# plot-standards: the plot script

Source: `scripts/plot_template.py`; every row ran in `test_folder/plot-standards` (the template filled as grouped bars
with error bars, two lines, a scatter and the user's energy-ranking bar chart, every knob changed once) and in
`test/skills/plot-standards/check.mjs`.

## Filling it in (step 4.3)

Each `figures_standard/_templates/<plot_name>.py` starts as a copy of `scripts/plot_template.py` (step 4.3). In the
copy, delete the knob groups this plot type does not use (a bar chart carries no heatmap knobs; a line plot carries no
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

As copied, the template stops at its tick line (`ValueError: 'locs' must be 1D with shape (N,), but your input
has shape ()`); filled in, it runs.

Check: the filled copy imports only `os`, `numpy`, `pandas`, `matplotlib`; it reads `data.csv` from its own folder
and nothing else; it contains no `import` of a sibling module and no absolute data path. On a fail, rewrite the
copy: a subfolder that cannot run after being copied to another machine violates the contract.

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
