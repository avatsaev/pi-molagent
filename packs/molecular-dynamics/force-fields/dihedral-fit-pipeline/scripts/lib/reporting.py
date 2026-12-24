"""reporting.py — REPORT.md generation + all_plots/ mirroring.

Hard rules (per skill SKILL.md):
- Every stage writes a REPORT.md to its own folder.
- Every PNG produced is also copied (not symlinked) to <run_root>/all_plots/.
"""
import shutil
from pathlib import Path
from datetime import datetime


def pyplot():
    """matplotlib.pyplot on the Agg backend, imported on demand so that the
    prepare and submit modes stay stdlib-only and run on a login node."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def mirror_plot(plot_path, run_root):
    """Copy plot_path to <run_root>/all_plots/<basename>."""
    plot_path = Path(plot_path)
    dest_dir = Path(run_root) / "all_plots"
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(plot_path, dest_dir / plot_path.name)


def write_report(stage_dir, title, sections):
    """Write a REPORT.md.

    Parameters
    ----------
    stage_dir : path of stage folder (e.g. <run_root>/01_dft_outlier_audit)
    title : str (top header)
    sections : list of (heading_str, body_str) tuples
        body_str is markdown — caller controls formatting.
    """
    out = [f"# {title}\n",
           f"_Generated {datetime.now().isoformat(timespec='seconds')}_\n",
           ""]
    for heading, body in sections:
        out.append(f"## {heading}\n")
        out.append(body.rstrip() + "\n\n")
    Path(stage_dir).mkdir(parents=True, exist_ok=True)
    with open(Path(stage_dir) / "REPORT.md", "w") as f:
        f.write("\n".join(out))


def kv_table_md(rows, headers):
    """Quick markdown table from list of dicts. headers = list of keys."""
    lines = ["| " + " | ".join(headers) + " |",
             "|" + "|".join(["---"] * len(headers)) + "|"]
    for row in rows:
        lines.append("| " + " | ".join(str(row.get(h, "")) for h in headers) + " |")
    return "\n".join(lines)
