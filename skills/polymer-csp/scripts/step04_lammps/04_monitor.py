#!/usr/bin/env python3
"""04_monitor.py — poll SLURM + count completed structs per job dir.

Reports per (protocol, method, cell): SLURM state, n_done, n_fail, n_pending.
"""
import argparse
import json
import os
import subprocess
import sys

ap = argparse.ArgumentParser()
ap.add_argument("workdir")
args = ap.parse_args()
WORKDIR = os.path.realpath(args.workdir)
JOBS_BASE = os.path.join(WORKDIR, "04_lammps", "jobs")

manifest_path = os.path.join(JOBS_BASE, "manifest.json")
if not os.path.exists(manifest_path):
    print("no manifest — run 02_setup_jobs.py first", file=sys.stderr); sys.exit(1)
manifest = json.load(open(manifest_path))


def slurm_state_of(job_dir):
    """Find most-recent slurm_*.log and infer state from sacct via job id in filename."""
    logs = sorted(f for f in os.listdir(job_dir) if f.startswith("slurm_") and f.endswith(".log"))
    if not logs: return "NOT_SUBMITTED", None
    last = logs[-1]
    jid = last.replace("slurm_", "").replace(".log", "")
    r = subprocess.run(["sacct", "-j", jid, "--format=State", "--noheader", "--parsable2"],
                       capture_output=True, text=True)
    state = r.stdout.splitlines()[0].strip() if r.stdout else "UNKNOWN"
    return state, jid


def count_progress(job_dir):
    n_done = n_fail = n_pending = 0
    for d in sorted(os.listdir(job_dir)):
        if not d.startswith("struct_"): continue
        log = os.path.join(job_dir, d, "lammps.log")
        if not os.path.exists(log):
            n_pending += 1; continue
        with open(log) as fh:
            content = fh.read()
        if "CRYSTAL_PREDICT_FINAL_PE" in content:
            n_done += 1
        elif "ERROR" in content or "ERROR:" in content:
            n_fail += 1
        else:
            n_pending += 1
    return n_done, n_fail, n_pending


rows = []
for j in manifest:
    state, jid = slurm_state_of(j["job_dir"])
    n_done, n_fail, n_pending = count_progress(j["job_dir"])
    rows.append({
        "protocol": j["protocol"], "method": j["method"], "cell": j["cell"],
        "n_structs": j["n_structs"], "state": state, "jobid": jid,
        "done": n_done, "fail": n_fail, "pending": n_pending,
    })

# Print table
print(f"{'protocol':<6}{'meth':<5}{'cell':<14}{'n':<4}{'state':<12}{'jobid':<10}{'done':<5}{'fail':<5}{'pend':<5}")
for r in rows:
    print(f"{r['protocol']:<6}{r['method']:<5}{r['cell']:<14}{r['n_structs']:<4}"
          f"{r['state']:<12}{str(r['jobid'] or '-'):<10}"
          f"{r['done']:<5}{r['fail']:<5}{r['pending']:<5}")

# Aggregate
total_done = sum(r["done"] for r in rows)
total_fail = sum(r["fail"] for r in rows)
total_pend = sum(r["pending"] for r in rows)
total_n = sum(r["n_structs"] for r in rows)
print(f"\nTOTAL: {total_done}/{total_n} done, {total_fail} fail, {total_pend} pending")
