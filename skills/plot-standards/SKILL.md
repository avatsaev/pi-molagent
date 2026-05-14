---
name: plot-standards
description: THE canonical plotting pipeline — use this for every plotting task in every project. Each project gets a `figures_standard/` directory with one subfolder per plot; each subfolder is fully self-contained (single Python script + data CSV + info.txt + PNG) and portable to any machine with numpy/pandas/matplotlib. All plot knobs (title text + size, axis labels + sizes, tick sizes, tick intervals, y/x min/max, colors, line widths, fonts, margin) live in one commented block at the top of the script. The pattern is project-agnostic; per-project data-slicing lives in a `rebuild_all.py` orchestrator at the project root.
---

# Plot standards — universal pipeline

**This is THE canonical way to produce plots. Every new project follows this
pattern — no exceptions unless the user explicitly asks for something else.**

This skill defines a project-agnostic plotting pattern. The same structure
works for any dataset, any domain. The only project-specific file is
`rebuild_all.py` at the project root — it knows where the raw data lives and
how to slice it. Everything downstream is standardized.

## The contract

For every project that needs figures, create a directory (by convention
`figures_standard/`) with this structure:

```
figures_standard/
├── rebuild_all.py              # project-specific: raw data → per-plot data.csv
├── rebuild_ml.py  (optional)   # if sklearn/scipy needed; runs via SLURM
├── rebuild_ml.sh  (optional)   # SLURM wrapper
├── README.md                   # auto-generated index
├── tune_and_preview.ipynb      # real-time preview in Jupyter
├── _templates/                 # universal plot-script templates (one per plot-type)
├── all_plots/                  # gallery — COPIES of every rendered PNG
└── <plot_name>/                # ONE SUBFOLDER PER PLOT
    ├── <plot_name>.py          # self-contained script with all knobs at top
    ├── data.csv                # the slim data slice this plot consumes
    ├── <plot_name>.png         # rendered output
    └── info.txt                # plain-text: project context, data source path, description
```

**Invariants**:

- Each subfolder is self-contained. Copy it anywhere with numpy + pandas +
  matplotlib → `python <plot_name>.py` → PNG. No shared modules, no imports
  from siblings.
- Each script has ALL its knobs in one commented block at the top. No
  `plot_style.py` to copy around. No shared constants.
- Only knobs relevant to this plot appear in the script. A bar chart doesn't
  have heatmap knobs. A line plot doesn't have bar-width constants.
- `rebuild_all.py` does the project-specific data slicing once and writes a
  slim `data.csv` into each subfolder. The plot script reads `data.csv`,
  nothing else.

## Per-plot script template (the universal pattern)

Every plot script follows this shape. Only the KNOBS block and the PLOT CODE
block change per plot type (bar/line/scatter/heatmap/etc).

