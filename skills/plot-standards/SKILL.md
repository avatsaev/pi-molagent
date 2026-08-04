---
name: plot-standards
description: THE canonical plotting procedure — use it for every plot, figure, chart, graph or dashboard image in every project, and for every request to tweak, restyle, rebuild, or add one. Triggers on "plot", "make a figure", "chart", "graph", "publication figure", "matplotlib", "change the font size / colors / axis range on that plot", "rebuild the figures", "add a plot", "regenerate the figures after the data changed", "rename the labels on the plot". Builds a `figures_standard/` directory with one self-contained subfolder per plot (one Python script with every knob at the top + data.csv + info.txt + PNG), portable to any machine with numpy + pandas + matplotlib. Do NOT use it to compute the underlying data — only to slice already-computed tabular output and render it.
---

# plot-standards

Produces `figures_standard/<plot_name>/<plot_name>.png` at 300 DPI, plus the
self-contained `<plot_name>.py`, `data.csv` and `info.txt` that regenerate it,
and a `figures_standard/all_plots/` gallery of every PNG.

## When to use

- Use whenever the user asks for ANY plot, figure, chart or graph, or asks to
  change one that already exists. There is no exception unless the user
  explicitly says "do not use the standard layout".
- Use when the user says "rebuild the figures", "add a plot", "the data
  changed, refresh the plots", "rename the labels".
- Do NOT use it to produce the numbers being plotted. Run the analysis skill
  first (`interring-dihedrals`, `rg-trajectory`, `gaussian-*-analysis`,
  `dihedral-fit-pipeline`, …), then feed its CSV output into this skill.
- Do NOT use it for interactive/HTML dashboards. This skill emits PNG only.

## Dependencies

| need | molagent.json key | resolved via |
|---|---|---|
| Python with numpy + pandas + matplotlib | `binaries.python` | `"$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python` |
| login-node execution policy (local vs SLURM decision, step 2) | `cluster.login_node_python_stdlib_only` | read from `$MOLAGENT_EFFECTIVE_CONFIG` |
| scheduler for `rebuild_ml.sh` only | `runner.mode`, `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter` | `lib/molagent_runner.py` |

Never hardcode an interpreter path, account, partition or qos in any file this
skill writes. If a key is unset the resolver prints what to add to
`molagent.json`; tell the user to run `/molagent:doctor`.

## Inputs / outputs

**Inputs**
- One or more tabular data files (CSV, or TSV/log already parsed to columns)
  with absolute paths supplied by the user or produced by an upstream skill.
- The plot name(s), plot type(s) (bar / line / scatter / heatmap / …) and axis
  meanings, supplied by the user.

**Outputs** (all paths relative to the project root; `figures_standard/` is the
directory name unless the user names another):

```
figures_standard/
├── rebuild_all.py              # project-specific: raw data -> per-plot data.csv
├── rebuild_ml.py   (only if step 2 routes to SLURM)
├── rebuild_ml.sh   (only if step 2 routes to SLURM)
├── README.md                   # generated index of all plots
├── tune_and_preview.ipynb      # optional; only if the user asks for a Jupyter preview loop (step 6)
├── _templates/<plot_name>.py   # master copy of each plot script
├── all_plots/<plot_name>.png   # gallery — COPIES of every rendered PNG
└── <plot_name>/
    ├── <plot_name>.py
    ├── data.csv
    ├── <plot_name>.png
    └── info.txt
```

## Procedure

### 1. Resolve the interpreter

```bash
PY="$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python)"
"$PY" -c "import numpy, pandas, matplotlib; print('deps-ok')"
```

- CHECK: the second command prints `deps-ok` and exits 0.
- ON FAIL (resolver error): stop, print the resolver message, tell the user to
  set `binaries.python` in `molagent.json` and run `/molagent:doctor`.
- ON FAIL (ImportError): stop and ask the user: "The interpreter at `$PY` is
  missing numpy/pandas/matplotlib. Which Python should I use for plotting?"
  Do not pip-install anything.

### 2. Route the build: local or SLURM

Read the two flags:

```bash
"$PY" - <<'EOF'
import json, os
c = json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]))
print("stdlib_only=", (c.get("cluster") or {}).get("login_node_python_stdlib_only", False))
print("runner_mode=", (c.get("runner") or {}).get("mode", "local"))
EOF
```

Decide with these exact conditions, in order:

