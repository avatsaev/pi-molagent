#!/usr/bin/env python3
"""Measure this machine for molagent init; asks nothing, installs nothing, writes nothing.

  python3 lib/probe.py                    a short plain summary
  python3 lib/probe.py --json             the facts as JSON (format "probe": 1)
  python3 lib/probe.py --record DIR       also save what each command printed and each file read into DIR
  python3 lib/probe.py --replay DIR       compute the facts from such a folder; runs nothing
  python3 lib/probe.py --modules A B ...  also ask the module system for these names
  python3 lib/probe.py --net              add one HTTPS HEAD request to https://github.com (3 s timeout)

Standard library only, Python 3.8 or newer. Every outside command has a timeout of 10 s at most and the run stops
starting commands after 50 s. A fact that cannot be measured is null and its command and error are in "errors".
Collecting (Live, Replay) is kept apart from parsing (the parse_* functions, text to facts).
A record keeps only what the parsers read: the output of who, ~/.ssh/config, conda's JSON, scontrol's partition and
node lines and Lmod's shell code are cut to the parts parsed (no user names, no environment, no account lists).
"""
import argparse
import datetime
import getpass
import json
import os
import platform
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

FORMAT = 1
RECORD_FORMAT = 1
TIMEOUT = 10
BUDGET = 50
ENV_KEYS = (
    "HOME", "SCRATCH", "TMPDIR", "CONDA_EXE", "LMOD_CMD", "MODULESHOME",
    "SLURM_JOB_ID", "SLURM_CPUS_ON_NODE", "SLURM_MEM_PER_NODE", "SLURM_MEM_PER_CPU",
    "PBS_JOBID", "NCPUS", "PBS_NP", "LSB_JOBID", "LSB_DJOB_NUMPROC", "JOB_ID", "SGE_ROOT", "NSLOTS",
    "_CONDOR_JOB_AD", "FLUX_JOB_ID", "PJM_JOBID",
)
# The job variables of every scheduler, from the one list of them (lib/job_env.json; lib/status.mjs reads it too):
# (scheduler, variable, the variable that must also be set or None).
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "job_env.json"), encoding="utf-8") as _fh:
    _JOB_ENV = json.load(_fh)
    JOB_VARS = tuple((j["scheduler"], j["var"], j.get("with")) for j in _JOB_ENV["job_vars"])
    SCHEDULER_SIGNS = tuple(_JOB_ENV.get("scheduler_signs") or ())


def scheduler_signs(env):
    """The signs of a scheduler that is not on PATH (lib/job_env.json scheduler_signs): a variable set, a file or
    folder there, a glob that matches; [{scheduler, sign}] in the list's order."""
    import glob as _glob
    out = []
    for e in SCHEDULER_SIGNS:
        if e.get("env") and env.get(e["env"]):
            out.append({"scheduler": e["scheduler"], "sign": "$%s=%s" % (e["env"], env[e["env"]])})
        elif e.get("path") and os.path.exists(e["path"]):
            out.append({"scheduler": e["scheduler"], "sign": e["path"]})
        elif e.get("glob"):
            out.extend({"scheduler": e["scheduler"], "sign": m} for m in sorted(_glob.glob(e["glob"]))[:3])
    return out
SCHED_COMMANDS = (
    "sbatch", "sinfo", "scontrol", "sacctmgr", "squeue",
    "qsub", "qstat", "pbsnodes", "qmgr", "qconf", "qhost",
    "bsub", "bqueues", "lsid", "condor_submit", "condor_q", "condor_version", "flux", "pjsub",
)
CONTAINERS = ("apptainer", "singularity", "docker", "podman", "shifter", "sarus", "ch-run", "enroot")
CONTAINER_VERSION = {"enroot": ["version"]}  # the others take --version
WHICH = SCHED_COMMANDS + CONTAINERS + (
    "hostname", "who", "quota", "nvidia-smi", "sw_vers", "sysctl", "python3", "conda", "mamba",
)
CONDA_HOMES = ("miniconda3", "anaconda3", "miniforge3", "mambaforge")
MODULE_FIXED = (
    "/usr/share/lmod/lmod/libexec/lmod", "/opt/apps/lmod/lmod/libexec/lmod",
    "/usr/share/Modules/libexec/modulecmd.tcl", "/usr/share/modules/libexec/modulecmd.tcl",
    "/etc/profile.d/lmod.sh", "/etc/profile.d/z00_lmod.sh", "/etc/profile.d/modules.sh",
)
PARTITION_FIELDS = ("PartitionName", "Default", "State", "MaxTime", "DefaultTime", "QoS", "DefMemPerCPU",
                    "DefMemPerNode", "MaxMemPerNode", "TotalNodes", "TotalCPUs")
