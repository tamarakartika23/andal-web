"""Menjalankan pipeline HoQ tanpa web.

    python hoq.py uji --nama "..." --dokumen FOLDER --run <run ANDAL> [--inventaris file.csv]     semua tahap, dipandu
    python hoq.py sumber                                  run ANDAL yang dapat dipakai
    python hoq.py produk ["Nama produk"]                  daftar atau buat produk
    python hoq.py dokumen P-xxxxxx file.pdf [--judul ... --jenis ... --url ... --transfer ... --ganti D01]
    python hoq.py analisis P-xxxxxx <run ANDAL>
    python hoq.py jalankan H-... ec|mapping|roof|priority [--ec ec-...] [--mapping mapping-...] [--model tahap=model] [--tanpa-cache] [--setuju N]
    python hoq.py lihat H-...

`jalankan` tanpa --setuju hanya menampilkan jumlah panggilan API; tidak ada yang dikirim.
"""
import argparse
import sys
from pathlib import Path

from ..llm import FatalError
from ..runs import UserError
from .. import config as cfg
from . import adapter, engine, pilot, pipeline, products


def _show(analysis_id):
    info = pipeline.get(analysis_id)
    print(f"{info['product_name']} · CR dari {info['source']['module_run_id']} ({info['source']['output_version']}) · dokumen {info['collection_version']}")
    for m in pipeline.module_runs(analysis_id):
        rows = engine.read_log(engine.run_folder(analysis_id, m["module_run_id"]))
        cost, calls = sum(r["cost_usd"] or 0 for r in rows), sum(r["kind"] == "llm" and r["cache"] == "miss" for r in rows)
        print(f"\n{m['module_run_id']}  {m['status']}  {calls} panggilan LLM  ${cost:.4f}  {m['message']}")
        print("  " + ", ".join(f"{k} {v}" for k, v in m["counts"].items()))
        if m["status"] != "done":
            continue
        if m["module"] == "ec":
            for e in engine.output(analysis_id, m["module_run_id"], "master_ec"):
                print(f"  {e['ec_id']}  {e['ec_name']} [{e['unit']}]  dari {', '.join(e['origin_cr_ids'])}" + (f"  ! {'; '.join(e['flags'])}" if e["flags"] else ""))
        if m["module"] == "priority":
            result = engine.output(analysis_id, m["module_run_id"], "priority")
            for r in result["rows"]:
                value = "–" if r["absolute"] is None else f"{r['absolute']:.2f}"
                print(f"  {r['ec_id']}  " + (f"peringkat {r['rank']}, P = {value}, {100 * r['relative']:.1f}% di antara EC yang lengkap" if r["rank"] else
                                             f"belum dapat diperingkat, skor yang diketahui {value}, coverage {100 * r['coverage']:.0f}%, kosong: {', '.join(r['missing_cr_ids']) or '-'}"))
            if result["note"]:
                print("  " + result["note"])


def main(argv=None):
    p = argparse.ArgumentParser(prog="python hoq.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="command", required=True)
    u = s.add_parser("uji")
    for name in ("nama", "dokumen", "run"):
        u.add_argument("--" + name, required=True)
    u.add_argument("--inventaris")
    u.add_argument("--model", action="append", default=[], metavar="TAHAP=MODEL")
    s.add_parser("sumber")
    s.add_parser("produk").add_argument("nama", nargs="?")
    d = s.add_parser("dokumen")
    d.add_argument("produk")
    d.add_argument("file", type=Path)
    for name in ("judul", "jenis", "url", "transfer", "catatan", "ganti"):
        d.add_argument("--" + name, default="")
    a = s.add_parser("analisis")
    a.add_argument("produk")
    a.add_argument("run")
    j = s.add_parser("jalankan")
    j.add_argument("analisis")
    j.add_argument("modul", choices=engine.MODULES)
    j.add_argument("--ec")
    j.add_argument("--mapping")
    j.add_argument("--model", action="append", default=[], metavar="TAHAP=MODEL")
    j.add_argument("--tanpa-cache", action="store_true")
    j.add_argument("--setuju", type=int)
    s.add_parser("lihat").add_argument("analisis")
    o = p.parse_args(argv)
    if o.command == "uji":
        if not cfg.api_key():
            raise UserError("API key OpenRouter belum tersimpan. Buka web (python run.py), isi key di halaman Run ANDAL dengan centang Simpan di komputer ini, lalu ulangi.")
        print(f"Menyiapkan dokumen untuk {o.nama}")
        analysis_id = pilot.prepare(o.nama, o.dokumen, o.run, o.inventaris)
        print(f"\nAnalisis {analysis_id}")
        for c in pipeline._crs(analysis_id):
            print(f"  {c['cr_id']}  O = {c['opportunity_score']:.2f}  {c['cr_label']}")
        ask = lambda text: input(f"{text} Ketik ya lalu Enter: ").strip().lower() in ("ya", "y")
        try:
            pilot.run(analysis_id, ask, models=dict(x.split("=", 1) for x in o.model if "=" in x))
        finally:
            print()
            _show(analysis_id)
            print(f"\nArsip hasil untuk diperiksa: {pilot.archive(analysis_id)}")
    elif o.command == "sumber":
        adapter.main([])
    elif o.command == "produk":
        for x in [products.create(o.nama)] if o.nama else products.list_products():
            print(f"{x['product_id']}  {x['name']}  {len(x['documents'])} dokumen")
    elif o.command == "dokumen":
        if not o.file.is_file():
            raise UserError(f"File tidak ditemukan: {o.file}")
        doc_id, v = products.add_document(o.produk, o.file.name, o.file.read_bytes(), o.ganti or None, title=o.judul, source_type=o.jenis, url=o.url, transferability=o.transfer, notes=o.catatan)
        print(f"{doc_id} versi {v['version']}: {v['chunks']} chunk")
        for w in v["warnings"]:
            print("  ! " + w)
    elif o.command == "analisis":
        print(pipeline.create(o.produk, o.run))
    elif o.command == "lihat":
        _show(o.analisis)
    else:
        refs = {k: v for k, v in (("ec", o.ec), ("mapping", o.mapping)) if v}
        need = pipeline.estimate(o.analisis, o.modul, refs)
        if o.setuju is None and need["calls"]:
            print(f"Memerlukan {need['calls']} panggilan LLM" + (f", {need['extra']}" if need.get("extra") else "") + f". Belum ada yang dikirim.\nUntuk menjalankan, tambahkan --setuju {need['calls']}")
            return
        m = pipeline.start(o.analisis, o.modul, refs, dict(x.split("=", 1) for x in o.model if "=" in x), o.setuju or 0, not o.tanpa_cache)
        print(f"{m['module_run_id']}  {m['status']}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except (UserError, FatalError) as e:
        sys.exit(str(e))
