"""Modul 2: ekstraksi EC per CR, exact deduplication, konsolidasi semantik, dan Master EC."""
import json
import random
from collections import Counter
from itertools import combinations

from .. import config as cfg
from .. import stages
from ..runs import UserError
from . import evidence, prompting, retrieval

PAIRS_PER_CALL, GROUPS_PER_CALL, ALL_PAIRS_LIMIT = 20, 10, 45      # batas semua pasangan: keputusan 36
IDENTITY = ("ec_name", "ec_definition", "measurement_object", "measurement_condition", "unit")


def text(ec):
    """Rumusan EC untuk prompt dan pencarian."""
    extra = "; ".join(f"{label}: {ec[k]}" for label, k in (("objek ukur", "measurement_object"), ("kondisi ukur", "measurement_condition")) if ec[k])
    return f"{ec['ec_name']} [{ec['unit']}]. {ec['ec_definition']}" + (f" ({extra})" if extra else "")


def check_extraction(answer):
    if (answer["status"] == "unknown") != (not answer["ecs"]):
        raise ValueError("Status dan daftar EC tidak konsisten")
    if any(not e["ec_name"].strip() or not e["ec_definition"].strip() for e in answer["ecs"]):
        raise ValueError("EC tanpa nama atau definisi")
    return answer


def candidates(crs, answers, sent, index):
    """Semua EC yang diusulkan, termasuk yang ditolak kode beserta alasannya."""
    out = []
    for cr in crs:
        for e in answers[cr["cr_id"]]["ecs"]:
            issues = evidence.problems(True, e["chunk_id"], e["quotes"], sent[cr["cr_id"]], index)
            issues += ["tanpa satuan"] * (not e["unit"].strip()) + ["tanpa objek ukur"] * (not e["measurement_object"].strip())
            out.append({"ec_candidate_id": f"C{len(out) + 1:03d}", "origin_cr_id": cr["cr_id"], **{k: e[k].strip() for k in (*IDENTITY, "scale_orientation", "evidence_type", "abstraction_note", "rationale")},
                        "evidence": evidence.reference(e["chunk_id"], e["quotes"], index), "status": "ditolak" if issues else "diterima", "issues": issues})
    return out


def deduplicate(found):
    """Gabung hanya bila nama, definisi, objek, kondisi, dan satuannya sama. Nama yang sama saja tidak cukup (§5.5)."""
    groups = {}
    for c in found:
        if c["status"] == "diterima":
            groups.setdefault(tuple(evidence.normalize(c[k]) for k in IDENTITY), []).append(c)
    return [{"unique_id": f"U{n:03d}", "candidate_ids": [c["ec_candidate_id"] for c in g], **{k: g[0][k] for k in (*IDENTITY, "scale_orientation")},
             "origin_cr_ids": list(dict.fromkeys(c["origin_cr_id"] for c in g))} for n, g in enumerate(groups.values(), 1)]


def check_labels(batch, pairs):
    def check(answer):
        rows = answer["labels"]
        if Counter(r["pair_id"] for r in rows) != Counter(batch):
            raise ValueError("Ada pasangan yang hilang, ganda, atau tidak dikenal")
        if any((r["ec_a"], r["ec_b"]) != pairs[r["pair_id"]] for r in rows):
            raise ValueError("ID EC salah atau A/B tertukar")
        return rows
    return check


def check_choices(batch, groups):
    def check(answer):
        rows = answer["choices"]
        if Counter(r["group_id"] for r in rows) != Counter(batch) or any(r["representative_id"] not in groups[r["group_id"]] for r in rows):
            raise ValueError("Kelompok atau rumusan wakil tidak sesuai input")
        return rows
    return check


def masters(groups, choices, by_id, found):
    source, out = {c["ec_candidate_id"]: c for c in found}, []
    for g, members in groups.items():
        chosen = choices.get(g, members[0])
        ids = [c for m in members for c in by_id[m]["candidate_ids"]]
        orientation = {by_id[m]["scale_orientation"] for m in members}
        flags = (["orientasi skala anggota berbeda"] if len(orientation) > 1 else []) + (["nilai lebih besar berarti karakteristik lebih lemah; periksa namanya"] if by_id[chosen]["scale_orientation"] == "berlawanan" else [])
        out.append({"ec_id": f"EC{len(out) + 1:02d}", "representative_id": chosen, "member_ids": members, "candidate_ids": ids, **{k: by_id[chosen][k] for k in (*IDENTITY, "scale_orientation")},
                    "origin_cr_ids": list(dict.fromkeys(source[c]["origin_cr_id"] for c in ids)),
                    "evidence": [{"ec_candidate_id": c, "origin_cr_id": source[c]["origin_cr_id"], "evidence_type": source[c]["evidence_type"], **source[c]["evidence"]} for c in ids], "flags": flags})
    return out


