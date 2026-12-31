"""Modul 3: relasi dan arah CR–EC dalam satu panggilan per pasangan, lalu agregasi arah per EC oleh kode.

Skor 9/3/1 hanya dari dokumen. Sel yang tidak dibahas dokumen (N/A) ditanyakan sekali lagi dengan prompt terpisah: bila AI tidak menemukan mekanisme
langsung maupun tidak langsung, selnya menjadi usulan 0 (source "reasoning") dan langsung dihitung sampai diperiksa manusia (keputusan 57-59)."""
from . import evidence, prompting, retrieval
from .ec import text

KNOWN = ("9", "3", "1", "0")
RELATED = ("9", "3", "1")


def judge(answer, sent, index):
    """Terapkan aturan rubrik. Skor yang gagal diperiksa menjadi N/A; arah yang gagal menjadi "?" tanpa menggugurkan skornya."""
    r, d = answer["relationship"], answer["direction"]
    score, kind, none = r["score"], r["evidence_type"], r["score"] == "N/A"
    issues = evidence.problems(not none, r["chunk_id"], r["quotes"], sent, index)
    if score == "0" and kind != "membantah":
        issues.append("skor 0 tanpa kutipan yang membantah")
    if kind == "membantah" and score not in ("0", "1"):
        issues.append("kutipan membantah tetapi skor lebih dari 1")
    if any(none != (r[k] == "tidak_ada") for k in ("evidence_type", "outcome_type", "evidence_path")):
        issues.append("N/A dan jenis bukti tidak konsisten")
    final = "N/A" if issues else score

    value = d["value"]
    turn = evidence.problems(value != "?", d["chunk_id"], d["quotes"], sent, index)
    if value == "◇" and not d["range_condition"].strip():
        turn.append("◇ tanpa rentang atau kondisi")
    if value != "?" and score not in RELATED:
        turn.append("arah diisi padahal tidak ada hubungan")
    direction = None if final not in RELATED else "?" if turn else value      # None = tidak berlaku
    return {"mechanism": answer["mechanism"], "score_llm": score, "score": final, "evidence_type": kind, "outcome_type": r["outcome_type"], "evidence_path": r["evidence_path"],
            "relationship_evidence": evidence.reference(r["chunk_id"], r["quotes"], index) if final != "N/A" else None, "relationship_rationale": r["rationale"], "relationship_issues": issues,
            "direction_llm": value, "direction": direction, "range_condition": d["range_condition"],
            "direction_evidence": evidence.reference(d["chunk_id"], d["quotes"], index) if direction not in (None, "?") else None, "direction_rationale": d["rationale"], "direction_issues": turn,
            "source": "unknown" if final == "N/A" else "document"}


def aggregate(cells, ec_ids):
    """Arah per EC: semua yang diketahui sama menghasilkan arah itu; berbeda menghasilkan conflict, bukan optimum; tidak ada menghasilkan "?"."""
    out = []
    for ec in ec_ids:
        mine = [c for c in cells if c["ec_id"] == ec]
        known = {c["direction"] for c in mine if c["direction"] not in (None, "?")}
        out.append({"ec_id": ec, "direction": "?" if not known else known.pop() if len(known) == 1 else "conflict", "by_cr": {c["cr_id"]: c["direction"] for c in mine if c["direction"] is not None}})
    return out


def run(engine, product, crs, ecs, index):
    pairs = {f"{c['cr_id']}_{e['ec_id']}": (c, e) for c in crs for e in ecs}      # semua pasangan, tanpa saringan kemiripan
    queries = {k: f"{c['cr_label']}\n{text(e)}" for k, (c, e) in pairs.items()}
    vectors = engine.embed("retrieval", list(queries.values()))
    hits = engine.step("retrieval", lambda: {k: index.top(q, retrieval.MAPPING_TOP_K, [v["chunk_id"] for v in pairs[k][1]["evidence"]]) for k, q in zip(pairs, vectors)}, len(pairs), "retrieval",
                       config=retrieval.CONFIG["mapping"])
    engine.save("retrieval", [r for k in pairs for r in retrieval.record(k, queries[k], hits[k])])
    sent = {k: [h[0] for h in v] for k, v in hits.items()}
    answers = engine.map("joint", {k: (prompting.fill("joint", nama_produk=product, cr=c["cr_label"], ec=text(e), chunks=index.block(sent[k])), lambda a: a) for k, (c, e) in pairs.items()},
                         prompting.SCHEMAS["joint"], prompting.VERSIONS["joint"])

    def cells():
        out = []
        for k, (c, e) in pairs.items():
            cell = {"cr_id": c["cr_id"], "ec_id": e["ec_id"], "origin": c["cr_id"] in e["origin_cr_ids"], **judge(answers[k], sent[k], index)}
            cell["flags"] = flags(cell)
            out.append(cell)
        return out
    result = engine.step("verifikasi_kutipan", cells, len(answers))
    empty = {f"{c['cr_id']}_{c['ec_id']}": c for c in result if c["score"] == "N/A"}
    proposals = engine.map("usulan_nol", {k: (prompting.fill("usulan_nol", nama_produk=product, cr=pairs[k][0]["cr_label"], ec=text(pairs[k][1])), check_proposal) for k in empty}, prompting.SCHEMAS["usulan_nol"], prompting.VERSIONS["usulan_nol"])
    engine.step("terapkan_usulan_nol", lambda: [propose(empty[k], p) for k, p in proposals.items()], len(proposals))
    engine.save("cells", result)
    directions = engine.step("agregasi_arah", lambda: aggregate(result, [e["ec_id"] for e in ecs]), len(result))
    engine.save("ec_directions", directions)
    return counts(result, directions, len(crs))


def check_proposal(answer):
    if not answer["reason"].strip() or not (answer["direct_path"].strip() and answer["indirect_path"].strip()):
        raise ValueError("Mekanisme langsung dan tidak langsung harus dipertimbangkan")
    return answer


def propose(cell, proposal):
    """Tempelkan usulan pada sel tanpa bukti dokumen. "mungkin_ada" tetap N/A."""
    cell["proposal"] = proposal
    if proposal["status"] == "tidak_ada_mekanisme":
        cell |= {"score": "0", "source": "reasoning", "flags": ["usulan 0 dari penalaran AI, bukan dari dokumen"]}
    return cell


def document_score(cell):
    """Skor menurut dokumen saja, tanpa usulan 0."""
    return "N/A" if "proposal" in cell else cell["score"]


def flags(cell):
    out = ["EC ditemukan untuk CR ini, tetapi hubungannya N/A"] if cell["origin"] and cell["score"] == "N/A" else []
    if cell["score"] in RELATED and cell["outcome_type"] == "proksi":      # keputusan 45: proksi boleh mendapat skor apa pun, tetapi selalu ditandai
        out.append("bukti proksi: dokumen tidak mengukur CR ini secara langsung")
    return out


def counts(result, directions, crs):
    count = lambda v: sum(c["score"] == v for c in result)
    return {"cr": crs, "ec": len(directions), "cells": len(result), **{f"score_{v}": count(v) for v in KNOWN}, "not_available": count("N/A"), "proxy": sum(c["score"] in RELATED and c["outcome_type"] == "proksi" for c in result),
            "direction_unknown": sum(d["direction"] == "?" for d in directions), "direction_conflict": sum(d["direction"] == "conflict" for d in directions), "human": sum("human" in c for c in result), "proposed_zero": sum(c["source"] == "reasoning" for c in result)}
