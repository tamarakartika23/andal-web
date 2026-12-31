"""Hasil Kandidat HoQ sebuah run ANDAL sebagai input EC Discovery.

Hanya membaca. Run sumber selalu dipilih pemanggil; tidak ada pemilihan "run terbaru".

    python -m backend.hoq.adapter                      daftar run yang dapat dipakai
    python -m backend.hoq.adapter <run_id>             ringkasan input EC
    python -m backend.hoq.adapter <run_id> cr.json     simpan input EC
"""
import csv
import math
import sys
from pathlib import Path

from .. import review, runs
from ..runs import UserError

SCHEMA_VERSION = "1.0"
READY, EMPTY = "ready", "no_candidates"


def _number(value):
    return float(value) if value not in ("", None) else None


def _version(state):
    return "terkoreksi" if state.get("parent") else "otomatis"


def _priority(path):
    with open(path / "run_results" / "prioritisasi_cr.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _item(row, master):
    return {
        "cr_id": row["id_master"], "cr_label": row["rumusan_cr"],
        "importance": _number(row["importance"]), "satisfaction": _number(row["satisfaction"]), "opportunity_score": _number(row["opportunity"]),
        "opportunity_region": row["wilayah_opportunity"], "ipa_kano_category": row["kategori_ipa_kano"],
        "evidence_count": int(row["jumlah_evidence"]), "review_count": int(row["frekuensi"]), "evidence_status": row["status_evidence"],
        "evidence_refs": [{"review_id": e["review_id"], "source_cr_id": e["id_asal"], "evidence_id": e["id_evidence"], "quote": e["kutipan"]} for e in master["evidence"]]}


def _check(item):
    """Hentikan bila keluaran ANDAL tidak konsisten, daripada meneruskan bobot yang keliru ke HoQ."""
    i, s, o = item["importance"], item["satisfaction"], item["opportunity_score"]
    problems = []
    if None in (i, s, o) or not math.isclose(o, i + max(i - s, 0), abs_tol=1e-9):
        problems.append("Opportunity score tidak sesuai dengan importance dan satisfaction")
    if item["opportunity_region"] != "underserved":
        problems.append("kandidat berada di luar wilayah underserved")
    if len(item["evidence_refs"]) != item["evidence_count"] or len({e["review_id"] for e in item["evidence_refs"]}) != item["review_count"]:
        problems.append("jumlah evidence atau ulasan tidak cocok")
    if problems:
        raise UserError(f"{item['cr_id']}: {'; '.join(problems)}.")


def _reason(rows, report):
    """Penjelasan mengapa tidak ada kandidat HoQ."""
    if not rows:
        return "Tidak ada CR produk di run ini."
    if report["frekuensi_min"] == report["frekuensi_maks"]:
        return (f"Semua {len(rows)} Master CR disebut oleh jumlah ulasan yang sama ({report['frekuensi_min']}), jadi importance dan Opportunity tidak dapat dihitung. "
                "Tambahkan ulasan, atau periksa apakah ada CR bermakna sama yang belum tergabung.")
    unrated = sum(not r["satisfaction"] for r in rows)
    return "Tidak ada Master CR di wilayah underserved." + (f" {unrated} Master CR tidak memiliki skor polaritas." if unrated else "")


def review_status(run_id):
    """Berapa hasil AI yang sudah ditandai peneliti pada versi ini. Bukan bagian dari sha256, karena dapat berubah tanpa mengubah CR."""
    data = review.view(run_id)
    keys = {"ekstraksi": ["e:" + c["id"] for r in data["reviews"] for c in r["cr"]],
            "polaritas": [f"p:{c['id']}@{e['id']}" for r in data["reviews"] for c in r["cr"] for e in c["evidence"] if "dinilai" in e],
            "konsolidasi": ["k:" + m["id"] for m in data["masters"]]}
    return {s: {"decided": sum(data["marks"].get(k, {}).get("v") in ("ok", "no") for k in ks), "total": len(ks)} for s, ks in keys.items()}


def load(run_id):
    """Keluaran CR sebuah run dalam bentuk kontrak antarmodul."""
    path, state = runs._finished(run_id), runs.get(run_id)
    rows, report = _priority(path), runs.read_json(path / "run_results" / "evaluation_report.json")
    masters = {m["id_master"]: m for m in runs.read_json(path / "master_cr.json")}
    items = [_item(r, masters[r["id_master"]]) for r in rows if r["kandidat_hoq"] == "True"]
    for item in items:
        _check(item)
    manifest = runs.read_json(path / "run_manifest.json")
    return {
        "schema_version": SCHEMA_VERSION, "module": "cr", "module_run_id": run_id, "output_version": _version(state), "created": state["created"],
        "status": READY if items else EMPTY, "reason": "" if items else _reason(rows, report),
        "product_label": state["product"], "note": state.get("note") or "", "corrected_from": state.get("parent"),
        "reviews": state["reviews"], "master_cr_count": len(rows),
        "config": {k: manifest.get(k) for k in ("models", "prompt_sha256", "pairing", "embedding", "seed")},
        "sha256": runs.sha(items), "items": items, "review_status": review_status(run_id)}


def sources():
    """Semua run selesai yang dapat dipilih sebagai sumber, terbaru lebih dulu."""
    out = []
    for state in runs.list_runs():
        if state["status"] != "done":
            continue
        rows = _priority(runs.folder(state["id"]))
        out.append({"run_id": state["id"], "output_version": _version(state), "corrected_from": state.get("parent"), "product_label": state["product"],
                    "note": state.get("note") or "", "created": state["created"], "reviews": state["reviews"], "master_cr_count": len(rows),
                    "candidate_count": sum(r["kandidat_hoq"] == "True" for r in rows)})
    return out


def main(args):
    if not args:
        for s in sources():
            print(f"{s['run_id']}  {s['output_version']:<10}  {s['candidate_count']} kandidat  {s['product_label']}{' · ' + s['note'] if s['note'] else ''}")
        return
    data = load(args[0])
    print(f"{data['product_label']} · {data['output_version']} · {len(data['items'])} kandidat dari {data['master_cr_count']} Master CR")
    for i in data["items"]:
        print(f"  {i['cr_id']}  O = {i['opportunity_score']:.2f}  {i['review_count']} ulasan  {i['cr_label']}")
    if data["reason"]:
        print("  " + data["reason"])
    for stage, x in data["review_status"].items():
        print(f"  {stage}: {x['decided']} dari {x['total']} sudah diperiksa")
    if len(args) > 1:
        runs.write_json(Path(args[1]), data)
        print(f"Tersimpan: {args[1]}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except UserError as e:
        sys.exit(str(e))
