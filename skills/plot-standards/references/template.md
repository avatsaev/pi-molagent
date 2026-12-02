# plot-standards: the plot script

Source: the template below; every row ran in `test_folder/plot-standards` (the template filled as grouped bars with
error bars, two lines, a scatter and the user's energy-ranking bar chart, every knob changed once) and in
`test/skills/plot-standards/check.mjs`.

## Filling it in (step 4.3)

Each `figures_standard/_templates/<plot_name>.py` starts as this template. Copy the KNOBS block verbatim, then
delete the knob groups this plot type does not use (a bar chart carries no heatmap knobs; a line plot carries no
bar-width constant), and with a group the PLOT CODE lines that read it: without the LEGEND group, the two `leg` lines
go too (else `NameError: name 'LEGEND_LOC' is not defined`). A knob the plot type needs and the template lacks (a
heatmap colormap, a bar width) goes into the KNOBS block in the same form. Only the KNOBS values and the PLOT CODE
block change between plot types.

| in the template | write |
|---|---|
| `<name>` (docstring, `savefig`) | the plot name, which is the subfolder's name |
| `<one-line what-this-shows>` | the one-line description |
| `# ... plot-specific code here (bars / lines / scatter / heatmap / etc.) ...` | the plot drawn from `d` with the KNOBS colors, widths and `LEGEND_LABELS` |
| `ax.set_xticks(...)  ; ax.set_xticklabels(...` | categorical x: the tick positions and the label column; numeric x: `ax.tick_params(axis="x", labelsize=XTICK_SIZE)` |

As written, the template stops at its tick line (`ValueError: 'locs' must be 1D with shape (N,), but your input
has shape ()`); filled in, it runs.

## The template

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
XLABEL_SIZE    = 22
XLABEL_PAD     = None                   # distance (pt) from axis. None = default. Bigger = further away.
XLABEL_X       = None                   # horizontal position in axes coords (None=default 0.5, range 0-1)
XLABEL_Y       = None                   # vertical position in axes coords (None=default, e.g. -0.15)
XTICK_SIZE     = 20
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
ERRORBAR_LW    = 2.0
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
DPI            = 300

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
if XLABEL and XLABEL_Y is not None:
    ax.xaxis.set_label_coords(XLABEL_X if XLABEL_X is not None else 0.5, XLABEL_Y)
elif XLABEL and XLABEL_X is not None:
    ax.xaxis.label.set_x(XLABEL_X)
if YLABEL and YLABEL_X is not None:
    ax.yaxis.set_label_coords(YLABEL_X, YLABEL_Y if YLABEL_Y is not None else 0.5)
elif YLABEL and YLABEL_Y is not None:
    ax.yaxis.label.set_y(YLABEL_Y)

if YMIN is not None or YMAX is not None:
    ylo, yhi = ax.get_ylim()
    ax.set_ylim(YMIN if YMIN is not None else ylo,
                YMAX if YMAX is not None else yhi)

if XMIN is not None or XMAX is not None:
    xlo, xhi = ax.get_xlim()
    ax.set_xlim(XMIN if XMIN is not None else xlo,
                XMAX if XMAX is not None else xhi)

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

Check: the template imports only `os`, `numpy`, `pandas`, `matplotlib`; it reads `data.csv` from its own folder
and nothing else; it contains no `import` of a sibling module and no absolute data path. On a fail, rewrite the
template: a subfolder that cannot run after being copied to another machine violates the contract.

## Fonts and labels

| item | behaviour |
|---|---|
| `FONT_FAMILY` | Arial, else Helvetica, else DejaVu Sans: on a machine without Arial and Helvetica the PNG uses DejaVu Sans Bold, with no warning |
| `XLABEL_X`, `XLABEL_Y`, `YLABEL_X`, `YLABEL_Y` | axes coordinates; one left `None` keeps matplotlib's default for it (`XLABEL_X` alone moves the x label along the axis at its usual distance below the tick labels) |
| a plot without labelled artists and with the legend lines | `UserWarning: No artists with labels found to put in legend.` and no legend: delete the LEGEND group and the `leg` lines |

## Symptoms

| symptom | cause | action |
|---|---|---|
| PNG unchanged after editing the script | edited the copy in `_templates/` instead of the subfolder, or the script errored before `savefig` | rerun `<python> <name>.py` inside the subfolder and read the traceback |
| tweak disappears after a full rebuild | tweak was made in the subfolder only | copy the script back to `_templates/<name>.py` (step 6) |
| font renders non-bold for χ / Δ / subscripts | `mathtext.default` not `"bf"` | restore the full rcParams block of the template |
| labels clipped at the figure edge | `PLOT_MARGIN` too small or long rotated tick labels | raise `PLOT_MARGIN`; keep `bbox_inches="tight"` |
| legend sits on top of the data | default `LEGEND_LOC` collides | `LEGEND_LOC="best"` → raise `YMAX` → separate legend PNG (> 10 entries only, `references/figure_rules.md`) |
