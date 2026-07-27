#!/usr/bin/env python3
"""
GIWAXS simulation for polycrystalline thin film.

Samples many crystallite orientations (like a real polycrystal) and sums
the Bragg peak contributions. No artificial halo or diffuse scattering.

Usage:
    python simulate_giwaxs.py
"""

import os
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.image import imread
from matplotlib.colors import PowerNorm
from pathlib import Path
from scipy.signal import fftconvolve

from pymatgen.core import Structure
from pymatgen.io.cif import CifWriter
from pygidsim.experiment import ExpParameters
from pygidsim.giwaxs_sim import GIWAXSFromCif

BASE = Path("/xdisk/ssaiev/ssaiev1/ONR_2026/crystal/vasp/candidates")
CIF_DIR = BASE / "cif"
PLOTS_DIR = BASE / "giwaxs_plots"

# ============================================================
# SETTINGS
# ============================================================
ENERGY_EV = 12000
WAVELENGTH = 12398.0 / ENERGY_EV
K = 2 * np.pi / WAVELENGTH
AI_DEG = 0.15
AI_RAD = np.radians(AI_DEG)

QXY_MAX = 2.0
QZ_MAX = 2.2
NPTS_XY = 500
NPTS_Z = 275

# Peak broadening
FWHM = 0.035  # A^-1
MU_PV = 0.3   # pseudo-Voigt mixing

# Orientation sampling: tilt the preferred axis by chi degrees
# In a real film, crystallites have a distribution of orientations.
# We sample many tilt angles chi from the substrate normal.
# chi=0 → perfectly oriented, chi=90 → lying flat
MOSAIC_W = 12.0   # FWHM of out-of-plane distribution (degrees)
N_CHI = 51         # number of tilt angles


# ============================================================
# CORE FUNCTIONS
# ============================================================

def get_peaks(cif_path, orientation):
    """Get Bragg peaks from pygidSIM."""
    params = ExpParameters(q_xy_max=QXY_MAX+0.5, q_z_max=QZ_MAX+0.5,
                           ai=AI_DEG, en=ENERGY_EV)
    el = GIWAXSFromCif(str(cif_path), params)
    q_2d, intensity, mi = el.giwaxs.giwaxs_sim(
        orientation=orientation, return_mi=True, max_mi=10)
    return q_2d, intensity, mi


def missing_wedge(qxy_g, qz_g):
    """Ewald sphere inaccessible region."""
    QXY, QZ = np.meshgrid(qxy_g, qz_g)
    qz_eff = QZ - K * np.sin(AI_RAD)
    k2 = K**2 - qz_eff**2
    mask = np.ones_like(QXY, dtype=bool)
    mask[k2 < 0] = False
    qxy_min = K * np.cos(AI_RAD) - np.sqrt(np.maximum(k2, 0))
    mask[np.abs(QXY) < np.maximum(qxy_min, 0)] = False
    return mask