MACHO = (b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce")


# the keys of each fact (format 1); a fact that could not be measured keeps them, with null values
SHAPES = {
    "host": {"short": None, "full": None, "source": None},
    "os": {"system": None, "release": None, "distribution": None, "machine": None, "source": None},
    "cpu": {"logical_cores": None, "usable_cores": None, "model": None, "source": None},
    "memory_mb": {"value": None, "source": None},
    "gpus": {"value": None, "note": None, "source": None},
    "users_logged_in": {"value": None, "source": None},
    "job": {"kind": None, "id": None, "cores": None, "memory_mb": None, "source": None},
    "limits": {"cgroup": None, "rlimit_cpu_s": None, "rlimit_as_mb": None, "source": None},
    "scheduler": {"kind": None, "also_found": [], "commands": None, "compat_commands": [], "submit": None,
                  "cluster": None, "version": None, "slurm": None, "source": None},
    "modules": {"system": None, "command": None, "set_up": None, "found": None, "evidence": None, "source": None},
    "conda": {"executables": None, "environments": None, "source": None},
    "containers": {"found": None, "looked_for": list(CONTAINERS), "source": None},
    "storage": {"home": None, "scratch": None, "tmpdir": None, "tmp": None, "quota": None, "source": None},
    "python": {"this": None, "path_python3": None, "source": None},
    "ssh_hosts": {"value": None, "source": None},
    "internet": {"checked": True, "ok": None, "status": None, "seconds": None, "error": None, "source": None},
}


class NotRecorded(Exception):
    pass


class Result:
    def __init__(self, argv, rc=None, out="", err="", error=None, seconds=0.0):
        self.argv, self.rc, self.out, self.err, self.error, self.seconds = argv, rc, out, err, error, seconds

    @property
    def source(self):
        return " ".join(shlex.quote(a) for a in self.argv)

    def problem(self):
        """Why this command gave nothing usable, or None."""
        if self.error:
            return self.error
        if self.rc != 0:
            text = (self.err.strip() or self.out.strip()).splitlines()
            return "exit %s%s" % (self.rc, (": " + text[0][:200]) if text else ", no output")
        return None


# ---------------------------------------------------------------- collecting

def _safe(key):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", key)


class Live:
    """Runs commands and reads files; with a record folder, also saves each one."""

    def __init__(self, record=None):
        self.t0 = time.monotonic()
        self.record = record
        self.items = {}
        if record:
            os.makedirs(record, exist_ok=True)

    def _save(self, name, text):
        if self.record and text:
            with open(os.path.join(self.record, name), "w", encoding="utf-8") as f:
                f.write(text)
            return name
        return None

    def cmd(self, key, argv, timeout=TIMEOUT, keep=None, keep_err=None, note=None):
        """keep / keep_err: functions that cut stdout / stderr to what the parser reads, before parsing and saving."""
        t = time.monotonic()
        if t - self.t0 > BUDGET:
            res = Result(argv, error="skipped: the run's %d s budget was spent" % BUDGET)
        else:
            res = _run(argv, timeout)
        if keep:
            res.out = keep(res.out)
        if keep_err:
            res.err = keep_err(res.err)
        k = _safe(key)
        self.items[k] = {"kind": "cmd", "argv": list(argv), "rc": res.rc, "error": res.error,
                         "seconds": round(res.seconds, 3), "out": self._save(k + ".out", res.out),
                         "err": self._save(k + ".err", res.err), "filtered": note}
        return res

    def read(self, key, path, keep=None, note=None, limit_block=False):
        """(text, error); error is "absent" when the file does not exist."""
        text, error = None, None
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                if limit_block:
                    lines = []
                    for line in f:
                        if not line.strip():
                            break
                        lines.append(line)
                    text = "".join(lines)
                else:
                    text = f.read(1 << 20)
        except FileNotFoundError:
            error = "absent"
        except OSError as e:
            error = "%s: %s" % (type(e).__name__, e.strerror or e)
        if text is not None and keep:
            text = keep(text)
        k = _safe(key)
        self.items[k] = {"kind": "file", "path": path, "error": error, "data": None, "filtered": note}
        if text is not None:
            self.items[k]["data"] = self._save(k + ".txt", text) if text else ""
        return text, error

    def value(self, key, fn):
        v = fn()
        self.items[_safe(key)] = {"kind": "value", "value": v}
        return v

    def seconds(self):
        return {k: (it["argv"], it["seconds"]) for k, it in self.items.items() if it["kind"] == "cmd"}

    def finish(self):
        if self.record:
            with open(os.path.join(self.record, "index.json"), "w", encoding="utf-8") as f:
                json.dump({"probe_record": RECORD_FORMAT, "items": self.items}, f, indent=1)
                f.write("\n")


class Replay:
    """Gives back what a record folder holds; a command or file the record lacks is an error, never a guess."""

    def __init__(self, folder):
        self.folder = folder
        try:
            with open(os.path.join(folder, "index.json"), encoding="utf-8") as f:
                idx = json.load(f)
        except (OSError, ValueError) as e:
            raise SystemExit("probe: cannot read the record %s: %s" % (folder, e))
        if not isinstance(idx, dict) or idx.get("probe_record") != RECORD_FORMAT:
            raise SystemExit("probe: %s is not a probe record of format %d" % (folder, RECORD_FORMAT))
        self.items = idx["items"]

    def _text(self, name):
        if not name:
            return ""
        with open(os.path.join(self.folder, name), encoding="utf-8") as f:
            return f.read()

    def _get(self, key, kind):
        it = self.items.get(_safe(key))
        if it is None or it.get("kind") != kind:
            raise NotRecorded("not in the record: %s %s" % (kind, key))
        return it

    def cmd(self, key, argv, timeout=TIMEOUT, keep=None, keep_err=None, note=None):
        it = self._get(key, "cmd")
        if it["argv"] != list(argv):
            raise NotRecorded("the record ran %s, the probe asks %s" % (it["argv"], list(argv)))
        return Result(argv, it.get("rc"), self._text(it.get("out")), self._text(it.get("err")),
                      it.get("error"), it.get("seconds", 0.0))

    def read(self, key, path, keep=None, note=None, limit_block=False):
        it = self._get(key, "file")
        if it["path"] != path:
            raise NotRecorded("the record read %s, the probe asks %s" % (it["path"], path))
        if it.get("error"):
            return None, it["error"]
        return self._text(it.get("data")), None

    def value(self, key, fn):
        return self._get(key, "value")["value"]

    def seconds(self):
        return {k: (it["argv"], it.get("seconds", 0.0)) for k, it in self.items.items() if it.get("kind") == "cmd"}

    def finish(self):
        pass


def _run(argv, timeout):
    env = dict(os.environ, LC_ALL="C")
    t = time.monotonic()
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, start_new_session=True)
    except FileNotFoundError:
        return Result(argv, error="not found")
    except OSError as e:
        return Result(argv, error="%s: %s" % (type(e).__name__, e.strerror or e))
    error = None
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (OSError, AttributeError):
            p.kill()
        try:
            out, err = p.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
        error = "timeout after %d s" % timeout
    dec = lambda b: (b or b"").decode("utf-8", errors="replace")
    return Result(argv, None if error else p.returncode, dec(out), dec(err), error, time.monotonic() - t)


def exe_info(path):
    """Whether an executable is a script or a link to one (a site wrapper) or a binary."""
    info = {"path": path, "link": None, "real": None, "type": None, "interpreter": None,
            "mentions_slurm": None, "error": None}
    try:
        if os.path.islink(path):
            info["link"] = os.readlink(path)
        info["real"] = os.path.realpath(path)
        with open(info["real"], "rb") as f:
            head = f.read(4096)
        if head.startswith(b"#!"):
            info["type"] = "script"
            info["interpreter"] = head.split(b"\n", 1)[0][2:].strip().decode("utf-8", "replace")
        elif head[:4] == b"\x7fELF" or head[:4] in MACHO:
            info["type"] = "binary"
        else:
            info["type"] = "unknown"
        info["mentions_slurm"] = b"slurm" in head.lower()
    except OSError as e:
        info["error"] = "%s: %s" % (type(e).__name__, e.strerror or e)
    return info


def statvfs(path):
    try:
        s = os.statvfs(path)
        return {"path": path, "free_bytes": s.f_bavail * s.f_frsize, "total_bytes": s.f_blocks * s.f_frsize}
    except (OSError, AttributeError) as e:
        return {"path": path, "error": "%s: %s" % (type(e).__name__, getattr(e, "strerror", None) or e)}


def rlimits():
    try:
        import resource
    except ImportError:
        return None
    out = {"infinity": resource.RLIM_INFINITY}
    for name in ("RLIMIT_CPU", "RLIMIT_AS"):
        r = getattr(resource, name, None)
        out[name] = list(resource.getrlimit(r)) if r is not None else None
    return out


def head_request(url, timeout=3):
    import urllib.request
    import urllib.error
    t = time.monotonic()
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "molagent-probe"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status = r.status
        return {"ok": True, "status": status, "seconds": round(time.monotonic() - t, 3), "error": None}
    except urllib.error.HTTPError as e:
        return {"ok": True, "status": e.code, "seconds": round(time.monotonic() - t, 3), "error": None}
    except Exception as e:  # noqa: BLE001 - any failure means no answer
        return {"ok": False, "status": None, "seconds": round(time.monotonic() - t, 3),
                "error": "%s: %s" % (type(e).__name__, e)}


# record filters: cut an output to what its parser reads

def keep_who(text):
    """who: one placeholder per line in place of the user name; nothing else of the line."""
    names, out = {}, []
    for line in text.splitlines():
        p = line.split()
        if p:
            names.setdefault(p[0], "u%d" % (len(names) + 1))
            out.append(names[p[0]])
    return "\n".join(out) + ("\n" if out else "")


def keep_conda(text):
    try:
        d = json.loads(text)
    except ValueError:
        return text[:2000]
    if not isinstance(d, dict):
        return text[:2000]
    return json.dumps({k: d[k] for k in ("envs", "root_prefix") if k in d}, indent=1) + "\n"


def keep_fields(fields):
    def keep(text):
        out = []
        for line in text.splitlines():
            toks = [t for t in line.split() if t.split("=", 1)[0] in fields]
            if toks:
                out.append(" ".join(toks))
        return "\n".join(out) + ("\n" if out else "")
    return keep


def keep_node(text):
    """scontrol show node: the NodeName field, and a "not found" line as printed."""
    out = []
    for line in text.splitlines():
        m = re.search(r"(?:^|\s)(NodeName=\S+)", line)
        if m:
            out.append(m.group(1))
        elif re.search(r"Node \S+ not found", line):
            out.append(line.strip())
    return "".join(l + "\n" for l in out)


def keep_config(text):
    return "".join(l + "\n" for l in text.splitlines() if re.match(r"^(ClusterName|SLURM_VERSION)\s*=", l))


def keep_ssh(text):
    return "".join(l + "\n" for l in text.splitlines() if re.match(r"^\s*Host\s", l, re.I))


def keep_lmod_out(text):
    return "".join(l + "\n" for l in text.splitlines() if re.match(r"^echo '.*';$", l))


# ---------------------------------------------------------------- parsing (text to facts)

def parse_os_release(text):
    d = {}
    for line in text.splitlines():
        m = re.match(r'^([A-Z_]+)=(.*)$', line.strip())
        if m:
            v = m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            d[m.group(1)] = v
    if d.get("PRETTY_NAME"):
        return d["PRETTY_NAME"]
    if d.get("NAME"):
        return (d["NAME"] + " " + d.get("VERSION", "")).strip()
    raise ValueError("no PRETTY_NAME or NAME line")


