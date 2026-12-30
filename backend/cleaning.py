"""Tahap pembersihan data, tanpa API. Urutan dan aturannya mengikuti pipeline_seamless (notebook 01, teks_bebas.py) dan notebook
akuisisi data: buang teks kosong dan ID ganda, buang isian template Shopee, rapikan spasi, gabungkan ulasan lanjutan, lalu keluarkan
ulasan yang hanya berisi template. Kata, emoji, dan tanda baca pembeli tidak diubah.
"""
import math
import re
from collections import Counter

# Label pada teks_bebas.py (riset)
RESEARCH_LABELS = ("Kenyamanan", "Desain", "Berat", "Warna", "Model", "Fleksibilitas", "Bahan", "Styling", "Kualitas", "Sepadan dengan Harga", "Produk")
# Label isian lain pada 9.164 ulasan populasi yang belum ada di daftar riset (diperiksa 29 Desember 2026)
MORE_LABELS = ("Pas untuk Acara", "Saran Tampilan", "Ketebalan", "Kenyamanan Dipakai", "Berat Sepatu", "Sol dalam Empuk", "Desain Modern dan Simpel",
               "Desain Modern", "Keaslian", "Tampilan", "Konsistensi Kualitas", "Kualitas Bahan", "Hacked")
LABELS = RESEARCH_LABELS + MORE_LABELS
ANY_LABEL = re.compile(r"^\s*([^:\n]{2,40}?)\s*:\s*\S")      # calon label yang belum dikenal; hanya dilaporkan, tidak dibuang

USED, EMPTY, DUPLICATE, ONLY_TEMPLATE = "dipakai", "teks kosong", "ID ganda", "hanya isian template"


def _names(labels):
    return "|".join(re.escape(x) for x in sorted(labels, key=len, reverse=True))


def tidy(text):
    return re.sub(r"\s+", " ", text).strip()


def whole_days(value):
    try:
        n = float(value)
    except ValueError:
        return None
    return int(n) if math.isfinite(n) and n >= 0 and n.is_integer() else None


def compose(main, follow, days):
    """Sama dengan susun_teks pada riset."""
    main, follow = tidy(main), tidy(follow)
    if not follow:
        return main
    n = whole_days(days)
    follow = f"Ulasan lanjutan{'' if n is None else f' setelah {n} hari'}: {follow}"
    return f"Ulasan utama: {main} {follow}" if main else follow


def is_flattened(texts, labels=LABELS):
    """True bila banyak isian menyatu dalam satu baris, jadi template tidak dapat dipisahkan dari tulisan pembeli."""
    found = re.compile(rf"(?:^|(?<=\s))(?:{_names(labels)})\s*:", re.I)
    counts = [max((len(found.findall(line)) for line in t.split("\n")), default=0) for t in texts]
    return sum(n > 1 for n in counts) * 20 > sum(n > 0 for n in counts)


def clean(rows, strip_template=True, extra_labels=()):
    """rows: [{review_id, text, follow_up, days}]. Mengembalikan satu baris per ulasan asal, dipakai atau tidak, beserta alasannya."""
    template = re.compile(rf"^\s*(?:{_names([*LABELS, *extra_labels])})\s*:", re.I)
    out, seen = [], {}
    for r in rows:
        original = "\n".join(t for t in (r["text"], r["follow_up"]) if t.strip())
        removed, kept = [], []
        for text in (r["text"], r["follow_up"]):
            lines = text.split("\n")
            drop = [strip_template and bool(template.match(x)) for x in lines]
            removed += [x.strip() for x, d in zip(lines, drop) if d]
            kept.append("\n".join(x for x, d in zip(lines, drop) if not d))
        final = compose(*kept, r["days"])
        status = EMPTY if not original.strip() else DUPLICATE if r["review_id"] in seen else ONLY_TEMPLATE if not final else USED
        note = "isi berbeda dari baris pertama" if status == DUPLICATE and seen[r["review_id"]] != original else ""
        if status != EMPTY:
            seen.setdefault(r["review_id"], original)
        out.append({"review_id": r["review_id"], "status": status, "teks_asli": original, "isian_dibuang": "\n".join(removed),
                    "teks_dianalisis": final if status == USED else "", "catatan": note})
    return out


def summary(cleaned):
    status = Counter(r["status"] for r in cleaned)
    return {"rows": len(cleaned), "used": status[USED], "empty": status[EMPTY], "duplicate": status[DUPLICATE], "only_template": status[ONLY_TEMPLATE],
            "with_template": sum(bool(r["isian_dibuang"]) for r in cleaned), "template_lines": sum(len(r["isian_dibuang"].splitlines()) for r in cleaned)}


def unknown_labels(rows, extra_labels=()):
    """Baris "label:isi" yang tidak dibuang, supaya peneliti dapat memutuskan apakah itu template atau tulisan pembeli."""
    known = {x.lower() for x in (*LABELS, *extra_labels)}
    count = Counter(m[1].strip().lower() for r in rows for t in (r["text"], r["follow_up"]) for line in t.split("\n") if (m := ANY_LABEL.match(line)))
    return [{"label": k, "count": n} for k, n in count.most_common() if k not in known][:12]
