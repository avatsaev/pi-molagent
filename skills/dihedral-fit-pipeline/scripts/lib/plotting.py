"""plotting.py — uniform style + plot helpers (matplotlib).

Follows the plot-standards skill: knobs at top, one-line invocation, save then mirror.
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


def plot_pes(angles, energies, path, label="DFT", color="#1A1A1A",
              xlabel="dihedral (deg)", ylabel="E (kcal/mol)", title=None):
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.plot(angles, energies, "o-", color=color, linewidth=LW_PRIMARY,
            markersize=MS, label=label)
    standard_axes(ax, xlabel, ylabel, title)
    ax.legend(fontsize=LEGEND_SIZE)
    save_and_close(fig, path)


def plot_pair(angles, e1, e2, path, label1="DFT", label2="LAMMPS",
              color1="#1A1A1A", color2="#D62728",
              xlabel="dihedral (deg)", ylabel="E (kcal/mol, rel min)",
              title=None, rmse_text=None):
    fig, ax = plt.subplots(figsize=(11, 5.5))
    ax.plot(angles, e1, "o-", color=color1, linewidth=LW_PRIMARY, markersize=MS, label=label1)
    ax.plot(angles, e2, "s--", color=color2, linewidth=LW_PRIMARY, markersize=MS-1, label=label2)
    standard_axes(ax, xlabel, ylabel, title)
    if rmse_text:
        ax.text(0.02, 0.97, rmse_text, transform=ax.transAxes, fontsize=11, va="top",
                bbox=dict(facecolor="white", edgecolor="#888", boxstyle="round,pad=0.35"))
    ax.legend(fontsize=LEGEND_SIZE, loc="best")
    save_and_close(fig, path)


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


def plot_rmse_vs_n(n_values, rmse_values, path, chosen_n=None,
                    title="N selection (elbow)", path_label=""):
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.plot(n_values, rmse_values, "o-", color="#1F77B4", linewidth=LW_PRIMARY, markersize=MS)
    if chosen_n is not None:
        idx = list(n_values).index(chosen_n)
        ax.plot(chosen_n, rmse_values[idx], "s", color="red", markersize=12,
                label=f"chosen N={chosen_n}")
        ax.legend(fontsize=LEGEND_SIZE)
    ax.set_xlabel("N (number of nharmonic terms)", fontsize=LABEL_SIZE)
    ax.set_ylabel("Fit RMSE (kcal/mol)", fontsize=LABEL_SIZE)
    title_full = title + (f"  [{path_label}]" if path_label else "")
    ax.set_title(title_full, fontsize=TITLE_SIZE, fontweight="bold")
    ax.tick_params(labelsize=TICK_SIZE)
    ax.grid(True, ls=":", alpha=0.3)
    save_and_close(fig, path)
