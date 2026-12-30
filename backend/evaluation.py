"""Ringkasan pemeriksaan peneliti: angka, Excel, dan gambar. Mengukur persetujuan satu peneliti yang melihat jawaban AI, bukan akurasi."""
import io
import math

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import figures, review, runs

VERDICT = {"ok": "Setuju", "no": "Tidak setuju", "hm": "Tinjau ulang", None: "Belum ditandai"}
LEVELS = [-1.0, -0.5, 0.0, 0.5, 1.0, None]
FIGURES = {"eval_persetujuan": "agreement_by_stage", "eval_polaritas": "polarity_ai_vs_researcher", "eval_kesalahan": "error_types"}
STAGES = {"ekstraksi": "Extraction", "polaritas": "Polarity", "konsolidasi": "Consolidation"}
# Beda arah, intensitas, dan status mengikuti kategori pada uji model polaritas; moderat dihitung sebagai arah tersendiri.
ERRORS = {
    "rumusan": ("ekstraksi", "Rumusan CR diganti", "CR wording changed"), "aspek": ("ekstraksi", "Jenis aspek diganti", "Aspect type changed"),
    "dibuang": ("ekstraksi", "Bukan kebutuhan pelanggan", "Not a customer need"), "terlewat": ("ekstraksi", "CR terlewat", "Missed CR"),
    "arah": ("polaritas", "Beda arah", "Different direction"), "intensitas": ("polaritas", "Beda intensitas", "Different intensity"),
    "status": ("polaritas", "Beda status dinilai", "Rated vs. not rated"),
    "salah_gabung": ("konsolidasi", "Anggota salah digabung", "Wrongly merged members"), "terpisah": ("konsolidasi", "Seharusnya digabung", "Should be merged"),
    "wakil": ("konsolidasi", "Rumusan wakil diganti", "Representative changed")}


def wilson(k, n, z=1.96):
    """Rentang 95% untuk proporsi k/n, sebagai [bawah, atas]; None bila n = 0."""
    if not n:
        return None
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0.0, mid - half), min(1.0, mid + half)]


def rate(k, n):
    return {"k": k, "n": n, "value": k / n if n else None, "range": wilson(k, n)}


def polarity_difference(ai, human):
    if ai == human:
        return ""
    if ai is None or human is None:
        return "status"
    sign = lambda x: (x > 0) - (x < 0)
    return "arah" if sign(ai) != sign(human) else "intensitas"


