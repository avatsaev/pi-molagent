"""gates.py — interactive pause-gates and symmetry detection.

The user explicitly required (verbatim):
    "this can be always verified with me, you will tell me that there was a problem
    you correct, and you will show two plots, before and after correction. so i can
    validate"
    "if found best coefficients you make full resume in md file, about what was done,
    then make plot, I check and we can proceed."

So every stage that makes a non-trivial decision MUST pause and show the user the
artifact (plot + REPORT.md) before continuing — unless --no-interactive is passed.

Also: detect whether a rotational path is symmetric (so mirror-symmetry repair is
the correct primary fix) vs asymmetric (where neighbour-mean is the right fallback).
"""
import sys


def pause_gate(stage_label, summary_lines, plots_dir, report_path,
                interactive=True):
    """Pause for user validation. Show summary + key paths; require ENTER to continue.

    If `interactive=False`, prints the summary and continues (CI/non-interactive mode).

    Parameters
    ----------
    stage_label : str (e.g., "Stage 01 — outlier audit")
    summary_lines : list of str (each printed as bullet)
    plots_dir : Path; printed as where plots live
    report_path : Path to REPORT.md
    interactive : bool; if True, prompt user

    Returns True if user OK'd, False if user said n/no/stop.
    """
    print()
    print("=" * 70)
    print(f"  GATE: {stage_label}")
    print("=" * 70)
    for line in summary_lines:
        print(f"  • {line}")
    print()
    print(f"  Plots:   {plots_dir}")
    print(f"  Report:  {report_path}")
    print()
    if not interactive:
        import os as _os
        if _os.environ.get("DIHFIT_ALLOW_AUTOPILOT") != "yes-i-explicitly-authorized":
            print("=" * 70)
            print("  HARD STOP: --no-interactive was passed but DIHFIT_ALLOW_AUTOPILOT")
            print("  env var is not set to 'yes-i-explicitly-authorized'.")
            print()
            print("  The skill is designed to PAUSE at every stage so the user can")
            print("  review the REPORT.md + plots before continuing. Bypassing this")
            print("  with --no-interactive requires explicit user authorization.")
            print()
            print(f"  Stage:  {stage_label}")
            print(f"  Report: {report_path}")
            print(f"  Plots:  {plots_dir}")
            print("=" * 70)
            sys.exit(2)
        print("  [non-interactive mode — auto-continuing; review artifacts later]")
        print("=" * 70)
        return True

    while True:
        ans = input("  Approve and continue? [y/N/s(skip-this-gate-only)]: ").strip().lower()
        if ans in ("y", "yes"):
            print("  → approved, continuing.")
            print("=" * 70)
            return True
        if ans in ("n", "no", "stop"):
            print("  → halted by user. Edit the artifacts, then re-run this stage.")
            print("=" * 70)
            return False
        if ans in ("s", "skip"):
            print("  → skipped (auto-continue this gate only).")
            print("=" * 70)
            return True
        print("  Please answer y, n, or s.")


def is_symmetric_conformer(conformer_label):
    """Decide whether a conformer label corresponds to a left-right symmetric
    rotational path (where mirror-symmetry repair E(φ) ← E(360−φ) is exact).

    Symmetric paths: TXT, ttt, tct, TTT, all-trans, palindrome conformers.
    The canonical test: D1 == D3 (both terminals in the same state).

    Examples (DME convention "(D1, D2_scanned, D3)"):
      'TXT (t,g+,t)'         → SYMMETRIC (D1=t, D3=t)
      'TTX (g+,t,g+)'        → SYMMETRIC (D1=g+, D3=g+)
      'g-,g+,g+'             → SYMMETRIC (gauche-gauche by class)
      'g-,g+,t'              → ASYMMETRIC (D1=g-, D3=t)
      'TGX (g-,g-,t)'        → ASYMMETRIC (D3=t)
    """
    if not conformer_label:
        return False
    s = conformer_label.lower()
    # Look for D1, D3 stripped of class qualifiers
    # Common formats: "g-,g+,t"  "(g-,g+,t)"  "TXT (t,g+,t)"  "TTX (g+,t,g+)"
    inner = s
    if "(" in inner and ")" in inner:
        inner = inner[inner.find("(")+1:inner.find(")")]
    parts = [p.strip() for p in inner.split(",")]
    if len(parts) != 3:
        return False
    d1, _, d3 = parts
    # Treat g+/g- as both "g" by class for symmetry purposes .
    def cls(x):
        x = x.strip()
        if x.startswith("t"): return "t"
        if x.startswith("g"): return "g"
        return x
    return cls(d1) == cls(d3)


def assert_no_silent_decision(decision_label, choice, alternatives, reason):
    """Print a decision-record line that NEVER lets the pipeline silently pick
    one option. Always emits the full decision context.

    Use at every selector point (best-scan, half-range winner, fit chosen, etc.).
    """
    print()
    print(f"  DECISION  [{decision_label}]")
    print(f"    Chosen      : {choice}")
    print(f"    Alternatives: {alternatives}")
    print(f"    Reason      : {reason}")
    print()


# ── RT scale (used for ordering gate thresholds) ─────────────────────────────
# kT at 300 K = 0.5961 kcal/mol. Used as physical anchor for "is this swap
# meaningful" —  recommended scaling to RT.
RT_300K_KCAL = 0.5961
DFT_NOISE_FLOOR_KCAL = 0.2  # ωB97X-D / 6-31G** typical PES noise 
ORDERING_SOFT_FRACTION = 0.7  # soft-warn cap = 0.7 * RT