def parse_sw_vers(text):
    d = dict(re.findall(r"^(\w+):\s*(.+?)\s*$", text, re.M))
    if "ProductName" not in d or "ProductVersion" not in d:
        raise ValueError("no ProductName and ProductVersion lines")
    return "%s %s" % (d["ProductName"], d["ProductVersion"])


def parse_cpuinfo_model(text):
    for key in ("model name", "Model", "cpu model", "Processor"):
        m = re.search(r"^%s\s*:\s*(.+?)\s*$" % re.escape(key), text, re.M)
        if m:
            return m.group(1)
    raise ValueError("no model name line in the first processor block")


def parse_meminfo_mb(text):
    m = re.search(r"^MemTotal:\s+(\d+)\s+kB\s*$", text, re.M)
    if not m:
        raise ValueError("no 'MemTotal: N kB' line")
    return int(m.group(1)) // 1024


def parse_sysctl(text):
    d = dict(re.findall(r"^([\w.]+):\s*(.*?)\s*$", text, re.M))
    for k in ("hw.logicalcpu", "hw.memsize", "machdep.cpu.brand_string"):
        if k not in d:
            raise ValueError("no %s line" % k)
    if not d["hw.logicalcpu"].isdigit() or not d["hw.memsize"].isdigit():
        raise ValueError("hw.logicalcpu or hw.memsize is not a number")
    return {"cores": int(d["hw.logicalcpu"]), "memory_mb": int(d["hw.memsize"]) // (1 << 20),
            "model": d["machdep.cpu.brand_string"]}


NO_GPU = ("No devices were found", "couldn't communicate with the NVIDIA driver")


def parse_nvidia_smi(res):
    """(gpus, note); raises on output it does not know."""
    text = res.out + res.err
    for msg in NO_GPU:
        if msg in text:
            return [], "nvidia-smi: " + msg
    if res.problem():
        raise ValueError(res.problem())
    gpus = []
    for line in res.out.splitlines():
        if not line.strip():
            continue
        m = re.match(r"^(.+?),\s*(\d+)\s*$", line)
        if not m:
            raise ValueError("unrecognised line: %r" % line[:100])
        gpus.append({"name": m.group(1).strip(), "memory_mb": int(m.group(2))})
    return gpus, None


def parse_who_count(text):
    return len({l.split()[0] for l in text.splitlines() if l.split()})


def slurm_hours(s):
    """SLURM time text (sbatch --time formats, or UNLIMITED) to hours; "unlimited"; "none" when not set."""
    s = s.strip()
    if s.upper() in ("UNLIMITED", "INFINITE"):
        return "unlimited"
    if s.upper() in ("", "NONE"):
        return "none"
    pats = (
        (r"(\d+)", lambda m: int(m[0]) / 60),
        (r"(\d+):(\d+)", lambda m: int(m[0]) / 60 + int(m[1]) / 3600),
        (r"(\d+):(\d+):(\d+)", lambda m: int(m[0]) + int(m[1]) / 60 + int(m[2]) / 3600),
        (r"(\d+)-(\d+)", lambda m: 24 * int(m[0]) + int(m[1])),
        (r"(\d+)-(\d+):(\d+)", lambda m: 24 * int(m[0]) + int(m[1]) + int(m[2]) / 60),
        (r"(\d+)-(\d+):(\d+):(\d+)", lambda m: 24 * int(m[0]) + int(m[1]) + int(m[2]) / 60 + int(m[3]) / 3600),
    )
    for pat, f in pats:
        m = re.fullmatch(pat, s)
        if m:
            h = round(f(m.groups()), 4)
            return int(h) if h == int(h) else h
    raise ValueError("unrecognised SLURM time %r" % s)


def parse_scontrol_config(text):
    d = dict(re.findall(r"^(\w+)\s*=\s*(.*?)\s*$", text, re.M))
    if "ClusterName" not in d or "SLURM_VERSION" not in d:
        raise ValueError("no ClusterName and SLURM_VERSION lines")
    return d["ClusterName"], d["SLURM_VERSION"]


def parse_assoc(text):
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        p = line.split("|")
        if len(p) != 5:
            raise ValueError("expected 5 fields (Cluster|Account|Partition|QOS|DefaultQOS): %r" % line[:120])
        out.append({"cluster": p[0], "account": p[1], "partition": p[2] or None,
                    "qos": [q for q in p[3].split(",") if q], "default_qos": p[4] or None})
    if not out:
        raise ValueError("no association lines")
    return out


def parse_default_account(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) != 1 or "|" in lines[0]:
        raise ValueError("expected one line with the default account, got %d" % len(lines))
    return lines[0]


def _int_or(v):
    return int(v) if re.fullmatch(r"\d+", v or "") else v


def _mb(v):
    """A SLURM memory field in MB: a number, "unlimited", or None when the field is absent."""
    if v is None:
        return None
    if v.isdigit():
        return int(v)
    if v.upper() == "UNLIMITED":
        return "unlimited"
    raise ValueError("unrecognised memory value %r" % v)


def parse_partitions(text):
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        f = dict(t.split("=", 1) for t in line.split() if "=" in t)
        if "PartitionName" not in f:
            raise ValueError("no PartitionName in %r" % line[:120])
        p = {"name": f["PartitionName"], "default": f.get("Default") == "YES", "state": f.get("State"),
             "max_time_h": slurm_hours(f["MaxTime"]) if "MaxTime" in f else None,
             "default_time_h": slurm_hours(f["DefaultTime"]) if "DefaultTime" in f else None,
             "qos": None if f.get("QoS") in (None, "N/A") else f["QoS"],
             "def_mem_per_cpu_mb": _mb(f.get("DefMemPerCPU")), "def_mem_per_node_mb": _mb(f.get("DefMemPerNode")),
             "max_mem_per_node_mb": _mb(f.get("MaxMemPerNode")),
             "nodes": _int_or(f.get("TotalNodes")), "cores": _int_or(f.get("TotalCPUs"))}
        out.append(p)
    if not out:
        raise ValueError("no partition lines")
    return out


def parse_gres_gpus(gres):
    gpus = []
    for item in re.split(r",(?![^(]*\))", gres):
        m = re.fullmatch(r"gpu(?::([^:(]+))?:(\d+)(?:\(.*\))?", item.strip())
        if m:
            gpus.append({"type": m.group(1), "per_node": int(m.group(2))})
    return gpus


def parse_sinfo_nodes(text):
    """sinfo -h -e -o '%R|%c|%m|%G|%D' -> partition -> node groups."""
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        p = line.split("|")
        if len(p) != 5 or not (p[1].isdigit() and p[2].isdigit() and p[4].isdigit()):
            raise ValueError("expected partition|cores|memory MB|gres|nodes with whole numbers: %r" % line[:120])
        gres = None if p[3] in ("(null)", "") else p[3]
        out.setdefault(p[0], []).append({"nodes": int(p[4]), "cores": int(p[1]), "memory_mb": int(p[2]),
                                         "gres": gres, "gpus": parse_gres_gpus(gres) if gres else []})
    if not out:
        raise ValueError("no node lines")
    return out


def _tres(s):
    d = {}
    for item in s.split(","):
        if item:
            k, _, v = item.partition("=")
            d[k] = _int_or(v)
    return d


def parse_qos(text):
    out = []
    for line in text.splitlines():
        if not line.strip():
            continue
        p = line.split("|")
        if len(p) != 5:
            raise ValueError("expected 5 fields (Name|MaxWall|GrpTRES|MaxTRESPU|MaxJobsPU): %r" % line[:120])
        if p[4] and not p[4].isdigit():
            raise ValueError("MaxJobsPU is not a number: %r" % p[4])
        out.append({"name": p[0], "max_wall_h": slurm_hours(p[1]), "group_limits": _tres(p[2]),
                    "per_user_limits": _tres(p[3]), "max_jobs_per_user": int(p[4]) if p[4] else "none"})
    return out


def parse_slurm_node(res):
    """True when this host is a node of the cluster, False when scontrol says it is not."""
    if res.rc == 0 and re.search(r"^NodeName=\S+", res.out, re.M):
        return True
    m = re.search(r"Node \S+ not found", res.out + res.err)
    if m and not res.error:
        return False
    raise ValueError(res.problem() or "unrecognised output of scontrol show node")


