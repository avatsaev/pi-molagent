---
name: plot-standards
description: Make, restyle and rebuild figures the one standard way in every project - each plot a self-contained folder in figures_standard/ (one Python script with every knob at the top, data.csv, info.txt, a 300 DPI PNG), sliced by rebuild_all.py from tables an analysis already wrote, with an all_plots/ gallery. Use when the user asks for any plot, figure, chart, graph, dashboard image or publication figure, says matplotlib, change the font size, colors or axis range on that plot, rebuild the figures, add a plot, regenerate the figures after the data changed, or rename the labels on the plot.
metadata:
  requires: numpy pandas matplotlib
---

# plot-standards

Builds `figures_standard/<plot_name>/` (`<plot_name>.py`, `data.csv`, `info.txt`, `<plot_name>.png` at 300 DPI) for every plot, with `rebuild_all.py`, `_templates/`, `README.md` and the `all_plots/` gallery, from tables an analysis already wrote.

## Inputs

| input | from | default |
|---|---|---|
| the tables to plot: CSV, or TSV or a log already parsed to columns, by absolute path | file | from the user or an upstream skill |
| `<plot_name>`, the plot type (bar, line, scatter, heatmap, …), what each axis means | user | — |
| the project folder, where every command below runs; the figure folder | user | the current folder; `figures_standard/` |
| `<python>`: Python with numpy, pandas and matplotlib | config | `binaries.python`, else `$PI_STUDIO_PYTHON`, else `python3`; resolved in step 1 |
| the build route (step 2); the batch job of the SLURM route | config | `runner.mode`; `runner.slurm.account`, `runner.slurm.default_partition`, `runner.slurm.qos`, `runner.slurm.submitter` |

## Steps

1. Resolve the interpreter; `<python>` in every later command is the path printed after `PY=`:

   ```bash
   PY="$("$MOLAGENT_PKG_ROOT/lib/resolve_binary.sh" python)"
   echo "PY=$PY"
   "$PY" -c "import numpy, pandas, matplotlib; print('deps-ok')"
   ```
2. Read the route flag and the node's load and free memory, then decide the route once, for the whole task, by the first condition that holds:

   ```bash
   <python> - <<'EOF'
   import json, os
   c = json.load(open(os.environ["MOLAGENT_EFFECTIVE_CONFIG"]))
   print("runner_mode=", (c.get("runner") or {}).get("mode", "local"))
   EOF
   uptime; free -m
   ```

   1. If the build imports `sklearn`, or does scipy curve-fitting/optimization, or any single figure's data slice takes > 60 s to compute → SLURM route.
   2. Else if `runner_mode= slurm` and the build runs figure builders concurrently (multiprocessing, threads, or `xargs -P`), the whole `rebuild_all.py` run exceeds 60 s wall time, or `uptime` and `free -m` show the node busy → SLURM route. The one sequential `subprocess.run` per figure inside `rebuild_all.py` counts as single-threaded and stays on the local route.
   3. Else → local route: every command below runs directly with `<python>`. The SLURM route: `references/rebuild_all.md`.
3. Match the request to exactly one row and go to its step; one route per pass. Every plot request takes this standard layout, unless the user explicitly says "do not use the standard layout":

   | user asked for | step |
   |---|---|
   | a plot in a project with no `figures_standard/` yet | 4 |
   | one more plot in an existing `figures_standard/` | 5 |
   | change font/size/color/limits/ticks/margin on an existing plot | 6 |
   | refresh plots because the source data changed | 7 |
   | rename category labels (short names, canonical order, color keys) | 8 |

   Every row ends with step 10 for the figures the user asked about.
4. Bootstrap. 4.1 Create the skeleton; check `test -d figures_standard/_templates && test -d figures_standard/all_plots`:

   ```bash
   mkdir -p figures_standard/_templates figures_standard/all_plots
   ```

   4.2 Copy the `rebuild_all.py` pattern, `cp "$MOLAGENT_SKILLS/plot-standards/scripts/rebuild_all_template.py" figures_standard/rebuild_all.py`, and fill the lines `references/rebuild_all.md` names; `<python> -m py_compile figures_standard/rebuild_all.py` exits 0 before the file runs. 4.3 For each figure copy the template, `cp "$MOLAGENT_SKILLS/plot-standards/scripts/plot_template.py" figures_standard/_templates/<plot_name>.py`, and fill the lines `references/template.md` names, by the rules of `references/figure_rules.md`. 4.4 Render everything:

   ```bash
   <python> figures_standard/rebuild_all.py
   ```

   Check: exit 0; for every `<plot_name>` all four files `figures_standard/<plot_name>/{<plot_name>.py,data.csv,<plot_name>.png,info.txt}` exist, and `figures_standard/all_plots/<plot_name>.png`; a PNG comes only from `rebuild_all.py`. 4.5 Verify no plot is empty: every line shows > 1 (header plus at least one data row). Then step 9.

   ```bash
   for f in figures_standard/*/data.csv; do echo "$(wc -l < "$f") $f"; done
   ```
