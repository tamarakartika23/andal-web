"""API halaman HoQ. Sumber CR selalu run ANDAL yang sedang dibuka peneliti; produk dan versi dokumennya dikunci saat analisis dibuat."""
import csv
import io
import threading
from urllib.parse import quote

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from .. import config as cfg
from .. import runs
from ..runs import UserError
from . import adapter, documents, engine, figure, history, pipeline, products, prompting, review

router = APIRouter(prefix="/api/hoq")
MAX_FILE = 60 * 10**6
_lock = threading.RLock()
_job = {}      # analisis yang sedang atau terakhir berjalan sejak aplikasi dibuka


# ---------- produk dan dokumen ----------

def _choice_file():
    return cfg.DATA / "hoq" / "produk_per_run.json"


def _choices():
    return runs.read_json(_choice_file()) if _choice_file().is_file() else {}


def _chosen(run_id, analyses):
    """Produk untuk run ini: yang dipilih peneliti, atau yang dipakai analisis terakhirnya."""
    known = {p["product_id"] for p in products.list_products()}
    return next((p for p in (_choices().get(run_id), *(a["product_id"] for a in analyses)) if p in known), None)


def _snapshot(product):
    return products.snapshot(product["product_id"]) if any(d.get("active", True) for d in product["documents"]) else None


def _new_vectors(product_id, version):
    """Jumlah potongan yang belum memiliki vektor, dan perkiraan biayanya."""
    texts = {c["text"] for c in products.collection(product_id, version)[1]}
    new = [t for t in texts if not engine.vector_file(t).is_file()]
    return {"chunks": len(new), "cost_usd": sum(len(t) for t in new) / 4 * cfg.EMBEDDING["usd_per_token"]}


def _current_prompts(m):
    """Apakah run ini memakai tahap dan versi prompt yang berlaku sekarang."""
    return set(m["prompts"]) == set(engine.STAGE_MODELS[m["module"]]) and all(p["sha256"] == runs.sha(prompting.template(s)) for s, p in m["prompts"].items())


def _summary(m):
    return {k: m[k] for k in ("module_run_id", "module", "status", "message", "created", "counts")} | {"finished": m.get("finished"), "output_version": m["output_version"], "parent": m.get("parent"), "correction": m.get("correction"), "order": pipeline.order(m), "current_prompts": _current_prompts(m), "calls": m["approved_calls"], "models": {s: x["name"] for s, x in m["models"].items()}}


@router.get("/run/{run_id}")
def overview(run_id: str):
    source, analyses = adapter.load(run_id), pipeline.analyses(run_id)
    product_id = _chosen(run_id, analyses)
    product = products.get(product_id) if product_id else None
    version = _snapshot(product) if product else None
    current = pipeline.find(product_id, run_id, version) if version else None
    need = None
    if version and source["items"]:
        need = {"calls": len(source["items"]), "embedding": _new_vectors(product_id, version), "average_usd": {k: pipeline.average_cost("ekstraksi_ec", m["model"]) for k, m in cfg.CATALOG.items()}}
    job = dict(_job) if _job.get("source_run_id") == run_id else None
    return {"source": {k: source[k] for k in ("module_run_id", "output_version", "corrected_from", "status", "reason", "product_label", "review_status")}
            | {"items": [{k: i[k] for k in ("cr_id", "cr_label", "opportunity_score", "review_count")} for i in source["items"]]},
            "products": [{"product_id": p["product_id"], "name": p["name"], "documents": len(p["documents"])} for p in products.list_products()],
            "product": product, "collection_version": version, "chunking": documents.CONFIG, "embedding_model": cfg.EMBEDDING["model"], "current_analysis": current, "estimate": need, "default_model": pipeline.DEFAULT_MODEL, "job": job,
            "analyses": [{k: a[k] for k in ("analysis_id", "created", "product_name", "collection_version")} | {"runs": [_summary(m) for m in pipeline.module_runs(a["analysis_id"])]} for a in analyses]}