def compute(run_id):
    data = review.view(run_id)
    # Tanda yang terbawa dari run asal sudah dihitung di sana
    marks, added, finished = {k: m for k, m in data["marks"].items() if not m.get("carried")}, data["added"], set(data["finished"])
    rows, errors = {s: [] for s in STAGES}, dict.fromkeys(ERRORS, 0)
    matrix, found, missed = [[0] * 6 for _ in LEVELS], 0, 0
    for r in data["reviews"]:
        for c in r["cr"]:
            m = marks.get("e:" + c["id"], {})
            wrong = m.get("v") == "no"
            kinds = [k for k, yes in (("dibuang", m.get("drop")), ("rumusan", "cr" in m and m["cr"] != c["cr"]), ("aspek", "aspect" in m and m["aspect"] != c["aspect"])) if wrong and yes]
            for k in kinds:
                errors[k] += 1
            if r["id"] in finished and m and m["v"] != "hm" and not m.get("drop"):
                found += 1
            rows["ekstraksi"].append({"review_id": r["id"], "ulasan": r["text"], "id": c["id"], "cr_ai": c["cr"], "aspek_ai": c["aspect"], "kutipan": " | ".join(e["quote"] for e in c["evidence"]),
                                      "v": m.get("v"), "cr_koreksi": m.get("cr", ""), "aspek_koreksi": m.get("aspect", ""), "jenis": kinds, "alasan": m.get("why", "")})
            if review.changes_cr(data["marks"].get("e:" + c["id"])):
                continue      # polaritas CR yang dikoreksi dinilai ulang di versi terkoreksi
            for e in c["evidence"]:
                if "dinilai" not in e:
                    continue
                m = marks.get(f"p:{c['id']}@{e['id']}", {})
                ai = e["skor"] if e["dinilai"] else None
                human = {"ok": ai, "no": m.get("skor")}.get(m.get("v"), "")
                kinds = [k] if human != "" and (k := polarity_difference(ai, human)) else []
                if human != "":
                    matrix[LEVELS.index(ai)][LEVELS.index(human)] += 1
                for k in kinds:
                    errors[k] += 1
                rows["polaritas"].append({"review_id": r["id"], "ulasan": r["text"], "id": f"{c['id']}@{e['id']}", "cr": c["cr"], "kutipan": e["quote"], "skor_ai": ai, "alasan_ai": e["alasan"],
                                          "v": m.get("v"), "skor_peneliti": human, "jenis": kinds, "alasan": m.get("why", "")})
        missed += len(added.get(r["id"], [])) if r["id"] in finished else 0
    names, joined = {m["id"]: m["cr"] for m in data["masters"]}, set()
    for m in data["masters"]:
        mark = marks.get("k:" + m["id"], {})
        member = {x["id"]: x["cr"] for x in m["members"]}
        out = [member[i] for i in member if mark.get("v") == "no" and i not in mark["keep"]]
        join = mark.get("join", [])
        joined |= {frozenset((m["id"], j)) for j in join}
        rep = member[mark["rep"]] if mark.get("rep", m["rep"]) != m["rep"] else ""
        kinds = [k for k, yes in (("salah_gabung", out), ("terpisah", join), ("wakil", rep)) if yes]
        errors["salah_gabung"] += len(out)
        errors["wakil"] += bool(rep)
        rows["konsolidasi"].append({"id": m["id"], "cr": m["cr"], "anggota": " | ".join(member.values()), "jumlah_ulasan": m["reviews"], "v": mark.get("v"), "dikeluarkan": " | ".join(out),
                                    "digabung_dengan": " | ".join(names[j] for j in join), "wakil_koreksi": rep, "jenis": kinds, "alasan": mark.get("why", "")})
    errors["terpisah"], errors["terlewat"] = len(joined), sum(map(len, added.values()))
    stages = {}
    for s, items in rows.items():
        n = {v: sum(x["v"] == v for x in items) for v in ("ok", "no", "hm")}
        stages[s] = {**n, "total": len(items), "agreement": rate(n["ok"], n["ok"] + n["no"])}
    text = {r["id"]: r["text"] for r in data["reviews"]}
    return {"stages": stages, "coverage": rate(found, found + missed) | {"reviews": len(finished), "total_reviews": len(data["reviews"])}, "matrix": matrix,
            "errors": [{"key": k, "stage": ERRORS[k][0], "label": ERRORS[k][1], "n": n} for k, n in sorted(errors.items(), key=lambda x: -x[1]) if n],
            "rows": rows, "missed": [{"review_id": i, "ulasan": text[i], "kutipan": x["quote"], "cr": x["cr"], "aspek": x["aspect"], "ulasan_selesai": i in finished} for i, a in added.items() for x in a],
            "any": bool(marks or added)}


def summary(run_id):
    """Tanpa baris rinci, untuk halaman web."""
    return {k: v for k, v in compute(run_id).items() if k not in ("rows", "missed")}


# ---------- Excel ----------

def _sheet(book, title, columns, rows):
    ws = book.create_sheet(title)
    ws.append([c[0] for c in columns])
    for r in rows:
        ws.append([None] * len(columns))
        for i, (_, _, get) in enumerate(columns, 1):
            value, cell = get(r), ws.cell(ws.max_row, i)
            cell.value = value
            if isinstance(value, str):
                cell.data_type = "s"      # teks ulasan yang diawali "=" bukan rumus
    for i, (_, width, _) in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(i)].width = width
    for row in ws.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="24654A")
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = ws.dimensions
    return ws


