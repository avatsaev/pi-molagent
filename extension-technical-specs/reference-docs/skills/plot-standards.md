# `plot-standards` — THE canonical plotting pipeline

> **This is THE canonical way to produce plots.** Every new project follows
> this pattern — no exceptions unless the user explicitly asks for something
> else. Each project gets a `figures_standard/` directory with one subfolder
> per plot; each subfolder is fully self-contained (single Python script +
> data CSV + info.txt + PNG) and portable to any machine with numpy / pandas
> / matplotlib.

**Layer**: 4 — Simulate / Analyze (downstream of MD output).

**Inputs**: any project that produces tabular output (CSVs, log files,
LAMMPS dumps post-processed into CSVs).

**Outputs**: `figures_standard/<plot_name>/<plot_name>.png` + data.csv +
info.txt.

**Dependencies**: numpy + pandas + matplotlib (login-node-allowed under
the **narrow plotting exception** — see [`claude_config.md`](../claude_config.md)
RULE #0).

---

## The contract

For every project that needs figures, create a directory (by convention
`figures_standard/`) with this structure:

```
figures_standard/
├── rebuild_all.py              ← project-specific: raw data → per-plot data.csv
├── rebuild_ml.py  (optional)   ← if sklearn/scipy needed; runs via SLURM
├── rebuild_ml.sh  (optional)   ← SLURM wrapper
├── README.md                   ← auto-generated index
├── tune_and_preview.ipynb      ← real-time preview in Jupyter
├── _templates/                 ← universal plot-script templates (one per plot-type)
├── all_plots/                  ← gallery — COPIES of every rendered PNG
└── <plot_name>/                ← ONE SUBFOLDER PER PLOT
    ├── <plot_name>.py          ← self-contained script with all knobs at top
    ├── data.csv                ← the slim data slice this plot consumes
    ├── <plot_name>.png         ← rendered output
    └── info.txt                ← plain-text: project context, data source, description
```

### Invariants

- **Each subfolder is self-contained.** Copy it anywhere with numpy +
  pandas + matplotlib → `python <plot_name>.py` → PNG. No shared modules,
  no imports from siblings.
- **Each script has ALL its knobs in one commented block at the top.** No
  `plot_style.py` to copy around. No shared constants.
- **Only knobs relevant to this plot appear in the script.** A bar chart
  doesn't have heatmap knobs. A line plot doesn't have bar-width constants.
- `rebuild_all.py` does the project-specific data slicing once and writes
  a slim `data.csv` into each subfolder. The plot script reads `data.csv`,
  nothing else.

---

## The universal plot-script template (KNOBS block)

Every plot script follows the same shape. **Only the KNOBS block and the
PLOT CODE block change per plot type** (bar / line / scatter / heatmap /
etc).

The KNOBS block exposes (full template in `SKILL.md`):

- **Title**: `TITLE`, `TITLE_SIZE`, `TITLE_WEIGHT`.
- **X axis**: `XLABEL`, `XLABEL_SIZE`, `XLABEL_PAD`, `XLABEL_X/_Y`,
  `XTICK_SIZE`, `XMIN/XMAX`, `X_ROTATION`, `X_HALIGN`, `XTICK_INTERVAL`.
- **Y axis**: symmetric set.
- **Colors**: `COLOR_1`, `COLOR_2`, `EDGE_COLOR`.
- **Legend**: `LEGEND_LABELS`, `LEGEND_SIZE`, `LEGEND_WEIGHT`,
  `LEGEND_LOC`, `LEGEND_FRAME`.
- **Error bars**: `ERRORBAR_LW`, `ERRORBAR_CAP`, `ERRORBAR_COLOR`.
- **Frame**: `SPINE_WIDTH`, `TICK_WIDTH`, `TICK_LENGTH`.
- **Canvas & margin**: `FIG_WIDTH`, `FIG_HEIGHT`, `PLOT_MARGIN`, `DPI`.
- **Fonts**: `FONT_FAMILY`, `FONT_WEIGHT`.

Editing values, saving, and rerunning produces an updated PNG in ~1 s.

---

## Default style (baked into the template)

Unless the user specifies otherwise:

- **Font**: Arial sans-serif, **bold everywhere** (`font.weight: 'bold'` +
  `mathtext.default: 'bf'` so χ, Δ, etc. render bold).
- **Sizes**: title 24, axis label 25, xtick 20, ytick 22, legend 20.
- **4-sided frame** (all spines), linewidth 2.0.
- **No grid, no background tint, no panel labels** (a), (b), (c).
- **No decorative rims / highlights / annotations / trend lines** unless
  explicitly requested.
- **One plot per PNG** (no multi-subplot composites). Split into N
  separate PNGs.
- **PNG output only** (300 DPI). No PDF unless asked.
- Every series with sample-size > 1 shows **standard deviation as error
  bars**; linewidth 2.0, cap 3 pt.
- **Legend inline** via `loc='upper right'`; fall back to `'best'` or
  expand y-axis for headroom if it collides with data.
- Numeric values only live **inside** heatmap cells / stacked-bar
  segments (they ARE the data). No `ax.text(x, y, f"{v:.2f}")` above bars.
- Tick spacing defaults to matplotlib auto; set `YTICK_INTERVAL` /
  `XTICK_INTERVAL` for fixed increments.
- **Audience-friendly names** in labels — avoid internal codenames
  (`cat5_01`, `lzd4`, etc.) in any paper/slide figure.

---

## Workflow rules

### "Tweak a single plot" (user self-service, no agent needed)

1. Open the subfolder's script in any editor.
2. Change values in the KNOBS block at top.
3. Save, rerun: `python <name>.py`.
4. PNG refreshes.

### "Real-time preview in Jupyter"

Open `tune_and_preview.ipynb`. Set `FIGURE = '<name>'`, run the preview
cell; it reruns the script and displays the PNG inline.

### "Rebuild everything after data changes"

`python rebuild_all.py` regenerates all non-ML figures from current CSVs.
ML-heavy figures: `sbatch rebuild_ml.sh`.

### "Add a new plot"

Agent steps:

1. Add a `build_<name>()` function to `rebuild_all.py`.
2. Drop a template into `_templates/<name>.py`.
3. Register in `BUILDERS` + `DESCRIPTIONS`.
4. Run `python rebuild_all.py <name>`.

---

## `info.txt` contract

Every subfolder carries a plain-text provenance note:

```
Plot: <name>
Project: <project name>
Description: <1-2 sentences what this plot shows>
Data source: <full path(s) to raw CSV / data files the slice came from>
Built by: <generator script path> at <timestamp>
Author: <user>
```

This survives any copy-paste move.

---

## Discipline rules (from `lessons/plot-discipline.md`)

- **Zero overlap, ever** — legends, labels, annotations must never touch
  data.
- Suggest annotations in chat first; never add them unilaterally.
- **Verify settings by reading the script, not by rendering and viewing
  PNGs.**
- **Never `Read` PNG/PDF files unless the user explicitly asks** — verify
  via the script.
- For "style swap" requests, **edit rcParams on the existing script**; do
  not rebuild the pipeline.
- Grep the generating script before claiming a feature cannot be
  reproduced.
- After data replacement, audit EVERY downstream output for staleness.
- After renaming labels, grep `rebuild_all.py` for old strings — stale
  filters silently produce empty `data.csv`.

### Audience-friendly naming

- Slide / paper figures: rename pipeline codes (`cat5_01`, `lzd4`,
  `bb_180_180`, `H03_z40_1000`) to **`P1..P20`** ranked by DFT energy
  (lowest = P1).
- Apply the same `P1..PN` scheme across all polymers so cross-polymer
  plots align.
- Keep a `polymorph_mapping.csv` (internal_name, polymer, rank,
  audience_name) next to the figure for traceability.
- Internal codes OK in debug plots, diagnostic outputs, and CSVs the user
  is analyzing directly.

### ONR-2026 short names (canonical)

**Polymers** (canonical order, override only with documented reason):

```
P-C10, P-C10/C6, P-est-C11, P-est-C10/C6, P-OEG, P-OEG+C10,
P-OEG+C10/C6, PE-C10, PE-C10/C6, PE-est-C10/C6, PE-OEG,
PE-C10/C6+OEG, P2E-C10/C6+OEG
```

**Solvents**: `CHCl3, PhCl, o-DCB, Tol, o-Xyl, Anis, cHex, 1,3-Diox,
1,4-Diox, DMSO`.

Full mapping tables in `lessons/plot-discipline.md`.

### Comparison plot parity checklist

When two (or more) plots will sit side-by-side, they **MUST share**:

- x-axis sort rule (one rule applied to every dataset — e.g. DFT rank,
  density).
- y-axis range.
- color scheme (same colors mean the same physical thing in both plots).
- legend labels AND legend position.
- figure size.

Data may differ; structure cannot.

### What NOT to put on plots

- Outlined shapes / rims / highlighter markers.
- Callout annotation text ("DMSO synergy", "OEG region").
- `axvspan` / `axhspan` range highlights.
- Reference or trend lines (exception: standard `y = x` in predicted-vs-
  actual).
- Numeric annotations above bars or near points.
- Outlier text labels.
- Decorative legends that duplicate axis labels.

**Allowed**: data labels that ARE the data (heatmap cell values, stacked-
bar % segments, R / R² in scatter titles).

---

## Gotcha: renaming a label

When the user asks to rename category labels (e.g. polymer short names
`POLY_SHORT` / `CANONICAL_ORDER` / `POLY_COLORS`), you MUST also grep
`rebuild_all.py` for all hardcoded references to the OLD labels inside
pair dicts, list comprehensions, `df[df['poly']=='X']` filters, etc.
Renaming in the lookup dict but leaving old names in the orchestrator
produces **empty `data.csv` files and blank plots** — the filter matches
nothing.

After renaming, search for every old value:

```bash
grep -n "OLD_NAME" rebuild_all.py _templates/*.py
```

Replace all hits, then rebuild. Verify `data.csv` is non-empty for each
renamed category.

---

## Cross-references (in user's memory store)

- `feedback_plot_quality.md` — no overlapping elements, ever.
- `feedback_no_decorations_on_plots.md` — plot only requested data.
- `feedback_no_images_in_chat.md` — never `Read` PNGs to "verify"
  styling.
- `feedback_trust_own_code.md` — verify settings by reading code.
- `feedback_find_original_before_dismissing.md` — check source scripts
  before claiming data is unavailable.
- `feedback_minimum_viable_comparison.md` — swap rcParams on an existing
  script; don't rebuild the pipeline to "compare styles".
- `feedback_audience_friendly_names.md` — no internal codenames in
  deliverables.
- `feedback_comparison_plots_identical.md` — pair plots share sort rule,
  y-range, colors, legend, figure size.

---

## Related skills

This skill is project-agnostic; every other skill in this repo can feed
data into a `rebuild_all.py` and follow this convention.