@router.get("/run/{run_id}/status")
def run_status(run_id: str):
    """Status setiap modul untuk menu: none, running, stopped, failed, atau done. Mapping dihitung dari EC terbaru, atap dari mapping terbaru."""
    latest, refs = {}, {}
    all_runs = [(a["analysis_id"], m) for a in pipeline.analyses(run_id) for m in pipeline.module_runs(a["analysis_id"])]
    for module, source in (("ec", None), ("mapping", "ec"), ("roof", "mapping")):
        mine = [(a, m) for a, m in all_runs if m["module"] == module and (source is None or source in refs and any(i["run_id"] == refs[source] for i in m["inputs"]))]
        if mine:
            newest = max(mine, key=lambda x: pipeline.order(x[1]))[1]
            done = [m for _, m in mine if m["status"] == "done"]
            latest[module] = newest["status"] if newest["status"] == "running" else "done" if done else newest["status"]
            if done:
                refs[module] = max(done, key=pipeline.order)["module_run_id"]
    if _job.get("source_run_id") == run_id and _job.get("status") == "running":
        latest[_job["module"]] = "running"
    return {m: latest.get(m, "none") for m in ("ec", "mapping", "roof")}


@router.get("/templates/{module}")
def templates(module: str):
    """Template prompt yang akan dipakai, supaya dapat dibaca sebelum modul dijalankan."""
    if module not in ("ec", "mapping", "roof"):
        raise UserError("Modul tidak dikenal.")
    m = cfg.CATALOG[pipeline.DEFAULT_MODEL]
    return {"product": "", "stages": [{"stage": s, "model": f"{m['name']} (bawaan, dapat diganti)", "params": m["params"], "version": prompting.VERSIONS[s], "same_version": True, "template": prompting.template(s), "calls": 0, "items": []}
                                      for s in engine.STAGE_MODELS[module]]}


class ProductChoice(BaseModel):
    product_id: str = ""
    name: str = ""


@router.post("/run/{run_id}/product")
def choose_product(run_id: str, body: ProductChoice):
    """Pilih produk yang sudah ada, atau buat baru bila hanya nama yang diisi."""
    runs.folder(run_id)
    with _lock:
        if body.product_id:
            product = products.get(body.product_id)
        else:
            if any(p["name"].casefold() == body.name.strip().casefold() for p in products.list_products()):
                raise UserError("Produk dengan nama ini sudah ada. Pilih dari daftar supaya dokumennya dipakai lagi.")
            product = products.create(body.name)
        runs.write_json(_choice_file(), _choices() | {run_id: product["product_id"]})
    return overview(run_id)


@router.post("/products/{product_id}/documents")
def upload(product_id: str, file: UploadFile = File(), source_type: str = Form("")):
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise UserError(f"File lebih besar dari {MAX_FILE // 10**6} MB.")
    with _lock:
        doc_id, version = products.add_document(product_id, file.filename or "", data, source_type=source_type)
    return {"doc_id": doc_id, **version}


class DocumentChange(BaseModel):
    title: str | None = None
    source_type: str | None = None
    url: str | None = None
    active: bool | None = None


@router.post("/products/{product_id}/documents/{doc_id}")
def change_document(product_id: str, doc_id: str, body: DocumentChange):
    with _lock:
        return products.change_document(product_id, doc_id, **body.model_dump())


@router.get("/products/{product_id}/documents/{doc_id}/{version}/file")
def original(product_id: str, doc_id: str, version: int):
    name, data = products.original(product_id, doc_id, version)
    return _download(data, name, "application/octet-stream")


@router.get("/products/{product_id}/documents/{doc_id}/{version}/references")
def references(product_id: str, doc_id: str, version: int):
    return {"text": products.removed(product_id, doc_id, version)}


@router.get("/products/{product_id}/passage/{chunk_id}")
def passage(product_id: str, chunk_id: str):
    return products.passage(product_id, chunk_id)


# ---------- menjalankan ----------

class Start(BaseModel):
    approved_calls: int
    models: dict[str, str] = {}
    refs: dict[str, str] = {}
    fresh: bool = False      # tanya AI dari awal, tanpa memakai jawaban atau hasil lama


def _work(analysis_id, module, body, stop):
    def report(substage, done, total):
        _job.update(substage=substage, done=done, total=total)
    try:
        m = pipeline.start(analysis_id, module, body.refs, body.models, body.approved_calls, use_cache=not body.fresh, stop=stop, report=report, reuse=not body.fresh)
        if module != "ec" and m["status"] == "done":
            review.carry(analysis_id, m["module_run_id"])
        if module == "mapping" and m["status"] == "done":      # prioritas dihitung kode tanpa biaya, jadi langsung menyusul
            pipeline.start(analysis_id, "priority", {"mapping": m["module_run_id"]}, approved_calls=0, reuse=True)
        _job.update(status=m["status"], message=m["message"], module_run_id=m["module_run_id"])
    except UserError as e:
        _job.update(status="failed", message=str(e))
    except Exception as e:
        _job.update(status="failed", message=f"Galat tak terduga ({type(e).__name__}). Jalankan lagi; yang berhasil tidak diulang.")
        raise
    finally:
        with runs._lock:
            runs._active.pop(analysis_id, None)


