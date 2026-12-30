"""Shared openpyxl helpers and input checks for the ANDAL workbook exporters.

Presentation only: nothing here makes semantic decisions or recalculates scores.
"""
import json
import math
from pathlib import Path

try:
    from openpyxl import Workbook
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.table import Table, TableStyleInfo
except ImportError as exc:
    raise SystemExit("openpyxl is required: python3 -m pip install openpyxl") from exc

TEXT = "202020"
MAX_CELL = 32767   # Excel limit per cell
MAX_ROW = 409      # Excel limit for row height, in points
ASPECTS = {"product", "non_product", "uncertain"}
EXTRACT_HEADERS = ["review_id", "teks_ulasan", "no_cr", "rumusan_cr", "kutipan", "cek_kode",
                   "aspect_type", "id_cr_lokal", "id_evidence"]
EXTRACT_WIDTHS = [17, 53, 9, 46, 47, 17, 17, 24, 28]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def index(rows, key):
    get = key if callable(key) else lambda r: r.get(key)
    out = {}
    for r in rows:
        k = get(r)
        require(k is not None and k not in out, f"Duplicate/missing key: {k!r} ({key})")
        out[k] = r
    return out


def rid(r):
    return str(r["review_id"])


def distinct_reviews(evidence):
    return list(dict.fromkeys(rid(e) for e in evidence))


def quote_lines(evidence):
    return "\n".join(f'• "{e["kutipan"]}" [{e["review_id"]}]' for e in evidence)


def merge_type(members):
    exact = any(len(c["source_ids"]) > 1 for c in members)
    semantic = len(members) > 1
    return ("exact + semantic" if exact and semantic else "semantic" if semantic
            else "exact" if exact else "singleton")


def member_cells(members, width):
    cells = [f'{c["rumusan_cr"]} ({len(c["source_ids"])})\n\n{quote_lines(c["evidence"])}'
             for c in members]
    return cells + [None] * (width - len(cells))


def extraction_blocks(reviews, extraction):
    """Verify extraction against the reviews; return display rows per review and CRs by local ID."""
    by_review, by_extraction = index(reviews, rid), index(extraction, rid)
    require(by_review.keys() == by_extraction.keys(), "Review coverage mismatch")
    groups, local_by, evidence_count = [], {}, 0
    for review in reviews:
        i, text, crs = rid(review), review.get("review_text"), by_extraction[rid(review)].get("cr")
        require(isinstance(text, str) and isinstance(crs, list), f"Missing review or CR list {i}")
        block = []
        if not crs:
            block.append([i, text or None, None, None, None,
                          "NO_CR" if text.strip() else "NO_FREE_TEXT", None, None, None])
        for n, c in enumerate(crs, 1):
            cid, ev = c.get("id_cr_lokal"), c.get("evidence")
            require(cid and cid not in local_by and c.get("aspect_type") in ASPECTS
                    and isinstance(c.get("rumusan_cr"), str) and isinstance(ev, list) and ev,
                    f"Invalid/duplicate CR {cid} in review {i}")
            local_by[cid] = {**c, "review_id": i}
            seen = set()
            for e in ev:
                quote, eid = e.get("kutipan"), e.get("id_evidence")
                require(str(e.get("review_id")) == i and e.get("id_asal", cid) == cid
                        and eid and eid not in seen
                        and isinstance(quote, str) and quote and quote in text,
                        f"Evidence mismatch {cid} / {eid}")
                seen.add(eid)
                evidence_count += 1
            block.append([i, text, n, c["rumusan_cr"], "\n".join("• " + e["kutipan"] for e in ev),
                          "OK", c["aspect_type"], cid, "\n".join(e["id_evidence"] for e in ev)])
        groups.append(block)
    return groups, local_by, evidence_count


# ---------- worksheet formatting ----------

def new_workbook():
    wb = Workbook()
    wb.remove(wb.active)
    return wb


def font(**kw):
    return Font(**{"name": "Calibri", "size": 11, "color": TEXT, **kw})


def fill(color):
    return PatternFill("solid", fgColor=color)


