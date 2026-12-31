"""Uji terpandu: dari folder dokumen sampai prioritas teknis, dengan persetujuan sebelum setiap modul.

Aman diulang: produk, dokumen, analisis, dan modul yang sudah selesai dipakai lagi, sehingga tidak dibayar dua kali."""
import csv
import threading
import zipfile
from pathlib import Path

from .. import config as cfg
from .. import runs
from ..runs import UserError
from . import documents, engine, pipeline, products

TITLE = {"ec": "Mencari engineering characteristics", "mapping": "Menilai hubungan CR–EC dan arahnya", "roof": "Menilai korelasi antar-EC (atap)", "priority": "Menghitung prioritas teknis"}
PRIVATE = {"prompt_"}      # prompt terisi memuat potongan dokumen, jadi tidak ikut arsip hasil


def _inventory(path):
    """{nama file: metadata} dari document_inventory.csv pipeline_seamless."""
    if not path:
        return {}
    if not Path(path).is_file():
        raise UserError(f"Inventaris tidak ditemukan: {path}")
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {r["file_name"]: r for r in csv.DictReader(f) if r.get("file_name")}


def prepare(name, folder, run_id, inventory=None, say=print):
    """Produk, dokumen, dan analisis. Mengembalikan analysis_id."""
    folder = Path(folder)
    if not folder.is_dir():
        raise UserError(f"Folder dokumen tidak ditemukan: {folder}")
    files, meta = [f for f in sorted(folder.iterdir()) if f.suffix.lower() in documents.TYPES], _inventory(inventory)
    if not files:
        raise UserError(f"Tidak ada PDF, TXT, atau Word di {folder}.")
    product = next((p for p in products.list_products() if p["name"] == name), None) or products.create(name)
    known = {v["sha256"] for d in product["documents"] for v in d["versions"]}
    for f in files:
        data = f.read_bytes()
        if runs.hashlib.sha256(data).hexdigest() in known:
            continue
        m = meta.get(f.name, {})
        try:
            doc_id, v = products.add_document(product["product_id"], f.name, data, **{k: m.get(k, "") for k in products.META})
        except UserError as e:
            say(f"  ! {f.name} dilewati: {e}")
            continue
        say(f"  {doc_id}  {v['chunks']:>4} potongan  {v['title'][:70]}")
        for w in v["warnings"]:
            say(f"       ! {w}")
    version, source = products.snapshot(product["product_id"]), pipeline.adapter.load(run_id)
    base = cfg.DATA / "hoq"
    for p in sorted(base.iterdir(), reverse=True) if base.is_dir() else []:
        if engine.ANALYSIS_ID.match(p.name) and (p / "hoq.json").is_file():
            old = pipeline.get(p.name)
            if (old["product_id"], old["collection_version"], old["source"]["module_run_id"], old["source"]["sha256"]) == (product["product_id"], version, run_id, source["sha256"]):
                return p.name
    return pipeline.create(product["product_id"], run_id, version)


def _finished(analysis_id, module, refs):
    """Run modul yang sudah selesai dengan input yang sama, terbaru."""
    for m in reversed(pipeline.module_runs(analysis_id)):
        if m["module"] == module and m["status"] == "done" and all(any(i["module"] == k and i["run_id"] == v for i in m["inputs"]) for k, v in refs.items()):
            return m
    return None


def _with_progress(analysis_id, work, say):
    """Tampilkan jumlah panggilan yang selesai setiap beberapa detik, supaya layar tidak tampak macet."""
    stop = threading.Event()

    def watch():
        shown = 0
        while not stop.wait(5):
            running = next((m for m in reversed(pipeline.module_runs(analysis_id)) if m["status"] == "running"), None)
            done = sum(r["kind"] == "llm" and r["status"] == "ok" for r in engine.read_log(engine.run_folder(analysis_id, running["module_run_id"]))) if running else 0
            if done != shown:
                shown = done
                say(f"  {done} panggilan selesai...")
    t = threading.Thread(target=watch, daemon=True)
    t.start()
    try:
        return work()
    finally:
        stop.set()
        t.join()


def run(analysis_id, ask, say=print, models=None):
    """Jalankan modul yang belum selesai. ask(teks) mengembalikan True bila disetujui. Mengembalikan True bila semuanya selesai."""
    refs = {}
    for module in engine.MODULES:
        mine = {k: refs[k] for k in pipeline.NEEDS[module]}
        done = _finished(analysis_id, module, mine)
        if done:
            say(f"\n{TITLE[module]}: sudah selesai, dipakai lagi.")
        else:
            need = pipeline.estimate(analysis_id, module, mine)
            say(f"\n{TITLE[module]}")
            if need["calls"]:
                if not ask(f"  Mengirim {need['calls']} panggilan AI{', ' + need['extra'] if need.get('extra') else ''}. Lanjutkan?"):
                    say("  Berhenti di sini. Yang sudah selesai tersimpan.")
                    return False
            chosen = {s: m for s, m in (models or {}).items() if s in engine.STAGE_MODELS[module]}
            done = _with_progress(analysis_id, lambda: pipeline.start(analysis_id, module, mine, chosen, need["calls"]), say)
            if done["status"] != "done":
                say("  " + done["message"])
                return False
        say("  " + ", ".join(f"{k} {v}" for k, v in done["counts"].items()))
        refs[module] = done["module_run_id"]
        if module == "ec" and not done["counts"]["master_ec"]:
            say("  Tidak ada EC yang didukung dokumen, jadi modul berikutnya tidak dijalankan. Ini hasil yang sah, bukan galat.")
            return True
    return True


def archive(analysis_id):
    """ZIP hasil dan log untuk diperiksa bersama. Tidak memuat dokumen, potongan dokumen, prompt terisi, cache, atau API key."""
    base = engine.analysis_folder(analysis_id)
    target = cfg.DATA / f"hasil_{analysis_id}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(base.rglob("*")):
            name = f.relative_to(base).as_posix()
            if f.is_file() and not name.startswith("cache/") and not any(f.name.startswith(p) for p in PRIVATE):
                z.write(f, name)
        docs, _ = products.collection(pipeline.get(analysis_id)["product_id"], pipeline.get(analysis_id)["collection_version"])
        z.writestr("dokumen.json", runs.json.dumps(list(docs.values()), ensure_ascii=False, indent=1))
    return target
