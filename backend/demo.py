"""Halaman demo statis: satu run yang sudah selesai, hanya untuk dilihat. Tidak membutuhkan server, API key, atau Python di tempat tujuannya."""
import io
import json
import zipfile

from . import config as cfg
from . import evaluation, figures, runs, sent

READ_ME = """# Halaman demo ANDAL

Dibuat otomatis oleh ANDAL Web dari run `{id}` ({product}, {reviews} ulasan). Jangan diedit manual; buat ulang dari ANDAL Web bila hasilnya berubah.

**Siapa pun yang dapat membuka repo atau halaman ini dapat membaca semua teks ulasan, kutipan, dan hasilnya.** Hasil ini eksploratif dan belum divalidasi manusia.

Cara menerbitkan dengan GitHub Pages: taruh seluruh isi folder ini di repo, lalu Settings > Pages > Deploy from a branch > main, lalu folder tempat isinya ditaruh (/docs atau / (root)).
"""


def build(run_id):
    """ZIP berisi situs siap unggah. Alamat berkasnya harus cocok dengan fileUrl dan request di frontend/src/api.js."""
    state = runs.get(run_id)
    results = runs.results(run_id)      # sekaligus memastikan run sudah selesai
    index = (cfg.DIST / "index.html").read_text(encoding="utf-8")
    setting = f"<script>window.ANDAL_DEMO = {json.dumps({'run': run_id})};</script>"
    head = index.index("<script")
    index = index[:head] + '<meta name="robots" content="noindex" />\n    ' + setting + "\n    " + index[head:]
    buffer, base = io.BytesIO(), f"data/runs/{run_id}"
    dump = lambda x: json.dumps(x, ensure_ascii=False)
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("index.html", index)
        z.writestr(".nojekyll", "")
        z.writestr("README.md", READ_ME.format(**{k: state[k] for k in ("id", "product", "reviews")}))
        for f in sorted((cfg.DIST / "assets").iterdir()):
            z.write(f, f"assets/{f.name}")
        z.writestr(f"{base}.json", dump(state))
        z.writestr(f"{base}/results.json", dump(results))
        for stage in runs.STAGE_COLUMNS:
            z.writestr(f"{base}/stage/{stage}.json", dump(runs.stage_rows(run_id, stage)))
            z.writestr(f"{base}/stage/{stage}/csv.csv", runs.stage_csv(run_id, stage))
        z.writestr(f"{base}/excel.xlsx", runs.excel_bytes(run_id))
        z.writestr(f"{base}/csv.zip", runs.csv_zip(run_id))
        z.writestr(f"{base}/all.zip", runs.everything(run_id))
        z.writestr(f"{base}/prompts.json", dump(sent.view(run_id)))
        z.writestr(f"{base}/prompts-text.txt", sent.text(run_id))
        checked = evaluation.summary(run_id)
        z.writestr(f"{base}/evaluation.json", dump(checked))
        if checked["any"]:
            z.writestr(f"{base}/evaluation-excel.xlsx", evaluation.excel(run_id))
        for name in ("gabungan", "opportunity", "ipa_kano", *(evaluation.FIGURES if checked["any"] else ())):
            for kind in ("png", "svg"):
                z.writestr(f"{base}/figure/{name}.{kind}", runs.figure(run_id, name, kind))
    return buffer.getvalue()