def _check(module, body):
    if not cfg.api_key():
        raise UserError("Isi API key OpenRouter dulu.")
    if set(body.models) - set(engine.STAGE_MODELS[module]) or set(body.models.values()) - set(cfg.CATALOG):
        raise UserError("Pilihan model tidak dikenal.")


def _launch(run_id, analysis_id, module, body):
    """Dipanggil sambil memegang runs._lock."""
    if body.approved_calls != pipeline.estimate(analysis_id, module, body.refs)["calls"]:
        raise UserError("Jumlah panggilan berubah. Muat ulang halaman, lalu setujui lagi.")
    runs._active[analysis_id] = stop = threading.Event()
    _job.clear()
    _job.update(source_run_id=run_id, analysis_id=analysis_id, module=module, status="running", message="", substage="indeks", done=0, total=0, module_run_id=None)
    threading.Thread(target=_work, args=(analysis_id, module, body, stop), daemon=True).start()


@router.post("/run/{run_id}/ec")
def start_ec(run_id: str, body: Start):
    """Kunci CR dan versi dokumen ke sebuah analisis, lalu jalankan EC Discovery di latar belakang."""
    _check("ec", body)
    with runs._lock:      # satu pekerjaan berbayar pada satu waktu, termasuk run ANDAL
        if runs._active:
            raise UserError("Masih ada run yang berjalan. Tunggu atau hentikan dulu.")
        product_id = _chosen(run_id, pipeline.analyses(run_id))
        if not product_id:
            raise UserError("Pilih produk dan unggah dokumen teknisnya dulu.")
        version = products.snapshot(product_id)
        analysis_id = pipeline.find(product_id, run_id, version) or pipeline.create(product_id, run_id, version)
        _launch(run_id, analysis_id, "ec", body)
    return overview(run_id)


@router.post("/analysis/{analysis_id}/start/{module}")
def start_module(analysis_id: str, module: str, body: Start):
    """Mapping (sekaligus prioritas) atau atap, dari hasil EC yang dipilih di layar."""
    if module not in ("mapping", "roof"):
        raise UserError("Modul tidak dikenal.")
    _check(module, body)
    info = pipeline.get(analysis_id)
    products.collection(info["product_id"], info["collection_version"])      # dokumennya harus ada di komputer ini
    with runs._lock:
        if runs._active:
            raise UserError("Masih ada run yang berjalan. Tunggu atau hentikan dulu.")
        _launch(info["source"]["module_run_id"], analysis_id, module, body)
    return dict(_job)


@router.post("/run/{run_id}/cancel")
def cancel(run_id: str):
    with runs._lock:
        if _job.get("source_run_id") == run_id and _job.get("analysis_id") in runs._active:
            _job["message"] = "Menghentikan; menunggu panggilan yang sedang berjalan..."      # sebelum set(), supaya tidak menimpa pesan akhirnya
            runs._active[_job["analysis_id"]].set()
    return overview(run_id)


# ---------- hasil EC ----------

def _outputs(analysis_id, run_id, *names):
    return {n: engine.output(analysis_id, run_id, n) for n in names}


@router.get("/analysis/{analysis_id}/ec/{run_id}")
def ec_result(analysis_id: str, run_id: str):
    info, manifest = pipeline.get(analysis_id), runs.read_json(engine.run_folder(analysis_id, run_id) / "manifest.json")
    local = any(p["product_id"] == info["product_id"] for p in products.list_products())      # hasil dari komputer lain tidak membawa dokumennya
    return {"analysis": info, "run": _summary(manifest) | {"retrieval": manifest["retrieval"]["config"], "embedding": manifest["retrieval"]["embedding"]}, "documents_here": local,
            "documents": {d["doc_id"]: d for d in history.documents(analysis_id)}, "cr": runs.read_json(engine.analysis_folder(analysis_id) / "cr.json")["items"],
            **_outputs(analysis_id, run_id, "master_ec", "candidates", "unique", "pair_labels", "conflicts", "cr_status")}


@router.get("/analysis/{analysis_id}/run/{run_id}/log")
def module_log(analysis_id: str, run_id: str):
    rows = engine.read_log(engine.run_folder(analysis_id, run_id))
    return {"rows": rows, "summary": engine.summarize(rows)}


