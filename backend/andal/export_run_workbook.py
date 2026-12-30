#!/usr/bin/env python3
"""Export verified ANDAL outputs to the six-sheet final workbook; no new semantic or numerical decisions."""
import argparse
import csv
import json
import math
import re
from pathlib import Path

from openpyxl.styles import Alignment, Border, Side

import andal_xlsx as x

SCORES = {-1, -.5, 0, .5, 1}
NUMS = {"jumlah_evidence", "frekuensi", "jumlah_review_dinilai", "polaritas_rata_rata", "importance",
        "satisfaction", "opportunity", "ranking", "opportunity_threshold"}
BOOLS = {"evidence_terbatas", "kandidat_hoq"}


def wording(c):
    """Exact-dedup key: letters and digits only, same as stages.same_wording_key."""
    return re.sub(r"[\W_]+", "", c["rumusan_cr"].lower())


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        rows = list(reader)
    x.require(reader.fieldnames, f"Malformed CSV {path.name}")
    x.require(all(None not in r and None not in r.values() for r in rows), f"CSV field count mismatch {path.name}")
    return list(reader.fieldnames), rows


def typed(value, key):
    if value == "":
        return None
    if key in NUMS:
        n = float(value)
        x.require(math.isfinite(n), f"Invalid numeric {key}")
        return int(n) if n.is_integer() else n
    if key in BOOLS:
        x.require(value.lower() in ("true", "false"), f"Invalid Boolean {key}")
        return value.lower() == "true"
    return value


def polarity_rows(reviews, extraction, polarity, mapping_by):
    """One row per product evidence, each matched to exactly one polarity record."""
    pol_by = x.index(polarity, lambda p: (p["id_cr_lokal"], p["id_evidence"]))
    ex_by = x.index(extraction, x.rid)
    product_ev, rows = {}, []
    for review in reviews:
        for c in ex_by[x.rid(review)]["cr"]:
            if c["aspect_type"] != "product":
                continue
            for e in c["evidence"]:
                key = (c["id_cr_lokal"], e["id_evidence"])
                p, mp = pol_by.get(key), mapping_by.get(c["id_cr_lokal"])
                x.require(key not in product_ev and p and mp and type(p["dinilai"]) is bool
                          and type(p["skor"]) in (int, float) and p["skor"] in SCORES
                          and (p["dinilai"] or p["skor"] == 0), f"Missing/invalid polarity or mapping {key}")
                product_ev[key] = {**e, "dinilai": p["dinilai"], "skor": p["skor"]}
                rows.append([x.rid(review), review["review_text"], *key, c["rumusan_cr"], e["kutipan"],
                             p["dinilai"], p["skor"], p["skor"] if p["dinilai"] else None, p.get("alasan"),
                             mp["id_candidate"], mp["id_master"]])
    x.require(product_ev.keys() == pol_by.keys(), "Unmapped polarity records")
    return product_ev, rows


def consolidation_rows(masters, candidates, mapping_by, local_by, product_ev, width):
    candidate_by = x.index(candidates, "id_candidate")
    seen_c, seen_l, seen_e, rows = set(), set(), set(), []

    def canonical(evidence):
        return sorted(json.dumps([x.rid(e), e["id_asal"], e["id_evidence"], e["kutipan"],
                                  e["dinilai"], float(e["skor"])]) for e in evidence)

    for m in masters:
        mid = m["id_master"]
        x.require(m["aspect_type"] == "product" and m["id_wakil"] in m["member_ids"], f"Invalid master {mid}")
        members = []
        for cid in [m["id_wakil"], *(i for i in m["member_ids"] if i != m["id_wakil"])]:
            c = candidate_by.get(cid)
            x.require(c and c["aspect_type"] == "product" and cid not in seen_c,
                      f"Missing/duplicate candidate {cid}")
            seen_c.add(cid)
            members.append(c)
        x.require(m["rumusan_cr"] == members[0]["rumusan_cr"], f"Representative wording changed {mid}")
        x.require(canonical(m["evidence"]) == canonical([e for c in members for e in c["evidence"]]),
                  f"Master evidence mismatch {mid}")
        for c in members:
            for i in c["source_ids"]:
                src, mp = local_by.get(i), mapping_by.get(i)
                x.require(src and src["aspect_type"] == "product" and wording(src) == wording(c)
                          and mp and mp["id_candidate"] == c["id_candidate"] and mp["id_master"] == mid
                          and i not in seen_l, f"Source CR mismatch {i}")
                seen_l.add(i)
            for e in c["evidence"]:
                key = (e["id_asal"], e["id_evidence"])
                p = product_ev.get(key)
                x.require(e["id_asal"] in c["source_ids"] and p and key not in seen_e
                          and x.rid(e) == x.rid(p) and e["kutipan"] == p["kutipan"]
                          and e["dinilai"] == p["dinilai"] and e["skor"] == p["skor"],
                          f"Evidence/polarity changed {key}")
                seen_e.add(key)
        kind = x.merge_type(members)
        if kind != "singleton":
            rows.append([mid, m["rumusan_cr"], len(x.distinct_reviews(m["evidence"])), len(members),
                         *x.member_cells(members, width), kind])
    products = {i for i, c in local_by.items() if c["aspect_type"] == "product"}
    x.require(seen_c == candidate_by.keys() and seen_l == mapping_by.keys() == products
              and seen_e == product_ev.keys(), "Consolidation coverage mismatch")
    return rows, len(products)