5. Add one plot: 5.1 copy and fill `figures_standard/_templates/<name>.py` (step 4.3); 5.2 add `build_<name>()` to `rebuild_all.py`, register it in `BUILDERS` and `DESCRIPTIONS`; then render it. Check: `figures_standard/<name>/<name>.png` and `all_plots/<name>.png` exist, `wc -l < figures_standard/<name>/data.csv` > 1, and `grep -c '"<name>"' figures_standard/rebuild_all.py` ≥ 3 (the `_emit` call, `BUILDERS`, `DESCRIPTIONS`). Then step 9.

   ```bash
   <python> figures_standard/rebuild_all.py <name>
   ```
6. Tweak: edit ONLY the KNOBS block of `figures_standard/<name>/<name>.py`, then render it and check that the PNG is newer than the script (`ls -l --time-style=full-iso figures_standard/<name>/<name>.py figures_standard/<name>/<name>.png`):

   ```bash
   (cd figures_standard/<name> && <python> <name>.py)
   ```

   A fix that needs the PLOT CODE block: first print exactly "PLOT CODE edit needed in <name>.py (chart structure, not a knob): <what changes>.", then edit and render again. Then mirror the change back so a full rebuild keeps it; `diff figures_standard/<name>/<name>.py figures_standard/_templates/<name>.py` prints nothing, else copy again with absolute paths. An interactive preview loop, only if the user asks for one: `references/rebuild_all.md`.

   ```bash
   cp figures_standard/<name>/<name>.py figures_standard/_templates/<name>.py
   cp figures_standard/<name>/<name>.png figures_standard/all_plots/<name>.png
   ```
7. Rebuild after the source data changed: the command of step 4.4 (on the SLURM route also `figures_standard/rebuild_ml.sh`), then step 4.5, then confirm every PNG is newer than `<raw_data>`, the absolute path of the raw data; the `find` prints nothing:

   ```bash
   find figures_standard -name '*.png' ! -newer <raw_data> -print
   ```
8. Rename category labels: a label renamed in the lookup dict but left inside a filter (`df[df['poly']=='X']`, pair dicts, list comprehensions) silently gives an empty `data.csv` and a blank plot. Find every use of the old string `<old_name>`, replace every hit, then step 7, then step 4.5. Check: `grep -c "<old_name>" figures_standard/rebuild_all.py figures_standard/_templates/*.py` is 0 for every file, and every renamed category still has `wc -l < data.csv` > 1; a 1-line `data.csv`: a filter still has the old string, grep again including `figures_standard/*/`.

   ```bash
   grep -n "<old_name>" figures_standard/rebuild_all.py figures_standard/_templates/*.py
   ```
9. Provenance: each subfolder carries `info.txt` in the form of `references/rebuild_all.md`. Check: `test -s figures_standard/<name>/info.txt`, the `Data source:` line holds an absolute path that exists, and `grep -nE '^(Project|Description): *(<|$)' figures_standard/<name>/info.txt` prints nothing.
10. Show: each build, add, tweak, rebuild or rename ends here, for the figures the user asked about and no others: after `rebuild_all.py` (step 4.4 or 7), only the ones the request named, never every figure of the folder. If the tool `show_figure` is not among your tools, skip this step and name each PNG's absolute path in your answer. Otherwise call `show_figure` once per figure, after its PNG and `info.txt` exist (step 9 passed), with absolute paths:

    | parameter | value |
    |---|---|
    | `path` | `<project>/figures_standard/<name>/<name>.png` |
    | `script` | `<project>/figures_standard/<name>/<name>.py` |
    | `data` | `<project>/figures_standard/<name>/data.csv` |
    | `title` | a short title, the plot's `TITLE` or what it shows |
    | `caption` | one or two plain-text sentences: what is plotted and, after a tweak, what changed |
    | `look` | omit for one figure; `false` when you show more than one in this reply (the tool lets you see at most three per reply) |

    Show each figure once per reply; do not also embed its PNG as a Markdown image. A call that returns an error: read it, fix the path, call again; the figure files stay as they are. Check: every figure the user asked about was shown once, or its path named when the tool is absent.

## Results