@router.get("/analysis/{analysis_id}/run/{run_id}/prompts")
def module_prompts(analysis_id: str, run_id: str):
    path = engine.run_folder(analysis_id, run_id)
    manifest, out = runs.read_json(path / "manifest.json"), []
    for s in (s for s in engine.STAGE_MODELS[manifest["module"]] if s in manifest["prompts"]):      # run lama belum tentu memiliki semua tahap
        sent, used = path / f"prompt_{s}.json", manifest["prompts"][s]
        saved = runs.read_json(sent) if sent.is_file() else {"calls": 0, "items": []}
        out.append({"stage": s, "model": manifest["models"][s]["name"], "params": manifest["models"][s]["params"], "version": used["version"], "same_version": used["sha256"] == runs.sha(prompting.template(s, used["version"])),
                    "template": prompting.template(s, used["version"]), "calls": saved["calls"], "items": [{"label": i["id"], "text": i["prompt"]} for i in saved["items"]]})
    return {"product": pipeline.get(analysis_id)["product_name"], "stages": out}


def _download(data, name, kind):
    return Response(data, media_type=kind, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}", "X-Content-Type-Options": "nosniff"})


def _csv(rows, name):
    columns, out = list(dict.fromkeys(k for r in rows for k in r)), io.StringIO(newline="")
    w = csv.DictWriter(out, fieldnames=columns)
    w.writeheader()
    w.writerows({k: runs.json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in r.items()} for r in rows)
    return _download(out.getvalue().encode("utf-8-sig"), name, "text/csv")


def _flat(e, docs):
    v = docs.get(e["doc_id"], {})
    where = f"hlm. {e['page']}" if e["page"] else " ".join(filter(None, [e["section"], f"paragraf {'-'.join(map(str, e['paragraphs']))}" if e["paragraphs"] else ""]))
    return {"dokumen": v.get("title", e["doc_id"]), "jenis_dokumen": v.get("source_type", ""), "letak": where, "chunk_id": e["chunk_id"], "kutipan": " | ".join(e["quotes"])}


@router.get("/analysis/{analysis_id}/ec/{run_id}/{table}.csv")
def ec_csv(analysis_id: str, run_id: str, table: str):
    name = f"{table}_{run_id}.csv"
    docs = {d["doc_id"]: d for d in history.documents(analysis_id)}
    if table == "master_ec":      # satu baris per bukti, supaya setiap EC dapat dilacak sampai kutipannya
        return _csv([{k: m[k] for k in ("ec_id", "ec_name", "ec_definition", "measurement_object", "measurement_condition", "unit")} | {"cr_asal": e["origin_cr_id"], "kandidat": e["ec_candidate_id"], **_flat(e, docs)}
                     for m in engine.output(analysis_id, run_id, "master_ec") for e in m["evidence"]], name)
    if table == "kandidat_ec":
        return _csv([{k: v for k, v in c.items() if k != "evidence"} | (_flat(c["evidence"], docs) if c["evidence"] else {}) for c in engine.output(analysis_id, run_id, "candidates")], name)
    raise UserError("Tabel tidak dikenal.")


@router.get("/analysis/{analysis_id}/run/{run_id}/retrieval")
def retrieval_rows(analysis_id: str, run_id: str):
    """Potongan dokumen yang dibaca AI untuk setiap item. Teksnya hanya ada bila dokumennya ada di komputer ini."""
    rows, manifest = engine.output(analysis_id, run_id, "retrieval"), runs.read_json(engine.run_folder(analysis_id, run_id) / "manifest.json")
    info, used = pipeline.get(analysis_id), {r["chunk_id"] for r in rows}
    try:
        chunks = {c["chunk_id"]: {k: c[k] for k in ("doc_id", "page", "section", "paragraphs", "text")} for c in products.collection(info["product_id"], info["collection_version"])[1] if c["chunk_id"] in used}
    except UserError:
        chunks = {}
    return {"rows": rows, "chunks": chunks, "config": manifest["retrieval"], "documents": {d["doc_id"]: d for d in history.documents(analysis_id)}}


@router.get("/analysis/{analysis_id}/run/{run_id}/log.csv")
def log_csv(analysis_id: str, run_id: str):
    return _csv(engine.read_log(engine.run_folder(analysis_id, run_id)), f"execution_log_{run_id}.csv")


# ---------- rumah HoQ ----------

def _from(analysis_id, module, **refs):
    """Run modul yang memakai input tertentu, terbaru lebih dulu."""
    return [m for m in reversed(pipeline.module_runs(analysis_id)) if m["module"] == module and all(any((i["module"], i["run_id"]) == x for i in m["inputs"]) for x in refs.items())]