def simulate(cif_path, preferred_axis, mosaic_w=MOSAIC_W):
    """
    Polycrystalline GIWAXS with fiber texture.

    preferred_axis: which crystal direction is preferentially normal
                    to the substrate. e.g. [0,1,0] for edge-on.

    Crystallites are tilted by chi from this preferred direction,
    weighted by a Gaussian distribution with FWHM = mosaic_w.
    Full in-plane rotation (fiber texture) is handled by pygidSIM.
    """
    # Get peaks for the preferred orientation
    q_2d, intensity, mi = get_peaks(cif_path, preferred_axis)
    q_total = np.sqrt(q_2d[0]**2 + q_2d[1]**2)

    # Debye-Waller + polarization
    two_theta = 2 * np.arcsin(np.clip(q_total * WAVELENGTH / (4*np.pi), 0, 1))
    corr = np.exp(-0.08**2 * q_total**2)  # DW
    corr *= 0.5 * (1 + np.cos(two_theta)**2) - 0.5*0.95*np.sin(two_theta)**2  # pol
    I = intensity * corr

    # Grid
    qxy_g = np.linspace(-QXY_MAX, QXY_MAX, NPTS_XY)
    qz_g = np.linspace(0, QZ_MAX, NPTS_Z)
    step_xy = qxy_g[1] - qxy_g[0]
    step_z = qz_g[1] - qz_g[0]
    img = np.zeros((NPTS_Z, NPTS_XY))

    # Polar angle of each peak in the (qxy, qz) plane
    chi_0 = np.arctan2(q_2d[0], q_2d[1])

    # Mosaic distribution: Gaussian tilt from preferred direction
    chi_max = min(3 * mosaic_w, 40)
    chi_arr = np.linspace(-chi_max, chi_max, N_CHI)
    sigma = mosaic_w / (2 * np.sqrt(2 * np.log(2)))
    w = np.exp(-chi_arr**2 / (2 * sigma**2))
    w *= np.sin(np.radians(np.abs(chi_arr) + 0.3))  # solid angle
    w /= w.sum()

    # Tilt each peak and place on grid
    for chi_deg, wt in zip(chi_arr, w):
        if wt < 1e-6:
            continue
        d_chi = np.radians(chi_deg)
        new_qxy = q_total * np.sin(chi_0 + d_chi)
        new_qz = q_total * np.cos(chi_0 + d_chi)
        ok = (new_qz > 0) & (new_qz < QZ_MAX) & (np.abs(new_qxy) < QXY_MAX)

        for qx, qz, Iv in zip(new_qxy[ok], new_qz[ok], I[ok]):
            for s in [1, -1]:
                ix = int((s * qx + QXY_MAX) / step_xy)
                iz = int(qz / step_z)
                if 0 <= ix < NPTS_XY and 0 <= iz < NPTS_Z:
                    img[iz, ix] += wt * Iv

    # Pseudo-Voigt convolution
    sig = FWHM / (2 * np.sqrt(2 * np.log(2)))
    gam = FWHM / 2
    ks = max(int(8*FWHM/step_xy), 9) | 1
    kk = np.linspace(-4*FWHM, 4*FWHM, ks)
    KX, KZ = np.meshgrid(kk, kk)
    G = np.exp(-(KX**2+KZ**2)/(2*sig**2)); G /= G.sum()
    L = 1.0/(1+(KX**2+KZ**2)/gam**2); L /= L.sum()
    kern = MU_PV*L + (1-MU_PV)*G; kern /= kern.sum()
    img = fftconvolve(img, kern, mode='same')

    # Missing wedge
    img[~missing_wedge(qxy_g, qz_g)] = 0

    return qxy_g, qz_g, img


def simulate_mixed(cif_path, populations):
    """
    Mixed orientations — real polycrystal.

    populations: list of (preferred_axis, fraction, mosaic_w)
    e.g. [(b_axis, 0.7, 12), (c_axis, 0.3, 15)]
    """
    img_sum = None
    for axis, frac, w in populations:
        qxy_g, qz_g, img = simulate(cif_path, axis, w)
        if img_sum is None:
            img_sum = frac * img
        else:
            img_sum += frac * img
    return qxy_g, qz_g, img_sum


def plot(ax, qxy_g, qz_g, img, title=""):
    """Plot with viridis colormap matching experimental style."""
    ax.pcolormesh(qxy_g, qz_g, img, cmap='viridis',
                  norm=PowerNorm(gamma=0.25, vmin=0, vmax=img.max() * 0.7),
                  shading='auto', rasterized=True)
    ax.set_xlim(-QXY_MAX, QXY_MAX)
    ax.set_ylim(0, QZ_MAX)
    ax.set_xlabel(r'$q_{xy}$ ($\AA^{-1}$)', fontsize=10)
    ax.set_ylabel(r'$q_z$ ($\AA^{-1}$)', fontsize=10)
    ax.set_title(title, fontsize=10)
    ax.set_aspect('equal')


