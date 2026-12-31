"""Cadangan hasil HoQ di riwayat/hoq/, ikut ke Git seperti run ANDAL.

Satu ZIP per run modul yang selesai, dan tidak pernah ditulis ulang, sehingga dua komputer tidak saling menimpa. Isinya hasil, manifest, log,
CR sumber, dan keterangan dokumen. Dokumen, potongan dokumen, prompt terisi, dan cache jawaban tidak ikut; kutipan pendek yang menjadi bukti ikut."""
import io
import json
import re
import shutil
import uuid
import zipfile

from .. import config as cfg
from .. import runs
from . import engine, products
from .engine import ANALYSIS_ID, MODULES, analysis_folder, run_folder

NAME = re.compile(r"^(H-[0-9]{8}-[0-9]{6}-[0-9a-f]{4})__((ec|mapping|roof|priority)-[0-9]{8}-[0-9]{6}-[0-9a-f]{4})\.zip$")
SHARED = ("hoq.json", "cr.json", "dokumen.json")
INSIDE = re.compile(r"^(manifest\.json|log\.jsonl|(otomatis|terkoreksi)/[a-z_]+\.json)$")


def documents(analysis_id):
    """Keterangan dokumen tanpa isinya. Disalin ke analisis, supaya tetap terbaca di komputer yang tidak memiliki dokumennya."""
    path = analysis_folder(analysis_id)
    if not (path / "dokumen.json").is_file():
        info = runs.read_json(path / "hoq.json")
        runs.write_json(path / "dokumen.json", list(products.collection(info["product_id"], info["collection_version"])[0].values()))
    return runs.read_json(path / "dokumen.json")


def save(analysis_id, run_id):
    """Cadangkan satu run modul yang selesai. Mengembalikan nama file, atau None bila gagal; kegagalan di sini tidak menggagalkan analisis."""
    target = cfg.HISTORY / "hoq" / f"{analysis_id}__{run_id}.zip"
    if target.is_file():
        return target.name
    tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        documents(analysis_id)
        base, path = analysis_folder(analysis_id), run_folder(analysis_id, run_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name in SHARED:
                z.write(base / name, name)
            for f in sorted(path.rglob("*")):
                name = f.relative_to(path).as_posix()
                if f.is_file() and INSIDE.match(name):
                    z.write(f, f"run/{name}")
        tmp.replace(target)
        return target.name
    except (OSError, runs.UserError) as e:
        print(f"Hasil {run_id} tidak dapat dicadangkan ke riwayat/hoq: {e}")
        return None
    finally:
        tmp.unlink(missing_ok=True)


def _restore(file, analysis_id, run_id):
    base = cfg.DATA / "hoq" / analysis_id
    target = base / run_id.split("-")[0] / run_id
    if target.exists():
        return
    with zipfile.ZipFile(io.BytesIO(file.read_bytes())) as z:
        names = [n for n in z.namelist() if n in SHARED or n.startswith("run/") and INSIDE.match(n[4:])]
        if len(names) != len(z.namelist()) or sum(i.file_size for i in z.infolist()) > runs.MAX_IMPORT:
            raise ValueError("isinya bukan cadangan HoQ")
        if json.loads(z.read("hoq.json"))["analysis_id"] != analysis_id or json.loads(z.read("run/manifest.json"))["module_run_id"] != run_id:
            raise ValueError("isinya tidak cocok dengan nama file")
        tmp = cfg.DATA / f"impor-{uuid.uuid4().hex}"
        try:
            for n in names:
                if n.startswith("run/"):
                    out = tmp / n[4:]
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(z.read(n))
                elif not (base / n).is_file():
                    base.mkdir(parents=True, exist_ok=True)
                    (base / n).write_bytes(z.read(n))
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp.replace(target)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def sync():
    """Saat aplikasi dibuka: pulihkan yang belum ada di komputer ini, lalu cadangkan yang belum ada di riwayat/hoq/."""
    folder, base = cfg.HISTORY / "hoq", cfg.DATA / "hoq"
    for f in sorted(folder.glob("*.zip")) if folder.is_dir() else []:
        m = NAME.match(f.name)
        try:
            if m:
                _restore(f, m[1], m[2])
        except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as e:
            print(f"riwayat/hoq/{f.name} dilewati: {e}")
    for p in sorted(base.iterdir()) if base.is_dir() else []:
        if ANALYSIS_ID.match(p.name) and (p / "hoq.json").is_file():
            for f in (x for module in MODULES for x in sorted((p / module).glob("*/manifest.json"))):
                if engine.RUN_ID.match(f.parent.name) and runs.read_json(f)["status"] == "done":
                    save(p.name, f.parent.name)