def _step(analysis_id, module, refs, found):
    stage = engine.STAGE_MODELS[module][0]
    return {"refs": refs, "stages": engine.STAGE_MODELS[module], "calls": pipeline.estimate(analysis_id, module, refs)["calls"], "average_usd": {k: pipeline.average_cost(stage, m["model"]) for k, m in cfg.CATALOG.items()},
            "runs": [_summary(m) for m in found]}


@router.get("/analysis/{analysis_id}/hoq/{ec_run}")
def house(analysis_id: str, ec_run: str, mapping: str = "", roof: str = ""):
    """Semua isi rumah dari satu hasil EC. mapping kosong = mapping selesai yang terbaru; atap dan prioritas selalu dari mapping yang sama.
    roof = "otomatis" memakai atap sebelum dikoreksi."""
    info, ecs = pipeline.get(analysis_id), engine.output(analysis_id, ec_run, "master_ec")
    out = {"analysis": info, "ec_run": ec_run, "cr": runs.read_json(engine.analysis_folder(analysis_id) / "cr.json")["items"], "ec": ecs, "documents": {d["doc_id"]: d for d in history.documents(analysis_id)},
           "documents_here": any(p["product_id"] == info["product_id"] for p in products.list_products()), "default_model": pipeline.DEFAULT_MODEL,
           "steps": {}, "mapping_run": None, "roof_run": None, "priority_run": None, "cells": [], "directions": [], "pairs": None, "priority": None, "unreviewed_zero": 0, "roof_corrected": False}
    if not ecs:
        return out
    maps = _from(analysis_id, "mapping", ec=ec_run)
    out["steps"]["mapping"] = _step(analysis_id, "mapping", {"ec": ec_run}, maps)
    done = [m["module_run_id"] for m in maps if m["status"] == "done"]
    if mapping and mapping not in done:
        raise UserError("Mapping ini tidak berasal dari hasil EC yang dipilih.")
    if not done:
        return out
    chosen = mapping or done[0]
    out |= {"mapping_run": chosen, "cells": engine.output(analysis_id, chosen, "cells"), "directions": engine.output(analysis_id, chosen, "ec_directions")}
    out["unreviewed_zero"] = review.zero_status(analysis_id, chosen, out["cells"])
    roofs = _from(analysis_id, "roof", ec=ec_run, mapping=chosen)
    out["steps"]["roof"] = _step(analysis_id, "roof", {"ec": ec_run, "mapping": chosen}, roofs)
    finished = lambda found: next((m["module_run_id"] for m in found if m["status"] == "done"), None)
    out["roof_corrected"] = any(m["status"] == "done" and m["output_version"] == "terkoreksi" for m in roofs)
    out["roof_run"], out["priority_run"] = finished([m for m in roofs if roof != "otomatis" or m["output_version"] == "otomatis"]), finished(_from(analysis_id, "priority", mapping=chosen))
    if out["roof_run"]:
        out["pairs"] = engine.output(analysis_id, out["roof_run"], "pairs")
    if out["priority_run"]:
        out["priority"] = engine.output(analysis_id, out["priority_run"], "priority")
    return out


@router.post("/analysis/{analysis_id}/priority/{mapping}")
def calculate_priority(analysis_id: str, mapping: str):
    """Hitung prioritas untuk mapping yang belum memilikinya, misalnya hasil dari terminal. Tidak memanggil AI."""
    return _summary(pipeline.start(analysis_id, "priority", {"mapping": mapping}, approved_calls=0, reuse=True))


def _complete(analysis_id, ec_run, mapping, roof):
    x = house(analysis_id, ec_run, mapping, roof)
    if not x["priority"]:
        raise UserError("Jalankan mapping dulu; matriksnya belum ada.")
    return x


@router.get("/analysis/{analysis_id}/hoq/{ec_run}/figure.{kind}")
def house_figure(analysis_id: str, ec_run: str, kind: str, mapping: str = "", roof: str = ""):
    if kind not in ("png", "svg"):
        raise UserError("Gambar tidak dikenal.")
    return _download(figure.render(_complete(analysis_id, ec_run, mapping, roof), kind), f"house_of_quality_{analysis_id}.{kind}", "image/png" if kind == "png" else "image/svg+xml")