```python
"""
Figure: <name>
Description: <one-line what-this-shows>
Reads data.csv in same folder, writes <name>.png.
Standalone — requires numpy, pandas, matplotlib only.
"""
import os
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator

# ═══════════════════════════════════════════════════════════════════════════
#  KNOBS — every tweakable parameter in one place.
#  Edit these values, save, rerun the script. Plot updates in ~1 s.
# ═══════════════════════════════════════════════════════════════════════════

# ── TITLE ───────────────────────────────────────────────────────────
TITLE          = "Your title here"      # appears at top of the figure
TITLE_SIZE     = 24                     # font size (pt)
TITLE_WEIGHT   = "bold"                 # "normal" or "bold"

# ── X AXIS ──────────────────────────────────────────────────────────
XLABEL         = ""                     # axis-title text ("" = none)
XLABEL_SIZE    = 22                     # xlabel font size
XLABEL_PAD     = None                   # distance (pt) from axis. None = default. Bigger = further away.
XLABEL_X       = None                   # horizontal position in axes coords (None=default 0.5, range 0-1)
XLABEL_Y       = None                   # vertical position in axes coords (None=default, e.g. -0.15)
XTICK_SIZE     = 20                     # size of tick labels along x
XMIN, XMAX     = None, None             # None = auto; or set number
X_ROTATION     = 55                     # degrees, rotate tick labels
X_HALIGN       = "right"                # horizontal alignment after rotation
XTICK_INTERVAL = None                   # None = auto; or fixed spacing (e.g. 0.5)

# ── Y AXIS ──────────────────────────────────────────────────────────
YLABEL         = "Your y-axis label"
YLABEL_SIZE    = 25
YLABEL_PAD     = None                   # distance (pt) from axis. None = default.
YLABEL_X       = None                   # horizontal position in axes coords (None=default, e.g. -0.10)
YLABEL_Y       = None                   # vertical position in axes coords (None=default 0.5, range 0-1)
YTICK_SIZE     = 22
YMIN, YMAX     = None, None             # None = auto; else hardcode values
YTICK_INTERVAL = None                   # None = auto; or fixed spacing (e.g. 20)

# ── COLORS ──────────────────────────────────────────────────────────
COLOR_1        = "#4e79a7"              # main color (blue)
COLOR_2        = "#e15759"              # secondary color (red)
EDGE_COLOR     = "none"                 # bar/wedge border

# ── LEGEND ──────────────────────────────────────────────────────────
LEGEND_LABELS  = ["Series A", "Series B"]
LEGEND_SIZE    = 20
LEGEND_WEIGHT  = "bold"
LEGEND_LOC     = "upper right"          # "upper right" / "upper left" / "best"
LEGEND_FRAME   = False

# ── ERROR BARS ──────────────────────────────────────────────────────
ERRORBAR_LW    = 2.0                    # error-bar line thickness
ERRORBAR_CAP   = 3                      # cap size (pt)
ERRORBAR_COLOR = "black"

# ── FRAME (spines + ticks) ──────────────────────────────────────────
SPINE_WIDTH    = 2.0                    # thickness of the 4 frame lines
TICK_WIDTH     = 2.0
TICK_LENGTH    = 5

# ── FIGURE CANVAS & MARGIN ──────────────────────────────────────────
FIG_WIDTH      = 11                     # canvas width in inches
FIG_HEIGHT     = 6                      # canvas height in inches
PLOT_MARGIN    = 0.4                    # whitespace around the plot (inches)
                                        # BIGGER = more background padding
                                        # WITHOUT scaling the plot itself
DPI            = 300                    # resolution of the saved PNG

# ── FONTS ───────────────────────────────────────────────────────────
FONT_FAMILY    = "Arial"                # falls back if not installed
FONT_WEIGHT    = "bold"                 # default for ALL text in plot

# ═══════════════════════════════════════════════════════════════════════════
#  PLOT CODE — edit only if you want to change chart structure.
#  For normal tweaking (sizes/colors/limits/etc) stay in KNOBS above.
# ═══════════════════════════════════════════════════════════════════════════

HERE = os.path.dirname(os.path.abspath(__file__))
d = pd.read_csv(os.path.join(HERE, "data.csv"))

plt.rcParams.update({
    "font.family":       "sans-serif",
    "font.sans-serif":   [FONT_FAMILY, "Helvetica", "DejaVu Sans"],
    "font.weight":       FONT_WEIGHT,
    "axes.labelweight":  FONT_WEIGHT,
    "axes.titleweight":  TITLE_WEIGHT,
    "mathtext.default":  "bf",
    "mathtext.fontset":  "stixsans",
    "axes.linewidth":    SPINE_WIDTH,
    "xtick.major.width": TICK_WIDTH,
    "ytick.major.width": TICK_WIDTH,
    "xtick.major.size":  TICK_LENGTH,
    "ytick.major.size":  TICK_LENGTH,
    "axes.grid":         False,
})

fig, ax = plt.subplots(figsize=(FIG_WIDTH, FIG_HEIGHT))

# ... plot-specific code here (bars / lines / scatter / heatmap / etc.) ...

ax.set_xticks(...)  ; ax.set_xticklabels(..., rotation=X_ROTATION, ha=X_HALIGN,
                                        fontsize=XTICK_SIZE)
ax.tick_params(axis="y", labelsize=YTICK_SIZE)
if XLABEL: ax.set_xlabel(XLABEL, fontsize=XLABEL_SIZE, labelpad=XLABEL_PAD)
if YLABEL: ax.set_ylabel(YLABEL, fontsize=YLABEL_SIZE, labelpad=YLABEL_PAD)
if TITLE:  ax.set_title(TITLE,  fontsize=TITLE_SIZE)

# Optional fine-grained label position (0-1 in axes coords)
if XLABEL and (XLABEL_X is not None or XLABEL_Y is not None):
    cx, cy = ax.xaxis.label.get_position()
    ax.xaxis.set_label_coords(XLABEL_X if XLABEL_X is not None else cx,
                              XLABEL_Y if XLABEL_Y is not None else cy)
if YLABEL and (YLABEL_X is not None or YLABEL_Y is not None):
    cx, cy = ax.yaxis.label.get_position()
    ax.yaxis.set_label_coords(YLABEL_X if YLABEL_X is not None else cx,
                              YLABEL_Y if YLABEL_Y is not None else cy)

if YMIN is not None or YMAX is not None:
    ylo, yhi = ax.get_ylim()
    ax.set_ylim(YMIN if YMIN is not None else ylo,
                YMAX if YMAX is not None else yhi)

# Optional tick-spacing override
if YTICK_INTERVAL is not None:
    ax.yaxis.set_major_locator(MultipleLocator(YTICK_INTERVAL))
if XTICK_INTERVAL is not None:
    ax.xaxis.set_major_locator(MultipleLocator(XTICK_INTERVAL))

leg = ax.legend(loc=LEGEND_LOC, fontsize=LEGEND_SIZE, frameon=LEGEND_FRAME)
for t in leg.get_texts(): t.set_fontweight(LEGEND_WEIGHT)

fig.tight_layout()
fig.savefig(os.path.join(HERE, "<name>.png"),
            dpi=DPI, bbox_inches="tight", pad_inches=PLOT_MARGIN)
plt.close(fig)
```