1. If the build imports `sklearn`, or does scipy curve-fitting/optimization, or
   any single figure's data slice takes **> 60 s** to compute → **SLURM route**.
2. Else if `stdlib_only == True` **and** the build runs figure builders
   concurrently (multiprocessing, threads, or `xargs -P`), **or** the whole
   `rebuild_all.py` run exceeds **60 s** wall time → **SLURM route**. The one
   sequential `subprocess.run` per figure inside `rebuild_all.py` counts as
   single-threaded and stays on the **local route**.
3. Else → **local route**.

- SLURM route: put those builders in `rebuild_ml.py`, write `rebuild_ml.sh`
  with `#SBATCH --account`, `--partition`, `--qos` filled from
  `runner.slurm.{account,default_partition,qos}`, and submit with
  `runner.slurm.submitter` (default `sbatch`). Never write a literal account,
  partition or qos string.
- Local route: every command below runs directly with `$PY`.
- CHECK: the printed keys parsed without error.
- ON FAIL: `MOLAGENT_EFFECTIVE_CONFIG` unset → stop and tell the user the
  molagent extension is not loaded.

### 3. Classify the request

Match the user's request to exactly one route and jump to that step. Do not
combine routes in one pass.

| user asked for | go to step |
|---|---|
| a plot in a project with no `figures_standard/` yet | 4 |
| one more plot in an existing `figures_standard/` | 5 |
| change font/size/color/limits/ticks/margin on an existing plot | 6 |
| refresh plots because the source data changed | 7 |
| rename category labels (short names, canonical order, color keys) | 8 |

### 4. Bootstrap a new project

4.1 Create the skeleton:

```bash
mkdir -p figures_standard/_templates figures_standard/all_plots
```

- CHECK: `test -d figures_standard/_templates && test -d figures_standard/all_plots`.
- ON FAIL: no write permission → stop and ask the user where to put
  `figures_standard/`.

4.2 Write `figures_standard/rebuild_all.py` with exactly this shape (fill in
the project-specific loading and slicing; keep every label/color dict inline at
the top of this file and nowhere else):

```python
#!/usr/bin/env python3
"""rebuild_all.py — project-specific: raw data -> per-plot data.csv + info.txt + PNG."""
import argparse, datetime, os, shutil, subprocess, sys
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PY   = sys.executable

# ── project-specific constants (labels, canonical order, colors) ─────────────
SRC          = "/abs/path/to/raw.csv"     # absolute path to the raw data
PROJECT      = "<fill in: project name>"  # written into every info.txt
LABELS       = {}                          # internal_name -> audience name
CANON_ORDER  = []                          # x-axis order applied to EVERY figure
COLORS       = {}                          # audience name -> hex color

DESCRIPTIONS = {}                          # plot_name -> one-line description


def _emit(name, df):
    """Write data.csv + info.txt + copy the template script, then render."""
    d = os.path.join(HERE, name)
    os.makedirs(d, exist_ok=True)
    df.to_csv(os.path.join(d, "data.csv"), index=False)
    shutil.copyfile(os.path.join(HERE, "_templates", name + ".py"),
                    os.path.join(d, name + ".py"))
    with open(os.path.join(d, "info.txt"), "w") as fh:
        fh.write(f"Plot: {name}\n"
                 f"Project: {PROJECT}\n"
                 f"Description: {DESCRIPTIONS.get(name, '')}\n"
                 f"Data source: {SRC}\n"
                 f"Built by: {os.path.abspath(__file__)} at "
                 f"{datetime.datetime.now().isoformat(timespec='seconds')}\n")
    subprocess.run([PY, name + ".py"], cwd=d, check=True)
    shutil.copyfile(os.path.join(d, name + ".png"),
                    os.path.join(HERE, "all_plots", name + ".png"))


def build_<name>():
    df = pd.read_csv(SRC)
    # ... project-specific slicing -> slim frame ...
    _emit("<name>", df)


BUILDERS = {"<name>": build_<name>}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("figs", nargs="*", default=list(BUILDERS), help="figure names")
    a = ap.parse_args()
    os.makedirs(os.path.join(HERE, "all_plots"), exist_ok=True)
    for f in (a.figs or list(BUILDERS)):
        BUILDERS[f]()
    with open(os.path.join(HERE, "README.md"), "w") as fh:
        fh.write("# Figures\n\n")
        for k in BUILDERS:
            fh.write(f"- `{k}/` — {DESCRIPTIONS.get(k, '')}\n")
```

