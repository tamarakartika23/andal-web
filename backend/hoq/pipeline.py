"""Analisis HoQ: mengunci sumber CR dan versi dokumen, lalu menjalankan modul dengan versi input yang dipilih eksplisit."""
import time
from datetime import datetime

from .. import config as cfg
from .. import runs
from ..runs import UserError
from . import adapter, documents, ec, engine, history, mapping, priority, products, prompting, retrieval, roof
from .engine import MODULES, STAGE_MODELS, analysis_folder, output, run_folder

NEEDS = {"ec": (), "mapping": ("ec",), "roof": ("ec", "mapping"), "priority": ("mapping",)}
DEFAULT_MODEL = "deepseek"      # sementara; bawaan ditetapkan setelah uji kecil (keputusan 33)
allow_draft_prompts = False      # hanya diubah oleh pengujian


def create(product_id, source_run_id, collection_version=None):
    """Salin CR terpilih ke analisis, sehingga analisis tetap utuh walaupun run ANDAL dipindahkan."""
    product, cr = products.get(product_id), adapter.load(source_run_id)
    if cr["status"] != adapter.READY:
        raise UserError(f"Tidak ada kandidat HoQ di run {source_run_id}. {cr['reason']}")
    version = collection_version or products.snapshot(product_id)
    products.collection(product_id, version)
    analysis_id = engine.new_id("H")
    path = cfg.DATA / "hoq" / analysis_id
    runs.write_json(path / "cr.json", cr)
    runs.write_json(path / "hoq.json", {"analysis_id": analysis_id, "created": products.now(), "product_id": product_id, "product_name": product["name"], "collection_version": version,
                                        "source": {k: cr[k] for k in ("module_run_id", "output_version", "corrected_from", "sha256", "review_status")}})
    return analysis_id


def find(product_id, source_run_id, version):
    """Analisis terbaru dengan CR dan versi dokumen yang sama persis, atau None."""
    digest = adapter.load(source_run_id)["sha256"]
    return next((a["analysis_id"] for a in analyses(source_run_id)
                 if (a["product_id"], a["collection_version"], a["source"]["sha256"]) == (product_id, version, digest)), None)


def analyses(source_run_id):
    """Semua analisis dari satu run ANDAL, terbaru lebih dulu."""
    base = cfg.DATA / "hoq"
    found = [get(p.name) for p in sorted(base.iterdir(), reverse=True) if engine.ANALYSIS_ID.match(p.name) and (p / "hoq.json").is_file()] if base.is_dir() else []
    return [a for a in found if a["source"]["module_run_id"] == source_run_id]


def recover():
    """Run modul yang terputus karena aplikasi ditutup dapat dilanjutkan."""
    for f in (cfg.DATA / "hoq").glob("*/*/*/manifest.json"):
        m = runs.read_json(f)
        if m["status"] == "running":
            runs.write_json(f, m | {"status": "stopped", "message": "Aplikasi ditutup saat analisis berjalan. Jalankan lagi; yang berhasil tidak diulang."})


def get(analysis_id):
    return runs.read_json(analysis_folder(analysis_id) / "hoq.json")


def module_runs(analysis_id):
    path = analysis_folder(analysis_id)
    return [x for m in MODULES for x in sorted((runs.read_json(f) for f in (path / m).glob("*/manifest.json")), key=order)]


def stamp():
    return time.time()


def order(manifest):
    """Urutan pembuatan. Run dari versi lama hanya mencatat waktu sampai detik."""
    return manifest.get("stamp") or datetime.fromisoformat(manifest["created"]).timestamp()


def _crs(analysis_id):
    return runs.read_json(analysis_folder(analysis_id) / "cr.json")["items"]


def _inputs(analysis_id, module, refs):
    """Isi setiap input dan catatan versinya. Semua input harus berasal dari EC yang sama."""
    if set(refs) != set(NEEDS[module]):
        raise UserError(f"Modul {module} memerlukan pilihan run: {', '.join(NEEDS[module]) or 'tidak ada'}.")
    data, version = {"cr": _crs(analysis_id)}, lambda r: runs.read_json(run_folder(analysis_id, r) / "manifest.json")["output_version"]
    lineage = [{"module": "cr", "run_id": get(analysis_id)["source"]["module_run_id"], "output_version": get(analysis_id)["source"]["output_version"], "sha256": runs.sha(data["cr"])}]
    if "mapping" in refs:
        source = next(i["run_id"] for i in runs.read_json(run_folder(analysis_id, refs["mapping"]) / "manifest.json")["inputs"] if i["module"] == "ec")
        if refs.get("ec", source) != source:
            raise UserError(f"Mapping {refs['mapping']} dibuat dari EC {source}, bukan {refs['ec']}.")
        data["cells"], data["directions"] = output(analysis_id, refs["mapping"], "cells"), output(analysis_id, refs["mapping"], "ec_directions")
        refs = {"ec": source, **refs}
    if "ec" in refs:
        data["ec"] = output(analysis_id, refs["ec"], "master_ec")
        lineage.append({"module": "ec", "run_id": refs["ec"], "output_version": version(refs["ec"]), "sha256": runs.sha(data["ec"])})
    if "mapping" in refs:
        lineage.append({"module": "mapping", "run_id": refs["mapping"], "output_version": version(refs["mapping"]), "sha256": runs.sha([data["cells"], data["directions"]])})
    return data, lineage


