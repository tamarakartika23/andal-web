"""Produk dan koleksi dokumen teknisnya. Satu produk memiliki satu koleksi, dipakai bersama oleh semua CR.

Semua isi berada di data/produk/, yang diabaikan Git, sehingga dokumen tidak pernah masuk repo publik secara otomatis."""
import re
import uuid
from datetime import datetime
from pathlib import Path

from .. import config as cfg
from .. import runs
from ..runs import UserError
from . import documents

PRODUCT_ID = re.compile(r"^P-[0-9a-f]{6}$")
META = ("title", "source_type", "url", "transferability", "notes")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def folder(product_id):
    path = cfg.DATA / "produk" / product_id
    if not PRODUCT_ID.match(product_id) or not (path / "produk.json").is_file():
        raise UserError("Produk tidak ditemukan.")
    return path


def create(name):
    if not name.strip():
        raise UserError("Nama produk wajib diisi.")
    product = {"product_id": f"P-{uuid.uuid4().hex[:6]}", "name": name.strip(), "created": now(), "documents": []}
    runs.write_json(cfg.DATA / "produk" / product["product_id"] / "produk.json", product)
    return product


def get(product_id):
    return runs.read_json(folder(product_id) / "produk.json")


def list_products():
    base = cfg.DATA / "produk"
    return [get(p.name) for p in sorted(base.iterdir()) if PRODUCT_ID.match(p.name) and (p / "produk.json").is_file()] if base.is_dir() else []


def add_document(product_id, file_name, data, doc_id=None, **meta):
    """Dokumen baru, atau versi baru bila doc_id diisi. Versi lama tidak dihapus."""
    path, product = folder(product_id), get(product_id)
    digest = runs.hashlib.sha256(data).hexdigest()
    for d in product["documents"]:
        if any(v["sha256"] == digest for v in d["versions"]):
            raise UserError(f"Isi file ini sudah ada sebagai {d['doc_id']}.")
    parsed = documents.read(file_name, data)
    if doc_id:
        doc = next((d for d in product["documents"] if d["doc_id"] == doc_id), None)
        if not doc:
            raise UserError("Dokumen tidak ditemukan.")
    else:
        doc = {"doc_id": f"D{len(product['documents']) + 1:02d}", "versions": []}
        product["documents"].append(doc)
    version = _add_version(path, doc, file_name, data, digest, parsed, meta)
    runs.write_json(path / "produk.json", product)
    return doc["doc_id"], version


def _add_version(path, doc, file_name, data, digest, parsed, meta):
    n, found = len(doc["versions"]) + 1, parsed["references"]
    version = {"version": n, "file_name": Path(file_name).name, "sha256": digest, "uploaded": now(), "chunks": len(parsed["chunks"]), "warnings": parsed["warnings"], "reader": parsed["reader"],
               "references": {"place": found["place"], "words": len(found["text"].split())} if found else None, **{k: str(meta.get(k) or "").strip() for k in META}}
    version["title"] = version["title"] or Path(file_name).stem
    target = path / "dokumen" / doc["doc_id"] / f"v{n}"
    chunks = [{"chunk_id": f"{doc['doc_id']}v{n}_{c.pop('suffix')}", "doc_id": doc["doc_id"], "doc_version": n, **c} for c in parsed["chunks"]]
    runs.write_json(target / "chunks.json", chunks)
    if found:
        (target / "daftar_pustaka.txt").write_text(found["text"], encoding="utf-8")      # yang dibuang tetap dapat diperiksa
    (target / ("asli" + Path(file_name).suffix.lower())).write_bytes(data)
    doc["versions"].append(version)
    return version


def upgrade():
    """Baca ulang dokumen yang diunggah sebelum daftar pustaka dibuang, sebagai versi baru. Versi lama tetap ada untuk hasil lama."""
    for product in list_products():
        path, changed = folder(product["product_id"]), False
        for doc in product["documents"]:
            old = doc["versions"][-1]
            if "references" in old:
                continue
            try:
                name, data = original(product["product_id"], doc["doc_id"], old["version"])
                _add_version(path, doc, name, data, old["sha256"], documents.read(name, data), old)
                changed = True
            except (UserError, OSError, StopIteration) as e:
                print(f"{product['name']} {doc['doc_id']} tidak dapat dibaca ulang: {e}")
        if changed:
            runs.write_json(path / "produk.json", product)


