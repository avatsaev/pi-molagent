#!/usr/bin/env python3
"""check_job.py - molagent:init's check of the programs where the jobs run: inside a batch job on a compute node, or on
a machine whose jobs run on itself (a laptop, a workstation).

  python3 lib/check_job.py PLAN.json        writes result.json next to PLAN.json

Standard library only. It runs lib/probe.py --json (unless the plan says no), then each check of the plan: a program's
check of its tools/<id>.md for each place (the config, a module, a conda environment, PATH), after loading that
module or activating that environment; a file or folder a program's route needs; for a Python package, an import in
each Python the skills use; for LAMMPS, also the packages and styles its build lists (its info command), compared with the
styles the plan names. It writes only result.json (by rename) into the plan's folder, and never runs on a login node:
where there is any sign of a scheduler (a command on PATH, or lib/job_env.json's scheduler_signs: $SLURM_CONF,
/etc/slurm/slurm.conf, /etc/slurm-*/slurm.conf, /etc/slurm-llnl, /opt/slurm/bin, /etc/pbs.conf, $LSF_ENVDIR, ...) and
this process is not inside a job, it stops before any check. The plan's cluster and package go into the result.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time

FORMAT = 1
CHECK_TIMEOUT = 40         # seconds one check may take
BUDGET = 200               # seconds after which no new check starts
OUT_LINES = 12             # lines of a check's output kept in result.json
HERE = os.path.dirname(os.path.abspath(__file__))

# the module system, where the job's shell has no module function yet
MODULE_INIT = (
    'type module >/dev/null 2>&1 || for f in /etc/profile.d/lmod.sh /etc/profile.d/z00_lmod.sh '
    '/usr/share/lmod/lmod/init/bash /etc/profile.d/modules.sh /usr/share/Modules/init/bash; do '
    '[ -f "$f" ] && . "$f" >/dev/null 2>&1 && break; done'
)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def job_vars():
    with open(os.path.join(HERE, "job_env.json"), encoding="utf-8") as fh:
        return [(j["scheduler"], j["var"], j.get("with")) for j in json.load(fh)["job_vars"]]


def inside_job(env):
    for kind, var, also in job_vars():
        if env.get(var) and (also is None or env.get(also) is not None):
            return kind
    return None


def scheduler_signs(env):
    """Each sign of a scheduler on this machine, on PATH or not: a scheduler command on PATH, then the signs of
    lib/job_env.json's scheduler_signs (a variable set, a file or folder there, a glob that matches)."""
    import glob as _glob
    path = env.get("PATH", "")
    out = ["%s on PATH (%s)" % (c, shutil.which(c, path=path)) for c in ("sbatch", "squeue", "qsub", "bsub")
           if shutil.which(c, path=path)]
    with open(os.path.join(HERE, "job_env.json"), encoding="utf-8") as fh:
        signs = json.load(fh).get("scheduler_signs") or []
    for e in signs:
        if e.get("env") and env.get(e["env"]):
            out.append("$%s=%s" % (e["env"], env[e["env"]]))
        elif e.get("path") and os.path.exists(e["path"]):
            out.append(e["path"])
        elif e.get("glob"):
            out.extend(sorted(_glob.glob(e["glob"]))[:3])
    return out


def on_login_node(env):
    """A sign of a scheduler here (on PATH or not) and this process is not inside a job: the jobs run on other
    nodes. The signs, or [] when the checks may run here."""
    if inside_job(env):
        return []
    return scheduler_signs(env)


def q(s):
    return "'" + str(s).replace("'", "'\\''") + "'"


def tail(text, n=OUT_LINES):
    lines = [l for l in (text or "").replace("\r", "").split("\n") if l.strip()]
    return lines[-n:]


