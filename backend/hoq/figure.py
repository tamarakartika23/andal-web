"""Gambar House of Quality untuk diunduh, berlabel bahasa Inggris. Semua angka dibaca dari hasil modul, tidak dihitung ulang."""
import io
import textwrap

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Polygon, Rectangle

from ..figures import INK, LINE, MUTED, RED, STYLE, _lock, _wrap

GREEN = "#24654a"
CELL = {"9": "#9fd3b6", "3": "#cfe8d8", "1": "#eaf4ec", "0": "#f3f5f3", "N/A": "#fff4d9"}
ROOF = {"synergy": ("#e0efe4", "S", GREEN), "trade_off": ("#fae3dd", "T", RED)}
W, H, HEAD, LEFT, WEIGHT, FOOT = 1.35, 0.62, 1.25, 3.3, 0.8, 0.42      # inci


def _lines(text, width, most):
    out = textwrap.wrap(text, width) or [""]
    return "\n".join(out[:most]) + ("…" if len(out) > most else "")


def draw(x):
    """x = isi web.house(): cr, ec, cells, directions, pairs (None bila atap belum dijalankan), priority."""
    crs, ecs, n = x["cr"], x["ec"], len(x["ec"])
    arrow = {d["ec_id"]: d["direction"] for d in x["directions"]}
    peak = 0.42 * n if x["pairs"] else 0
    width, height = LEFT + WEIGHT + W * n, peak + HEAD + H * len(crs) + 4 * FOOT
    fig = Figure(figsize=(max(width + 0.3, 7.5), height + 1.9))
    fw, fh = fig.get_size_inches()
    ax = fig.add_axes([0.15 / fw, 1.3 / fh, width / fw, height / fh])
    ax.set(xlim=(0, width), ylim=(height, 0))
    ax.axis("off")
    text = lambda a, b, s, **k: ax.text(a, b, s, **({"ha": "center", "va": "center", "fontsize": 8.5} | k))
    left = lambda j: LEFT + WEIGHT + W * j
    place = {e["ec_id"]: j for j, e in enumerate(ecs)}
    for p in x["pairs"] or []:
        i, j = sorted((place[p["ec_a"]], place[p["ec_b"]]))
        cx, cy = (left(i) + left(j) + W) / 2, peak - 0.42 * (j - i)
        color, mark, ink = ROOF.get(p["design_interaction"], ("#f3f5f3", "", MUTED))
        ax.add_patch(Polygon([(cx - W / 2, cy), (cx, cy - 0.42), (cx + W / 2, cy), (cx, cy + 0.42)], closed=True, fc=color, ec=LINE, lw=0.8))
        text(cx, cy - (0.07 if mark else 0), p["technical_correlation"].replace("-", "−"), color=ink, fontsize=11, weight="bold")
        if mark:
            text(cx, cy + 0.17, mark, color=ink, fontsize=7.5, weight="bold")
    text(0.05, peak + HEAD - 0.2, "Customer requirement", ha="left", weight="bold")
    text(LEFT + WEIGHT / 2, peak + HEAD - 0.2, "Opp.", weight="bold")
    for j, e in enumerate(ecs):
        c = left(j) + W / 2
        text(c, peak + 0.18, f"{e['ec_id']}  {arrow.get(e['ec_id'], '?')}", weight="bold", color=GREEN)
        text(c, peak + 0.64, _lines(e["ec_name"], 18, 4), fontsize=7.5)
        text(c, peak + HEAD - 0.12, _lines(e["unit"], 20, 1), fontsize=7, color=MUTED)
    cell = {(c["cr_id"], c["ec_id"]): c for c in x["cells"]}
    for i, c in enumerate(crs):
        y = peak + HEAD + H * i
        ax.plot([0, width], [y, y], color=LINE, lw=0.8)
        text(0.05, y + H / 2, _lines(f"{c['cr_id']}  {c['cr_label']}", 42, 3), ha="left", fontsize=8)
        text(LEFT + WEIGHT / 2, y + H / 2, f"{c['opportunity_score']:.2f}")
        for j, e in enumerate(ecs):
            v = cell[c["cr_id"], e["ec_id"]]
            ax.add_patch(Rectangle((left(j) + 0.04, y + 0.05), W - 0.08, H - 0.1, fc=CELL[v["score"]], ec="none"))
            text(left(j) + W / 2, y + H / 2, "0*" if v.get("zero") == "proposed" else v["score"], fontsize=10.5, weight="bold", color=INK if v["score"] != "N/A" else "#6b4b00")
            if v["score"] in ("9", "3", "1") and v["outcome_type"] == "proksi":
                text(left(j) + W - 0.16, y + 0.17, "P", fontsize=6.5, color=MUTED)
            if "human" in v or v.get("zero") == "confirmed":
                text(left(j) + 0.16, y + 0.17, "H", fontsize=6.5, color=RED, weight="bold")
    rows = {r["ec_id"]: r for r in x["priority"]["rows"]}
    percent = lambda v, d=0: "–" if v is None else f"{100 * v:.{d}f}%"
    show = (("Technical priority", lambda r: "–" if r["absolute"] is None else f"{r['absolute']:.2f}" if r["rankable"] else f"({r['absolute']:.2f})"), ("Relative priority", lambda r: percent(r["relative"], 1)),
            ("Rank", lambda r: str(r["rank"] or "–")), ("Opportunity-weighted coverage", lambda r: percent(r["coverage"])))
    for k, (name, value) in enumerate(show):
        y = peak + HEAD + H * len(crs) + FOOT * k
        ax.plot([0, width], [y, y], color=LINE, lw=0.8)
        text(0.05, y + FOOT / 2, name, ha="left", weight="bold")
        for j, e in enumerate(ecs):
            text(left(j) + W / 2, y + FOOT / 2, value(rows[e["ec_id"]]), color=GREEN if k < 3 else MUTED, weight="bold" if k < 3 else "normal")
    notes = [f"{x['analysis']['product_name']}. CR source: ANDAL run {x['analysis']['source']['module_run_id']}. Relationship 9 strong, 3 moderate, 1 weak, 0 none, N/A no evidence; P = proxy evidence" + ("; H = set or corrected by a human reviewer." if any("human" in c or c.get("zero") == "confirmed" for c in x["cells"]) else ".") + (f" 0* = no plausible mechanism found by the LLM, not yet reviewed; ranking is provisional ({x['unreviewed_zero']} cells)." if x["unreviewed_zero"] else ""),
             "Direction: ↑ increase, ↓ decrease, ◇ optimum, ? unknown. " + ("Roof: + positive, − negative, 0 none, ? unknown; S = synergy, T = trade-off." if x["pairs"] else "Roof not assessed."),
             "ECs with any N/A are not ranked; the value in parentheses sums only the known cells. Exploratory result from LLM output; not validated by experts."]
    fig.suptitle("House of Quality", x=0.15 / fw, ha="left", fontsize=12.5, color=INK, y=1 - 0.12 / fh, va="top")
    fig.text(0.15 / fw, 0.1 / fh, _wrap(notes, int(fw * 14.5)), ha="left", va="bottom", fontsize=7.5, color=MUTED)
    return fig


def render(x, kind):
    with _lock, matplotlib.rc_context(STYLE):
        fig = draw(x)
        FigureCanvasAgg(fig)
        out = io.BytesIO()
        fig.savefig(out, format=kind, dpi=300, facecolor="white", metadata={"Date": None} if kind == "svg" else None)
        return out.getvalue()