def priority(run_dir, masters):
    header, rows = read_csv(run_dir / "run_results/prioritisasi_cr.csv")
    sel_header, selected = read_csv(run_dir / "run_results/kandidat_hoq.csv")
    master_by = x.index(masters, "id_master")
    prior_by, selected_by = x.index(rows, "id_master"), x.index(selected, "id_master")
    x.require(prior_by.keys() == master_by.keys() and selected_by.keys() <= prior_by.keys()
              and header == sel_header, "Priority records mismatch")
    for p in rows:
        i = p["id_master"]
        m = master_by[i]
        x.require(p["rumusan_cr"] == m["rumusan_cr"]
                  and typed(p["frekuensi"], "frekuensi") == len(x.distinct_reviews(m["evidence"]))
                  and typed(p["jumlah_evidence"], "jumlah_evidence") == len(m["evidence"]),
                  f"Priority identity/count mismatch {i}")
        chosen = typed(p["kandidat_hoq"], "kandidat_hoq") is True
        x.require(chosen == (p["wilayah_opportunity"] == "underserved") == (i in selected_by),
                  f"HoQ gate mismatch {i}")
        x.require(not chosen or p == selected_by[i], f"Candidate row changed {i}")
    return header, rows, selected, master_by


def add_guide(wb, manifest, report, n, selected):
    """Reader-facing orientation: plain language, real counts, no recalculation or new decisions."""
    ws = wb.create_sheet("Panduan")
    ws.sheet_view.showGridLines = False
    for col, w in zip("ABCD", (3, 44, 18, 89)):
        ws.column_dimensions[col].width = w
    r = 2

    def row(a=None, b=None, c=None, kind="body", height=28, fmt=None):
        nonlocal r
        style = {"title": dict(size=16, bold=True, color="233B50"), "header": dict(bold=True),
                 "heading": dict(bold=True, color="FFFFFF")}.get(kind, {})
        color = {"heading": "233B50", "header": "D9D9D9"}.get(kind)
        for j, v in enumerate((a, b, c), 2):
            cell = x.put(ws, r, j, v)
            cell.font = x.font(**style)
            numeric = kind == "body" and isinstance(v, (int, float))
            cell.alignment = Alignment(horizontal="center" if numeric else None, vertical="center",
                                       wrap_text=kind not in ("title", "heading"))
            if color:
                cell.fill = x.fill(color)
            if kind == "title":
                cell.border = Border(bottom=Side(style="thin", color="AABAC8"))
            if fmt and numeric:
                cell.number_format = fmt
        height = {"heading": 26, "header": 27}.get(kind, height)
        if kind == "body":  # grow for long product names or CR wording
            height = max(height, 15 * max(x.text_lines(v, w) for v, w in zip((a, b, c), (44, 18, 89))) + 8
                         if any(v is not None for v in (a, b, c)) else 0)
        ws.row_dimensions[r].height = min(height, x.MAX_ROW)
        r += 1

    def as_text(v):
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)

    def gap():
        row(height=9)

    row("Panduan membaca hasil ANDAL", kind="title", height=32)
    row("Panduan", None, "Ringkasan kebutuhan pelanggan dari ulasan online, untuk tim pengembangan produk.", height=30)
    gap()
    row("Ringkasan analisis", kind="heading")
    row("Konteks produk", None, as_text(manifest.get("product_context") or manifest.get("product")
        or "Konteks produk tidak tercatat; periksa run manifest."), height=43)
    row("Tanggal analisis", None, as_text(manifest.get("date") or "Tidak tercatat"), height=25)
    row("Ulasan yang dianalisis", n["reviews"], "Jumlah ID ulasan unik dalam masukan, termasuk ulasan tanpa kebutuhan yang dapat diekstraksi.")
    row("Kebutuhan awal (CR)", n["extraction_cr"], "Semua kebutuhan yang ditemukan, termasuk aspek produk, nonproduk, dan aspek yang belum pasti.")
    row("Kebutuhan aspek produk", n["product_cr"], "Kebutuhan yang diteruskan ke analisis polaritas dan konsolidasi.")
    row("Kebutuhan unik setelah konsolidasi", n["master_cr"], "Master CR: kebutuhan yang sudah digabung jika rumusannya identik atau maknanya ekuivalen.")
    row("Kandidat perbaikan untuk HoQ", n["hoq"], "Hanya kebutuhan dalam wilayah underserved; bukan House of Quality yang sudah lengkap.")
    gap()
    row("Kebutuhan yang terpilih", kind="heading")
    row("Rumusan kebutuhan", "Opportunity", "Keterangan", kind="header")
    for p in selected[:5]:
        row(p["rumusan_cr"], typed(p["opportunity"], "opportunity"),
            f'{p["kategori_ipa_kano"]}; status bukti: {p["status_evidence"]}', height=32, fmt="0.000")
    if not selected:
        row("Belum ada kandidat", None, "Tidak ada kebutuhan yang memenuhi kriteria underserved.")
    if len(selected) > 5:
        row("Kandidat lainnya", len(selected) - 5, "Lihat seluruh daftar di sheet HoQ Final.")
    gap()
    row("Cara membaca workbook", kind="heading")
    row("Sheet", "Jumlah", "Apa yang perlu diperiksa", kind="header")
    row("Ekstraksi CR", n["extraction_cr"], "Baca CR dan kutipan asli. Pastikan rumusan benar-benar mewakili kebutuhan pelanggan. Baris NO_CR/NO_FREE_TEXT bukan keluhan.", height=44)
    row("Polaritas", n["polarity_evidence"], "Satu baris per kutipan aspek produk. Periksa penilaian dan alasannya. Skor yang tidak dapat dinilai dibiarkan kosong pada skor_digunakan.", height=44)
    row("Konsolidasi", n["consolidated_groups"], "Periksa kelompok yang digabung dan CR wakil. Exact = rumusan identik; semantic = makna ekuivalen. Kebutuhan tanpa penggabungan tetap ada di Prioritas.", height=44)
    row("Prioritas", n["master_cr"], "Periksa frekuensi, importance, satisfaction, opportunity, kategori IPA-Kano dan keterbatasan bukti sebelum mengambil keputusan.", height=40)
    row("HoQ Final", n["hoq"], "Daftar kebutuhan underserved dengan kutipan pendukung. Gunakan sebagai masukan awal diskusi pengembangan produk.", height=40)
    gap()
    row("Arti istilah dan cara menggunakan hasil", kind="heading")
    row("CR (Customer Requirement)", None, "Kebutuhan pelanggan yang diturunkan dari ulasan, bukan solusi teknis.")
    row("Polaritas", None, "−1 = sangat negatif; −0,5 = negatif; 0 = moderat/ambigu; +0,5 = positif; +1 = sangat positif. Belum dinilai berbeda dari nilai 0.", height=40)
    row("Importance (I)", None, "0–1: ukuran relatif berdasarkan jumlah review unik yang menyebut kebutuhan. Bukan hasil survei kepentingan.")
    row("Satisfaction (S)", None, "0–1: tingkat pemenuhan relatif dari polaritas kutipan yang dapat dinilai. Sel kosong berarti belum dapat dihitung.")
    row("Opportunity (O)", None, "0–2: I + maksimum(I − S, 0). Nilai besar berarti kebutuhan relatif penting dan/atau belum terpenuhi, tetapi bukan satu-satunya kriteria seleksi.", height=40)
    row("Wilayah Opportunity", None, "Underserved = perlu perhatian; appropriately served = relatif sesuai; overserved = relatif telah terpenuhi. Hanya underserved menjadi kandidat HoQ.", height=40)
    row("IPA-Kano", None, "Must-be, one-dimensional, attractive, indifferent adalah kategori dari pola I dan S. Ini bukan hasil kuesioner Kano langsung.", height=40)
    gap()
    row("Yang perlu diperhatikan sebelum mengambil keputusan", kind="heading")
    row("Status analisis", None, "Hasil eksploratif belum tervalidasi secara independen. Tinjau ekstraksi, kelompok CR, dan penilaian polaritas sebelum mengandalkan hasil.", height=40)
    row("Bukti yang terbatas", report.get("k_min_evidence"), "Jumlah review dinilai minimum menurut aturan kecukupan bukti. Jika belum tercapai, status terbatas perlu diperhatikan. Sel kosong berarti ambang tidak terdefinisi.", height=40)
    if report.get("acuan_satisfaction_cadangan"):
        row("Acuan satisfaction cadangan", None, "Tidak ada CR yang memenuhi ambang bukti; normalisasi menggunakan semua CR dengan skor valid. Interpretasi bersifat relatif dan sementara.", height=44)
    row("Pengaruh frekuensi", None, "Jika frekuensi bervariasi, CR berfrekuensi minimum memperoleh I = 0 dan frekuensi maksimum otomatis underserved bila S terdefinisi. Jika frekuensi seragam, I tidak terdefinisi. Frekuensi rendah tidak berarti keluhan tidak penting.", height=60)
    row("Batas HoQ Final", None, "Daftar kandidat CR saja. CR–EC mapping, bobot EC, hubungan antar-EC, dan target spesifikasi belum dihitung.", height=38)
    row("Data lengkap CSV", None, "Buka arsip CSV_ANDAL dan INDEX.csv untuk memilih tabel detail; gunakan ID review, CR, kandidat, Master CR dan evidence untuk menelusuri data antartahap. Excel ini adalah ringkasan, bukan mesin hitung ulang.", height=46)
    row("Provenance", None, as_text(manifest.get("mode") or "Mode analisis tidak tercatat. Lihat run manifest."), height=35)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_dir", type=Path)
    p.add_argument("output")
    a = p.parse_args()
    reviews, extraction, polarity, candidates, masters, mappings, manifest = (
        x.read_json(a.run_dir / f"{n}.json") for n in
        ("reviews", "extraction", "polarity", "exact_candidates", "master_cr", "source_to_master", "run_manifest"))
    report = x.read_json(a.run_dir / "run_results/evaluation_report.json")
    mapping_by = x.index(mappings, "id_cr_lokal")
    groups, local_by, evidence_count = x.extraction_blocks(reviews, extraction)
    product_ev, pol_rows = polarity_rows(reviews, extraction, polarity, mapping_by)
    width = max([3, *(len(m["member_ids"]) for m in masters)])
    cons_rows, product_count = consolidation_rows(masters, candidates, mapping_by, local_by, product_ev, width)
    header, prior, selected, master_by = priority(a.run_dir, masters)

    final_headers = ["id_master", "rumusan_cr", "frekuensi", "importance", "satisfaction", "opportunity",
                     "ranking", "kategori_opportunity", "wilayah_opportunity", "kategori_ipa_kano",
                     "status_evidence", "jumlah_review_dinilai", "review_id", "kutipan"]
    final_rows = []
    for s in selected:
        ev = master_by[s["id_master"]]["evidence"]
        final_rows.append([*(typed(s[h], h) for h in final_headers[:-2]),
                           ", ".join(x.distinct_reviews(ev)), x.quote_lines(ev)])
    wide = {"wilayah_opportunity", "kategori_ipa_kano", "kategori_opportunity"}
    prior_widths = [48 if h == "rumusan_cr" else 15 if h == "id_master" else 25 if h in wide
                    else max(15, min(28, len(h) + 3)) for h in header]
    counts = dict(reviews=len(reviews), extraction_cr=len(local_by), extraction_evidence=evidence_count,
                  product_cr=product_count, polarity_evidence=len(pol_rows),
                  consolidated_groups=len(cons_rows), master_cr=len(masters), hoq=len(final_rows))

    wb = x.new_workbook()
    add_guide(wb, manifest, report, counts, selected)
    x.add_grouped_extraction(wb, groups)
    x.add_sheet(wb, "Polaritas",
                ["review_id", "teks_ulasan", "id_cr_lokal", "id_evidence", "rumusan_cr", "kutipan", "dinilai",
                 "skor_raw", "skor_digunakan", "alasan", "id_kandidat", "id_master"],
                pol_rows, [17, 50, 24, 28, 47, 48, 12, 13, 18, 58, 16, 16])
    x.add_sheet(wb, "Konsolidasi",
                ["id_cr", "rumusan_cr", "jumlah_review_pendukung", "jumlah_kandidat", "wakil",
                 *(f"anggota_{i}" for i in range(2, width + 1)), "jenis_gabungan"],
                cons_rows, [16, 45, 29, 17, *[48] * width, 20])
    x.add_sheet(wb, "Prioritas", header, [[typed(p[h], h) for h in header] for p in prior], prior_widths)
    ws = x.add_sheet(wb, "HoQ Final", final_headers, final_rows,
                     [15, 48, 13, 15, 15, 15, 12, 24, 25, 24, 20, 25, 40, 65])
    for i in range(2, len(final_rows) + 2):
        ws.cell(i, 9).font = x.font(bold=True, color="B91C1C")
    x.save(wb, a.output)
    print(json.dumps(counts))


if __name__ == "__main__":
    main()
