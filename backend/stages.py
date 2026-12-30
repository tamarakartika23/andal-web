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
