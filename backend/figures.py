"""Gambar hasil untuk diunduh, berlabel bahasa Inggris. Titik dan garis batas dibaca dari hasil perhitungan, tidak dihitung ulang."""
import io
import textwrap
import threading
from collections import defaultdict

import matplotlib
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patheffects import withStroke

INK, MUTED, LINE, GREY, RED, PINK = "#1b2a24", "#5d6d66", "#dde4df", "#8c9692", "#b5493d", "#f9e6e1"
STYLE = {"font.family": "DejaVu Sans", "font.size": 9, "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "axes.edgecolor": LINE,
         "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True, "grid.color": LINE, "grid.linewidth": 0.6, "svg.hashsalt": "andal"}
NAMES = {"gabungan": "combined_opportunity_ipa_kano", "opportunity": "opportunity_map", "ipa_kano": "ipa_kano_map", "alur": "cr_at_each_stage"}
_lock = threading.Lock()      # rcParams matplotlib berlaku untuk seluruh proses


def _wrap(lines, width=118):
    return "\n".join(textwrap.fill(x, width, subsequent_indent="   ") for x in lines)


HALO = [withStroke(linewidth=3, foreground="white")]      # nama wilayah tetap terbaca di atas garis


def _two(x):
    """Dua desimal, 0.125 menjadi 0.13 seperti di layar."""
    return f"{x + 1e-9:.2f}"


def _finish(fig, title, notes):
    fig.suptitle(title, x=0.01, ha="left", fontsize=12.5, color=INK)
    fig.supxlabel(_wrap(notes), x=0.01, ha="left", fontsize=7.5, color=MUTED)


def _map(results, product, kind):
    rows = [r for r in results["rows"] if r["importance"] is not None and r["satisfaction"] is not None]
    rep = results["report"]
    chosen = [r for r in rows if r["selected"]]
    fig = Figure(figsize=(8.6, 6.6 + 0.16 * len(chosen)), layout="constrained")
    ax = fig.add_subplot()
    if not rows:
        ax.axis("off")
        ax.text(0.5, 0.5, "Importance or satisfaction cannot be computed for this run.", ha="center")
    else:
        ax.set(xlim=(-0.04, 1.05), ylim=(-0.05, 1.07), xlabel="Importance (I)", ylabel="Satisfaction (S)")      # orientasi sama dengan peta riset
        ax.grid()
        combined = kind == "gabungan"
        if combined or kind == "opportunity":
            a, b = rep["batas_a_wilayah_jeong"], rep["batas_b_wilayah_jeong"]
            ax.fill([a, 1, 1], [0, 0, 1], color=PINK, zorder=0, lw=0)
            ax.plot([a, 1], [0, 1], color=RED, lw=1, ls="--")
            ax.plot([0, 1], [b, 1], color=MUTED, lw=1, ls="--")
            ax.text(0.985, 0.03, "Underserved", color=RED, weight="bold", ha="right")
            ax.text(0.03, 0.965, "Overserved", color=MUTED, weight="bold", va="top", path_effects=HALO)
            ax.text(0.03, b / 2, "Appropriately served", color=MUTED, weight="bold", va="center", path_effects=HALO)
        if combined or kind == "ipa_kano":
            line = {"color": "#257de0" if combined else MUTED, "lw": 1, "ls": ":" if combined else "--"}
            ax.axvline(rep["garis_importance_ipa_kano"], **line)
            ax.axhline(rep["garis_satisfaction_ipa_kano"], **line)
            for x, y, name in ((0.985, -0.04, "One-dimensional"), (0.985, 1.055, "Must-be"), (0.03, -0.04, "Indifferent"), (0.03, 1.055, "Attractive")):
                ax.text(x, y, name, color="#257de0" if combined else MUTED, weight="bold", path_effects=HALO, ha="left" if x < 0.5 else "right", va="top" if y > 0.5 else "bottom")
        groups = defaultdict(list)
        for r in rows:
            groups[round(r["satisfaction"], 4), round(r["importance"], 4)].append(r)
        for (s, i), g in groups.items():
            picked = [r["id"] for r in g if r["selected"]]
            ax.scatter([i], [s], s=210 if len(g) > 1 else 60, color=RED if picked else GREY, edgecolors="white", linewidths=1.2, zorder=3, clip_on=False)
            if len(g) > 1:
                ax.text(i, s, str(len(g)), color="white", fontsize=7.5, weight="bold", ha="center", va="center_baseline", zorder=4)
            if picked:
                ax.annotate(", ".join(picked), (i, s), xytext=(-8 if i > 0.8 else 8, 7), textcoords="offset points", ha="right" if i > 0.8 else "left", color=RED, fontsize=8.5, weight="bold")
        for color, label in ((RED, "Underserved / HoQ candidate"), (GREY, "Other CR")):
            ax.scatter([], [], s=45, color=color, label=label)
        fig.legend(loc="outside upper right", frameon=False, fontsize=8, ncols=2)
    missing = [r for r in results["rows"] if r not in rows]
    notes = [f"{product}. {len(rows)} Master CRs; a number inside a point is the count of CRs at the same position."]
    notes += [f"{r['id']}: {r['cr']} (I = {_two(r['importance'])}, S = {_two(r['satisfaction'])}, {r['reviews']} review{'s' if r['reviews'] != 1 else ''})" for r in chosen]
    if missing:
        notes.append("Not plotted, score undefined: " + "; ".join(f"{r['id']} {r['cr']}" for r in missing[:6]) + (f"; and {len(missing) - 6} more" if len(missing) > 6 else ""))
    if kind == "gabungan":
        notes.append("Shading and dashed lines: opportunity regions. Blue dotted lines: IPA–Kano quadrants.")
    notes.append("Exploratory result from LLM output; not validated by humans.")
    _finish(fig, "CR priority map: " + {"opportunity": "opportunity regions", "ipa_kano": "IPA–Kano quadrants", "gabungan": "opportunity regions and IPA–Kano quadrants"}[kind], notes)
    return fig


def _flow(counts, product):
    """counts = [(nama tahap, jumlah, keterangan)]."""
    fig = Figure(figsize=(8.6, 0.55 * len(counts) + 1.7), layout="constrained")
    ax = fig.add_subplot()
    bars = ax.barh([c[0] for c in counts], [c[1] for c in counts], height=0.55, color="#24654a")
    ax.bar_label(bars, labels=[f"{n:,} {unit}" for _, n, unit in counts], padding=5, color=INK)
    ax.invert_yaxis()
    ax.set_xlim(0, max(max(c[1] for c in counts), 1) * 1.35)
    ax.set_xlabel("Number of customer requirements")
    ax.grid(axis="x")
    ax.tick_params(axis="y", colors=INK, length=0)
    _finish(fig, "Customer requirements at each stage", [f"{product}. Exploratory result from LLM output; not validated by humans."])
    return fig


def render(name, kind, results, counts, product):
    """Isi file PNG (300 dpi) atau SVG."""
    with _lock, matplotlib.rc_context(STYLE):
        fig = _flow(counts, product) if name == "alur" else _map(results, product, name)
        FigureCanvasAgg(fig)
        out = io.BytesIO()
        fig.savefig(out, format=kind, dpi=300, facecolor="white", metadata={"Date": None} if kind == "svg" else None)
        return out.getvalue()