VERSION_RE = {
    # PBS Professional / OpenPBS Reference Guide, qstat: "qstat --version" prints "pbs_version = <version>"
    "pbs": (["qstat", "--version"], r"^pbs_version\s*=\s*(\S+)"),
    # IBM Spectrum LSF command reference, lsid: the first line names the product and version
    "lsf": (["lsid"], r"^(?:IBM Spectrum LSF|IBM Platform LSF|Platform LSF)\D*?(\d+(?:\.\d+)+)"),
    # Grid Engine qstat -help: the first line is the product and version, e.g. "SGE 8.1.9"
    "sge": (["qstat", "-help"], r"^(?:SGE|UGE|OGS/GE|GE)\s+(\S+)"),
    # HTCondor manual, condor_version: "$CondorVersion: <version> <date> ... $"
    "htcondor": (["condor_version"], r"^\$CondorVersion:\s*(\S+)"),
    # flux-core, flux version: a line "commands:  <version>"
    "flux": (["flux", "version"], r"^commands:\s+(\S+)"),
}


def parse_version(kind, res):
    if res.problem():
        raise ValueError(res.problem())
    m = re.search(VERSION_RE[kind][1], res.out + "\n" + res.err, re.M)
    if not m:
        raise ValueError("unrecognised version output")
    return m.group(1)


def parse_dotted_version(res):
    if res.problem():
        raise ValueError(res.problem())
    text = (res.out.strip() or res.err.strip()).splitlines()
    m = re.search(r"\d+\.\d+(?:\.\d+)*(?:[-+][\w.]+)?", text[0] if text else "")
    if not m:
        raise ValueError("no version number in the first line")
    return m.group(0)


def parse_python_version(res):
    if res.problem():
        raise ValueError(res.problem())
    m = re.search(r"^Python (\S+)", res.out + res.err, re.M)
    if not m:
        raise ValueError("no 'Python X.Y' line")
    return m.group(1)


def parse_module_avail(res):
    """Lmod / Environment Modules terse avail or spider: module names, directory headers dropped.
    Lmod 9 prints the list as shell code on stdout (echo '...';); older versions print plain lines on stderr."""
    if res.problem():
        raise ValueError(res.problem())
    lines = re.findall(r"^echo '(.*)';$", res.out, re.M)
    if not lines:
        lines = res.err.splitlines()
    names = []
    for l in lines:
        l = l.strip()
        if not l or l.endswith(":"):
            continue
        if re.search(r"\s", l) and not re.fullmatch(r"\S+\s+\((?:D|L|default)\)", l):
            raise ValueError("unrecognised module line: %r" % l[:100])
        names.append(l)
    return names


def parse_conda_envs(text, conda_path, root_hint):
    d = json.loads(text)
    if not isinstance(d, dict) or not isinstance(d.get("envs"), list):
        raise ValueError("no envs list in conda's JSON")
    root = d.get("root_prefix") or root_hint
    out = []
    for p in d["envs"]:
        if p == root:
            name = "base"
        elif os.path.basename(os.path.dirname(p)) == "envs":
            name = os.path.basename(p)
        else:
            name = None
        out.append({"name": name, "path": p})
    return out


def parse_ssh_hosts(text):
    hosts = []
    for line in text.splitlines():
        m = re.match(r"^\s*Host\s+(.*)$", line, re.I)
        if m:
            for h in m.group(1).split():
                if not re.search(r"[*?!]", h) and h not in hosts:
                    hosts.append(h)
    return hosts


def cgroup2_cpu(text):
    p = text.split()
    if len(p) != 2 or not p[1].isdigit() or not (p[0] == "max" or p[0].isdigit()):
        raise ValueError("unrecognised cpu.max %r" % text.strip())
    return "unlimited" if p[0] == "max" else _num(int(p[0]) / int(p[1]))


def cgroup2_mem(text):
    t = text.strip()
    if t == "max":
        return "unlimited"
    if not t.isdigit():
        raise ValueError("unrecognised memory.max %r" % t)
    return int(t) // (1 << 20)


def _num(x):
    x = round(x, 3)
    return int(x) if x == int(x) else x


def cgroup1_cpu(quota, period):
    q, p = quota.strip(), period.strip()
    if not re.fullmatch(r"-?\d+", q) or not p.isdigit():
        raise ValueError("unrecognised cpu.cfs_quota_us / cpu.cfs_period_us %r %r" % (q, p))
    return "unlimited" if int(q) < 0 else _num(int(q) / int(p))


def cgroup1_mem(text):
    t = text.strip()
    if not t.isdigit():
        raise ValueError("unrecognised memory.limit_in_bytes %r" % t)
    return "unlimited" if int(t) >= (1 << 62) else int(t) // (1 << 20)


def _lt(a, b):
    """a is a tighter limit than b (numbers beat "unlimited")."""
    if not isinstance(a, (int, float)):
        return False
    return not isinstance(b, (int, float)) or a < b


# ---------------------------------------------------------------- the probe

