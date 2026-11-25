#!/usr/bin/env python3
"""15_assert_resources.py — fail loudly when a Gaussian .com and its slurm script
disagree on cores or memory.

Gaussian's %nprocshared must equal the job's --ntasks, and %mem must equal --mem,
or the job either wastes cores or gets OOM-killed. This is asserted, not eyeballed.

Stdlib only. Exit 0 on match, 1 on mismatch, 2 on usage error.

Usage:
    15_assert_resources.py <input.com> <job.slurm>
"""

import re
import sys


def gb(text):
    """Normalize '160GB' / '160gb' / '163840MB' / '160' to float GB."""
    m = re.match(r"^\s*([0-9.]+)\s*([a-zA-Z]*)\s*$", text)
    if not m:
        return None
    v, unit = float(m.group(1)), m.group(2).lower()
    if unit in ("", "gb", "g"):
        return v
    if unit in ("mb", "m"):
        return v / 1024.0
    if unit in ("tb", "t"):
        return v * 1024.0
    if unit in ("kb", "k"):
        return v / (1024.0 * 1024.0)
    return None


def main():
    if len(sys.argv) != 3:
        sys.stderr.write(__doc__)
        return 2
    com_path, slurm_path = sys.argv[1], sys.argv[2]

    com_p = com_m = None
    for ln in open(com_path, errors="replace"):
        s = ln.strip()
        if s.lower().startswith("%nprocshared"):
            com_p = int(s.split("=", 1)[1])
        elif s.lower().startswith("%mem"):
            com_m = gb(s.split("=", 1)[1])
        elif s.startswith("#"):
            break

    slu_p = slu_m = None
    for ln in open(slurm_path, errors="replace"):
        s = ln.strip()
        if not s.startswith("#SBATCH"):
            continue
        if "--ntasks=" in s:
            slu_p = int(s.split("--ntasks=", 1)[1].split()[0])
        elif "--mem=" in s and "--mem-per" not in s:
            slu_m = gb(s.split("--mem=", 1)[1].split()[0])

    print("com   %%nprocshared=%s  %%mem=%s GB" % (com_p, com_m))
    print("slurm --ntasks=%s       --mem=%s GB" % (slu_p, slu_m))

    bad = []
    if com_p is None:
        bad.append("%nprocshared missing from %s" % com_path)
    if com_m is None:
        bad.append("%mem missing or unparseable in %s" % com_path)
    if slu_p is None:
        bad.append("--ntasks missing from %s" % slurm_path)
    if slu_m is None:
        bad.append("--mem missing or unparseable in %s" % slurm_path)
    if not bad:
        if com_p != slu_p:
            bad.append("cores differ: com %d vs slurm %d" % (com_p, slu_p))
        if abs(com_m - slu_m) > 1e-6:
            bad.append("memory differs: com %g GB vs slurm %g GB" % (com_m, slu_m))

    if bad:
        for b in bad:
            sys.stderr.write("MISMATCH: %s\n" % b)
        sys.stderr.write("Regenerate the .com with explicit --nprocshared/--mem-gb. "
                         "Never hand-edit either file.\n")
        return 1

    print("RESOURCES MATCH")
    return 0


if __name__ == "__main__":
    sys.exit(main())
