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