@router.get("/analysis/{analysis_id}/hoq/{ec_run}/{table}.csv")
def house_csv(analysis_id: str, ec_run: str, table: str, mapping: str = "", roof: str = ""):
    x = _complete(analysis_id, ec_run, mapping, roof)
    cr, ec, docs = {c["cr_id"]: c["cr_label"] for c in x["cr"]}, {e["ec_id"]: e["ec_name"] for e in x["ec"]}, x["documents"]
    bukti = lambda e, awal="": {awal + k: v for k, v in _flat(e, docs).items()} if e else {}
    if table == "hubungan_cr_ec":
        rows = [{"cr_id": c["cr_id"], "cr": cr[c["cr_id"]], "ec_id": c["ec_id"], "ec": ec[c["ec_id"]], **{k: c[k] for k in ("score", "score_llm", "direction", "direction_llm", "outcome_type", "evidence_type", "relationship_rationale", "direction_rationale", "relationship_issues", "direction_issues", "flags", "source")}, "usulan_nol": c.get("proposal", ""), "status_usulan_nol": c.get("zero", ""), "manusia": c.get("human", ""),
                 **bukti(c["relationship_evidence"]), **bukti(c["direction_evidence"], "arah_")} for c in x["cells"]]
    elif table == "atap":
        rows = [{"ec_a": p["ec_a"], "nama_a": ec[p["ec_a"]], "ec_b": p["ec_b"], "nama_b": ec[p["ec_b"]], **{k: p[k] for k in ("technical_correlation", "technical_correlation_llm", "design_interaction", "interaction_basis", "condition", "rationale", "issues", "source")}, "manusia": p.get("human", ""), **bukti(p["evidence"])} for p in x["pairs"] or []]
    elif table == "prioritas_teknis":
        rows = [{"ec_id": r["ec_id"], "ec": ec[r["ec_id"]], **{k: r[k] for k in ("rank", "absolute", "relative", "coverage", "rankable", "missing_cr_ids", "contributions")}} for r in x["priority"]["rows"]]
    else:
        raise UserError("Tabel tidak dikenal.")
    return _csv(rows, f"{table}_{analysis_id}.csv")


# ---------- pemeriksaan manusia ----------

class Mark(BaseModel):
    key: str
    mark: dict | None = None
    by: dict | None = None


class Added(BaseModel):
    items: list[dict]
    by: dict | None = None


@router.get("/analysis/{analysis_id}/review/{run_id}")
def get_review(analysis_id: str, run_id: str):
    info = pipeline.get(analysis_id)
    return review.view(analysis_id, run_id) | {"analysis": info, "documents": {d["doc_id"]: d for d in history.documents(analysis_id)}, "documents_here": any(p["product_id"] == info["product_id"] for p in products.list_products())}


@router.post("/analysis/{analysis_id}/review/{run_id}/mark")
def mark_review(analysis_id: str, run_id: str, body: Mark):
    with _lock:
        return review.set_mark(analysis_id, run_id, body.key, body.mark, body.by)


@router.post("/analysis/{analysis_id}/review/{run_id}/added")
def add_ec(analysis_id: str, run_id: str, body: Added):
    with _lock:
        return review.set_added(analysis_id, run_id, body.items, body.by)


class Finished(BaseModel):
    ec_id: str
    value: bool


@router.post("/analysis/{analysis_id}/review/{run_id}/finished")
def finish_ec(analysis_id: str, run_id: str, body: Finished):
    with _lock:
        return review.set_finished(analysis_id, run_id, body.ec_id, body.value)


@router.post("/analysis/{analysis_id}/review/{run_id}/corrected")
def create_corrected(analysis_id: str, run_id: str):
    with runs._lock:
        if analysis_id in runs._active:
            raise UserError("Analisis ini sedang berjalan. Tunggu sampai selesai.")
        return {"module_run_id": review.create_corrected(analysis_id, run_id)}


def _evaluated(analysis_id, ec_run, mapping):
    x = house(analysis_id, ec_run, mapping)
    return [ec_run, x["mapping_run"], x["roof_run"]]


@router.get("/analysis/{analysis_id}/evaluation/{ec_run}")
def get_evaluation(analysis_id: str, ec_run: str, mapping: str = ""):
    return review.compute(analysis_id, _evaluated(analysis_id, ec_run, mapping))


@router.get("/analysis/{analysis_id}/evaluation/{ec_run}/excel")
def evaluation_excel(analysis_id: str, ec_run: str, mapping: str = ""):
    return _download(review.excel(analysis_id, _evaluated(analysis_id, ec_run, mapping)), f"Evaluasi_HoQ_{analysis_id}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
