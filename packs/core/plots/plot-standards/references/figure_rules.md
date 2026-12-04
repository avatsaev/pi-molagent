# plot-standards: the figure rules

Every plot script, every change to one and every report about one follows these rules. Source: the user's
plot conventions (`steering/lessons/plot-discipline.md`); the legend-only PNG ran in `test_folder/plot-standards`.

| rule | what to do |
|---|---|
| one plot per PNG | a request for an N-panel figure becomes N separate PNGs in N subfolders; a multi-subplot composite is outside the standard |
| no shared modules | a plot script imports `os`, `numpy`, `pandas`, `matplotlib` and nothing else: no `plot_style.py`, no `from ..common import`, no reading a sibling's files; a subfolder that cannot be copied to a bare machine and run is wrong |
| zero overlap, ever | legend, labels and annotations stay clear of the data. A legend that collides: switch `LEGEND_LOC` to `"best"`, then raise `YMAX` for headroom; only a legend of > 10 entries that still does not fit gets a separate legend-only PNG (`fig_leg = plt.figure(...)`, `ax_leg = fig_leg.add_subplot(111)`, `ax_leg.axis("off")`, `ax_leg.legend(handles=...)`), stored next to the figure subfolder |
| only the requested data | decoration appears only when the user requests it: outlined shapes, rims or highlighter markers; callout text; `axvspan`/`axhspan`; reference or trend lines (the single exception is `y = x` in a predicted-vs-actual scatter); numeric annotations above bars or beside points; outlier text labels; panel labels (a)/(b)/(c); a background tint. Numbers are allowed only where they ARE the data: heatmap cell values, stacked-bar segment percentages, R / R² in a scatter title |
| ask before annotating | an annotation that seems useful: ask, verbatim, "Do you want me to add the annotation '<text>' at <location>? Answer yes or no." and wait; add it only on `yes` |
| check by reading | verify every setting by reading the script; open a rendered PNG or PDF only when the user explicitly asks you to look at it |
| style swaps | a style-swap request edits the rcParams/KNOBS of the existing script in place; the pipeline stays as it is, with no parallel directory to "compare styles" |
| data unavailable? | grep the generating script for the quantity before saying the data is unavailable or a plot is impossible |
| audience-friendly names | paper and slide figures carry no internal codenames (pipeline IDs such as `cat5_01`, `bb_180_180`): map them to a sequential audience scheme and keep the mapping CSV next to the figure; internal codes are allowed in debug/diagnostic plots and in CSVs |
| comparison parity | plots the user will place side by side share the x-axis sort rule, y-axis range, color mapping, legend labels, legend position and figure size; data may differ, structure may not. No common sort or color mapping: ask "These plots have no common <sort rule or color mapping>. Which one should all of them use?" and wait |
| compute elsewhere | the plotted quantity comes from a CSV that an analysis skill wrote; no CSV yet: stop and hand off to the analysis skill that produces it |
| route once | the build route is decided once, in step 2: after the SLURM route, every rebuild of the task takes the SLURM route too, and the route is not re-decided mid-task |
| done means audited | after a data change, audit EVERY downstream output (step 7) before reporting done |