def excel(run_id):
    d, state, book = compute(run_id), runs.get(run_id), Workbook()
    book.remove(book.active)
    label = lambda s: s.capitalize()
    lines = [(f"{label(s)}: tingkat persetujuan", x["agreement"], f"{x['ok']} setuju, {x['no']} tidak setuju, {x['hm']} tinjau ulang, {x['total'] - x['ok'] - x['no'] - x['hm']} belum ditandai")
             for s, x in d["stages"].items()]
    c = d["coverage"]
    lines.append(("Ekstraksi: kebutuhan yang ditemukan AI", c, f"Hanya dari {c['reviews']} ulasan bertanda selesai diperiksa, dari {c['total_reviews']} ulasan. CR yang ditinjau ulang tidak dihitung"))
    ws = _sheet(book, "Ringkasan", [("Ukuran", 42, lambda r: r[0]), ("Persen", 11, lambda r: r[1]["value"]), ("Jumlah", 10, lambda r: r[1]["k"]), ("Dari", 10, lambda r: r[1]["n"]),
                                    ("95% bawah", 12, lambda r: (r[1]["range"] or [None])[0]), ("95% atas", 12, lambda r: (r[1]["range"] or [None, None])[1]), ("Keterangan", 70, lambda r: r[2])], lines)
    for row in ws.iter_rows(min_row=2, max_row=len(lines) + 1):
        for i in (1, 4, 5):
            row[i].number_format = "0.0%"
    ws.append([])
    for x in d["errors"]:
        ws.append([f"{label(x['stage'])}: {x['label']}", None, x["n"]])
    ws.append([])
    for text in (f"Run {run_id}, {state['product']}", "Persetujuan satu peneliti yang melihat jawaban AI, bukan akurasi.", "Rentang 95% memakai metode Wilson dan menganggap setiap item saling independen. CR dari ulasan yang sama tidak sepenuhnya independen."):
        ws.append([text])
        ws.cell(ws.max_row, 1).data_type = "s"
    kinds = lambda r: ", ".join(ERRORS[k][1] for k in r["jenis"])
    get, score = lambda k: lambda r: r[k], lambda k: lambda r: "tidak dinilai" if r[k] is None else r[k]
    verdict, why = ("penilaian", 15, lambda r: VERDICT[r["v"]]), [("jenis_kesalahan", 26, kinds), ("alasan_peneliti", 36, get("alasan"))]
    _sheet(book, "Ekstraksi", [("review_id", 16, get("review_id")), ("teks_ulasan", 50, get("ulasan")), ("id_cr", 20, get("id")), ("cr_ai", 40, get("cr_ai")), ("aspek_ai", 14, get("aspek_ai")),
                               ("kutipan", 40, get("kutipan")), verdict, ("cr_koreksi", 40, get("cr_koreksi")), ("aspek_koreksi", 14, get("aspek_koreksi")), *why], d["rows"]["ekstraksi"])
    _sheet(book, "Polaritas", [("review_id", 16, get("review_id")), ("teks_ulasan", 50, get("ulasan")), ("id_evidence", 24, get("id")), ("cr", 40, get("cr")), ("kutipan", 40, get("kutipan")),
                               ("skor_ai", 13, score("skor_ai")), ("alasan_ai", 40, get("alasan_ai")), verdict, ("skor_peneliti", 14, score("skor_peneliti")), *why], d["rows"]["polaritas"])
    _sheet(book, "Konsolidasi", [("id_master", 12, get("id")), ("rumusan_wakil", 40, get("cr")), ("anggota", 50, get("anggota")), ("jumlah_ulasan", 14, get("jumlah_ulasan")), verdict,
                                 ("dikeluarkan", 40, get("dikeluarkan")), ("digabung_dengan", 40, get("digabung_dengan")), ("wakil_koreksi", 40, get("wakil_koreksi")), *why], d["rows"]["konsolidasi"])
    _sheet(book, "CR terlewat", [("review_id", 16, get("review_id")), ("teks_ulasan", 50, get("ulasan")), ("kutipan", 40, get("kutipan")), ("cr", 40, get("cr")), ("aspek", 14, get("aspek")),
                                 ("ulasan_selesai", 15, lambda r: "ya" if r["ulasan_selesai"] else "belum")], d["missed"])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# ---------- gambar ----------

GREEN, YELLOW = "#24654a", "#d9a520"