## info.txt contract

Every subfolder carries a plain-text provenance note:

```
Plot: <name>
Project: <project name>
Description: <1-2 sentences what this plot shows>
Data source: <full path(s) to raw CSV / data files the slice came from>
Built by: <generator script path> at <timestamp>
Author: <user>
```

This survives any copy-paste move. Future-you (or a collaborator) knows
immediately what the plot is, where the data came from, and which project
it belongs to.

## Rules for new projects

When starting any new plotting project:

1. Create `figures_standard/` directory at the project root.
2. Write `rebuild_all.py` with:
   - Project-specific data loading (big source CSVs)
   - Any project-specific label/color dicts (inline, at top)
   - One `build_<name>()` function per figure doing data slicing →
     `data.csv` + `info.txt` + run standalone script
   - `ALL_FIGS`/`BUILDERS` registry and argparse CLI
3. For each figure, drop a template script into `_templates/<name>.py`
   (copy the universal template, fill the KNOBS block, add plot-specific
   code in the PLOT CODE block).
4. Run `python rebuild_all.py` → bootstraps every subfolder + all_plots/
   gallery + README.md.

## Workflow rules

### "Tweak a single plot" (user self-service, no Claude needed)
1. Open the subfolder's script in any editor.
2. Change values in the KNOBS block at top (fonts, colors, limits, margin,
   etc.).
3. Save, rerun: `python <name>.py`.
4. PNG refreshes.

### "Real-time preview in Jupyter"
Open `tune_and_preview.ipynb`. Set `FIGURE = '<name>'`, run the preview cell;
it reruns the script and displays the PNG inline.

### "Rebuild everything after data changes"
`python rebuild_all.py` regenerates all non-ML figures from current CSVs.
ML-heavy figures: `sbatch rebuild_ml.sh` (HPC) or skip if not applicable.

