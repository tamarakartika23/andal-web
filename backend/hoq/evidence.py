"""Pemeriksaan bukti oleh kode. Ini hanya membuktikan kutipan ADA di chunk yang dikirim, bukan bahwa kutipan itu mendukung."""
import re
import unicodedata


def normalize(text):
    """Sama dengan pipeline_seamless: NFKC, huruf kecil, tanda kutip, tanda hubung, dan spasi."""
    text = unicodedata.normalize("NFKC", str(text)).lower()
    text = re.sub(r"[\u2018\u2019\u201c\u201d]", "'", text).replace('"', "'")
    text = re.sub(r"(\w)- (\w)", r"\1\2", re.sub(r"[\u2010-\u2015]", "-", text))
    return re.sub(r"\s+", " ", text).strip()


def problems(present, chunk_id, quotes, sent, index):
    """Masalah pada satu blok bukti. present = nilainya mengklaim ada bukti."""
    quotes = [q for q in quotes if q.strip()]
    if not present:
        return ["kutipan diisi padahal tidak ada nilai"] if chunk_id.strip() or quotes else []
    if chunk_id not in sent:
        return ["chunk_id tidak dikirim ke model"]
    if not quotes:
        return ["tanpa kutipan"]
    text = normalize(index.by_id[chunk_id]["text"])
    return ["kutipan tidak ditemukan di chunk"] if any(normalize(q) not in text for q in quotes) else []


def reference(chunk_id, quotes, index):
    """Provenance satu bukti, atau None bila tidak ada."""
    c = index.by_id.get(chunk_id)
    return None if c is None else {"chunk_id": chunk_id, "doc_id": c["doc_id"], "doc_version": c["doc_version"], "page": c["page"], "section": c["section"], "paragraphs": c["paragraphs"],
                                   "quotes": [q for q in quotes if q.strip()]}