def put(ws, row, col, value):
    """Write one cell. Text stays text, so a quote starting with '=' never becomes a formula."""
    cell = ws.cell(row, col)
    if isinstance(value, str):
        where = f"{ws.title}!{cell.coordinate}"
        require(len(value) <= MAX_CELL, f"Text exceeds Excel's {MAX_CELL}-character cell limit at {where}")
        require(not ILLEGAL_CHARACTERS_RE.search(value), f"Control character Excel cannot store at {where}")
        cell.value = value
        cell.data_type = "s"
    else:
        cell.value = value
    return cell


def text_lines(value, width):
    text = "" if value is None else str(value)
    return sum(max(1, math.ceil(len(p) / (width * 1.02))) for p in text.split("\n"))


def row_height(row, widths, minimum=27):
    return max(minimum, min(390, 17 * max(text_lines(v, w) for v, w in zip(row, widths)) + 10))


def bottom_rule(ws, row, ncols, color):
    for j in range(1, ncols + 1):
        ws.cell(row, j).border = Border(bottom=Side(style="thin", color=color))


DECIMAL3 = {"importance", "satisfaction", "opportunity", "opportunity_threshold", "polaritas_rata_rata"}
CENTERED = {"no_cr", "frekuensi", "ranking", "skor_raw", "skor_digunakan", "dinilai", "cek_kode"}


def add_sheet(wb, name, headers, rows, widths, table=True):
    """Add one formatted sheet: grey header, wrapped text, frozen header, optional filter table."""
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = "A2"
    for j, (h, w) in enumerate(zip(headers, widths), 1):
        ws.column_dimensions[get_column_letter(j)].width = w
        cell = put(ws, 1, j, h)
        cell.font, cell.fill = font(bold=True), fill("D9D9D9")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[1].height = 36
    for i, row in enumerate(rows, 2):
        require(len(row) == len(headers), f"Column count mismatch in {name} row {i}")
        for j, (h, value) in enumerate(zip(headers, row), 1):
            cell = put(ws, i, j, value)
            cell.font = font()
            center = h in CENTERED or h.startswith("jumlah_")
            cell.alignment = Alignment(horizontal="center" if center else None,
                                       vertical="center", wrap_text=True)
            if h.startswith("id_") or h == "review_id":
                cell.number_format = "@"
            elif h in DECIMAL3:
                cell.number_format = "0.000"
            elif h in ("skor_raw", "skor_digunakan"):
                cell.number_format = "0.0"
        ws.row_dimensions[i].height = row_height(row, widths)
        if table:
            bottom_rule(ws, i, len(headers), "D7D7D7")
    if table and rows:
        t = Table(displayName="ANDAL_" + name.replace(" ", "_"),
                  ref=f"A1:{get_column_letter(len(headers))}{len(rows) + 1}")
        t.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=False)
        ws.add_table(t)
    return ws


def add_grouped_extraction(wb, groups):
    """'Ekstraksi CR': review ID and text merged over each review's own block."""
    rows = [row if i == 0 else [None, None, *row[2:]] for b in groups for i, row in enumerate(b)]
    ws = add_sheet(wb, "Ekstraksi CR", EXTRACT_HEADERS, rows, EXTRACT_WIDTHS, table=False)
    start = 2
    for block in groups:
        end = start + len(block) - 1
        for col in (1, 2):
            if end > start:
                ws.merge_cells(start_row=start, end_row=end, start_column=col, end_column=col)
            ws.cell(start, col).alignment = Alignment(vertical="top", wrap_text=True)
        share = max(28, (20 * text_lines(block[0][1], EXTRACT_WIDTHS[1]) + 16) / len(block))
        for i, row in enumerate(block):
            ws.row_dimensions[start + i].height = min(
                MAX_ROW, max(share, row_height(row[2:], EXTRACT_WIDTHS[2:])))
        bottom_rule(ws, end, len(EXTRACT_HEADERS), "BFC3C5")
        start = end + 1
    return ws


def save(wb, path):
    path = Path(path)
    require(not path.exists(), f"Output already exists; choose a new path: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