def run_shell(script, timeout=CHECK_TIMEOUT):
    t0 = time.monotonic()
    try:
        p = subprocess.run(["bash", "--noprofile", "--norc", "-c", script], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, cwd="/")
        out = p.stdout.decode("utf-8", errors="replace")
        return p.returncode, out, round(time.monotonic() - t0, 2), None
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", errors="replace")
        return None, out, round(time.monotonic() - t0, 2), "timed out after %d s" % timeout


def find_version(pattern, text):
    try:
        m = re.search(pattern, text or "", re.M)
    except re.error:
        return None
    return m.group(1) if m and m.groups() else None


# ─── LAMMPS: what its build holds (its info command) ─────────────────────────

STYLE_HEADS = {"atom": "atom", "pair": "pair", "bond": "bond", "angle": "angle", "dihedral": "dihedral",
               "improper": "improper", "kspace": "kspace"}


def parse_lammps_help(text):
    """{packages: [...], styles: {kind: [...]}} from the output of LAMMPS's "info config styles" (or lmp -h, the same
    lists); None for what it does not list."""
    lines = (text or "").replace("\r", "").split("\n")
    packages, styles, cur, in_pkgs = None, {}, None, False
    for ln in lines:
        s = ln.strip()
        if s.startswith("Installed packages"):
            packages, in_pkgs, cur = [], True, None
            continue
        m = re.match(r"^\*?\s*(\w+)\s+styles?(\s*\(.*\))?:?\s*$", s, re.I)
        if m:
            in_pkgs = False
            k = m.group(1).lower()
            cur = STYLE_HEADS.get(k)
            if cur:
                styles.setdefault(cur, [])
            continue
        if in_pkgs:
            if s.startswith("List of") or s.startswith("*"):
                in_pkgs = False
            elif s:
                packages.extend(w for w in s.split() if re.match(r"^[A-Z0-9][A-Z0-9_-]*$", w))
            continue
        if cur and s:
            if s.startswith("*") or s.endswith(":"):
                cur = None
                continue
            styles[cur].extend(w for w in s.split() if not w.startswith("("))
        elif cur is None and s.startswith("List of"):
            continue
    return {"packages": packages, "styles": styles or None}


def lacking_styles(build, wanted):
    """The styles of wanted ([{kind, name, package, from}]) that the build does not list."""
    if not build or not build.get("styles"):
        return None
    out = []
    for w in wanted or []:
        have = build["styles"].get(w["kind"])
        if have is None:
            continue
        if w["name"] not in have:
            out.append(w)
    return out


# ─── one check ───────────────────────────────────────────────────────────────