| printed | next action |
|---|---|
| `PY=<path>` and `deps-ok` (step 1) | step 2 |
| `mkdir: cannot create directory … Permission denied` (step 4.1) | stop and ask "I cannot write figures_standard/ in this folder. Where should I put it?" and wait |
| `ERROR: Binary 'python' not found. …` (exit 1, step 1) | stop; show it; tell the user to set `binaries.python` in `molagent.json` to the interpreter's absolute path and run `/molagent:doctor` |
| `ModuleNotFoundError: No module named 'numpy'` (or pandas, matplotlib) | step 1: ask "The interpreter at `<python>` is missing numpy/pandas/matplotlib. Which Python should I use for plotting?" and wait; from a later script: the wrong interpreter, step 1 again; install nothing |
| `KeyError: 'MOLAGENT_EFFECTIVE_CONFIG'` (step 2), `RuntimeError: MOLAGENT_EFFECTIVE_CONFIG is not set.` | stop: tell the user the molagent extension is not loaded; load it and run `/molagent:doctor` |
| `KeyError: '<name>'`, `FileNotFoundError: … _templates/<name>.py` from `rebuild_all.py` | the builder is not in `BUILDERS`: add `"<name>": build_<name>` there and an entry to `DESCRIPTIONS`; the template was never copied: copy and fill it (step 4.3), then `rebuild_all.py <name>` |
| `SyntaxError` from `py_compile`, any other traceback of `rebuild_all.py` or a plot script | read it; fix `rebuild_all.py` or the plot script; compile again, rerun |
| `show_figure` is not among your tools (step 10) | skip the step; give the absolute path of each PNG in the answer |
| `1 figures_standard/<name>/data.csv` (step 4.5) | the slicing filter matched nothing, usually a renamed label left stale: step 8; ship no blank plot |
| a PNG path from the `find` of step 7 | stale, its builder did not run: `rebuild_all.py <name>`, then the check again |
| a line from the `grep -nE` of step 9 | `Project:` unfilled → set `PROJECT`; empty `Description:` → add `DESCRIPTIONS["<name>"]`; a bad path → fix `SRC`; then rerun that builder |
| a figure that looks wrong: unchanged after an edit, a tweak lost, χ or Δ not bold, labels clipped, the legend on the data | `references/template.md`, Symptoms |

## Options

| option | default | meaning |
|---|---|---|
| `rebuild_all.py <name> …` | every builder | the figures to build |
| `TITLE`, `TITLE_SIZE`, `TITLE_WEIGHT` | "Your title here", 24, bold | the title |
| `XLABEL`, `YLABEL`, `XLABEL_SIZE`, `YLABEL_SIZE` | "", "Your y-axis label", x 22, y 25 | axis titles ("" = none) |
| `XTICK_SIZE`, `YTICK_SIZE`, `X_ROTATION`, `X_HALIGN` | x 20, y 22, 55°, `ha="right"` | tick labels |
| `XMIN`/`XMAX`, `YMIN`/`YMAX`, `XTICK_INTERVAL`, `YTICK_INTERVAL` | None: matplotlib auto | axis limits, tick spacing |
| `XLABEL_PAD`/`YLABEL_PAD`; `XLABEL_X`, `XLABEL_Y`, `YLABEL_X`, `YLABEL_Y` | None: matplotlib auto | label distance (points); label position (axes coords 0–1) |
| `COLOR_1`, `COLOR_2`, `EDGE_COLOR` | `#4e79a7`, `#e15759`, none | series colors; bar/wedge border |
| `LEGEND_LABELS`, `LEGEND_SIZE`, `LEGEND_WEIGHT`, `LEGEND_LOC`, `LEGEND_FRAME` | Series A/B, 20, bold, `upper right`, frameless | the legend |
| `ERRORBAR_LW`, `ERRORBAR_CAP`, `ERRORBAR_COLOR` | 2.0, 3 pt, black | error bars, shown for every series with sample size > 1, as standard deviation |
| `SPINE_WIDTH`, `TICK_WIDTH`, `TICK_LENGTH` | 2.0, 2.0, 5 | frame: all 4 spines; grid off (`axes.grid` in the rcParams block) |
| `FIG_WIDTH`, `FIG_HEIGHT`, `PLOT_MARGIN`, `DPI` | 11 × 6 in, 0.4 in, 300 | canvas; padding around the plot, which does not rescale the plot; PNG only, PDF only if the user asks |
| `FONT_FAMILY`, `FONT_WEIGHT` | Arial sans-serif (falls back to Helvetica, DejaVu Sans), bold | all text, incl. `mathtext.default = "bf"` so χ, Δ render bold |

## Outputs

| file | content |
|---|---|
| `figures_standard/<plot_name>/<plot_name>.py`, `data.csv` | the plot script (KNOBS, PLOT CODE) and the slice it reads |
| `figures_standard/<plot_name>/<plot_name>.png`, `info.txt` | the figure; Plot, Project, Description, Data source, Built by |
| `figures_standard/_templates/<plot_name>.py` | the master copy of each plot script |
| `figures_standard/all_plots/<plot_name>.png` | the gallery: COPIES of every rendered PNG |
| `figures_standard/rebuild_all.py`, `README.md` | project-specific: raw data → per-plot `data.csv`; the generated index of all plots |
| `figures_standard/rebuild_ml.py`, `rebuild_ml.sh` | only on the SLURM route (step 2) |
| `figures_standard/tune_and_preview.ipynb` | only if the user asks for a Jupyter preview loop (step 6) |

## Limits

| cannot do | use instead |
|---|---|
| compute the plotted numbers | the analysis skill that writes the table (gaussian-tddft-analysis, gaussian-ir-raman, gaussian-scan-analysis, dihedral-fit-pipeline, …), then this skill on its CSV |
| interactive or HTML dashboards | PNG only |
| several panels in one PNG, a shared style module | one plot per PNG and one self-contained script per subfolder (`references/figure_rules.md`) |
| install a Python package | the interpreter the user names (step 1) |
