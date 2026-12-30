"""Aturan ANDAL yang deterministik: ID, pemeriksaan jawaban model, deduplikasi, dan pengelompokan. Tidak ada panggilan API."""
import json
import random
import re
from collections import Counter, defaultdict
from itertools import combinations

import numpy as np

from . import config as cfg
from .llm import fill


def review_block(review):
    return f'<ulasan review_id="{review["review_id"]}">{review["review_text"]}</ulasan>'


# ---------- 1. ekstraksi ----------

def literal_quote(quote, text):
    """Kutipan persis dari ulasan. Beda spasi atau huruf besar-kecil diperbaiki dari teks asli; selain itu ditolak."""
    if quote and quote in text:
        return quote
    words = quote.split()
    found = re.search(r"\s+".join(map(re.escape, words)), text, re.I) if words else None
    if not found:
        raise ValueError(f"Kutipan tidak ada di ulasan: {quote[:80]!r}")
    return found[0]


def check_extraction(review):
    def check(output):
        rid, crs, n = review["review_id"], [], 0
        for i, c in enumerate(output["customer_requirements"], 1):
            cid, evidence = f"{rid}#C{i:02d}", []
            if not c["rumusan_cr"].strip() or not c["evidence"]:
                raise ValueError("CR tanpa rumusan atau tanpa kutipan")
            for e in c["evidence"]:
                if e["review_id"] != rid:
                    raise ValueError("review_id pada evidence tidak sesuai")
                n += 1
                evidence.append({"review_id": rid, "id_asal": cid, "id_evidence": f"E{n:02d}",
                                 "kutipan": literal_quote(e["kutipan"], review["review_text"])})
            crs.append({"id_cr_lokal": cid, "rumusan_cr": c["rumusan_cr"].strip(), "aspect_type": c["aspect_type"], "evidence": evidence})
        return crs
    return check


# ---------- 2. polaritas ----------

def polarity_prompt(product, review, crs):
    block = "\n".join(
        f'<cr id="{c["id_cr_lokal"].split("#")[-1]}"><rumusan>{c["rumusan_cr"]}</rumusan>'
        + "".join(f'<evidence id="{e["id_evidence"]}">{e["kutipan"]}</evidence>' for e in c["evidence"]) + "</cr>" for c in crs)
    return fill("polaritas", nama_produk=product, blok_ulasan=review_block(review), blok_cr=block)


def check_polarity(crs):
    expected = {(c["id_cr_lokal"].split("#")[-1], e["id_evidence"]): c["id_cr_lokal"] for c in crs for e in c["evidence"]}

    def check(output):
        rows = output["penilaian_polaritas"]
        if Counter((r["id_cr_lokal"], r["id_evidence"]) for r in rows) != Counter(list(expected)):
            raise ValueError("Penilaian polaritas hilang, ganda, atau ID-nya salah")
        if any(not r["dinilai"] and float(r["skor"]) != 0 for r in rows):
            raise ValueError("Evidence yang tidak dinilai harus berskor 0")
        return [{"id_cr_lokal": expected[r["id_cr_lokal"], r["id_evidence"]], "id_evidence": r["id_evidence"],
                 "dinilai": r["dinilai"], "alasan": r["alasan"], "skor": float(r["skor"])} for r in rows]
    return check


# ---------- 3. deduplikasi rumusan identik ----------

def same_wording_key(text):
    return re.sub(r"[\W_]+", "", text.lower())


def deduplicate(extraction, polarity):
    """Gabung CR produk yang rumusannya identik (huruf dan angka saja). ID diacak dengan seed supaya tidak membawa urutan."""
    scores = {(p["id_cr_lokal"], p["id_evidence"]): p for p in polarity}
    groups = defaultdict(list)
    for r in extraction:
        for c in r["cr"]:
            if c["aspect_type"] == "product":
                groups[same_wording_key(c["rumusan_cr"])].append(c)
    keys = sorted(groups)
    random.Random(cfg.SEED).shuffle(keys)
    out = []
    for n, k in enumerate(keys, 1):
        wording = Counter(c["rumusan_cr"] for c in groups[k])
        evidence = []
        for c in groups[k]:
            for e in c["evidence"]:
                p = scores[c["id_cr_lokal"], e["id_evidence"]]
                evidence.append({**e, "dinilai": p["dinilai"], "skor": p["skor"], "alasan": p["alasan"]})
        out.append({"id_candidate": f"P{n:04d}", "rumusan_cr": min(wording, key=lambda w: (-wording[w], w)), "aspect_type": "product",
                    "source_ids": [c["id_cr_lokal"] for c in groups[k]], "evidence": evidence})
    return out


# ---------- 4. pasangan CR dan relasinya ----------

def pair_count(n):
    return n * (n - 1) // 2


