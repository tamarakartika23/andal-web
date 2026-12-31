"""Membaca PDF, TXT, dan Word yang memiliki teks, lalu memotongnya menjadi chunk. Tanpa OCR (keputusan 39).

Parameter chunk mengikuti baseline pipeline_seamless (keputusan 35). PDF dipotong per halaman. Word dan TXT tidak memiliki nomor
halaman tetap, jadi sumbernya ditulis sebagai judul bagian dan nomor paragraf."""
import io
import re
from importlib import metadata

from ..runs import UserError

CHUNK_WORDS, OVERLAP_WORDS, MIN_CHUNK_WORDS, MIN_PAGE_WORDS = 200, 40, 30, 20
CONFIG = {"chunk_words": CHUNK_WORDS, "overlap_words": OVERLAP_WORDS, "min_chunk_words": MIN_CHUNK_WORDS, "min_page_words": MIN_PAGE_WORDS, "references": "dibuang v1"}      # daftar pustaka: keputusan 52
TYPES = (".pdf", ".txt", ".docx")


def clean(text):
    """Sengaja minimal supaya isi teknis tidak berubah: sambung kata yang terpotong di akhir baris dan rapikan spasi."""
    return re.sub(r"\s+", " ", re.sub(r"(\w)-\n(\w)", r"\1\2", text)).strip()


# Judul daftar pustaka harus berdiri sendiri di satu baris; kata "references" di dalam kalimat atau daftar isi tidak dihitung.
REFERENCES = re.compile(r"^\W*(?:\d+\.?\s+|[ivx]+\.\s+)?(?:references(?: cited)?|reference list|bibliography|literature cited|works cited|daftar pustaka|daftar referensi|referensi)\s*[:.]?\s*$", re.I)
AFTER_REFERENCES = re.compile(r"^\W*(?:chapter|bab|appendix|appendices|annex|lampiran|supplementary material)\b.{0,80}$", re.I)
YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
MAX_REFERENCES = 0.45      # bila yang akan dibuang lebih dari ini, penandanya diragukan dan tidak ada yang dibuang


def _references(lines):
    """Set nomor baris yang merupakan daftar pustaka: dari judulnya sampai lampiran, bab berikutnya, atau akhir dokumen."""
    out, inside = set(), False
    for i, line in enumerate(lines):
        if REFERENCES.match(line):
            inside = inside or len(YEAR.findall(" ".join(lines[i + 1:i + 26]))) >= 2      # daftar isi tidak memuat tahun terbitan
        elif inside and AFTER_REFERENCES.match(line):
            inside = False
        if inside:
            out.add(i)
    words = lambda rows: sum(len(lines[i].split()) for i in rows)
    return out if words(out) <= MAX_REFERENCES * words(range(len(lines))) else set()


def _pdf(data):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise UserError("PDF ini dikunci dengan kata sandi.")
        return [p.extract_text() or "" for p in reader.pages]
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
    text = "\n".join(f"\n{x}\n" if REFERENCES.match(x) or AFTER_REFERENCES.match(x) else x for x in text.replace("\r\n", "\n").split("\n"))      # judul menjadi paragraf sendiri
    return [("", t) for t in map(clean, re.split(r"\n\s*\n", text)) if t]


def _windows(n):
    """(awal, akhir) setiap potongan untuk n kata."""
    for start in range(0, n, CHUNK_WORDS - OVERLAP_WORDS):
        yield start, min(start + CHUNK_WORDS, n)
        if start + CHUNK_WORDS >= n:
            return


def read(name, data):
    """{"chunks": [...], "warnings": [...], "references": {...} atau None} tanpa ID dokumen. Setiap chunk: suffix, page, section, paragraphs, text.

    Daftar pustaka tidak ikut dipotong: isinya judul karya lain, bukan temuan dokumen ini, tetapi dapat terpilih pencarian karena kata-katanya mirip."""
    kind = name[name.rfind("."):].lower() if "." in name else ""
    if kind == ".doc":
        raise UserError("Format .doc lama belum didukung. Simpan ulang sebagai .docx.")
    if kind not in TYPES:
        raise UserError("Gunakan dokumen PDF, TXT, atau Word (.docx).")
    chunks, warnings, references = [], [], None
    if kind == ".pdf":
        raw = _pdf(data)
        lines = [(n, x) for n, t in enumerate(raw, 1) for x in t.split("\n")]
        cut = _references([x for _, x in lines])
        kept = {n: [] for n in range(1, len(raw) + 1)}
        for i, (n, x) in enumerate(lines):
            if i not in cut:
                kept[n].append(x)
        pages = [clean("\n".join(kept[n])) for n in kept]
        gone = sorted({lines[i][0] for i in cut})
        if cut:
            references = {"place": f"hlm. {gone[0]}" + (f"–{gone[-1]}" if gone[-1] > gone[0] else ""), "text": "\n".join(lines[i][1] for i in sorted(cut))}
        empty = [n for n, t in enumerate(raw, 1) if len(clean(t).split()) < MIN_PAGE_WORDS]
        for n, text in enumerate(pages, 1):
            words = text.split()
            if n in empty or len(words) < MIN_PAGE_WORDS:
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
        cut = _references([t for _, t in blocks])
        if cut:
            references = {"place": f"paragraf {min(cut) + 1}–{max(cut) + 1}", "text": "\n".join(blocks[i][1] for i in sorted(cut))}
        words = [(w, i) for i, (_, t) in enumerate(blocks) if i not in cut for w in t.split()]
        for k, (a, b) in enumerate(_windows(len(words)), 1):
            if b - a >= MIN_CHUNK_WORDS or k == 1:
                first, last = words[a][1], words[b - 1][1]
                chunks.append({"suffix": f"c{k:03d}", "page": None, "section": blocks[first][0], "paragraphs": [first + 1, last + 1], "text": " ".join(w for w, _ in words[a:b])})
        if not chunks:
            raise UserError("Dokumen ini tidak memiliki teks.")
    # Versi pembaca memengaruhi letak spasi, dan karena itu juga isi chunk. pypdf 7.4.2 memberi chunk yang sama dengan pilot pipeline_seamless.
    package = {".pdf": "pypdf", ".docx": "python-docx"}.get(kind)
    return {"chunks": chunks, "warnings": warnings, "references": references, "reader": f"{package} {metadata.version(package)}" if package else "teks biasa"}


def locator(chunk):
    """Letak chunk di dokumen, untuk ditampilkan: "hlm. 3" atau "bagian Metode, paragraf 4–6"."""
    if chunk["page"]:
        return f"hlm. {chunk['page']}"
    a, b = chunk["paragraphs"]
    return (f"bagian {chunk['section']}, " if chunk["section"] else "") + (f"paragraf {a}" if a == b else f"paragraf {a}–{b}")