# ============================================================
# MAIN
# ============================================================
def main():
    print("GIWAXS Simulation — all 21 structures × 3 orientations")
    print(f"E={ENERGY_EV} eV, αi={AI_DEG}°, mosaic W={MOSAIC_W}°")

    ALL_STRUCTURES = [
        "cat1_01", "cat1_02", "cat1_03", "cat1_04", "cat1_05",
        "cat2_01", "cat2_02", "cat2_03",
        "cat3_01", "cat3_02", "cat3_03",
        "cat4_01", "cat4_02", "cat4_03",
        "cat5_01", "cat5_02", "cat5_03",
        "cat6_bb00_01", "cat6_bb00_02", "cat6_bb0180_01", "cat6_bb0180_02",
    ]

    # Ensure CIFs exist
    for name in ALL_STRUCTURES:
        cif = CIF_DIR / f"{name}.cif"
        if not cif.exists():
            contcar = BASE / name / "CONTCAR"
            if contcar.exists():
                s = Structure.from_file(str(contcar))
                CifWriter(s, symprec=None).write_file(str(cif))

    exp_path = PLOTS_DIR / "EXPERIMENTAL_GIWAXS.png"
    b_axis = np.array([0., 1., 0.])  # edge-on
    c_axis = np.array([0., 0., 1.])  # face-on
    populations = [
        (b_axis, 0.35, 12.0),   # 35% edge-on
        (c_axis, 0.65, 15.0),   # 65% face-on
    ]

    # Create subdirectories
    for subdir in ["edge_on", "face_on", "mixed"]:
        os.makedirs(PLOTS_DIR / subdir, exist_ok=True)

    # ---- Per-structure: 3 plots each ----
    for name in ALL_STRUCTURES:
        cif = CIF_DIR / f"{name}.cif"
        if not cif.exists():
            print(f"  {name}: no CIF, skipping")
            continue

        print(f"\n  {name}:")

        # Edge-on
        qxy_g, qz_g, img = simulate(cif, b_axis, 12.0)
        fig, ax = plt.subplots(1, 1, figsize=(6, 5))
        plot(ax, qxy_g, qz_g, img, f"{name} — edge-on")
        plt.tight_layout()
        plt.savefig(PLOTS_DIR / "edge_on" / f"{name}.png", dpi=150, bbox_inches='tight')
        plt.close()

        # Face-on
        qxy_g, qz_g, img = simulate(cif, c_axis, 15.0)
        fig, ax = plt.subplots(1, 1, figsize=(6, 5))
        plot(ax, qxy_g, qz_g, img, f"{name} — face-on")
        plt.tight_layout()
        plt.savefig(PLOTS_DIR / "face_on" / f"{name}.png", dpi=150, bbox_inches='tight')
        plt.close()

        # Mixed
        qxy_g, qz_g, img = simulate_mixed(cif, populations)
        fig, ax = plt.subplots(1, 1, figsize=(6, 5))
        plot(ax, qxy_g, qz_g, img, f"{name} — 35% edge + 65% face")
        plt.tight_layout()
        plt.savefig(PLOTS_DIR / "mixed" / f"{name}.png", dpi=150, bbox_inches='tight')
        plt.close()

        # Combined 1×3 strip
        fig, axes = plt.subplots(1, 3, figsize=(16, 5))
        qxy_g, qz_g, img = simulate(cif, b_axis, 12.0)
        plot(axes[0], qxy_g, qz_g, img, "Edge-on")
        qxy_g, qz_g, img = simulate(cif, c_axis, 15.0)
        plot(axes[1], qxy_g, qz_g, img, "Face-on")
        qxy_g, qz_g, img = simulate_mixed(cif, populations)
        plot(axes[2], qxy_g, qz_g, img, "Mixed 35/65")
        fig.suptitle(name, fontsize=13)
        plt.tight_layout()
        plt.savefig(PLOTS_DIR / f"{name}_3panel.png", dpi=150, bbox_inches='tight')
        plt.close()

        print(f"    edge-on, face-on, mixed, 3-panel → done")

    # ---- Summary: experiment vs best candidates (mixed) ----
    print("\n--- Summary figure ---")
    fig, axes = plt.subplots(1, 3, figsize=(16, 5))

    if exp_path.exists():
        axes[0].imshow(imread(str(exp_path)))
        axes[0].set_title("Experimental", fontsize=11)
        axes[0].axis('off')

    qxy_g, qz_g, img = simulate_mixed(CIF_DIR / "cat3_01.cif", populations)
    plot(axes[1], qxy_g, qz_g, img, "cat3_01 (best pi-stacked)")

    qxy_g, qz_g, img = simulate_mixed(CIF_DIR / "cat5_01.cif", populations)
    plot(axes[2], qxy_g, qz_g, img, "cat5_01 (DFT minimum)")

    plt.suptitle("Experimental vs Simulated (35% edge-on + 65% face-on)", fontsize=13)
    plt.tight_layout()
    plt.savefig(PLOTS_DIR / "summary_experiment_vs_simulated.png",
                dpi=200, bbox_inches='tight')
    plt.close()
    print("  Saved: summary_experiment_vs_simulated.png")

    print(f"\nAll plots in: {PLOTS_DIR}/")
    print(f"  edge_on/  — 21 individual edge-on plots")
    print(f"  face_on/  — 21 individual face-on plots")
    print(f"  mixed/    — 21 individual mixed plots")
    print(f"  *_3panel.png — 21 combined strips")


if __name__ == "__main__":
    main()