def make_pairs(candidates):
    """{pair_id: (a, b)} untuk seluruh pasangan, tanpa batas jumlah."""
    ids = sorted(c["id_candidate"] for c in candidates)
    return {f"PR{n:04d}": p for n, p in enumerate(combinations(ids, 2), 1)}


def rank_pairs(pairs, vectors):
    """Kemiripan setiap pasangan dan keputusan penyaring, aturannya sama dengan riset (evaluasi_retrieval.py).

    peringkat = peringkat tetangga terbaik dari dua arah; seri diurutkan menurut ID. vectors = {id_candidate: vektor}."""
    ids = sorted(vectors)
    if len(ids) < 2:
        return []
    v = np.asarray([vectors[i] for i in ids], dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    cosine = v @ v.T
    np.fill_diagonal(cosine, -np.inf)
    order = np.argsort(-cosine, axis=1, kind="stable")
    rank = np.empty_like(order)
    np.put_along_axis(rank, order, np.arange(1, len(ids) + 1)[None, :], axis=1)
    rank, at = np.minimum(rank, rank.T), {k: n for n, k in enumerate(ids)}
    rows = []
    for p, (a, b) in pairs.items():
        c, r = float(cosine[at[a], at[b]]), int(rank[at[a], at[b]])
        rows.append({"pair_id": p, "id_cr_a": a, "id_cr_b": b, "cosine_similarity": round(c, 6), "peringkat": r,
                     "status": "dibandingkan" if r <= cfg.EMBEDDING["top_k"] and c >= cfg.EMBEDDING["threshold"] else "tidak dibandingkan"})
    return rows


def pair_batches(pairs):
    ids = list(pairs)
    random.Random(cfg.SEED).shuffle(ids)
    return [ids[i:i + cfg.PAIRS_PER_CALL] for i in range(0, len(ids), cfg.PAIRS_PER_CALL)]


def relation_prompt(product, batch, pairs, by_id):
    def side(i, s):
        c = by_id[i]
        return {f"id_cr_{s}": i, f"rumusan_cr_{s}": c["rumusan_cr"], f"evidence_{s}": list(dict.fromkeys(e["kutipan"] for e in c["evidence"]))}
    lines = [json.dumps({"pair_id": p, **side(pairs[p][0], "a"), **side(pairs[p][1], "b")}, ensure_ascii=False) for p in batch]
    return fill("relasi", nama_produk=product, daftar_pasangan="\n".join(lines))


def check_relations(batch, pairs):
    def check(output):
        rows = output["hasil_klasifikasi"]
        if Counter(r["pair_id"] for r in rows) != Counter(batch):
            raise ValueError("Ada pasangan yang hilang, ganda, atau tidak dikenal")
        if any((r["id_cr_a"], r["id_cr_b"]) != pairs[r["pair_id"]] for r in rows):
            raise ValueError("ID CR salah atau A/B tertukar")
        return rows
    return check


# ---------- 5. kelompok yang seluruh anggotanya equivalent ----------

def _largest_clique(neighbors):
    """Kelompok terbesar yang semua anggotanya saling equivalent; bila seri, ID terkecil lebih dulu."""
    best = []

    def search(chosen, options):
        nonlocal best
        if len(chosen) > len(best):
            best = chosen
        for n, i in enumerate(options):
            if len(chosen) + len(options) - n <= len(best):
                return      # sisa pilihan tidak mungkin menghasilkan kelompok yang lebih besar
            search([*chosen, i], [j for j in options[n + 1:] if j in neighbors[i]])
    search([], sorted(neighbors))
    return best


def group_equivalents(candidates, labels):
    """({id_kelompok: anggota}, konflik). Rantai equivalent yang tidak lengkap tidak digabung, tetapi dicatat sebagai konflik."""
    near = {c["id_candidate"]: set() for c in candidates}
    equal = [r for r in labels if r["relation"] == "equivalent"]
    for r in equal:
        near[r["id_cr_a"]].add(r["id_cr_b"])
        near[r["id_cr_b"]].add(r["id_cr_a"])
    groups, seen = [], set()
    for start in sorted(near):      # tiap komponen terhubung diproses sendiri; hasilnya sama, tetapi jauh lebih cepat
        if start in seen:
            continue
        part, queue = set(), [start]
        while queue:
            i = queue.pop()
            if i not in part:
                part.add(i)
                queue.extend(near[i])
        seen |= part
        rest = {i: near[i] for i in part}
        while rest:
            g = _largest_clique(rest)
            groups.append(g)
            rest = {i: v - set(g) for i, v in rest.items() if i not in g}
    named = {f"G{n:04d}": g for n, g in enumerate(sorted(groups), 1)}
    home = {i: k for k, g in named.items() for i in g}
    return named, [r for r in equal if home[r["id_cr_a"]] != home[r["id_cr_b"]]]


# ---------- koreksi peneliti (versi terkoreksi) ----------

def corrected_extraction(extraction, polarity, review):
    """(ekstraksi terkoreksi, polaritas yang tetap berlaku, {review_id: CR produk yang perlu dinilai AI}).

    CR yang dikoreksi atau ditambahkan dinilai ulang, karena skor lama menjawab CR yang berbeda."""
    marks, old = review["marks"], defaultdict(list)
    for p in polarity:
        old[p["id_cr_lokal"]].append(p)
    out, kept, todo = [], [], {}
    for r in extraction:
        rid, crs, ask = r["review_id"], [], []
        for c in r["cr"]:
            m = marks.get("e:" + c["id_cr_lokal"], {})
            if m.get("drop"):
                continue
            if m.get("v") == "no":
                c = {**c, "rumusan_cr": m["cr"], "aspect_type": m["aspect"]}
                if c["aspect_type"] == "product":
                    ask.append(c)
            else:
                for p in old[c["id_cr_lokal"]]:
                    q = marks.get(f"p:{p['id_cr_lokal']}@{p['id_evidence']}", {})
                    if q.get("v") == "no":
                        p = {**p, "dinilai": q["skor"] is not None, "skor": q["skor"] or 0.0, "alasan": ("Dikoreksi peneliti. " + q.get("why", "")).strip()}
                    kept.append(p)
            crs.append(c)
        last = max((int(e["id_evidence"][1:]) for c in r["cr"] for e in c["evidence"]), default=0)
        first = max((int(c["id_cr_lokal"].split("#H")[1]) for c in r["cr"] if "#H" in c["id_cr_lokal"]), default=0)
        for n, x in enumerate(review["added"].get(rid, []), 1):
            cid = f"{rid}#H{first + n:02d}"
            c = {"id_cr_lokal": cid, "rumusan_cr": x["cr"], "aspect_type": x["aspect"],
                 "evidence": [{"review_id": rid, "id_asal": cid, "id_evidence": f"E{last + n:02d}", "kutipan": x["quote"]}]}
            crs.append(c)
            if c["aspect_type"] == "product":
                ask.append(c)
        out.append({"review_id": rid, "cr": crs})
        if ask:
            todo[rid] = ask
    return out, kept, todo


def researcher_groups(masters, marks):
    """(kelompok yang diputuskan peneliti, pasangan yang dipisahkan), memakai kunci rumusan karena ID kandidat berganti di setiap run."""
    by_id, groups, apart = {m["id"]: m for m in masters}, [], set()
    def left(m):
        mark = marks.get("k:" + m["id"], {})
        return {k for i, k in m["members"].items() if mark.get("v") != "no" or i in mark["keep"]}
    for m in masters:
        mark = marks.get("k:" + m["id"], {})
        if mark.get("v") not in ("ok", "no"):
            continue
        g = left(m)
        if mark["v"] == "no":
            apart |= {frozenset((x, y)) for x in set(m["members"].values()) - g for y in g}
            for j in mark["join"]:
                g = g | left(by_id[j])
        groups.append(g)
    merged = []
    for g in groups:
        for other in [x for x in merged if x & g]:
            merged.remove(other)
            g = g | other
        merged.append(g)
    return merged, apart


def group_with_decisions(candidates, labels, groups):
    """Seperti group_equivalents, tetapi kelompok peneliti dan kelompok run asal tetap utuh. CR baru boleh masuk bila equivalent dengan semua anggotanya."""
    equal = {frozenset((r["id_cr_a"], r["id_cr_b"])) for r in labels if r["relation"] == "equivalent"}
    fixed, taken = [sorted(g) for g in groups if g], {i for g in groups for i in g}
    for g in sorted(fixed, key=lambda g: (-len(g), g)):
        for c in sorted(x["id_candidate"] for x in candidates):
            if c not in taken and all(frozenset((c, i)) in equal for i in g):
                g.append(c)
                taken.add(c)
        g.sort()
    rest = [c for c in candidates if c["id_candidate"] not in taken]
    free = {c["id_candidate"] for c in rest}
    others, _ = group_equivalents(rest, [r for r in labels if r["id_cr_a"] in free and r["id_cr_b"] in free])
    named = {f"G{n:04d}": g for n, g in enumerate(sorted([*fixed, *others.values()]), 1)}
    home = {i: k for k, g in named.items() for i in g}
    return named, [r for r in labels if r["relation"] == "equivalent" and home[r["id_cr_a"]] != home[r["id_cr_b"]]]


def known_labels(pairs, by_id, origin):
    """({pair_id: label} yang tidak perlu ditanyakan lagi, kelompok yang dipertahankan, dalam ID kandidat). Jawaban run asal dipakai lagi supaya beda hasil hanya berasal dari koreksi."""
    ids = {same_wording_key(c["rumusan_cr"]): i for i, c in by_id.items()}
    keys, flip = {i: k for k, i in ids.items()}, {"a_parent_of_b": "b_parent_of_a", "b_parent_of_a": "a_parent_of_b"}
    old = {}
    for r in origin["labels"]:
        rest = {k: r[k] for k in ("perlu_review", "alasan")}
        old[r["a"], r["b"]] = {"relation": r["relation"], **rest}
        old[r["b"], r["a"]] = {"relation": flip.get(r["relation"], r["relation"]), **rest}
    decided, apart = researcher_groups(origin["masters"], origin["review"]["marks"])
    groups = [{ids[k] for k in g if k in ids} for g in decided]
    settled = {k for g in decided for k in g} | {k for x in apart for k in x}
    # Kelompok lain dipertahankan. Tanpa ini, kelompok yang seri dapat berubah hanya karena ID kandidat diacak ulang.
    kept = [{ids[k] for k in m["members"].values() if k in ids and k not in settled} for m in origin["masters"]]
    out = {}
    for p, (a, b) in pairs.items():
        together, x = any(a in g and b in g for g in groups), old.get((keys[a], keys[b]))
        if together and (not x or x["relation"] != "equivalent"):
            x = {"relation": "equivalent", "perlu_review": False, "alasan": "Digabung peneliti."}
        elif not together and frozenset((keys[a], keys[b])) in apart:
            x = {"relation": "related", "perlu_review": False, "alasan": "Dipisahkan peneliti."}
        if x:
            out[p] = {"pair_id": p, "id_cr_a": a, "id_cr_b": b, **x}
    return out, groups + kept


def known_choices(groups, by_id, origin):
    """Rumusan wakil yang sudah ada: yang diganti peneliti, lalu wakil lama bila anggotanya tidak berubah.
    Kelompok yang digabung atau dikurangi peneliti memakai wakil lama yang didukung ulasan terbanyak."""
    marks, picked, old, touched = origin["review"]["marks"], [], {}, []
    for m in origin["masters"]:
        mark = marks.get("k:" + m["id"], {})
        if mark.get("v") == "no":
            touched.append({m["members"][i] for i in mark["keep"]})
            if mark["rep"] != m["rep"]:
                picked.append(m["members"][mark["rep"]])
        old[frozenset(m["members"].values())] = m["members"][m["rep"]]
    out = {}
    for g, members in groups.items():
        ids = {same_wording_key(by_id[i]["rumusan_cr"]): i for i in members}
        human = next((k for k in picked if k in ids), None)
        key = human or old.get(frozenset(ids))
        if not key and any(t & set(ids) for t in touched):
            support = lambda keys: len({e["review_id"] for k in keys if k in ids for e in by_id[ids[k]]["evidence"]})
            key = max(((support(keys), rep) for keys, rep in old.items() if rep in ids), key=lambda x: (x[0], [-ord(c) for c in x[1]]), default=(0, None))[1]
        if len(members) > 1 and key:
            out[g] = {"id_kelompok": g, "id_wakil": ids[key], "alasan": "Dipilih peneliti." if human else "Wakil run asal."}
    return out


# ---------- 6. rumusan wakil dan Master CR ----------

def choice_prompt(product, batch, groups, by_id):
    lines = [json.dumps({"id_kelompok": g, "anggota": [{"id_cr": i, "rumusan_cr": by_id[i]["rumusan_cr"]} for i in groups[g]]},
                        ensure_ascii=False) for g in batch]
    return fill("wakil", nama_produk=product, daftar_kelompok="\n".join(lines))


def check_choices(batch, groups):
    def check(output):
        rows = output["hasil"]
        if Counter(r["id_kelompok"] for r in rows) != Counter(batch):
            raise ValueError("Ada kelompok yang hilang, ganda, atau tidak dikenal")
        if any(r["id_wakil"] not in groups[r["id_kelompok"]] for r in rows):
            raise ValueError("Rumusan wakil bukan anggota kelompok")
        return rows
    return check


def build_masters(groups, choices, by_id):
    """(Master CR, pemetaan CR asal). Rumusan wakil selalu diambil apa adanya dari anggotanya."""
    masters, mapping = [], []
    for g, members in groups.items():
        chosen = choices[g]["id_wakil"] if g in choices else members[0]
        mid = "M" + members[0]
        masters.append({"id_master": mid, "rumusan_cr": by_id[chosen]["rumusan_cr"], "aspect_type": "product",
                        "id_wakil": chosen, "member_ids": members, "evidence": [e for i in members for e in by_id[i]["evidence"]]})
        mapping += [{"id_cr_lokal": s, "id_candidate": i, "id_master": mid} for i in members for s in by_id[i]["source_ids"]]
    return masters, mapping