def run(engine, product, crs, index):
    version = prompting.VERSIONS
    queries = engine.embed("retrieval", [c["cr_label"] for c in crs])
    hits = engine.step("retrieval", lambda: {c["cr_id"]: index.mmr(q) for c, q in zip(crs, queries)}, len(crs), "retrieval", config=retrieval.CONFIG["ec"])
    engine.save("retrieval", [r for c in crs for r in retrieval.record(c["cr_id"], c["cr_label"], hits[c["cr_id"]])])
    sent = {k: [h[0] for h in v] for k, v in hits.items()}
    answers = engine.map("ekstraksi_ec", {c["cr_id"]: (prompting.fill("ekstraksi_ec", nama_produk=product, cr=c["cr_label"], chunks=index.block(sent[c["cr_id"]])), check_extraction) for c in crs},
                         prompting.SCHEMAS["ekstraksi_ec"], version["ekstraksi_ec"])
    found = engine.step("verifikasi_kutipan", lambda: candidates(crs, answers, sent, index), sum(len(a["ecs"]) for a in answers.values()))
    engine.save("candidates", found)
    engine.save("cr_status", [{"cr_id": c["cr_id"], "status": answers[c["cr_id"]]["status"], "unknown_reason": answers[c["cr_id"]]["unknown_reason"],
                               "accepted": sum(f["origin_cr_id"] == c["cr_id"] and f["status"] == "diterima" for f in found)} for c in crs])
    unique = engine.step("exact_deduplication", lambda: deduplicate(found), len(found))
    engine.save("unique", unique)
    if len(unique) > ALL_PAIRS_LIMIT:
        raise UserError(f"Ada {len(unique)} EC unik, di atas batas {ALL_PAIRS_LIMIT} untuk membandingkan semua pasangan. Ambang saringan embedding untuk EC belum ditetapkan (keputusan 36).")

    by_id = {u["unique_id"]: u for u in unique}
    pairs = {f"EP{n:04d}": p for n, p in enumerate(combinations(sorted(by_id), 2), 1)}
    order = list(pairs)
    random.Random(cfg.SEED).shuffle(order)
    batches = {f"B{n:03d}": order[i:i + PAIRS_PER_CALL] for n, i in enumerate(range(0, len(order), PAIRS_PER_CALL), 1)}
    line = lambda p: json.dumps({"pair_id": p, "ec_a": pairs[p][0], "teks_a": text(by_id[pairs[p][0]]), "ec_b": pairs[p][1], "teks_b": text(by_id[pairs[p][1]])}, ensure_ascii=False)
    labelled = engine.map("relasi_ec", {k: (prompting.fill("relasi_ec", nama_produk=product, pairs="\n".join(map(line, b))), check_labels(b, pairs)) for k, b in batches.items()},
                          prompting.SCHEMAS["relasi_ec"], version["relasi_ec"])
    labels = sorted((r for rows in labelled.values() for r in rows), key=lambda r: r["pair_id"])
    engine.save("pair_labels", labels)
    as_cr = [{"id_cr_a": r["ec_a"], "id_cr_b": r["ec_b"], "relation": r["relation"], "pair_id": r["pair_id"]} for r in labels]
    groups, conflicts = engine.step("pengelompokan", lambda: stages.group_equivalents([{"id_candidate": u} for u in by_id], as_cr), len(unique))
    engine.save("conflicts", [{"pair_id": c["pair_id"], "ec_a": c["id_cr_a"], "ec_b": c["id_cr_b"]} for c in conflicts])

    multi = [g for g, m in groups.items() if len(m) > 1]
    batches = {f"B{n:03d}": multi[i:i + GROUPS_PER_CALL] for n, i in enumerate(range(0, len(multi), GROUPS_PER_CALL), 1)}
    line = lambda g: json.dumps({"group_id": g, "anggota": [{"id": m, "ec": text(by_id[m])} for m in groups[g]]}, ensure_ascii=False)
    picked = engine.map("wakil_ec", {k: (prompting.fill("wakil_ec", nama_produk=product, groups="\n".join(map(line, b))), check_choices(b, groups)) for k, b in batches.items()},
                        prompting.SCHEMAS["wakil_ec"], version["wakil_ec"])
    choices = [r for rows in picked.values() for r in rows]
    engine.save("representative_choices", choices)
    result = engine.step("master_ec", lambda: masters(groups, {r["group_id"]: r["representative_id"] for r in choices}, by_id, found), len(groups))
    engine.save("master_ec", result)
    return {"cr": len(crs), "candidates": len(found), "rejected": sum(c["status"] == "ditolak" for c in found), "unique": len(unique), "pairs": len(pairs), "conflicts": len(conflicts), "master_ec": len(result)}