class Probe:
    def __init__(self, src):
        self.src = src
        self.errors = []

    def err(self, fact, source, error):
        self.errors.append({"fact": fact, "source": source, "error": str(error)})

    def guard(self, fact, fn, default=None):
        try:
            return fn()
        except NotRecorded as e:
            self.err(fact, "record", e)
        except Exception as e:  # noqa: BLE001 - one fact never stops the run
            self.err(fact, "probe", "%s: %s" % (type(e).__name__, e))
        return default

    def fact(self, name, fn):
        """One fact block; if it fails, the fact keeps its keys with null values and the error is listed."""
        return self.guard(name, fn, None) or {k: (list(v) if isinstance(v, list) else v)
                                               for k, v in SHAPES[name].items()}

    def cmd_fact(self, fact, key, argv, parse, **kw):
        """Run a command and parse it; (value, source); value None with an error when either fails."""
        try:
            res = self.src.cmd(key, argv, **kw)
        except NotRecorded as e:
            self.err(fact, " ".join(argv), e)
            return None, " ".join(argv)
        try:
            return parse(res), res.source
        except Exception as e:  # noqa: BLE001
            self.err(fact, res.source, e)
            return None, res.source

    def file_fact(self, fact, key, path, parse, absent_ok=False, **kw):
        try:
            text, error = self.src.read(key, path, **kw)
        except NotRecorded as e:
            self.err(fact, path, e)
            return None
        if error:
            if not (absent_ok and error == "absent"):
                self.err(fact, path, error)
            return None
        try:
            return parse(text)
        except Exception as e:  # noqa: BLE001
            self.err(fact, path, e)
            return None

    def run(self, modules=None, net=False):
        s = self.src
        f = {"probe": FORMAT}
        opts = self.guard("options", lambda: s.value("options", lambda: {"modules": modules or [], "net": bool(net)}),
                          {"modules": [], "net": False})
        f["time"] = self.guard("time", lambda: s.value("time", lambda: datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        plat = self.guard("os", lambda: s.value("platform", lambda: {
            "system": platform.system(), "release": platform.release(), "machine": platform.machine(),
            "hostname": socket.gethostname()}), {})
        env = self.guard("environment", lambda: s.value("env", lambda: {
            k: os.environ[k] for k in ENV_KEYS if k in os.environ}), {})
        home = self.guard("home", lambda: s.value("home", lambda: os.path.expanduser("~")))
        user = self.guard("user", lambda: s.value("user", getpass.getuser))
        which = self.guard("which", lambda: s.value("which", lambda: {n: shutil.which(n) for n in WHICH}), {})
        system = plat.get("system")

        g = self.fact
        f["host"] = g("host", lambda: self.host(plat, which))
        f["os"] = g("os", lambda: self.os_fact(plat, which, system))
        f["cpu"], f["memory_mb"] = self.guard("cpu", lambda: self.cpu_mem(which, system),
                                              (dict(SHAPES["cpu"]), dict(SHAPES["memory_mb"])))
        f["gpus"] = g("gpus", lambda: self.gpus(which))
        f["users_logged_in"] = g("users_logged_in", lambda: self.users(which))
        f["job"] = g("job", lambda: self.job(env))
        sched = g("scheduler", lambda: self.scheduler(which, user, f["host"]["short"], f["job"]))
        f["node_role"] = sched.pop("_node_role", None) or {
            "value": "compute" if f["job"].get("kind") else "unknown",
            "evidence": "inside a job" if f["job"].get("kind") else "the scheduler facts failed", "source": None}
        f["limits"] = g("limits", lambda: self.limits(system))
        f["scheduler"] = sched
        f["modules"] = g("modules", lambda: self.modules(env, opts.get("modules") or []))
        f["conda"] = g("conda", lambda: self.conda(env, which, home))
        f["containers"] = g("containers", lambda: self.containers(which))
        f["storage"] = g("storage", lambda: self.storage(env, home, which))
        f["python"] = g("python", lambda: self.python(which))
        f["ssh_hosts"] = g("ssh_hosts", lambda: self.ssh(home))
        if opts.get("net"):
            net = self.guard("internet", lambda: s.value("internet", lambda: head_request("https://github.com")), {})
            f["internet"] = {k: net.get(k) for k in ("ok", "status", "seconds", "error")}
            f["internet"] = dict(checked=True, **f["internet"], source="HEAD https://github.com (3 s timeout)")
        else:
            f["internet"] = {"checked": False, "source": "not asked (--net)"}
        total = self.guard("timing", lambda: s.value("run_seconds", lambda: None))
        secs = s.seconds()
        slow = max(sorted(secs), key=lambda k: secs[k][1]) if secs else None
        f["timing"] = {"seconds": total, "commands": len(secs),
                       "slowest": {"command": " ".join(shlex.quote(a) for a in secs[slow][0]),
                                   "seconds": secs[slow][1]} if slow else None}
        f["errors"] = self.errors
        return f

    # -- each fact

    def host(self, plat, which):
        name = plat.get("hostname") or ""
        full, src = None, "socket.gethostname()"
        if which.get("hostname"):
            full, src2 = self.cmd_fact("host.full", "hostname_f", ["hostname", "-f"], self._one_word)
            src = src2 if full else src
        if not full and "." in name:
            full = name
        return {"short": name.split(".")[0] or None, "full": full, "source": src}

    @staticmethod
    def _one_word(res):
        if res.problem():
            raise ValueError(res.problem())
        w = res.out.split()
        if len(w) != 1:
            raise ValueError("expected one name, got %r" % res.out[:100])
        return w[0]

    def os_fact(self, plat, which, system):
        d = {"system": system, "release": plat.get("release"), "distribution": None,
             "machine": plat.get("machine"), "source": "platform"}
        if system == "Linux":
            d["distribution"] = self.file_fact("os.distribution", "os_release", "/etc/os-release", parse_os_release)
            d["source"] = "platform, /etc/os-release"
        elif system == "Darwin":
            if which.get("sw_vers"):
                d["distribution"], src = self.cmd_fact("os.distribution", "sw_vers", ["sw_vers"], self._ok(parse_sw_vers))
                d["source"] = "platform, " + src
            else:
                self.err("os.distribution", "sw_vers", "not found")
        else:
            self.err("os.distribution", "probe", "no source for the distribution on %s" % system)
        return d

    @staticmethod
    def _ok(parse):
        def p(res):
            if res.problem():
                raise ValueError(res.problem())
            return parse(res.out)
        return p

    def cpu_mem(self, which, system):
        s = self.src
        counts = self.guard("cpu", lambda: s.value("cpu_count", lambda: {
            "logical": os.cpu_count(),
            "affinity": len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None}), {})
        cpu = {"logical_cores": counts.get("logical"), "usable_cores": counts.get("affinity"), "model": None,
               "source": "os.cpu_count(), os.sched_getaffinity(0)"}
        mem = {"value": None, "source": None}
        if system == "Linux":
            cpu["model"] = self.file_fact("cpu.model", "cpuinfo", "/proc/cpuinfo", parse_cpuinfo_model,
                                          limit_block=True, note="first processor block")
            cpu["source"] += ", /proc/cpuinfo"
            mem = {"value": self.file_fact("memory_mb", "meminfo", "/proc/meminfo", parse_meminfo_mb),
                   "source": "/proc/meminfo MemTotal"}
        elif system == "Darwin" and which.get("sysctl"):
            v, src = self.cmd_fact("cpu", "sysctl", ["sysctl", "hw.logicalcpu", "hw.memsize", "machdep.cpu.brand_string"],
                                   self._ok(parse_sysctl))
            if v:
                cpu["model"] = v["model"]
                cpu["logical_cores"] = v["cores"]
            cpu["source"] = "os.cpu_count(), " + src
            mem = {"value": v["memory_mb"] if v else None, "source": "sysctl hw.memsize"}
        else:
            self.err("memory_mb", "probe", "no source for the memory on %s" % system)
        if cpu["usable_cores"] is None:
            self.err("cpu.usable_cores", "os.sched_getaffinity", "not available on %s" % system)
        return cpu, mem

    def gpus(self, which):
        if not which.get("nvidia-smi"):
            return {"value": [], "note": "nvidia-smi not found", "source": "PATH"}
        argv = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
        v, src = self.cmd_fact("gpus", "nvidia_smi", argv, parse_nvidia_smi)
        if v is None:
            return {"value": None, "note": None, "source": src}
        return {"value": v[0], "note": v[1], "source": src}

    def users(self, which):
        if not which.get("who"):
            self.err("users_logged_in", "who", "not found")
            return {"value": None, "source": "who"}
        v, src = self.cmd_fact("users_logged_in", "who", ["who"], self._ok(parse_who_count), keep=keep_who,
                               note="user names replaced by u1, u2, ...; the rest of each line dropped")
        return {"value": v, "source": src}

    def job(self, env):
        for kind, var, also in JOB_VARS:
            if var in env and (also is None or also in env):
                cores, mem, srcs = None, None, [var]
                num = lambda k: int(env[k]) if re.fullmatch(r"\d+", env.get(k, "")) else None
                if kind == "slurm":
                    cores = num("SLURM_CPUS_ON_NODE")
                    srcs.append("SLURM_CPUS_ON_NODE")
                    if num("SLURM_MEM_PER_NODE") is not None:
                        mem = num("SLURM_MEM_PER_NODE")
                        srcs.append("SLURM_MEM_PER_NODE")
                    elif num("SLURM_MEM_PER_CPU") is not None and cores is not None:
                        mem = num("SLURM_MEM_PER_CPU") * cores
                        srcs.append("SLURM_MEM_PER_CPU x SLURM_CPUS_ON_NODE")
                elif kind == "pbs":
                    cores = num("NCPUS") if num("NCPUS") is not None else num("PBS_NP")
                    srcs.append("NCPUS or PBS_NP")
                elif kind == "lsf":
                    cores = num("LSB_DJOB_NUMPROC")
                    srcs.append("LSB_DJOB_NUMPROC")
                elif kind == "sge":
                    cores = num("NSLOTS")
                    srcs.append("SGE_ROOT, NSLOTS")
                return {"kind": kind, "id": env[var], "cores": cores, "memory_mb": mem,
                        "source": "environment: " + ", ".join(srcs)}
        return {"kind": None, "id": None, "cores": None, "memory_mb": None,
                "source": "environment: no job variable (%s)" % ", ".join(v for _, v, _ in JOB_VARS)}

    def node_role(self, job, sched, is_node):
        if job.get("kind"):
            return {"value": "compute", "evidence": "inside a %s job (%s)" % (job["kind"], job["id"]),
                    "source": job["source"]}
        kind = sched.get("kind")
        if kind is None and not sched.get("commands"):
            return {"value": "standalone", "evidence": "no scheduler command and no job", "source": "PATH, environment"}
        if kind == "slurm":
            if is_node is True:
                return {"value": "compute", "evidence": "this host is a node of the SLURM cluster, outside a job",
                        "source": "scontrol -o show node"}
            if is_node is False:
                return {"value": "login", "evidence": "SLURM is here and this host is not one of its nodes",
                        "source": "scontrol -o show node"}
            return {"value": "unknown", "evidence": "scontrol could not say whether this host is a node",
                    "source": "scontrol -o show node"}
        return {"value": "unknown", "evidence": "scheduler %s: whether this host is one of its nodes is not checked"
                % (kind or "of unknown kind"), "source": "PATH"}

    def scheduler(self, which, user, short, job):
        s = self.src
        cmds = {n: which[n] for n in SCHED_COMMANDS if which.get(n)}
        info = {}
        for n in cmds:
            info[n] = self.guard("scheduler.commands", lambda n=n: s.value("exe." + n, lambda: exe_info(cmds[n])), {})
        compat = sorted(n for n in ("qsub", "qstat", "pbsnodes", "qmgr") if n in cmds and info[n].get("mentions_slurm"))
        native = lambda names: any(n in cmds and n not in compat for n in names)
        found = []
        if "sbatch" in cmds or "sinfo" in cmds or "scontrol" in cmds:
            found.append("slurm")
        if native(("bsub", "bqueues", "lsid")):
            found.append("lsf")
        if native(("qconf", "qhost")):
            found.append("sge")
        if native(("pbsnodes", "qmgr")):
            found.append("pbs")
        if native(("condor_submit", "condor_q")):
            found.append("htcondor")
        if "flux" in cmds:
            found.append("flux")
        if "pjsub" in cmds:
            found.append("pjm")
        d = {"kind": found[0] if found else None, "also_found": found[1:], "commands": cmds,
             "compat_commands": compat, "submit": None, "cluster": None, "version": None, "slurm": None,
             "source": "PATH"}
        if not found and native(("qsub", "qstat")):
            d["kind"] = "unknown"
            self.err("scheduler.kind", "PATH", "qsub and qstat found, but neither PBS nor Grid Engine identified")
        kind = d["kind"]
        if kind is None:
            d["kind"] = "none"
            # a scheduler whose commands are not on PATH (a login profile adds them, pi started without it)
            try:
                d["outside_path"] = s.value("scheduler_signs", lambda: scheduler_signs(dict(os.environ)))
            except NotRecorded:
                d["outside_path"] = []
            d["_node_role"] = self.node_role(job, {"kind": None, "commands": cmds}, None)
            return d
        submit = {"slurm": "sbatch", "lsf": "bsub", "sge": "qsub", "pbs": "qsub", "htcondor": "condor_submit",
                  "flux": "flux", "pjm": "pjsub", "unknown": "qsub"}[kind]
        if submit in cmds:
            d["submit"] = self.submit_info(submit, info[submit])
        if kind == "slurm":
            self.slurm(d, user)
            is_node = None
            if not job.get("kind") and "scontrol" in cmds:
                is_node, _ = self.cmd_fact("node_role", "scontrol_node", ["scontrol", "-o", "show", "node", short],
                                           parse_slurm_node, keep=keep_node, keep_err=keep_node,
                                           note="NodeName field or the not-found line only")
            d["_node_role"] = self.node_role(job, d, is_node)
        else:
            if kind in VERSION_RE and VERSION_RE[kind][0][0] in cmds:
                d["version"], _ = self.cmd_fact("scheduler.version", "sched_version", VERSION_RE[kind][0],
                                                lambda r: parse_version(kind, r))
            d["_node_role"] = self.node_role(job, d, None)
        return d

    def submit_info(self, name, info):
        out = {"command": name, "path": info.get("path"), "wrapper": None, "evidence": None}
        t = info.get("type")
        if info.get("error"):
            self.err("scheduler.submit.wrapper", info.get("path"), info["error"])
        elif t == "script":
            out["wrapper"] = True
            via = (" is a link to %s," % info["real"]) if info.get("link") else " is"
            out["evidence"] = "%s%s a script (#!%s)" % (info["path"], via, info.get("interpreter"))
        elif t == "binary":
            out["wrapper"] = False
            via = (" is a link to %s," % info["real"]) if info.get("link") else " is"
            out["evidence"] = "%s%s a binary" % (info["path"], via)
        else:
            self.err("scheduler.submit.wrapper", info.get("path"), "neither a script nor a known binary format")
        return out

    def slurm(self, d, user):
        v, src = self.cmd_fact("scheduler.cluster", "scontrol_config", ["scontrol", "show", "config"],
                               self._ok(parse_scontrol_config), keep=keep_config,
                               note="ClusterName and SLURM_VERSION lines only")
        srcs = [src]
        if v:
            d["cluster"], d["version"] = v
        sl = {"default_account": None, "associations": None, "partitions": None, "qos": None}
        if user:
            sl["associations"], src = self.cmd_fact(
                "scheduler.slurm.associations", "sacctmgr_assoc",
                ["sacctmgr", "-nP", "show", "associations", "user=" + user, "format=Cluster,Account,Partition,QOS,DefaultQOS"],
                self._ok(parse_assoc))
            srcs.append(src)
            sl["default_account"], src = self.cmd_fact(
                "scheduler.slurm.default_account", "sacctmgr_user",
                ["sacctmgr", "-nP", "show", "user", user, "format=DefaultAccount"], self._ok(parse_default_account))
            srcs.append(src)
        else:
            self.err("scheduler.slurm.associations", "getpass.getuser()", "no user name")
        parts, src = self.cmd_fact("scheduler.slurm.partitions", "scontrol_partitions",
                                   ["scontrol", "-o", "show", "partition"], self._ok(parse_partitions),
                                   keep=keep_fields(PARTITION_FIELDS), note="fields " + ",".join(PARTITION_FIELDS))
        srcs.append(src)
        nodes, src = self.cmd_fact("scheduler.slurm.partitions", "sinfo_nodes",
                                   ["sinfo", "-h", "-e", "-o", "%R|%c|%m|%G|%D"], self._ok(parse_sinfo_nodes))
        srcs.append(src)
        if parts is not None:
            for p in parts:
                p["node_groups"] = None if nodes is None else nodes.get(p["name"], [])
        sl["partitions"] = parts
        names = []
        for a in sl["associations"] or []:
            names += a["qos"]
        for p in parts or []:
            if p["qos"]:
                names.append(p["qos"])
        names = sorted(set(names))
        if names:
            sl["qos"], src = self.cmd_fact(
                "scheduler.slurm.qos", "sacctmgr_qos",
                ["sacctmgr", "-nP", "show", "qos", "where", "name=" + ",".join(names),
                 "format=Name,MaxWall,GrpTRES,MaxTRESPU,MaxJobsPU"], self._ok(parse_qos))
            srcs.append(src)
        elif sl["associations"] is not None:
            sl["qos"] = []
        d["slurm"] = sl
        d["source"] = "PATH, " + "; ".join(srcs)

    def limits(self, system):
        out = {"cgroup": None, "rlimit_cpu_s": None, "rlimit_as_mb": None, "source": None}
        srcs = []
        if system == "Linux":
            out["cgroup"] = self.guard("limits.cgroup", self.cgroup)
            srcs.append("/proc/self/cgroup, /sys/fs/cgroup")
        rl = self.guard("limits.rlimit", lambda: self.src.value("rlimits", rlimits))
        if rl:
            inf = rl["infinity"]

            def conv(pair, div):
                if pair is None:
                    return None
                return {k: ("unlimited" if v == inf or v < 0 else v // div) for k, v in zip(("soft", "hard"), pair)}
            out["rlimit_cpu_s"] = conv(rl.get("RLIMIT_CPU"), 1)
            out["rlimit_as_mb"] = conv(rl.get("RLIMIT_AS"), 1 << 20)
            srcs.append("resource.getrlimit")
        else:
            self.err("limits.rlimit", "resource", "no resource module on %s" % system)
        out["source"] = ", ".join(srcs)
        return out

    def cgroup(self):
        s = self.src
        text, error = s.read("proc_self_cgroup", "/proc/self/cgroup")
        if error:
            raise ValueError("/proc/self/cgroup: " + error)
        lines = [l.split(":", 2) for l in text.splitlines() if l.count(":") >= 2]
        unified = [l[2] for l in lines if l[0] == "0" and l[1] == ""]
        ctrl, cerr = s.read("cgroup2_controllers", "/sys/fs/cgroup/cgroup.controllers")
        if unified and not cerr:
            return self._cgroup_chain(2, unified[0], {"cpu": "/sys/fs/cgroup", "memory": "/sys/fs/cgroup"})
        v1 = {}
        for _, names, path in lines:
            for n in names.split(","):
                if n in ("cpu", "memory"):
                    v1[n] = ("/sys/fs/cgroup/" + names, path)
        if not v1:
            raise ValueError("no cgroup v2 (0::) line with /sys/fs/cgroup/cgroup.controllers, and no v1 cpu or memory line")
        return self._cgroup_chain(1, v1, None)

    def _cgroup_chain(self, version, path_or_map, roots):
        """Limits of this process's cgroup, of its user slice and the tightest over every ancestor."""
        s = self.src

        def ancestors(p):
            p = p.rstrip("/") or "/"
            chain = [p]
            while p != "/":
                p = os.path.dirname(p) or "/"
                chain.append(p)
            return chain

        def read_limit(kind, i, base, cg):
            d = base.rstrip("/") + (cg if cg != "/" else "")
            if version == 2:
                name = "cpu.max" if kind == "cpu" else "memory.max"
                text, error = s.read("cg%d.%s.%d" % (version, kind, i), d + "/" + name)
                if error == "absent":
                    return "unlimited", None  # no interface file: no limit at this level
                if error:
                    return None, "%s/%s: %s" % (d, name, error)
                try:
                    return (cgroup2_cpu(text) if kind == "cpu" else cgroup2_mem(text)), None
                except ValueError as e:
                    return None, "%s/%s: %s" % (d, name, e)
            if kind == "cpu":
                q, e1 = s.read("cg1.cpu_quota.%d" % i, d + "/cpu.cfs_quota_us")
                per, e2 = s.read("cg1.cpu_period.%d" % i, d + "/cpu.cfs_period_us")
                if e1 == "absent" and e2 == "absent":
                    return "unlimited", None
                if e1 or e2:
                    return None, "%s/cpu.cfs_quota_us, cpu.cfs_period_us: %s" % (d, e1 or e2)
                try:
                    return cgroup1_cpu(q, per), None
                except ValueError as e:
                    return None, "%s: %s" % (d, e)
            text, error = s.read("cg1.memory.%d" % i, d + "/memory.limit_in_bytes")
            if error == "absent":
                return "unlimited", None
            if error:
                return None, "%s/memory.limit_in_bytes: %s" % (d, error)
            try:
                return cgroup1_mem(text), None
            except ValueError as e:
                return None, "%s: %s" % (d, e)

        res = {"version": version, "own": {}, "user_slice": None, "effective": {}}
        for kind in ("cpu", "memory"):
            if version == 2:
                base, path = roots[kind], path_or_map
            elif kind in path_or_map:
                base, path = path_or_map[kind]
            else:
                self.err("limits.cgroup", "/proc/self/cgroup", "no v1 %s controller line" % kind)
                continue
            field = "cpu_cores" if kind == "cpu" else "memory_mb"
            best, best_from = "unlimited", None
            for i, cg in enumerate(ancestors(path)):
                val, error = read_limit(kind, i, base, cg)
                if error:
                    self.err("limits.cgroup", base + cg, error)
                    best = None  # a level that cannot be read leaves the tightest limit unknown
                if i == 0:
                    res["own"]["path"] = cg
                    res["own"][field] = val
                if re.search(r"/user-\d+\.slice$", cg):
                    res["user_slice"] = res["user_slice"] or {"path": cg}
                    res["user_slice"][field] = val
                if val is not None and best is not None and _lt(val, best):
                    best, best_from = val, cg
            res["effective"][field] = best
            res["effective"][field.split("_")[0] + "_from"] = best_from
        return res

    def modules(self, env, asked):
        s = self.src
        cands = []
        if env.get("LMOD_CMD"):
            cands.append(env["LMOD_CMD"])
        mh = env.get("MODULESHOME")
        if mh:
            cands += [mh + "/libexec/lmod", mh + "/libexec/modulecmd.tcl", mh + "/bin/modulecmd"]
        cands += list(MODULE_FIXED)
        cands = [p for i, p in enumerate(cands) if p not in cands[:i]]
        exists = s.value("module_files", lambda: {p: os.path.exists(p) for p in cands})
        d = {"system": "none", "command": None, "set_up": False, "found": {}, "evidence": None,
             "source": "environment (LMOD_CMD, MODULESHOME), " + ", ".join(cands)}
        lm = env.get("LMOD_CMD")
        if lm and exists.get(lm):
            d.update(system="lmod", command=lm, set_up=True, evidence="LMOD_CMD")
        elif mh and exists.get(mh + "/libexec/lmod"):
            d.update(system="lmod", command=mh + "/libexec/lmod", set_up=True, evidence="MODULESHOME")
        elif mh and (exists.get(mh + "/libexec/modulecmd.tcl") or exists.get(mh + "/bin/modulecmd")):
            c = mh + "/libexec/modulecmd.tcl" if exists.get(mh + "/libexec/modulecmd.tcl") else mh + "/bin/modulecmd"
            d.update(system="tcl", command=c, set_up=True, evidence="MODULESHOME")
        else:
            for p in MODULE_FIXED:
                if exists.get(p) and p.endswith("/lmod"):
                    d.update(system="lmod", command=p, evidence=p + " (not set up in this shell)")
                    break
                if exists.get(p) and p.endswith("modulecmd.tcl"):
                    d.update(system="tcl", command=p, evidence=p + " (not set up in this shell)")
                    break
            else:
                inits = [p for p in MODULE_FIXED if p.startswith("/etc/profile.d/") and exists.get(p)]
                if inits:
                    d["system"] = None
                    self.err("modules", ", ".join(inits), "a module init script exists but no module command was found")
                else:
                    d["evidence"] = "no LMOD_CMD, no MODULESHOME, none of the usual files"
        if asked:
            if not (d["command"] and d["set_up"]):
                for n in asked:
                    d["found"][n] = None
                self.err("modules.found", "probe", "the module system is %s in this shell: names not searched"
                         % ("not set up" if d["command"] else "absent"))
            else:
                for n in asked:
                    d["found"][n] = self.module_find(d["command"], n)
        return d

    def module_find(self, command, name):
        argv = [command, "bash", "-t", "avail", name]
        v, _ = self.cmd_fact("modules.found", "module_avail." + name, argv, parse_module_avail,
                             keep=keep_lmod_out, note="echo lines only")
        if v == []:
            argv = [command, "bash", "-t", "spider", name]
            v, _ = self.cmd_fact("modules.found", "module_spider." + name, argv, parse_module_avail,
                                 keep=keep_lmod_out, note="echo lines only")
        return v

    def conda(self, env, which, home):
        s = self.src
        order = [which.get("conda"), which.get("mamba"), env.get("CONDA_EXE")]
        for h in CONDA_HOMES:
            if home:
                order += [os.path.join(home, h, "bin", "conda"), os.path.join(home, h, "bin", "mamba")]
        order = [p for i, p in enumerate(order) if p and p not in order[:i]]
        real = s.value("conda_candidates", lambda: {
            p: (os.path.realpath(p) if os.path.isfile(p) and os.access(p, os.X_OK) else None) for p in order})
        exes, seen = [], set()
        for p in order:
            r = real.get(p)
            if r and r not in seen:
                seen.add(r)
                exes.append({"path": p, "kind": "mamba" if os.path.basename(p) == "mamba" else "conda"})
        d = {"executables": exes, "environments": None,
             "source": "PATH, CONDA_EXE, ~/{%s}/bin" % ",".join(CONDA_HOMES)}
        conda = next((e["path"] for e in exes if e["kind"] == "conda"), None)
        if conda:
            root = os.path.dirname(os.path.dirname(conda))
            d["environments"], src = self.cmd_fact(
                "conda.environments", "conda_envs", [conda, "env", "list", "--json"],
                self._ok(lambda t: parse_conda_envs(t, conda, root)), keep=keep_conda,
                note="JSON keys envs and root_prefix only")
            d["source"] += "; " + src
        else:
            d["environments"] = []
        return d

    def containers(self, which):
        found = []
        for n in CONTAINERS:
            if which.get(n):
                argv = [n] + CONTAINER_VERSION.get(n, ["--version"])
                v, _ = self.cmd_fact("containers." + n, "container_version." + n, argv, parse_dotted_version)
                found.append({"name": n, "path": which[n], "version": v})
        return {"found": found, "looked_for": list(CONTAINERS), "source": "PATH; <name> --version"}

    def storage(self, env, home, which):
        s = self.src
        paths = {"home": home, "scratch": env.get("SCRATCH"), "tmpdir": env.get("TMPDIR"), "tmp": "/tmp"}
        st = s.value("statvfs", lambda: {k: statvfs(p) for k, p in paths.items() if p})
        d = {}
        for k in ("home", "scratch", "tmpdir", "tmp"):
            v = st.get(k)
            if v is None:
                d[k] = None
            elif v.get("error"):
                self.err("storage." + k, v["path"], v["error"])
                d[k] = {"path": v["path"], "free_gb": None}
            else:
                d[k] = {"path": v["path"], "free_gb": round(v["free_bytes"] / (1 << 30), 1)}
        d["quota"], d["source"] = None, "os.statvfs; GB = 2^30 bytes; "
        if which.get("quota"):
            d["quota"], src = self.cmd_fact("storage.quota", "quota", ["quota", "-s"], self._quota)
            d["source"] += src
        else:
            d["source"] += "quota not found"
        return d

    @staticmethod
    def _quota(res):
        if res.problem():
            raise ValueError(res.problem())
        if not res.out.strip():
            raise ValueError("no output")
        return res.out.rstrip("\n")

    def python(self, which):
        s = self.src
        this = s.value("python", lambda: {"path": sys.executable, "version": platform.python_version()})
        d = {"this": this, "path_python3": None, "source": "sys.executable; PATH"}
        p = which.get("python3")
        if p:
            v, src = self.cmd_fact("python.path_python3", "python3_version", [p, "--version"], parse_python_version)
            d["path_python3"] = {"path": p, "version": v}
        return d

    def ssh(self, home):
        if not home:
            return {"value": None, "source": "~/.ssh/config"}
        path = os.path.join(home, ".ssh", "config")
        try:
            text, error = self.src.read("ssh_config", path, keep=keep_ssh, note="Host lines only")
        except NotRecorded as e:
            self.err("ssh_hosts", path, e)
            return {"value": None, "source": path}
        if error == "absent":
            return {"value": [], "source": path + " (absent)"}
        if error:
            self.err("ssh_hosts", path, error)
            return {"value": None, "source": path}
        return {"value": parse_ssh_hosts(text), "source": path}


# ---------------------------------------------------------------- output

def summary(f):
    def g(d, *keys):
        for k in keys:
            if not isinstance(d, dict):
                return None
            d = d.get(k)
        return d
    lines = []
    h, o = f.get("host") or {}, f.get("os") or {}
    lines.append("host: %s (%s), %s %s, %s, %s" % (h.get("short"), h.get("full"), o.get("system"), o.get("release"),
                                                   o.get("distribution"), o.get("machine")))
    c = f.get("cpu") or {}
    gp = g(f, "gpus", "value")
    lines.append("cpu: %s logical cores (%s usable here), %s; memory %s MB; gpus: %s" % (
        c.get("logical_cores"), c.get("usable_cores"), c.get("model"), g(f, "memory_mb", "value"),
        "not known" if gp is None else (", ".join("%s %s MB" % (x["name"], x["memory_mb"]) for x in gp) or "none")))
    j = f.get("job") or {}
    lines.append("role: %s (%s)%s" % (g(f, "node_role", "value"), g(f, "node_role", "evidence"),
                                      "; job %s %s, %s cores, %s MB" % (j["kind"], j["id"], j["cores"], j["memory_mb"])
                                      if j.get("kind") else ""))
    lim = f.get("limits") or {}
    cg = lim.get("cgroup") or {}
    eff = cg.get("effective") or {}
    lines.append("limits here: cgroup %s cores, %s MB; CPU time per process %s s" % (
        eff.get("cpu_cores"), eff.get("memory_mb"), g(lim, "rlimit_cpu_s", "soft")))
    sc = f.get("scheduler") or {}
    line = "scheduler: %s" % sc.get("kind")
    if sc.get("kind") not in (None, "none"):
        line += " %s, cluster %s" % (sc.get("version"), sc.get("cluster"))
        sub = sc.get("submit") or {}
        if sub:
            line += "; %s at %s%s" % (sub.get("command"), sub.get("path"), " is a wrapper" if sub.get("wrapper") else "")
        sl = sc.get("slurm") or {}
        if sl:
            accts = sorted({a["account"] for a in sl.get("associations") or []})
            line += "; %d accounts (default %s), %d partitions, %d qos" % (
                len(accts), sl.get("default_account"), len(sl.get("partitions") or []), len(sl.get("qos") or []))
    elif sc.get("outside_path"):
        line += "; a scheduler outside PATH: %s" % ", ".join("%s (%s)" % (x["sign"], x["scheduler"]) for x in sc["outside_path"])
    lines.append(line)
    m = f.get("modules") or {}
    found = "; ".join("%s: %s" % (k, ", ".join(v) if v else ("none" if v == [] else "not searched"))
                      for k, v in (m.get("found") or {}).items())
    lines.append("modules: %s%s%s" % (m.get("system"), " (%s)" % m["command"] if m.get("command") else "",
                                       "; " + found if found else ""))
    cd = f.get("conda") or {}
    ex = cd.get("executables") or []
    envs = cd.get("environments")
    lines.append("conda: %s%s" % (ex[0]["path"] if ex else "none",
                                  ", %d environments" % len(envs) if ex and envs is not None else ""))
    ct = g(f, "containers", "found")
    lines.append("containers: %s" % ("not known" if ct is None else (
        ", ".join("%s %s" % (x["name"], x["version"]) for x in ct) or "none")))
    st = f.get("storage") or {}
    parts = ["%s %s (%s GB free)" % (k, st[k]["path"], st[k]["free_gb"]) for k in ("home", "scratch", "tmpdir", "tmp")
             if st.get(k)]
    lines.append("storage: " + "; ".join(parts) + ("; quota -s given" if st.get("quota") else ""))
    py = f.get("python") or {}
    lines.append("python: %s %s; python3 on PATH: %s" % (g(py, "this", "path"), g(py, "this", "version"),
                                                         g(py, "path_python3", "path")))
    lines.append("users logged in: %s; ssh hosts: %d" % (g(f, "users_logged_in", "value"),
                                                         len(g(f, "ssh_hosts", "value") or [])))
    net = f.get("internet") or {}
    if net.get("checked"):
        lines.append("internet: %s" % ("yes" if net.get("ok") else "no (%s)" % net.get("error")))
    t = f.get("timing") or {}
    lines.append("run: %s s, %s commands, slowest %s" % (t.get("seconds"), t.get("commands"),
                                                       "%s (%s s)" % (t["slowest"]["command"], t["slowest"]["seconds"])
                                                       if t.get("slowest") else "none"))
    errs = f.get("errors") or []
    lines.append("errors: %d" % len(errs))
    for e in errs:
        lines.append("  %s: %s: %s" % (e["fact"], e["source"], e["error"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="probe.py", description="Measure this machine for molagent init.",
                                 allow_abbrev=False)
    ap.add_argument("--json", action="store_true", help="print the facts as JSON")
    ap.add_argument("--record", metavar="DIR", help="also save each command's output and each file read into DIR")
    ap.add_argument("--replay", metavar="DIR", help="compute the facts from a record folder; run nothing")
    ap.add_argument("--modules", nargs="+", metavar="NAME", help="also ask the module system for these names")
    ap.add_argument("--net", action="store_true", help="one HTTPS HEAD request to https://github.com, 3 s timeout")
    a = ap.parse_args(argv)
    if a.replay and (a.record or a.modules or a.net):
        ap.error("--replay takes its options from the record: no --record, --modules or --net with it")
    if a.record and os.path.isdir(a.record) and os.listdir(a.record):
        ap.error("--record %s: the folder is not empty" % a.record)
    src = Replay(a.replay) if a.replay else Live(a.record)
    t0 = time.monotonic()
    p = Probe(src)
    if isinstance(src, Live):
        # the run's total is the last value of a live run
        facts = p.run(a.modules, a.net)
        total = round(time.monotonic() - t0, 3)
        src.items["run_seconds"] = {"kind": "value", "value": total}
        facts["timing"]["seconds"] = total
        src.finish()
    else:
        facts = p.run()
    print(json.dumps(facts, indent=2) if a.json else summary(facts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