def check_program(c):
    """A program's check at one place: load its modules or activate its environment, find the executable, run the
    check; for LAMMPS also the full -h."""
    pre = ["set +e", MODULE_INIT]
    for m in c.get("modules") or []:
        pre.append("module load %s >/dev/null 2>&1 || { echo '__molagent: module load %s failed'; "
                   "module load %s 2>&1 | tail -3; exit 97; }" % (q(m), m.replace("'", ""), q(m)))
    conda = c.get("conda")
    if conda:
        pre.append(". %s >/dev/null 2>&1 || { echo '__molagent: %s cannot be sourced'; exit 96; }"
                   % (q(conda["profile"]), conda["profile"].replace("'", "")))
        pre.append("conda activate %s >/dev/null 2>&1 || { echo '__molagent: conda activate %s failed'; exit 96; }"
                   % (q(conda["env"]), conda["env"].replace("'", "")))
    names = [c["exe"]] if c.get("exe") else list(c.get("commands") or [])
    if c.get("exe") and "/" in c["exe"]:
        pre.append("EXE=%s; [ -x \"$EXE\" ] || { echo \"__molagent: $EXE does not exist or is not executable\"; exit 98; }"
                   % q(c["exe"]))
    else:
        pre.append("EXE=; for n in %s; do p=$(command -v \"$n\" 2>/dev/null) && { EXE=$p; break; }; done" %
                   " ".join(q(n) for n in names))
        pre.append("[ -n \"$EXE\" ] || { echo '__molagent: not found: %s'; exit 98; }" % " ".join(names).replace("'", ""))
    pre.append('echo "__molagent_exe=$EXE"')
    check = c["check"].replace("{exe}", '"$EXE"')
    pre.append(check)
    if c.get("lammps_help"):
        # the build's packages and styles: LAMMPS's info command (lmp -h lists them too, but a GPU build aborts its
        # -h on a node without a GPU before it gets there)
        pre.append('echo "__molagent_full_help"; echo "info config styles" | "$EXE" -nocite -log none 2>&1 | head -c 400000')
    rc, out, secs, err = run_shell("\n".join(pre))
    exe = None
    m = re.search(r"^__molagent_exe=(.*)$", out, re.M)
    if m:
        exe = m.group(1).strip()
    help_text = None
    if "__molagent_full_help" in out:
        out, help_text = out.split("__molagent_full_help", 1)
    why = None
    marks = re.findall(r"^__molagent: (.*)$", out, re.M)
    version = find_version(c.get("version") or "", out) if not marks else None
    if err:
        why = err
    elif marks:
        why = marks[-1]
        rest = [l for l in tail(out, 4) if not l.startswith("__molagent")]
        if rest:
            why += ": " + " | ".join(rest[-2:])
    elif version is None:
        why = "the check printed no version (exit %s): %s" % (
            rc, " | ".join([l for l in tail(out, 3) if not l.startswith("__molagent")][-2:]) or "no output")
    shown = [l for l in tail(out) if not l.startswith("__molagent_exe=")]
    res = {"ok": why is None, "exe": exe, "version": version, "rc": rc, "seconds": secs, "output": shown}
    if why:
        res["why"] = why
    if c.get("lammps_help") and exe and not marks:
        build = parse_lammps_help(help_text or "")
        res["build"] = build
        lack = lacking_styles(build, c.get("styles"))
        res["lacking"] = lack
        if lack:
            res["ok"] = False
            res["why"] = "its build lacks " + ", ".join(
                "%s_style %s (package %s)" % (w["kind"], w["name"], w.get("package") or "not known") for w in lack)
        elif build.get("styles") is None:
            res["build_note"] = "LAMMPS's info command listed no styles, so the styles were not compared"
    return res


def check_files(c):
    """The files and folders a program's route needs (LigParGen, BOSS): each must exist where the jobs run."""
    missing = []
    for f in c.get("files") or []:
        ok = os.path.isdir(f["path"]) if f.get("kind") == "dir" else os.path.isfile(f["path"])
        if not ok:
            missing.append("%s = %s" % (f["key"], f["path"]))
    res = {"ok": not missing, "exe": (c.get("files") or [{}])[0].get("path"), "version": None, "rc": 0, "seconds": 0,
           "output": []}
    if missing:
        res["why"] = "does not exist on this node: " + ", ".join(missing)
    return res


def check_import(c):
    """A Python package: an import in one Python, which prints its version."""
    py = c["python"]
    code = "import %s as m; print(getattr(m, '__version__', '')); print(getattr(m, '__file__', ''))" % c["module"]
    pre = ["set +e"]
    conda = c.get("conda")
    if conda:
        pre.append(". %s >/dev/null 2>&1 && conda activate %s >/dev/null 2>&1" % (q(conda["profile"]), q(conda["env"])))
    pre.append("%s -c %s" % (q(py), q(code)))
    rc, out, secs, err = run_shell("\n".join(pre))
    lines = tail(out, 40)
    res = {"exe": py, "rc": rc, "seconds": secs, "output": lines[-OUT_LINES:]}
    if err or rc != 0:
        res.update(ok=False, version=None, why=err or ("the import fails: %s" % (lines[-1] if lines else "exit %s" % rc)))
    else:
        v = lines[-2] if len(lines) >= 2 else (lines[-1] if lines else "")
        res.update(ok=True, version=v or None, where=lines[-1] if lines else None)
    return res