- CHECK: `"$PY" -m py_compile figures_standard/rebuild_all.py` exits 0.
- ON FAIL: fix the syntax error; do not run the file.

4.3 For each figure write `figures_standard/_templates/<plot_name>.py` from
this universal template. Copy the KNOBS block verbatim, then **delete the knob
groups this plot type does not use** (a bar chart carries no heatmap knobs; a
line plot carries no bar-width constant). Only the KNOBS values and the PLOT
CODE block change between plot types.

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

- CHECK: the template imports only `os`, `numpy`, `pandas`, `matplotlib`; it
  reads `data.csv` from its own folder and nothing else; it contains no
  `import` of a sibling module and no absolute data path.
- ON FAIL: rewrite the template. A subfolder that cannot run after being copied
  to another machine violates the contract.

4.4 Render everything:

```bash
"$PY" figures_standard/rebuild_all.py
```

- CHECK: exits 0, and for every `<plot_name>` all four files exist —
  `figures_standard/<plot_name>/{<plot_name>.py,data.csv,<plot_name>.png,info.txt}`
  — and `figures_standard/all_plots/<plot_name>.png` exists.
- ON FAIL: read the traceback; fix `rebuild_all.py` or the template; rerun.
  Do not hand-render a PNG outside `rebuild_all.py`.

4.5 Verify no plot is empty:

```bash
for f in figures_standard/*/data.csv; do echo "$(wc -l < "$f") $f"; done
```

- CHECK: every line shows **> 1** (header plus at least one data row).
- ON FAIL: a `data.csv` with 1 line means the slicing filter matched nothing.
  Go to step 8 and grep for stale label strings. Do not ship a blank plot.

### 5. Add one plot to an existing project

```bash
# 5.1 write figures_standard/_templates/<name>.py   (step 4.3 template)
# 5.2 add build_<name>() to rebuild_all.py, register it in BUILDERS and DESCRIPTIONS
"$PY" figures_standard/rebuild_all.py <name>
```

- CHECK: `figures_standard/<name>/<name>.png` exists, `all_plots/<name>.png`
  exists, `wc -l < figures_standard/<name>/data.csv` > 1, and
  `grep -c '"<name>"' figures_standard/rebuild_all.py` >= 2 (BUILDERS +
  DESCRIPTIONS).
- ON FAIL: `KeyError: '<name>'` → the builder was not registered in `BUILDERS`.

### 6. Tweak an existing plot

Edit ONLY the KNOBS block of `figures_standard/<name>/<name>.py`, then:

```bash
cd figures_standard/<name> && "$PY" <name>.py
```

- CHECK: `<name>.png` mtime is newer than `<name>.py` mtime
  (`ls -l --time-style=full-iso <name>.py <name>.png`).
- ON FAIL: read the traceback. If the fix requires touching the PLOT CODE
  block, first print exactly this line in chat before editing:
  "PLOT CODE edit needed in <name>.py (chart structure, not a knob):
  <what changes>." Then make that edit and rerun the command above.
- Then mirror the change back so a full rebuild does not undo it:
  ```bash
  cp figures_standard/<name>/<name>.py figures_standard/_templates/<name>.py
  cp figures_standard/<name>/<name>.png figures_standard/all_plots/<name>.png
  ```
- CHECK: `diff figures_standard/<name>/<name>.py figures_standard/_templates/<name>.py`
  prints nothing.
- ON FAIL: copy again with absolute paths.
- Optional, ONLY if the user asks for an interactive preview loop: write
  `figures_standard/tune_and_preview.ipynb` containing one cell:

  ```python
  import subprocess, sys
  from IPython.display import Image, display
  FIGURE = "<name>"                 # set to the plot being tuned
  subprocess.run([sys.executable, FIGURE + ".py"], cwd=FIGURE, check=True)
  display(Image(f"{FIGURE}/{FIGURE}.png"))
  ```

  Rerunning that cell re-renders the PNG and displays it TO THE USER; do not
  `Read` the PNG yourself.
  - CHECK: the cell exits with no traceback and the PNG displays inline.
  - ON FAIL: delete the notebook and keep using the `"$PY" <name>.py` loop above.

### 7. Rebuild after the source data changed

```bash
"$PY" figures_standard/rebuild_all.py
```

- If step 2 routed to SLURM, additionally submit the ML figures with
  `runner.slurm.submitter` on `figures_standard/rebuild_ml.sh`.