### "Add a new plot"
User asks me to add a plot. I:
1. Add a `build_<name>()` function to `rebuild_all.py`
2. Drop a template into `_templates/<name>.py`
3. Register in `BUILDERS` + `DESCRIPTIONS`
4. Run `python rebuild_all.py <name>`

## Renaming a label (gotcha)

When the user asks to rename category labels (e.g., polymer short names
`POLY_SHORT` / `CANONICAL_ORDER` / `POLY_COLORS`), you MUST also grep
`rebuild_all.py` for all hardcoded references to the OLD labels inside
pair dicts, list comprehensions, `df[df['poly']=='X']` filters, etc. Renaming
in the lookup dict but leaving old names in the orchestrator produces EMPTY
`data.csv` files and blank plots — the filter matches nothing.

After renaming, search for every old value:
```bash
grep -n "OLD_NAME" rebuild_all.py _templates/*.py
```
Replace all hits, then rebuild. Verify `data.csv` is non-empty for each
renamed category.

## Defaults (conventions — can override per plot)

Unless the user specifies otherwise:

- Font: Arial sans-serif, **bold everywhere** (`font.weight: 'bold'` +
  `mathtext.default: 'bf'` so χ, Δ, etc. also render bold).
- Font sizes: title 24, axis label 25, xtick 20, ytick 22, legend 20.
- 4-sided frame (spines top/right/bottom/left), linewidth 2.0.
- No grid, no background tint, no panel labels (a), (b), (c), no decorative
  rims / highlights / annotations / trend lines unless explicitly requested.
- One plot per PNG (no multi-subplot composites). Split multi-panel into N
  separate PNG files.
- PNG output only (300 DPI). No PDF unless user asks.
- Every series with sample-size > 1 shows standard deviation as error bars;
  linewidth 2.0, cap 3 pt.
- Legend inline via `loc='upper right'`; fall back to `'best'` or expand
  y-axis for headroom if it collides with data. Last resort only (e.g., a
  13-entry legend that won't fit anywhere): build a tiny separate PNG with
  matplotlib's standalone-legend pattern (`fig_leg = plt.figure(...);
  ax_leg.axis('off'); ax_leg.legend(handles=...)`) — keep that legend file
  next to the figure subfolder.
- Numeric values only live INSIDE heatmap cells / stacked-bar segments (they
  ARE the data). No `ax.text(x, y, f"{v:.2f}")` annotations above bars.
- Tick spacing defaults to matplotlib auto; set `YTICK_INTERVAL` /
  `XTICK_INTERVAL` to fixed numbers when you need specific increments.
- Axis-label position defaults to matplotlib auto; tweak via `XLABEL_PAD` /
  `YLABEL_PAD` (distance from axis, in points) for the common case, or
  `XLABEL_X` / `XLABEL_Y` / `YLABEL_X` / `YLABEL_Y` (axes coords, 0–1) for
  full position control.
- `PLOT_MARGIN` controls whitespace around the plot WITHOUT scaling the plot
  itself. Increase it for more background padding.
- Audience-friendly names in labels — avoid internal codenames (cat5_01,
  lzd4, etc.) in any paper/slide figure.

These defaults are baked into the universal template above. Tweak in each
plot script's KNOBS block if a figure needs a variant.

## Cross-references

Related memories in this user's store (not part of the skill itself, but
reinforce behavior):

- `feedback_plot_quality.md` — no overlapping elements, ever
- `feedback_no_decorations_on_plots.md` — plot only requested data
- `feedback_no_images_in_chat.md` — never Read PNGs to "verify" styling
- `feedback_trust_own_code.md` — verify settings by reading code
- `feedback_find_original_before_dismissing.md` — check source scripts before
  claiming data is unavailable
- `feedback_minimum_viable_comparison.md` — swap rcParams on an existing
  script; don't rebuild the pipeline to "compare styles"
- `feedback_audience_friendly_names.md` — no internal codenames in
  deliverables
- `feedback_comparison_plots_identical.md` — pair plots share sort rule,
  y-range, colors, legend, figure size
