"""Chart style, sizing and saving shared by every analysis."""
import os
import math
import logging
import warnings
from contextvars import ContextVar

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from agents.report_style import safe_filename_component

warnings.filterwarnings("ignore")
# Category bar charts intentionally pass numeric-looking strings (years, codes)
# as discrete labels; matplotlib.category logs an INFO line each time. Mute it
# here too so standalone/CLI pipeline runs aren't noisy either.
logging.getLogger("matplotlib.category").setLevel(logging.WARNING)

plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.edgecolor": "#8a93b2",
                     "axes.labelcolor": "#1a2142", "xtick.color": "#4a5273", "ytick.color": "#4a5273",
                     "text.color": "#1a2142"})

CHARTS_DIR = "outputs/charts"
os.makedirs(CHARTS_DIR, exist_ok=True)

# Per-run chart isolation. When the pipeline runs with a run_id (API jobs),
# PNGs land in outputs/charts/<run_id>/ so concurrent jobs can never clobber
# each other's files. The ContextVar keeps this thread-safe without threading
# a parameter through every plotting helper; plain `python pipeline.py` runs
# keep the legacy shared-directory behavior (empty subdir).
_RUN_SUBDIR = ContextVar("agent4_run_subdir", default="")


def _run_charts_dir() -> str:
    sub = _RUN_SUBDIR.get()
    path = os.path.join(CHARTS_DIR, sub) if sub else CHARTS_DIR
    os.makedirs(path, exist_ok=True)
    return path


def _clear_chart_dir():
    target = _run_charts_dir()
    for filename in os.listdir(target):
        if not filename.lower().endswith(".png"):
            continue
        path = os.path.join(target, filename)
        if os.path.isfile(path):
            os.remove(path)

# ── palette ───────────────────────────────────────────────────────────────────
COLORS = {
    "primary":   "#3A52C4",   # carbon-copy blue, the report's bar colour
    "secondary": "#1A2142",
    "accent":    "#C2356B",
    "warning":   "#A88400",
    "purple":    "#2B8FB0",
    "bars":      ["#3A52C4", "#C2356B", "#A88400", "#2B8FB0", "#1A2142",
    "#8F5AA8", "#3F7D58", "#8A93B2", "#7A2E4D", "#5F7FE0"],
}

# Hard cap on chart output dimensions, enforced once at the single save
# chokepoint below - applies to EVERY chart family regardless of how many
# x-axis categories/time periods drove its figsize, so no per-chart-type cap
# logic is needed for the dimension guarantee itself.
CHART_SAVE_DPI = 150
MAX_CHART_DIM_PX = 1600
MAX_CHART_DIM_INCHES = MAX_CHART_DIM_PX / CHART_SAVE_DPI
# Beyond this many x-axis ticks, labels overlap into illegible mush - thin them
# to an evenly-spaced readable subset instead of drawing all of them. Kept low
# because the report renders these PNGs scaled down to ~700px wide, where even
# ~20 horizontal date labels ("2010-Q1" ...) collide.
MAX_XTICK_LABELS = 18
# Above this many ticks (but at/below the thinning cap) we still can't fit them
# horizontally at display size - rotate them so they stay readable.
ROTATE_XTICK_LABELS_ABOVE = 8
# Beyond this many time-series periods (months/quarters), a bar-per-period
# chart is illegible even after tick thinning - roll the chart up to a
# coarser grain (e.g. monthly -> yearly) instead.
MAX_TIME_SERIES_CHART_POINTS = 40


def _cap_chart_dimensions(fig):
    """Clamp a figure's physical size so the saved PNG never exceeds
    MAX_CHART_DIM_PX per side, independent of how densely-populated the data
    behind it is (500 months, 1000 categories, etc.)."""
    width, height = fig.get_size_inches()
    capped_width = min(width, MAX_CHART_DIM_INCHES)
    capped_height = min(height, MAX_CHART_DIM_INCHES)
    if (capped_width, capped_height) != (width, height):
        fig.set_size_inches(capped_width, capped_height)


def _thin_axis_tick_labels(ax, max_labels=MAX_XTICK_LABELS):
    """Keep at most `max_labels` evenly-spaced x-axis labels visible (and
    rotate them for legibility) instead of drawing one per category/period -
    a single generic pass applied to every axis in every chart, so any chart
    type with a dense category/time axis degrades gracefully."""
    labels = ax.get_xticklabels()
    n = len(labels)
    if n <= ROTATE_XTICK_LABELS_ABOVE:
        return
    step = math.ceil(n / max_labels) if n > max_labels else 1
    for i, label in enumerate(labels):
        label.set_visible(i % step == 0)
    for label in ax.get_xticklabels():
        if label.get_visible():
            label.set_rotation(45)
            label.set_ha("right")
            label.set_fontsize(8)


def _save(fig, name):
    safe_name = safe_filename_component(name)
    path = os.path.join(_run_charts_dir(), f"{safe_name}.png")
    if os.path.exists(path):
        os.remove(path)
    for ax in fig.get_axes():
        _thin_axis_tick_labels(ax)
    _cap_chart_dimensions(fig)
    # `bbox_inches="tight"` pads the saved extent beyond fig.get_size_inches()
    # (rotated labels/legends spill outside the axes, plus savefig's own
    # default pad_inches) - measure the real tight-bbox extent, add that same
    # pad, and pick a dpi (with a small safety margin for rounding) that keeps
    # the FINAL saved pixel dimensions within the cap.
    pad_inches = 0.1
    fig.canvas.draw()
    try:
        bbox = fig.get_tightbbox(fig.canvas.get_renderer())
        extent_inches = max(bbox.width, bbox.height, 1e-6) + 2 * pad_inches
    except Exception:
        width, height = fig.get_size_inches()
        extent_inches = max(width, height, 1e-6) + 2 * pad_inches
    safe_max_px = MAX_CHART_DIM_PX - 10  # margin for sub-pixel rounding in the renderer
    dpi = min(CHART_SAVE_DPI, safe_max_px / extent_inches)
    fig.savefig(path, dpi=dpi, bbox_inches="tight", pad_inches=pad_inches, facecolor="white")
    plt.close(fig)
    return path