- CHECK: exits 0, then rerun the emptiness check of step 4.5, then confirm
  every PNG is newer than the raw source file:
  ```bash
  find figures_standard -name '*.png' ! -newer <abs path to raw data> -print
  ```
- CHECK: that `find` prints nothing.
- ON FAIL: any PNG listed is stale — its builder did not run. Rerun
  `rebuild_all.py <that name>` and re-check. Audit EVERY downstream output
  before reporting done.

### 8. Rename category labels

Renaming a label in the lookup dict but leaving the old string inside a filter
(`df[df['poly']=='X']`, pair dicts, list comprehensions) silently produces an
empty `data.csv` and a blank plot.

```bash
grep -n "OLD_NAME" figures_standard/rebuild_all.py figures_standard/_templates/*.py
```

- Replace every hit, then rerun step 7, then step 4.5.
- CHECK: `grep -c "OLD_NAME" figures_standard/rebuild_all.py figures_standard/_templates/*.py`
  returns 0 for every file, AND every renamed category still has
  `wc -l < data.csv` > 1.
- ON FAIL: a renamed category has a 1-line `data.csv` → one filter still uses
  the old string. Grep again including `figures_standard/*/`.

### 9. Provenance

Every subfolder must carry `info.txt` in exactly this form (written by `_emit`
in step 4.2):

```
Plot: <name>
Project: <project name>
Description: <1-2 sentences what this plot shows>
Data source: <absolute path(s) to the raw data the slice came from>
Built by: <generator script path> at <timestamp>
```

- CHECK: `test -s figures_standard/<name>/info.txt`, the `Data source:` line
  holds an absolute path that exists, and
  `grep -nE '^(Project|Description): *(<|$)' figures_standard/<name>/info.txt`
  prints nothing.
- ON FAIL: unfilled `Project` → set `PROJECT` in `rebuild_all.py`; empty
  `Description` → add the `DESCRIPTIONS["<name>"]` entry; bad path → fix `SRC`.
  Then rerun that builder.

## Defaults

| setting | default | override by |
|---|---|---|
| figure directory | `figures_standard/` | user names another directory |
| font family | Arial sans-serif (falls back to Helvetica, DejaVu Sans) | `FONT_FAMILY` |
| font weight | `bold` everywhere, incl. `mathtext.default = "bf"` so χ, Δ render bold | `FONT_WEIGHT`, `TITLE_WEIGHT`, `LEGEND_WEIGHT` |
| title size | 24 | `TITLE_SIZE` |
| axis-label size | x 22, y 25 | `XLABEL_SIZE`, `YLABEL_SIZE` |
| tick-label size | x 20, y 22 | `XTICK_SIZE`, `YTICK_SIZE` |
| legend size | 20 | `LEGEND_SIZE` |
| legend position | `upper right`, frameless | `LEGEND_LOC`, `LEGEND_FRAME` |
| frame | all 4 spines, linewidth 2.0 | `SPINE_WIDTH` |
| ticks | width 2.0, length 5 | `TICK_WIDTH`, `TICK_LENGTH` |
| grid | off | `axes.grid` in the rcParams block |
| canvas | 11 × 6 in | `FIG_WIDTH`, `FIG_HEIGHT` |
| padding around plot | 0.4 in, does not rescale the plot | `PLOT_MARGIN` |
| output | PNG only, 300 DPI | `DPI`; PDF only if the user asks |
| x-tick rotation | 55°, `ha="right"` | `X_ROTATION`, `X_HALIGN` |
| tick spacing | matplotlib auto | `XTICK_INTERVAL`, `YTICK_INTERVAL` |
| axis limits | auto | `XMIN`/`XMAX`, `YMIN`/`YMAX` |
| axis-label placement | matplotlib auto | `XLABEL_PAD`/`YLABEL_PAD` (points), or `XLABEL_X/_Y`, `YLABEL_X/_Y` (axes coords 0–1) |
| error bars | shown for every series with sample size > 1, as standard deviation | `ERRORBAR_LW` 2.0, `ERRORBAR_CAP` 3 pt, `ERRORBAR_COLOR` black |
| panels per PNG | 1 | never — see Limits |

## Limits

- **One plot per PNG.** Never build a multi-subplot composite. A request for an
  N-panel figure becomes N separate PNGs in N subfolders.
- **No shared modules.** A plot script must import nothing but `os`, `numpy`,
  `pandas`, `matplotlib`. No `plot_style.py`, no `from ..common import`, no
  reading a sibling's files. If a subfolder cannot be copied to a bare machine
  and run, it is wrong.
