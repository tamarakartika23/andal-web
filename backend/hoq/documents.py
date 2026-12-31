"""Membaca PDF, TXT, dan Word yang memiliki teks, lalu memotongnya menjadi chunk. Tanpa OCR (keputusan 39).

Parameter chunk mengikuti baseline pipeline_seamless (keputusan 35). PDF dipotong per halaman. Word dan TXT tidak memiliki nomor
halaman tetap, jadi sumbernya ditulis sebagai judul bagian dan nomor paragraf."""
import io
import re
from importlib import metadata

from ..runs import UserError

CHUNK_WORDS, OVERLAP_WORDS, MIN_CHUNK_WORDS, MIN_PAGE_WORDS = 200, 40, 30, 20
CONFIG = {"chunk_words": CHUNK_WORDS, "overlap_words": OVERLAP_WORDS, "min_chunk_words": MIN_CHUNK_WORDS, "min_page_words": MIN_PAGE_WORDS}
TYPES = (".pdf", ".txt", ".docx")


def clean(text):
    """Sengaja minimal supaya isi teknis tidak berubah: sambung kata yang terpotong di akhir baris dan rapikan spasi."""
    return re.sub(r"\s+", " ", re.sub(r"(\w)-\n(\w)", r"\1\2", text)).strip()


def _pdf(data):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise UserError("PDF ini dikunci dengan kata sandi.")
        return [clean(p.extract_text() or "") for p in reader.pages]
    except UserError:
        raise
    except Exception as e:      # PDF yang rusak dapat memicu banyak jenis galat di pypdf
        raise UserError("PDF tidak dapat dibaca.") from e


def _docx(data):
    """[(judul bagian, teks)] sesuai urutan dokumen, termasuk isi tabel."""
    import docx
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as e:      # python-docx melempar beberapa jenis galat untuk file yang bukan .docx
        raise UserError("File Word tidak dapat dibaca. Simpan ulang sebagai .docx.") from e
    out, heading = [], ""
    for block in document.iter_inner_content():
        if hasattr(block, "rows"):
            out += [(heading, clean(" | ".join(dict.fromkeys(c.text.strip() for c in row.cells if c.text.strip())))) for row in block.rows]
        else:
            text = clean(block.text)
            if text and block.style is not None and re.match(r"(heading|title|judul)", block.style.name or "", re.I):
                heading = text
            out.append((heading, text))
    return [(h, t) for h, t in out if t]


def _txt(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return [("", t) for t in map(clean, re.split(r"\n\s*\n", text.replace("\r\n", "\n"))) if t]


def _windows(n):
    """(awal, akhir) setiap potongan untuk n kata."""
    for start in range(0, n, CHUNK_WORDS - OVERLAP_WORDS):
        yield start, min(start + CHUNK_WORDS, n)
        if start + CHUNK_WORDS >= n:
            return


def read(name, data):
    """{"chunks": [...], "warnings": [...]} tanpa ID dokumen. Setiap chunk: suffix, page, section, paragraphs, text."""
    kind = name[name.rfind("."):].lower() if "." in name else ""
    if kind == ".doc":
        raise UserError("Format .doc lama belum didukung. Simpan ulang sebagai .docx.")
    if kind not in TYPES:
        raise UserError("Gunakan dokumen PDF, TXT, atau Word (.docx).")
    chunks, warnings = [], []
    if kind == ".pdf":
        pages = _pdf(data)
        empty = [n for n, t in enumerate(pages, 1) if len(t.split()) < MIN_PAGE_WORDS]
        for n, text in enumerate(pages, 1):
            words = text.split()
            if n in empty:
                continue
            for k, (a, b) in enumerate(_windows(len(words)), 1):
                if b - a >= MIN_CHUNK_WORDS:
                    chunks.append({"suffix": f"p{n:03d}_c{k:02d}", "page": n, "section": "", "paragraphs": None, "text": " ".join(words[a:b])})
        if empty:
            shown = ", ".join(map(str, empty[:20])) + (", ..." if len(empty) > 20 else "")
            warnings.append(f"{len(empty)} dari {len(pages)} halaman hampir tidak memiliki teks dan tidak dipakai: {shown}. Mungkin hasil pindai.")
        if not chunks:
            raise UserError("PDF ini tidak memiliki teks yang dapat dibaca, kemungkinan hasil pindai. OCR belum didukung.")
    else:
        blocks = _docx(data) if kind == ".docx" else _txt(data)
        words = [(w, i) for i, (_, t) in enumerate(blocks) for w in t.split()]
        for k, (a, b) in enumerate(_windows(len(words)), 1):
            if b - a >= MIN_CHUNK_WORDS or k == 1:
                first, last = words[a][1], words[b - 1][1]
                chunks.append({"suffix": f"c{k:03d}", "page": None, "section": blocks[first][0], "paragraphs": [first + 1, last + 1], "text": " ".join(w for w, _ in words[a:b])})
        if not chunks:
            raise UserError("Dokumen ini tidak memiliki teks.")
    # Versi pembaca memengaruhi letak spasi, dan karena itu juga isi chunk. pypdf 7.4.2 memberi chunk yang sama dengan pilot pipeline_seamless.
    package = {".pdf": "pypdf", ".docx": "python-docx"}.get(kind)
    return {"chunks": chunks, "warnings": warnings, "reader": f"{package} {metadata.version(package)}" if package else "teks biasa"}


def locator(chunk):
    """Letak chunk di dokumen, untuk ditampilkan: "hlm. 3" atau "bagian Metode, paragraf 4–6"."""
    if chunk["page"]:
        return f"hlm. {chunk['page']}"
    a, b = chunk["paragraphs"]
    return (f"bagian {chunk['section']}, " if chunk["section"] else "") + (f"paragraf {a}" if a == b else f"paragraf {a}–{b}")