def _agreement(ax, d):
    for y, (s, name) in enumerate(STAGES.items()):
        x, left = d["stages"][s], 0
        n = x["ok"] + x["no"] + x["hm"]
        for v, color in (("ok", GREEN), ("no", figures.RED), ("hm", YELLOW)):
            width = 100 * x[v] / n if n else 0
            ax.barh(y, width, left=left, height=0.55, color=color, edgecolor="white", linewidth=1.5)
            if width >= 4:
                ax.text(left + width / 2, y, f"{width:.0f}%", ha="center", va="center", color=figures.INK if v == "hm" else "white")
            left += width
        if not n:
            ax.text(1, y, "Not reviewed yet", va="center", color=figures.MUTED)
    ax.set_yticks(range(3), [f"{name} (n = {sum(d['stages'][s][v] for v in ('ok', 'no', 'hm'))} of {d['stages'][s]['total']})" for s, name in STAGES.items()])
    ax.set(xlim=(0, 100), xticks=[])
    ax.invert_yaxis()
    ax.spines[:].set_visible(False)
    for color, label in ((GREEN, "Agree"), (figures.RED, "Disagree"), (YELLOW, "Re-review")):
        ax.barh(0, 0, color=color, label=label)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.02), ncols=3, frameon=False)


def _matrix(ax, d):
    m, names = d["matrix"], ["−1", "−0.5", "0", "0.5", "1", "Not\nrated"]
    top = max(map(max, m))
    for i, row in enumerate(m):
        for j, n in enumerate(row):
            share = n / top if top else 0
            color = matplotlib.colors.to_rgba(GREEN if i == j else figures.RED, 0.15 + 0.85 * share) if n else "#f6f8f6"
            ax.add_patch(matplotlib.patches.Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor=color, edgecolor="white", linewidth=2))
            ax.text(j, i, n or "·", ha="center", va="center", color="white" if share > 0.5 else figures.INK if n else figures.MUTED)
    ax.set(xlim=(-0.5, 5.5), ylim=(5.5, -0.5), xlabel="Researcher score", ylabel="AI score", aspect="equal")
    ax.set_xticks(range(6), names)
    ax.set_yticks(range(6), names)
    ax.spines[:].set_visible(False)


def _errors(ax, d):
    items = d["errors"]
    if not items:
        ax.axis("off")
        ax.text(0.5, 0.5, "No corrections recorded yet.", ha="center", transform=ax.transAxes)
        return
    bars = ax.barh([f"{STAGES[x['stage']]}: {ERRORS[x['key']][2]}" for x in items], [x["n"] for x in items], height=0.55, color=figures.RED)
    ax.bar_label(bars, padding=5, color=figures.INK)
    ax.invert_yaxis()
    ax.set(xlim=(0, max(x["n"] for x in items) * 1.15), xticks=[])
    ax.spines["bottom"].set_visible(False)


def figure(run_id, name, kind):
    if name not in FIGURES or kind not in ("png", "svg"):
        raise runs.UserError("Gambar tidak dikenal.")
    d, product = compute(run_id), runs.get(run_id)["product"]
    draw, title, size, note = {
        "eval_persetujuan": (_agreement, "Researcher agreement with AI output at each stage", (8.6, 3.4), "n = items marked so far, of all AI outputs at that stage. Percentages include Re-review items."),
        "eval_polaritas": (_matrix, "Polarity scores: AI vs. researcher", (6.4, 6.4), "Green cells: same score. Red cells: different score. Items marked Re-review are not included."),
        "eval_kesalahan": (_errors, "Corrections by type", (8.6, 1.7 + 0.38 * max(len(d["errors"]), 1)), "One item can have more than one type of correction."),
    }[name]
    with figures._lock, matplotlib.rc_context(figures.STYLE):
        fig = Figure(figsize=size, layout="constrained")
        ax = fig.add_subplot()
        draw(ax, d)
        ax.tick_params(length=0, colors=figures.INK)
        notes = [f"{product}. {note}", "Judged by one researcher who could see the AI output; this is agreement, not accuracy."]
        fig.suptitle(title, x=0.01, ha="left", fontsize=12.5, color=figures.INK)
        fig.supxlabel(figures._wrap(notes, int(size[0] * 13.5)), x=0.01, ha="left", fontsize=7.5, color=figures.MUTED)
        FigureCanvasAgg(fig)
        out = io.BytesIO()
        fig.savefig(out, format=kind, dpi=300, facecolor="white", metadata={"Date": None} if kind == "svg" else None)
        return out.getvalue()
