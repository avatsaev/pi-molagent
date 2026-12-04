"""plotting.py — uniform style + plot helpers (matplotlib).

Style constants at the top; plot_before_after() draws stage 01's outlier-audit plot, saved at 300 DPI.
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MultipleLocator


# ── style defaults (override per-plot if needed) ─────────────────────────
LABEL_SIZE = 13
TICK_SIZE = 11
TITLE_SIZE = 14
LEGEND_SIZE = 11
SPINE_W = 1.4
TICK_W = 1.3
LW_PRIMARY = 2.0
LW_SECONDARY = 1.6
MS = 6
DPI = 300

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["DejaVu Sans"],
    "axes.linewidth": SPINE_W,
    "xtick.major.width": TICK_W,
    "ytick.major.width": TICK_W,
})


def standard_axes(ax, xlabel, ylabel, title=None, xmin=0, xmax=360, xtick=60):
    if title:
        ax.set_title(title, fontsize=TITLE_SIZE, fontweight="bold")
    ax.set_xlabel(xlabel, fontsize=LABEL_SIZE)
    ax.set_ylabel(ylabel, fontsize=LABEL_SIZE)
    ax.tick_params(labelsize=TICK_SIZE)
    ax.set_xlim(xmin, xmax)
    ax.xaxis.set_major_locator(MultipleLocator(xtick))
    ax.xaxis.set_minor_locator(MultipleLocator(10))
    ax.grid(True, ls=":", alpha=0.3)


def save_and_close(fig, path):
    fig.savefig(path, dpi=DPI, bbox_inches="tight")
    plt.close(fig)


def plot_before_after(angles, e_before, e_after, path,
                       title="Outlier audit", xlabel="dihedral (deg)",
                       ylabel="E (kcal/mol)", flagged=None):
    """flagged = list of indices flagged as outliers."""
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.plot(angles, e_before, "o-", color="#888", linewidth=1.6, markersize=5,
            alpha=0.6, label="raw DFT")
    ax.plot(angles, e_after, "s-", color="#1F77B4", linewidth=LW_PRIMARY,
            markersize=MS, label="repaired")
    if flagged:
        a_flag = [angles[i] for i in flagged]
        e_flag = [e_before[i] for i in flagged]
        ax.scatter(a_flag, e_flag, color="red", s=100, zorder=5,
                    marker="x", linewidth=2.5, label="flagged outlier")
    standard_axes(ax, xlabel, ylabel, title)
    ax.legend(fontsize=LEGEND_SIZE, loc="best")
    save_and_close(fig, path)
