"""Modul 5: prioritas teknis. Seluruhnya deterministik, tanpa LLM.

P_j = jumlah (Opportunity CR × skor relasi) dari sel yang diketahui. Skor 0 termasuk diketahui; N/A tidak.
Hanya EC yang semua selnya diketahui yang diperingkat (keputusan 34). Persentase dihitung di antara EC yang lengkap."""


def calculate(crs, ec_ids, cells):
    weight = {c["cr_id"]: c["opportunity_score"] for c in crs}
    score = {(c["cr_id"], c["ec_id"]): c["score"] for c in cells}
    if set(score) != {(c, e) for c in weight for e in ec_ids}:
        raise ValueError("Relationship matrix tidak memuat semua pasangan CR–EC")
    total, rows = sum(weight.values()), []
    for e in ec_ids:
        parts = {c: None if score[c, e] == "N/A" else weight[c] * int(score[c, e]) for c in weight}
        known = [c for c, v in parts.items() if v is not None]
        rows.append({"ec_id": e, "absolute": sum(parts[c] for c in known) if known else None, "relative": None, "rank": None, "rankable": len(known) == len(weight),
                     "coverage": sum(weight[c] for c in known) / total if total else None, "known_cells": len(known), "total_cells": len(weight), "missing_cr_ids": [c for c in weight if c not in known], "contributions": parts})
    complete = [r for r in rows if r["rankable"]]
    whole = sum(r["absolute"] for r in complete)
    if whole > 0:      # semua nol: persentase dan peringkat tidak bermakna
        for r in complete:
            r["relative"] = r["absolute"] / whole
            r["rank"] = 1 + sum(round(o["absolute"], 12) > round(r["absolute"], 12) for o in complete)
    rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, r["ec_id"]))
    shares = {c: w / total if total else None for c, w in weight.items()}
    return {"rows": rows, "cr_weight_share": shares, "complete": len(complete), "incomplete": len(rows) - len(complete),
            "note": "" if whole > 0 else "Belum ada EC yang semua hubungannya diketahui." if not complete else "Semua EC yang lengkap bernilai 0, jadi tidak ada peringkat."}


def run(engine, crs, ecs, cells):
    result = engine.step("technical_prioritization", lambda: calculate(crs, [e["ec_id"] for e in ecs], cells), len(cells))
    engine.save("priority", result)
    return {"ec": len(ecs), "ranked": sum(r["rank"] is not None for r in result["rows"]), "incomplete": result["incomplete"]}
