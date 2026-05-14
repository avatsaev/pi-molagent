"""nharmonic_fit.py — least-squares fitting in the cosine basis.

LAMMPS nharmonic potential:  E(phi) = sum_{n=0..N-1} A_n * cos^n(phi)

This module provides:
- fit_nharmonic(angles_deg, energies, n_terms, mask=None) → coefficients (length n_terms)
- evaluate_nharmonic(coeffs, angles_deg) → energies
- rmse(y_true, y_pred) → scalar
- pick_best_n(angles, energies, n_range=range(4,10), elbow_tol=0.02) → best_n, fit_results dict
- fit_half_range(angles, energies, n_terms, half="left"|"right") → coefficients

Pure stdlib + numpy.
"""
import math
import numpy as np


def fit_nharmonic(angles_deg, energies, n_terms, mask=None):
    """Least-squares fit of E = sum A_n cos^n(phi).

    Returns coefficient array of length n_terms.
    """
    a = np.asarray(angles_deg, dtype=float)
    e = np.asarray(energies, dtype=float)
    if mask is not None:
        m = np.asarray(mask, dtype=bool)
        a = a[m]; e = e[m]
    c = np.cos(np.radians(a))
    A = np.column_stack([c**k for k in range(n_terms)])
    coeffs, *_ = np.linalg.lstsq(A, e, rcond=None)
    return coeffs


def evaluate_nharmonic(coeffs, angles_deg):
    a = np.asarray(angles_deg, dtype=float)
    c = np.cos(np.radians(a))
    return np.sum(np.array([coeffs[k] * c**k for k in range(len(coeffs))]), axis=0)


def rmse(y_true, y_pred):
    y_true = np.asarray(y_true); y_pred = np.asarray(y_pred)
    return float(np.sqrt(np.mean((y_true - y_pred)**2)))


def fit_half_range(angles_deg, energies, n_terms, half):
    """Fit nharmonic on the [0,180] window OR the [180,360] window only.

    half: "left" → [0, 180]; "right" → [180, 360]; "full" → [0, 360].
    Returns (coefficients, mask used, RMSE on fit window).
    """
    a = np.asarray(angles_deg, dtype=float) % 360.0
    e = np.asarray(energies, dtype=float)
    if half == "left":
        mask = (a >= 0.0) & (a <= 180.0)
    elif half == "right":
        mask = (a >= 180.0) & (a <= 360.0)
    else:
        mask = np.ones_like(a, dtype=bool)
    if mask.sum() < n_terms:
        raise ValueError(f"only {mask.sum()} points in window {half}; need >= n_terms={n_terms}")
    coeffs = fit_nharmonic(a[mask], e[mask], n_terms)
    fit_e = evaluate_nharmonic(coeffs, a[mask])
    return coeffs, mask, rmse(e[mask], fit_e)


def pick_best_n(angles_deg, energies, n_range=range(4, 11), elbow_tol=0.02, half="full"):
    """Sweep n_terms; pick smallest N where RMSE(N+1) - RMSE(N) > -elbow_tol.

    Returns (best_n, results) where results is a list of dicts:
    [{'n': N, 'rmse': float, 'coeffs': array}, ...]
    """
    results = []
    for n in n_range:
        try:
            coeffs, mask, r = fit_half_range(angles_deg, energies, n, half)
            results.append({'n': n, 'rmse': r, 'coeffs': coeffs.tolist()})
        except ValueError:
            continue
    if not results:
        raise ValueError("no successful fits")
    best_n = results[0]['n']
    for i in range(1, len(results)):
        delta = results[i-1]['rmse'] - results[i]['rmse']
        if delta < elbow_tol:
            best_n = results[i-1]['n']
            break
    else:
        best_n = results[-1]['n']
    return best_n, results


def half_range_winner(angles_deg, energies, n_terms,
                       rmse_tie_threshold=0.10, coef_diff_threshold=0.5):
    """Fit both halves; pick the one with lower full-range RMSE.

    Tie criterion: |RMSE_A − RMSE_B| < rmse_tie_threshold AND
    max|A_coef − B_coef| < coef_diff_threshold.

    Returns dict with 'A_coeffs', 'B_coeffs', 'A_rmse_full', 'B_rmse_full',
    'winner' ('A' or 'B' or 'tie'), 'max_coef_diff'.
    """
    a = np.asarray(angles_deg, dtype=float) % 360.0
    e = np.asarray(energies, dtype=float)
    A_coeffs, _, _ = fit_half_range(a, e, n_terms, "left")
    B_coeffs, _, _ = fit_half_range(a, e, n_terms, "right")
    rmse_A = rmse(e, evaluate_nharmonic(A_coeffs, a))
    rmse_B = rmse(e, evaluate_nharmonic(B_coeffs, a))
    rmse_tie = abs(rmse_A - rmse_B) < rmse_tie_threshold
    max_coef_diff = float(np.max(np.abs(np.asarray(A_coeffs) - np.asarray(B_coeffs))))
    coef_tie = max_coef_diff < coef_diff_threshold
    if rmse_tie and coef_tie:
        winner = "tie"
    else:
        winner = "A" if rmse_A < rmse_B else "B"
    return {
        'A_coeffs': A_coeffs.tolist(),
        'B_coeffs': B_coeffs.tolist(),
        'A_rmse_full': rmse_A,
        'B_rmse_full': rmse_B,
        'winner': winner,
        'rmse_tie_threshold': rmse_tie_threshold,
        'coef_diff_threshold': coef_diff_threshold,
        'max_coef_diff': max_coef_diff,
    }