def discover(plan, probe):
    """The modules the job's probe saw for each program that may come from one, not yet a check of the plan."""
    out = []
    found = ((probe or {}).get("modules") or {}).get("found") or {}
    for d in plan.get("discover") or []:
        have = {tuple(c.get("modules") or []) for c in plan["checks"] if c["tool"] == d["tool"]}
        for prefix in d["prefixes"]:
            for m in found.get(prefix) or []:
                if (m,) in have:
                    continue
                have.add((m,))
                found_set = {d["module_key"]: m}
                if d.get("exe") and d.get("exe_key"):
                    found_set[d["exe_key"]] = d["exe"]
                out.append({"tool": d["tool"], "from": "module", "label": "the module %s (module avail in the job)" % m,
                            "set": found_set, "modules": [m], "exe": d.get("exe"),
                            "commands": d["commands"], "check": d["check"], "version": d["version"],
                            "lammps_help": d.get("lammps_help", False), "styles": d.get("styles")})
    return out


def main(argv):
    if len(argv) != 2:
        sys.stderr.write(__doc__)
        return 2
    plan_file = os.path.abspath(argv[1])
    folder = os.path.dirname(plan_file)
    with open(plan_file, encoding="utf-8") as fh:
        plan = json.load(fh)
    env = dict(os.environ)
    res = {"check_job": FORMAT, "plan": os.path.basename(plan_file), "started": now(), "ended": None,
           "host": os.uname().nodename, "job": None, "where": "here", "probe": None, "checks": [], "stopped": None}
    kind = inside_job(env)
    if kind:
        res["where"] = "job"
        res["job"] = {"scheduler": kind, "id": env.get("SLURM_JOB_ID") or env.get("PBS_JOBID") or env.get("LSB_JOBID")}
    for k in ("cluster", "package"):
        if k in plan:
            res[k] = plan[k]
    signs = on_login_node(env)
    if signs:
        res["refused"] = ("a scheduler is here (%s) and no job runs here: the checks run only in a job; start pi where "
                          "the scheduler's commands are on PATH" % ", ".join(signs))
        res["ended"] = now()
        write(folder, res)
        sys.stderr.write("check_job.py: %s\n" % res["refused"])
        return 3
    t0 = time.monotonic()
    if plan.get("probe", True):
        args = [sys.executable, "-B", "-I", os.path.join(HERE, "probe.py"), "--json"]
        if plan.get("probe_modules"):
            args += ["--modules"] + list(plan["probe_modules"])
        try:
            p = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=120, cwd="/")
            res["probe"] = json.loads(p.stdout.decode("utf-8", errors="replace"))
        except Exception as e:  # noqa: BLE001 - any failure of the probe is reported, the checks still run
            res["probe"] = {"error": "lib/probe.py failed: %s" % e}
    checks = list(plan.get("checks") or []) + discover(plan, res["probe"])
    for c in checks:
        if time.monotonic() - t0 > BUDGET:
            res["stopped"] = "time: %d s used; the checks after this one were not run" % BUDGET
            break
        kind = c.get("kind") or ("import" if c.get("python") else "files" if c.get("files") else "program")
        try:
            r = check_import(c) if kind == "import" else check_files(c) if kind == "files" else check_program(c)
        except Exception as e:  # noqa: BLE001
            r = {"ok": False, "why": "the check failed to run: %s" % e, "exe": None, "version": None, "output": []}
        keep = {k: c[k] for k in ("tool", "from", "label", "set") if k in c}
        if kind == "import":
            keep["module"] = c["module"]
            keep["python"] = c["python"]
        res["checks"].append({**keep, "kind": kind, **r})
    res["ended"] = now()
    write(folder, res)
    return 0


def write(folder, res):
    tmp = os.path.join(folder, ".result.json.tmp-%d" % os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, os.path.join(folder, "result.json"))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