def removed(product_id, doc_id, version):
    """Teks daftar pustaka yang tidak dipakai."""
    file = _version_folder(product_id, doc_id, version) / "daftar_pustaka.txt"
    if not file.is_file():
        raise UserError("Tidak ada daftar pustaka yang dibuang dari dokumen ini.")
    return file.read_text(encoding="utf-8")


def change_document(product_id, doc_id, active=None, **meta):
    """Ubah keterangan versi terakhir, atau pakai/tidaknya dokumen pada analisis berikutnya. Dokumen tidak pernah dihapus, karena analisis lama merujuknya."""
    product = get(product_id)
    doc = next((d for d in product["documents"] if d["doc_id"] == doc_id), None)
    if not doc:
        raise UserError("Dokumen tidak ditemukan.")
    if active is not None:
        doc["active"] = bool(active)
    for k in META:
        if meta.get(k) is not None:
            doc["versions"][-1][k] = str(meta[k]).strip()
    doc["versions"][-1]["title"] = doc["versions"][-1]["title"] or Path(doc["versions"][-1]["file_name"]).stem
    runs.write_json(folder(product_id) / "produk.json", product)
    return product


def _version_folder(product_id, doc_id, version):
    path = folder(product_id) / "dokumen" / doc_id / f"v{version}"
    if not re.match(r"^D[0-9]{2,4}$", doc_id) or not (path / "chunks.json").is_file():
        raise UserError("Isi dokumen ini tidak ada di komputer ini.")
    return path


def passage(product_id, chunk_id):
    """Satu potongan teks. chunk_id memuat dokumen dan versinya, misalnya D01v1_p003_c02."""
    m = re.match(r"^(D[0-9]{2,4})v([0-9]+)_", chunk_id)
    found = m and next((c for c in runs.read_json(_version_folder(product_id, m[1], m[2]) / "chunks.json") if c["chunk_id"] == chunk_id), None)
    if not found:
        raise UserError("Potongan dokumen tidak ditemukan.")
    return found


def original(product_id, doc_id, version):
    """(nama file, isi) dokumen yang diunggah."""
    path = _version_folder(product_id, doc_id, version)
    doc = next(d for d in get(product_id)["documents"] if d["doc_id"] == doc_id)
    return doc["versions"][int(version) - 1]["file_name"], next(path.glob("asli.*")).read_bytes()


def snapshot(product_id):
    """Kunci isi koleksi sekarang sebagai versi koleksi. Isi yang sama selalu menghasilkan versi yang sama."""
    product = get(product_id)
    members = [{"doc_id": d["doc_id"], "version": d["versions"][-1]["version"], "sha256": d["versions"][-1]["sha256"]} for d in product["documents"] if d.get("active", True)]
    if not members:
        raise UserError("Belum ada dokumen teknis yang dipakai untuk produk ini.")
    version = "K-" + runs.sha([members, documents.CONFIG])[:12]
    file = folder(product_id) / "koleksi" / f"{version}.json"
    if not file.is_file():
        runs.write_json(file, {"collection_version": version, "created": now(), "chunking": documents.CONFIG, "documents": members})
    return version


def collection(product_id, version):
    """(metadata dokumen menurut doc_id, semua chunk) untuk satu versi koleksi."""
    path, product = folder(product_id), get(product_id)
    file = path / "koleksi" / f"{version}.json"
    if not re.match(r"^K-[0-9a-f]{12}$", version) or not file.is_file():
        raise UserError("Versi koleksi dokumen tidak ditemukan.")
    docs, chunks = {}, []
    for m in runs.read_json(file)["documents"]:
        d = next(d for d in product["documents"] if d["doc_id"] == m["doc_id"])
        docs[m["doc_id"]] = {"doc_id": m["doc_id"], **d["versions"][m["version"] - 1]}
        chunks += runs.read_json(path / "dokumen" / m["doc_id"] / f"v{m['version']}" / "chunks.json")
    return docs, chunks