- **Zero overlap, ever.** Legend, labels and annotations must never touch data.
  If the legend collides, in this order: switch `LEGEND_LOC` to `"best"`, then
  raise `YMAX` for headroom. Only if a legend has **> 10 entries** and still
  does not fit, build a separate legend-only PNG (`fig_leg = plt.figure(...)`,
  `ax_leg.axis("off")`, `ax_leg.legend(handles=...)`) stored next to the figure
  subfolder.
- **Never add decoration the user did not request**: no outlined shapes, rims
  or highlighter markers; no callout text; no `axvspan`/`axhspan`; no reference
  or trend lines (the single exception is `y = x` in a predicted-vs-actual
  scatter); no numeric annotations above bars or beside points; no outlier text
  labels; no panel labels (a)/(b)/(c); no background tint. Numbers are allowed
  only where they ARE the data: heatmap cell values, stacked-bar segment
  percentages, R / R² in a scatter title.
- **Ask before annotating.** If an annotation seems useful, ask in chat first,
  verbatim: "Do you want me to add the annotation '<text>' at <location>?
  Answer yes or no." Add it only on `yes`.
- **Never open a rendered image to check styling.** Do not `Read` a PNG or PDF
  unless the user explicitly asks you to look at it. Verify every setting by
  reading the script.
- **Style-swap requests**: edit the rcParams/KNOBS of the existing script in
  place. Do not rebuild the pipeline or create a parallel directory to
  "compare styles".
- **Before saying data is unavailable**, grep the generating script for the
  quantity. Do not claim a plot is impossible without that grep.
- **Audience-friendly names**: no internal codenames (pipeline IDs such as
  `cat5_01`, `bb_180_180`) in any paper or slide figure — map them to a
  sequential audience scheme and keep the mapping CSV next to the figure.
  Internal codes are allowed in debug/diagnostic plots and in CSVs.
- **Comparison parity**: plots the user will place side by side MUST share the
  x-axis sort rule, y-axis range, color mapping, legend labels, legend position
  and figure size. Data may differ; structure may not. If no common sort or
  color mapping exists, ask the user — do not guess.
- **Do not compute the plotted quantity here.** If the CSV does not exist yet,
  stop and hand off to the analysis skill that produces it.
- **Build routing is decided once, in step 2.** Never start a local rebuild
  after step 2 routed to SLURM, and never re-decide the route mid-task.

## Failure modes

| symptom | cause | action |
|---|---|---|
| `data.csv` has 1 line; PNG is blank | slicing filter matched nothing, usually a renamed label left stale in `rebuild_all.py` | step 8: grep the old string in `rebuild_all.py` and `_templates/*.py`, replace all hits, rebuild, re-check line count |
| `KeyError: '<name>'` from `rebuild_all.py` | builder not registered in `BUILDERS` | add `"<name>": build_<name>` to `BUILDERS` and an entry to `DESCRIPTIONS` |
| `FileNotFoundError: _templates/<name>.py` | template never written | write it per step 4.3, rerun `rebuild_all.py <name>` |
| PNG unchanged after editing the script | edited the copy in `_templates/` instead of the subfolder, or the script errored before `savefig` | rerun `"$PY" <name>.py` inside the subfolder and read the traceback |
| tweak disappears after a full rebuild | tweak was made in the subfolder only | copy the script back to `_templates/<name>.py` (step 6) |
| font renders non-bold for χ / Δ / subscripts | `mathtext.default` not `"bf"` | restore the full rcParams block from the step 4.3 template |
| labels clipped at the figure edge | `PLOT_MARGIN` too small or long rotated tick labels | raise `PLOT_MARGIN`; keep `bbox_inches="tight"` |
| legend sits on top of the data | default `LEGEND_LOC` collides | `LEGEND_LOC="best"` → raise `YMAX` → separate legend PNG (> 10 entries only) |
| `ModuleNotFoundError: pandas` | wrong interpreter | re-resolve with `resolve_binary.sh python`; do not install anything |
| PNG older than the raw data file | that builder did not rerun | `"$PY" figures_standard/rebuild_all.py <name>`, then re-run the `find ! -newer` check |
| `RuntimeError: MOLAGENT_EFFECTIVE_CONFIG is not set` | molagent extension not loaded | stop; tell the user to load the extension and run `/molagent:doctor` |
