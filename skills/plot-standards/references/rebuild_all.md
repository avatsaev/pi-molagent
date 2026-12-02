# plot-standards: rebuild_all.py, info.txt, the SLURM route, the preview notebook

Source: the code below; every row ran in `test_folder/plot-standards` (a made-up project of three plots built,
extended, tweaked, rebuilt after a data change and renamed; the failure modes) and in
`test/skills/plot-standards/check.mjs`.

## rebuild_all.py (step 4.2)

`figures_standard/rebuild_all.py` has exactly this shape. Fill in the project-specific loading and slicing: `SRC`,
`PROJECT`, `LABELS`, `CANON_ORDER`, `COLORS`, `DESCRIPTIONS`, and one `build_<name>()` per figure in place of the
pattern, each registered in `BUILDERS`. Keep every label/color dict inline at the top of this file and nowhere else.
As written, the pattern stops at `def build_<name>():` (`SyntaxError: expected '('`).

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

`_emit` writes `data.csv`, copies `_templates/<name>.py` into the subfolder, writes `info.txt`, runs the script there
with the interpreter that runs `rebuild_all.py`, and copies the PNG to `all_plots/`. Every run ends by writing
`README.md`, the index of every builder. `rebuild_all.py <name> …` builds the named figures only.

## info.txt (step 9)

Every subfolder carries `info.txt` in exactly this form, written by `_emit`:

```
Plot: <name>
Project: <project name>
Description: <1-2 sentences what this plot shows>
Data source: <absolute path(s) to the raw data the slice came from>
Built by: <generator script path> at <timestamp>
```

## The SLURM route (step 2)

Put the builders that need it in `rebuild_ml.py`, and write `rebuild_ml.sh` with `#SBATCH --account`, `--partition`,
`--qos` filled from `runner.slurm.{account,default_partition,qos}`: write them as `{{ account }}`, `{{ partition }}`,
`{{ qos }}` (and the interpreter as `{{ python }}`) in a template, fill it with `render_slurm(<template>, <script>)`
of `lib/molagent_runner.py`, and submit it with `submit_slurm(<script>)`, which runs `runner.slurm.submitter`
(`sbatch` by default). Every file this skill writes takes the interpreter, account, partition and qos from
`molagent.json` (`sys.executable`, the placeholders); none holds them as literal strings. Without the config,
`render_slurm` stops with `RuntimeError: MOLAGENT_EFFECTIVE_CONFIG is not set.` After a data change (step 7),
submit `figures_standard/rebuild_ml.sh` the same way.

## The preview notebook (step 6)

Only if the user asks for an interactive preview loop: write `figures_standard/tune_and_preview.ipynb` containing
one cell, run in a Jupyter kernel that has IPython, numpy, pandas and matplotlib:

```python
import subprocess, sys
from IPython.display import Image, display
FIGURE = "<name>"                 # set to the plot being tuned
subprocess.run([sys.executable, FIGURE + ".py"], cwd=FIGURE, check=True)
display(Image(f"{FIGURE}/{FIGURE}.png"))
```

Rerunning that cell re-renders the PNG and displays it TO THE USER; the agent reads no PNG itself. Check: the cell
exits with no traceback and the PNG displays inline. A traceback (in a kernel without IPython:
`ModuleNotFoundError: No module named 'IPython'`): delete the notebook and keep using the command of step 6.