def estimate(analysis_id, module, refs):
    """Jumlah panggilan LLM sebelum berjalan. Biaya hanya diberikan bila tahap dan model itu sudah pernah tercatat."""
    data, _ = _inputs(analysis_id, module, refs)
    n_cr, n_ec = len(data["cr"]), len(data.get("ec", []))
    if module == "ec":
        limit = ec.ALL_PAIRS_LIMIT * (ec.ALL_PAIRS_LIMIT - 1) // 2
        return {"calls": n_cr, "extra": f"ditambah paling banyak {-(-limit // ec.PAIRS_PER_CALL)} panggilan relasi EC dan beberapa panggilan rumusan wakil", "cr": n_cr}
    if module == "mapping":
        return {"calls": n_cr * n_ec, "extra": "ditambah satu panggilan usulan 0 untuk setiap sel yang tidak dibahas dokumen", "cr": n_cr, "ec": n_ec, "cr_ec_pairs": n_cr * n_ec, "ec_ec_pairs": n_ec * (n_ec - 1) // 2}
    if module == "roof":
        return {"calls": n_ec * (n_ec - 1) // 2, "ec": n_ec, "ec_ec_pairs": n_ec * (n_ec - 1) // 2}
    return {"calls": 0}


def average_cost(substage, model):
    """Rata-rata biaya nyata per panggilan dari log semua analisis di komputer ini, atau None bila belum pernah tercatat."""
    found = [r["cost_usd"] for f in (cfg.DATA / "hoq").glob("H-*/*/*/log.jsonl") for r in engine.read_log(f.parent)
             if r["substage"] == substage and (r["model"] or "").startswith(model) and r["cost_usd"] is not None and r["status"] == "ok"]
    return sum(found) / len(found) if found else None


def start(analysis_id, module, refs=None, models=None, approved_calls=None, use_cache=True, stop=None, report=None, reuse=False):
    """Jalankan modul, atau lanjutkan run yang belum selesai dengan input dan setelan yang sama. Mengembalikan manifest.

    reuse = pakai run yang sudah selesai bila input dan setelannya sama persis, daripada membuat salinannya."""
    if module not in MODULES:
        raise UserError("Modul tidak dikenal.")
    refs, info = refs or {}, get(analysis_id)
    data, lineage = _inputs(analysis_id, module, refs)
    chosen = dict.fromkeys(STAGE_MODELS[module], DEFAULT_MODEL) | (models or {})
    if set(chosen) != set(STAGE_MODELS[module]) or any(k not in cfg.CATALOG for k in chosen.values()):
        raise UserError("Pilihan model tidak dikenal.")
    drafts = [s for s in STAGE_MODELS[module] if not prompting.approved(s)]
    if drafts and not allow_draft_prompts:
        raise UserError(f"Prompt {', '.join(drafts)} masih draf dan belum disetujui, jadi API tidak dipanggil.")
    need = estimate(analysis_id, module, refs)["calls"]
    if approved_calls != need:
        raise UserError(f"Modul {module} memerlukan {need} panggilan LLM. Setujui jumlah itu untuk melanjutkan.")

    config = {"models": {s: {k: cfg.CATALOG[m][k] for k in ("name", "model", "tag", "provider", "params", "timeout")} for s, m in chosen.items()},
              "prompts": {s: {"version": prompting.VERSIONS[s], "sha256": runs.sha(prompting.template(s))} for s in STAGE_MODELS[module]},
              "retrieval": {"config": retrieval.CONFIG[module], "embedding": cfg.EMBEDDING["model"]} if module in retrieval.CONFIG else None,
              "collection_version": info["collection_version"], "chunking": documents.CONFIG, "algorithm": engine.ALGORITHM_VERSION}
    fingerprint = runs.sha([lineage, config])
    if reuse and (same := [m for m in module_runs(analysis_id) if m["module"] == module and m["status"] == "done" and m["fingerprint"] == fingerprint]):
        return same[-1]
    again = next((m for m in module_runs(analysis_id) if m["module"] == module and m["status"] != "done" and m["fingerprint"] == fingerprint and m["use_cache"] == use_cache), None)
    run_id = again["module_run_id"] if again else engine.new_id(module)
    path = analysis_folder(analysis_id) / module / run_id
    manifest = {"schema_version": "1.0", "module": module, "module_run_id": run_id, "output_version": "otomatis", "created": again["created"] if again else products.now(), "stamp": order(again) if again else stamp(), "status": "running", "message": "",
                "inputs": lineage, "human_input": any(i["output_version"] != "otomatis" for i in lineage), **config, "fingerprint": fingerprint, "use_cache": use_cache, "approved_calls": need, "counts": {}}
    runs.write_json(path / "manifest.json", manifest)
    worker = engine.Engine(analysis_id, path, "resume" if again else "first_run", use_cache, stop, report)
    try:
        index = None
        if module in retrieval.CONFIG:
            index = retrieval.Index(worker, products.collection(info["product_id"], info["collection_version"])[1])
        name = info["product_name"]
        if module == "ec":
            counts = ec.run(worker, name, data["cr"], index)
        elif not data["ec"]:
            raise UserError("Tidak ada Master EC, jadi modul ini tidak dapat dijalankan. Tambahkan dokumen yang membahas kebutuhan pelanggan ini.")
        elif module == "mapping":
            counts = mapping.run(worker, name, data["cr"], data["ec"], index)
        elif module == "roof":
            counts = roof.run(worker, name, data["ec"], data["directions"], index)
        else:
            counts = priority.run(worker, data["cr"], data["ec"], data["cells"])
        manifest |= {"status": "done", "counts": counts, "finished": products.now()}
    except InterruptedError:
        manifest |= {"status": "stopped", "message": "Dihentikan. Panggilan yang berhasil tersimpan."}
    except Exception as e:
        manifest |= {"status": "failed", "message": str(e)[:400]}
        runs.write_json(path / "manifest.json", manifest)
        raise
    runs.write_json(path / "manifest.json", manifest)
    if manifest["status"] == "done":
        history.save(analysis_id, run_id)
    return manifest
