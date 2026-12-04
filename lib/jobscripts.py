#!/usr/bin/env python3
"""jobscripts.py - read the user's job scripts: scheduler lines, module lines, and the line that starts each program.

Standard library only. Reads files, changes nothing, starts nothing.

  python3 lib/jobscripts.py --json PATH...                      files, or folders read whole (site/)
  python3 lib/jobscripts.py --json --home DIR [--skip DIR]...    job scripts under a home folder
                            [--depth N] [--tools DIR]

A job script is a file with #SBATCH or #PBS lines (#BSUB, #$, #PJM and #flux: lines are named, not read).
From each: account, partition, qos, time, nodes, tasks, cores, memory, GPUs, job name and output files from the
scheduler lines; the module lines in their order; the conda lines; the environment lines; and the line that starts
each program, matched to tools/<id>.md by its commands. Every value keeps its line and text. A line this reader does
not understand is kept and listed under "unread" with the reason.

In a folder given as PATH, a file with no scheduler line is read as a shell script when it is one (a #! line of a
shell, or a .sh, .bash, .zsh or .csh name): its module, conda, environment and program lines, as a job script's; a
LAMMPS input (an in.* or *.in name, or two or more lines that start with a LAMMPS command) is listed under
lammps_inputs with the styles it names; any other file is a document: listed, not read.
The home scan reads files with a scheduler line in their first 4 KB only, at most --depth folders deep, files of at
most 256 KB, skipping hidden folders, links to folders, the --skip folders and folders of installed software.
  python3 lib/jobscripts.py --json --folder DIR [--skip DIR]... [--depth N]
reads a folder the user names with the home scan's limits; there a file is a job script, a shell script or a LAMMPS
input as above, a document only by its name (.md, .txt, .html, .htm, .rst, .pdf), and anything else is passed over.
"""

import json
import os
import re
import shlex
import sys
import time

FORMAT = 1
MAX_BYTES = 256 * 1024     # a job script is small; a larger file is not read
HEAD_BYTES = 4096          # where a home scan looks for a scheduler line
MAX_FILES = 20000          # files a home scan looks at, at most
BUDGET_S = 20.0            # seconds a home scan may take
DEFAULT_DEPTH = 4
MAX_UNREAD = 200           # unread lines kept per script; the rest are counted
SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "dist-packages", "lib64", "proc"}

DIRECTIVES = (
    ("slurm", re.compile(r"^#SBATCH\b")),
    ("pbs", re.compile(r"^#PBS\b")),
    ("lsf", re.compile(r"^#BSUB\b")),
    ("sge", re.compile(r"^#\$\s")),
    ("pjm", re.compile(r"^#PJM\b")),
    ("flux", re.compile(r"^#flux:")),
)
READ_KINDS = ("slurm", "pbs")
HAS_DIRECTIVE = re.compile(rb"^(#SBATCH|#PBS)\b", re.M)

# SLURM options: the option names of each value
SLURM_OPTS = {
    "account": ("-A", "--account"),
    "partition": ("-p", "--partition"),
    "qos": ("-q", "--qos"),
    "time": ("-t", "--time"),
    "nodes": ("-N", "--nodes"),
    "ntasks": ("-n", "--ntasks"),
    "ntasks_per_node": ("--ntasks-per-node",),
    "cpus_per_task": ("-c", "--cpus-per-task"),
    "memory": ("--mem",),
    "memory_per_cpu": ("--mem-per-cpu",),
    "gres": ("--gres",),
    "gpus": ("-G", "--gpus"),
    "gpus_per_node": ("--gpus-per-node",),
    "job_name": ("-J", "--job-name"),
    "output": ("-o", "--output"),
    "error": ("-e", "--error"),
}
SLURM_FLAGS = {"--exclusive", "--requeue", "--no-requeue", "--hold", "--overcommit", "-O", "--contiguous",
               "--use-min-nodes", "--spread-job", "--test-only", "--wait", "-W", "--parsable", "--quiet", "-Q",
               "--verbose", "-v", "--oversubscribe", "-s", "--ignore-pbs"}

PBS_FLAGS = {"-V", "-h", "-z", "-I", "-X", "-f"}

LAUNCHERS = {"srun", "mpirun", "mpiexec", "mpiexec.hydra", "ibrun", "aprun", "jsrun", "orterun", "charmrun"}
LAUNCHER_FLAGS = {"--oversubscribe", "-oversubscribe", "--bind-to-core", "-v", "--verbose", "--exclusive", "-l",
                  "--label", "-u", "--unbuffered", "--allow-run-as-root", "-q", "--quiet", "--display-map",
                  "--report-bindings", "-prepend-rank", "--prepend-rank"}
LAUNCHER_TWO = {"--mca", "-mca", "-gmca", "--gmca", "-genv", "--genv", "-env", "--env"}
WRAPPERS = {"time", "exec", "nohup", "command", "builtin", "stdbuf", "nice", "ionice", "taskset", "numactl"}
SHELL = {"cd", "cp", "mv", "rm", "mkdir", "rmdir", "echo", "printf", "cat", "ln", "ls", "date", "hostname", "pwd",
         "touch", "sleep", "wait", "exit", "return", "set", "unset", "ulimit", "umask", "trap", "shift", "true",
         "false", "test", "[", "[[", "read", "sort", "head", "tail", "grep", "egrep", "sed", "awk", "cut", "tr",
         "wc", "tar", "gzip", "gunzip", "bzip2", "xz", "zip", "unzip", "find", "xargs", "tee", "chmod", "chown",
         "rsync", "scp", "sync", "du", "df", "basename", "dirname", "seq", "expr", "let", "local", "declare",
         "typeset", "readonly", "alias", "if", "then", "else", "elif", "fi", "for", "while", "until", "do",
         "done", "case", "esac", "function", "{", "}", "(", ")", ";;", "break", "continue", "uniq", "paste",
         "diff", "cmp", "md5sum", "sha256sum", "stat", "file", "realpath", "readlink", "mktemp", "whoami", "id",
         "env", "printenv", "which", "type", "hash", "nproc", "free", "uptime", "squeue", "sacct", "scontrol",
         "sinfo", "qstat", "scancel", "qdel", "sbatch", "qsub", "srun_wait", "module_list", "eval"}

SHELL_NAMES = (".sh", ".bash", ".zsh", ".csh", ".ksh")
SHEBANG = re.compile(r"^#!\s*(\S*/)?(env\s+)?(ba|z|k|da|c|tc)?sh\b")
DOC_NAMES = (".md", ".txt", ".html", ".htm", ".rst", ".pdf")
LAMMPS_START = re.compile(r"^\s*(units|atom_style|pair_style|bond_style|angle_style|dihedral_style|improper_style|"
                          r"kspace_style|read_data|read_restart|boundary|run|minimize|fix|velocity|thermo|timestep)\s")
LAMMPS_STYLE = re.compile(r"^\s*(atom_style|pair_style|bond_style|angle_style|dihedral_style|improper_style|"
                          r"kspace_style)\s+([A-Za-z][A-Za-z0-9/._-]*)")

ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
VARIABLE = re.compile(r"^\$\{?[A-Za-z_][A-Za-z0-9_]*\}?")


# ─── tools/: the commands of each program ────────────────────────────────────

def own_package():
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def read_tools(tools_dir):
    """{command: tool id} from the frontmatter of tools/<id>.md (id, kind, commands); python packages have none."""
    out = {}
    try:
        names = sorted(n for n in os.listdir(tools_dir) if n.endswith(".md"))
    except OSError:
        return out
    for name in names:
        try:
            with open(os.path.join(tools_dir, name), encoding="utf-8") as f:
                lines = f.read().replace("\r", "").split("\n")
        except OSError:
            continue
        if not lines or lines[0] != "---":
            continue
        fm = {}
        for ln in lines[1:]:
            if ln == "---":
                break
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(?: (.*))?$", ln)
            if m and m.group(1) not in fm:
                fm[m.group(1)] = (m.group(2) or "").strip()
        tid = fm.get("id") or name[:-3]
        if fm.get("kind") == "python-package":
            continue
        for c in (fm.get("commands") or "").split():
            if c != "none" and c not in out:
                out[c] = tid
    return out


def tool_of(command, tools):
    """The tool id whose command this is: the command, a variant (lmp_gpu, a command and _word) or a version
    (python3.11); None otherwise."""
    base = os.path.basename(command)
    if base in tools:
        return tools[base]
    for c, tid in tools.items():
        if re.match(r"^" + re.escape(c) + r"(?:_[A-Za-z0-9_]+|[.-]?[0-9][0-9.]*)$", base):
            return tid
    return None


# ─── values ──────────────────────────────────────────────────────────────────

def slurm_hours(text):
    """SLURM --time to hours: minutes, minutes:seconds, hours:minutes:seconds, days-hours[:minutes[:seconds]]."""
    t = text.strip()
    if t.upper() in ("UNLIMITED", "INFINITE"):
        return None
    m = re.match(r"^(\d+)-(\d+)(?::(\d+))?(?::(\d+))?$", t)
    if m:
        d, h, mi, s = (int(x) if x else 0 for x in m.groups())
        return round(d * 24 + h + mi / 60 + s / 3600, 4)
    parts = t.split(":")
    if not all(p.isdigit() for p in parts) or not 1 <= len(parts) <= 3:
        return None
    n = [int(p) for p in parts]
    if len(n) == 1:
        return round(n[0] / 60, 4)
    if len(n) == 2:
        return round(n[0] / 60 + n[1] / 3600, 4)
    return round(n[0] + n[1] / 60 + n[2] / 3600, 4)


def pbs_hours(text):
    """PBS walltime to hours: [[hours:]minutes:]seconds, or seconds."""
    parts = text.strip().split(":")
    if not all(re.match(r"^\d+(\.\d+)?$", p) for p in parts) or not 1 <= len(parts) <= 3:
        return None
    n = [float(p) for p in parts]
    while len(n) < 3:
        n.insert(0, 0.0)
    return round(n[0] + n[1] / 60 + n[2] / 3600, 4)


def memory_mb(text, default_unit):
    """A size to MB. SLURM's default unit is MB, PBS's is bytes; K, M, G, T with or without B."""
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([kmgtpKMGTP]?)([bBwW]?)$", text.strip())
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2).upper() or ("" if m.group(3) else default_unit)
    factor = {"": 1 / 1048576, "B": 1 / 1048576, "K": 1 / 1024, "M": 1, "G": 1024, "T": 1048576, "P": 1073741824}
    if m.group(3).lower() == "w":
        n *= 8
    return round(n * factor[unit if unit else "B"], 3)


def gres_gpus(text):
    """GPUs of a --gres value: gpu:2, gpu:a100:2, gpu (one); None when it names no gpu."""
    total = None
    for part in text.split(","):
        bits = part.split(":")
        if bits[0] != "gpu":
            continue
        last = bits[-1].split("(")[0]
        total = (total or 0) + (int(last) if last.isdigit() else 1)
    return total


def gpus_value(text):
    """GPUs of a --gpus, -G or --gpus-per-node value: 2 or a100:2."""
    last = text.split(":")[-1]
    return int(last) if last.isdigit() else None


# ─── one file ────────────────────────────────────────────────────────────────

def logical_lines(text):
    """[(first line number, joined text, heredoc body?)] with backslash continuations joined."""
    raw = text.replace("\r", "").split("\n")
    out = []
    i = 0
    end = None
    while i < len(raw):
        start = i + 1
        line = raw[i]
        if end is not None:
            out.append((start, line, True))
            if line.lstrip("\t").strip() == end:
                end = None
            i += 1
            continue
        while line.endswith("\\") and not line.lstrip().startswith("#") and i + 1 < len(raw):
            i += 1
            line = line[:-1] + " " + raw[i].strip()
        m = None if line.lstrip().startswith("#") else HEREDOC.search(line)
        if m:
            end = m.group(2)
        out.append((start, line, False))
        i += 1
    return out


def kind_of(line):
    for kind, rx in DIRECTIVES:
        if rx.match(line):
            return kind
    return None


def put(values, key, value, line, text, extra=None):
    """Set values[key]; a later line wins, the earlier ones are kept under "also"."""
    entry = {"value": value, "line": line, "text": text}
    if extra:
        entry.update(extra)
    if key in values:
        old = values[key]
        entry["also"] = old.get("also", []) + [{"value": old["value"], "line": old["line"]}]
    values[key] = entry


def read_slurm(body, line, text, values, other, unread):
    try:
        tokens = shlex.split(body, comments=True)
    except ValueError as e:
        unread.append({"line": line, "text": text, "why": "the #SBATCH line does not split into options (%s)" % e})
        return
    names = {}
    for key, opts in SLURM_OPTS.items():
        for o in opts:
            names[o] = key
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        opt, val = tok, None
        if tok.startswith("--") and "=" in tok:
            opt, val = tok.split("=", 1)
        elif re.match(r"^-[A-Za-z]$", tok) is None and re.match(r"^-[A-Za-z].+", tok) and not tok.startswith("--"):
            opt, val = tok[:2], tok[2:]
        key = names.get(opt)
        if key is None:
            if opt in SLURM_FLAGS or not tok.startswith("-"):
                other.append({"line": line, "option": tok})
                i += 1
                continue
            # an option this reader does not use: its value is the next token when it is not an option
            if val is None and i + 1 < len(tokens) and not tokens[i + 1].startswith("-"):
                other.append({"line": line, "option": opt, "value": tokens[i + 1]})
                i += 2
            else:
                other.append({"line": line, "option": opt, **({"value": val} if val is not None else {})})
                i += 1
            continue
        if val is None:
            if i + 1 >= len(tokens):
                unread.append({"line": line, "text": text, "why": "%s has no value" % opt})
                i += 1
                continue
            val = tokens[i + 1]
            i += 2
        else:
            i += 1
        if key == "time":
            h = slurm_hours(val)
            put(values, "time", val, line, text, {"hours": h})
            if h is None and val.upper() not in ("UNLIMITED", "INFINITE"):
                unread.append({"line": line, "text": text, "why": "the time %s is not a SLURM time" % val})
        elif key in ("memory", "memory_per_cpu"):
            put(values, key, val, line, text, {"mb": memory_mb(val, "M")})
        elif key in ("gres", "gpus", "gpus_per_node"):
            n = gres_gpus(val) if key == "gres" else gpus_value(val)
            if key == "gres" and n is None:
                other.append({"line": line, "option": opt, "value": val})
            else:
                put(values, "gpus" if key == "gres" else key, val, line, text, {"count": n})
        elif key in ("nodes", "ntasks", "ntasks_per_node", "cpus_per_task"):
            m = re.match(r"^(\d+)(?:-(\d+))?$", val)
            put(values, key, val, line, text, {"count": int(m.group(2) or m.group(1)) if m else None})
        else:
            put(values, key, val, line, text)


def read_pbs(body, line, text, values, other, unread):
    try:
        tokens = shlex.split(body, comments=True)
    except ValueError as e:
        unread.append({"line": line, "text": text, "why": "the #PBS line does not split into options (%s)" % e})
        return
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        opt, val = tok[:2], tok[2:] or None
        if not re.match(r"^-[A-Za-z]$", opt):
            other.append({"line": line, "option": tok})
            i += 1
            continue
        if val is None and opt not in PBS_FLAGS:
            if i + 1 < len(tokens):
                val = tokens[i + 1]
                i += 1
        i += 1
        if opt == "-A":
            put(values, "account", val, line, text)
        elif opt == "-q":
            put(values, "partition", val, line, text, {"named": "queue"})
        elif opt == "-N":
            put(values, "job_name", val, line, text)
        elif opt == "-o":
            put(values, "output", val, line, text)
        elif opt == "-e":
            put(values, "error", val, line, text)
        elif opt == "-l" and val:
            read_pbs_resources(val, line, text, values, other, unread)
        else:
            other.append({"line": line, "option": opt, **({"value": val} if val is not None else {})})


def read_pbs_resources(spec, line, text, values, other, unread):
    """-l walltime=..., select=N:ncpus=M:mem=X:ngpus=G, nodes=N:ppn=M, mem=X, ncpus=N, qos=Q; comma separated."""
    parts = []
    for p in re.split(r",(?=[A-Za-z_]+=)", spec):
        parts.append(p)
    for p in parts:
        if "=" not in p:
            unread.append({"line": line, "text": text, "why": "the resource %s has no value" % p})
            continue
        name, val = p.split("=", 1)
        if name == "walltime":
            put(values, "time", val, line, text, {"hours": pbs_hours(val)})
        elif name == "select":
            chunk = val.split(":")
            n = chunk[0]
            put(values, "nodes", n, line, text, {"count": int(n) if n.isdigit() else None, "named": "select"})
            for c in chunk[1:]:
                if "=" not in c:
                    continue
                k, v = c.split("=", 1)
                if k == "ncpus":
                    put(values, "cpus_per_node", v, line, text, {"count": int(v) if v.isdigit() else None})
                elif k == "mpiprocs":
                    put(values, "ntasks_per_node", v, line, text, {"count": int(v) if v.isdigit() else None})
                elif k == "mem":
                    put(values, "memory_per_node", v, line, text, {"mb": memory_mb(v, "B")})
                elif k == "ngpus":
                    put(values, "gpus_per_node", v, line, text, {"count": int(v) if v.isdigit() else None})
                else:
                    other.append({"line": line, "option": "-l select:" + k, "value": v})
        elif name == "nodes":
            bits = val.split(":")
            put(values, "nodes", bits[0], line, text, {"count": int(bits[0]) if bits[0].isdigit() else None})
            for b in bits[1:]:
                if b.startswith("ppn="):
                    v = b[4:]
                    put(values, "cpus_per_node", v, line, text, {"count": int(v) if v.isdigit() else None})
                elif b.startswith("gpus="):
                    v = b[5:]
                    put(values, "gpus_per_node", v, line, text, {"count": int(v) if v.isdigit() else None})
                else:
                    other.append({"line": line, "option": "-l nodes:" + b})
        elif name == "mem":
            put(values, "memory", val, line, text, {"mb": memory_mb(val, "B")})
        elif name == "ncpus":
            put(values, "ncpus", val, line, text, {"count": int(val) if val.isdigit() else None})
        elif name == "ngpus":
            put(values, "gpus", val, line, text, {"count": int(val) if val.isdigit() else None})
        elif name == "qos":
            put(values, "qos", val, line, text)
        else:
            other.append({"line": line, "option": "-l " + name, "value": val})


def cores_of(values, scheduler):
    """The cores a job asks for, when its lines say it without doubt; with the lines it came from."""
    def n(key):
        v = values.get(key)
        return v.get("count") if v else None
    if scheduler == "slurm":
        per = n("cpus_per_task") or 1
        if n("ntasks"):
            return {"value": n("ntasks") * per, "lines": sorted({values[k]["line"] for k in ("ntasks", "cpus_per_task") if k in values})}
        if n("ntasks_per_node"):
            nodes = n("nodes") or 1
            keys = [k for k in ("nodes", "ntasks_per_node", "cpus_per_task") if k in values]
            return {"value": nodes * n("ntasks_per_node") * per, "lines": sorted({values[k]["line"] for k in keys})}
        if n("cpus_per_task") and (n("nodes") or 1) == 1:
            keys = [k for k in ("nodes", "cpus_per_task") if k in values]
            return {"value": per, "lines": sorted({values[k]["line"] for k in keys})}
        return None
    if scheduler == "pbs":
        if n("cpus_per_node"):
            nodes = n("nodes") or 1
            keys = [k for k in ("nodes", "cpus_per_node") if k in values]
            return {"value": nodes * n("cpus_per_node"), "lines": sorted({values[k]["line"] for k in keys})}
        if n("ncpus"):
            return {"value": n("ncpus"), "lines": [values["ncpus"]["line"]]}
    return None


def commands_of(text):
    """The simple commands of a shell line, each as its words (a; b && c | d gives a, b, c, d); quotes respected.
    None when the line does not split."""
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|")
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return None
    out, cur = [], []
    for t in tokens:
        if t and set(t) <= set(";&|"):
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def strip_prefix(words):
    """Drop VAR=value words and wrappers (time, exec, nohup, env and their options) in front of a command."""
    i = 0
    while i < len(words):
        w = words[i]
        if ASSIGN.match(w):
            i += 1
            continue
        if w in WRAPPERS or w == "env":
            i += 1
            while i < len(words) and (words[i].startswith("-") or (w == "env" and ASSIGN.match(words[i]))):
                if words[i] in ("-n",) and i + 1 < len(words):
                    i += 1
                i += 1
            continue
        break
    return words[i:]


def after_launcher(words, tools):
    """The words after a launcher's options (mpirun -np 64 lmp ... gives lmp ...)."""
    i = 1
    while i < len(words):
        w = words[i]
        if not w.startswith("-"):
            break
        if "=" in w or w in LAUNCHER_FLAGS:
            i += 1
        elif w in LAUNCHER_TWO:
            i += 3
        elif i + 1 < len(words) and not words[i + 1].startswith("-") and tool_of(words[i + 1], tools) is None \
                and "/" not in words[i + 1]:
            i += 2
        else:
            i += 1
    return words[i:]


def module_line(words):
    """(action, names) of a module or ml command; None when it is not one."""
    if not words:
        return None
    if words[0] == "module":
        rest = [w for w in words[1:] if not w.startswith("-")]
        if not rest:
            return ("list", [])
        return (rest[0], rest[1:])
    if words[0] == "ml":
        rest = words[1:]
        if not rest:
            return ("list", [])
        if rest[0] in ("load", "add", "unload", "rm", "del", "purge", "use", "unuse", "swap", "switch", "list",
                       "avail", "spider", "show", "save", "restore"):
            return (rest[0], [w for w in rest[1:] if not w.startswith("-")])
        loads = [w for w in rest if not w.startswith("-")]
        unloads = [w[1:] for w in rest if w.startswith("-") and len(w) > 1]
        if unloads and not loads:
            return ("unload", unloads)
        return ("load", loads)
    return None


def conda_line(words):
    """{action, env or profile} of a conda line; None when it is not one."""
    if not words:
        return None
    w0 = words[0]
    if w0 in ("conda", "mamba", "micromamba") and len(words) >= 2:
        if words[1] == "activate":
            env = next((w for w in words[2:] if not w.startswith("-")), "base")
            return {"action": "activate", "env": env}
        if words[1] == "deactivate":
            return {"action": "deactivate"}
        if words[1] in ("run",):
            return None
    if w0 in ("source", ".") and len(words) >= 2:
        if words[1].endswith("/etc/profile.d/conda.sh") or words[1].endswith("/etc/profile.d/mamba.sh"):
            return {"action": "profile", "profile": words[1]}
        if os.path.basename(words[1]) == "activate":
            return {"action": "activate", "env": words[2] if len(words) > 2 else "base", "via": words[1]}
    if w0 == "eval" and len(words) >= 2 and re.search(r"\b(conda|mamba|micromamba)\b.*\bhook\b", " ".join(words[1:])):
        return {"action": "hook"}
    return None


def read_script(path, text, tools):
    """Everything this reader takes from one job script."""
    lines = logical_lines(text)
    kinds = {}
    for _, ln, body in lines:
        k = None if body else kind_of(ln)
        if k:
            kinds[k] = kinds.get(k, 0) + 1
    scheduler = None
    for kind, _ in DIRECTIVES:
        if kinds.get(kind):
            scheduler = kind
            break
    values, other, unread = {}, [], []
    modules, conda, env, programs = [], [], [], []
    shell_lines = heredoc_lines = 0
    first_command = None
    loaded = []      # modules loaded so far, in order
    for no, ln, body in lines:
        if body:
            heredoc_lines += 1
            continue
        s = ln.strip()
        if not s:
            continue
        if no == 1 and s.startswith("#!"):
            continue
        k = kind_of(ln)
        if k:
            if first_command is not None:
                unread.append({"line": no, "text": ln, "why": "a scheduler line after the first command (line %d): "
                               "the scheduler does not read it" % first_command})
            elif k != scheduler:
                unread.append({"line": no, "text": ln, "why": "a %s line in a %s script" % (k, scheduler)})
            elif k == "slurm":
                read_slurm(ln[len("#SBATCH"):], no, ln, values, other, unread)
            elif k == "pbs":
                read_pbs(ln[len("#PBS"):], no, ln, values, other, unread)
            else:
                unread.append({"line": no, "text": ln, "why": "%s lines are not read yet" % k})
            continue
        if s.startswith("#"):
            continue
        if first_command is None:
            first_command = no
        parts = commands_of(s)
        if parts is None:
            unread.append({"line": no, "text": ln, "why": "the line does not split into words"})
            continue
        for words in parts:
            if read_command(words, no, ln, tools, modules, conda, env, programs, unread, loaded) == "shell":
                shell_lines += 1
    cores = cores_of(values, scheduler)
    kept = unread[:MAX_UNREAD]
    return {
        "file": path,
        "scheduler": scheduler,
        "directives": kinds,
        "lines": len(text.replace("\r", "").split("\n")),
        "values": values,
        "cores": cores,
        "other_options": other,
        "modules": modules,
        "conda": conda,
        "environment": env,
        "programs": programs,
        "unread": kept,
        "unread_more": len(unread) - len(kept),
        "shell_lines": shell_lines,
        "heredoc_lines": heredoc_lines,
    }


def read_command(words, no, ln, tools, modules, conda, env, programs, unread, loaded):
    """Read one simple command; returns "shell" for a plain shell command, else None."""
    if not words:
        return None
    if words[0] == "setenv" and len(words) >= 2:
        env.append({"line": no, "text": ln, "name": words[1], "value": " ".join(words[2:])})
        return None
    if words[0] == "export" and len(words) >= 2:
        for w in words[1:]:
            if not w.startswith("-"):
                name, _, val = w.partition("=")
                env.append({"line": no, "text": ln, "name": name, "value": val})
        return None
    if all(ASSIGN.match(w) for w in words):
        for w in words:
            name, val = w.split("=", 1)
            env.append({"line": no, "text": ln, "name": name, "value": val})
        return None
    if ASSIGN.match(words[0]) and ("$(" in words[0] or "`" in words[0]):
        # NAME=$(command ...): a value only the shell knows; the words split inside the substitution
        env.append({"line": no, "text": ln, "name": words[0].split("=", 1)[0], "value": " ".join(words).split("=", 1)[1],
                    "from_command": True})
        return None
    mod = module_line(strip_prefix(words) or words)
    if mod:
        action, names = mod
        modules.append({"line": no, "text": ln, "action": action, "names": names})
        if action in ("load", "add"):
            loaded.extend(names)
        elif action in ("swap", "switch") and len(names) == 2:
            loaded[:] = [n for n in loaded if n != names[0]] + [names[1]]
        elif action in ("unload", "rm", "del"):
            loaded[:] = [n for n in loaded if n not in names]
        elif action == "purge":
            loaded[:] = []
        return None
    c = conda_line(words)
    if c:
        conda.append({"line": no, "text": ln, **c})
        return None
    if words[0] in ("source", ".") and len(words) >= 2:
        env.append({"line": no, "text": ln, "source": words[1]})
        return None
    rest = strip_prefix(words)
    if not rest:
        return None
    launcher = None
    if os.path.basename(rest[0]) in LAUNCHERS:
        launcher = os.path.basename(rest[0])
        rest = after_launcher(rest, tools)
        if not rest:
            unread.append({"line": no, "text": ln, "why": "%s starts no program this reader can see" % launcher})
            return None
    cmd = rest[0]
    if VARIABLE.match(cmd):
        unread.append({"line": no, "text": ln, "why": "the program is named by a variable (%s)" % cmd})
        return None
    if cmd.startswith("$(") or cmd.startswith("`"):
        unread.append({"line": no, "text": ln, "why": "the program is named by a command substitution (%s)" % cmd})
        return None
    tid = tool_of(cmd, tools)
    if tid is None and launcher is None:
        if os.path.basename(cmd) in SHELL:
            return "shell"
        unread.append({"line": no, "text": ln, "why": "a command that is not one of the programs of tools/"})
        return None
    prog = {"line": no, "text": ln, "tool": tid, "command": os.path.basename(cmd),
            "path": cmd if "/" in cmd else None, "launcher": launcher, "modules_loaded": list(loaded)}
    if tid == "apptainer" and len(rest) >= 3 and rest[1] in ("exec", "run", "shell"):
        j = 2
        while j < len(rest) and rest[j].startswith("-"):
            j += 2 if rest[j] in ("-B", "--bind", "--env", "--home", "-H", "--pwd", "-W", "--workdir", "--overlay") else 1
        if j < len(rest):
            prog["image"] = rest[j]
            if j + 1 < len(rest):
                inner = rest[j + 1]
                prog["inside"] = {"command": os.path.basename(inner), "path": inner if "/" in inner else None,
                                  "tool": tool_of(inner, tools)}
    programs.append(prog)
    return None


# ─── files, folders, the home scan ───────────────────────────────────────────

def read_file(path, limit=MAX_BYTES):
    """(text, why not) of a file: not read when larger than limit, binary, or unreadable."""
    try:
        st = os.stat(path)
    except OSError as e:
        return None, "cannot be read (%s)" % e.strerror
    if st.st_size > limit:
        return None, "larger than %d KB" % (limit // 1024)
    try:
        with open(path, "rb") as f:
            data = f.read(limit + 1)
    except OSError as e:
        return None, "cannot be read (%s)" % e.strerror
    if b"\0" in data[:HEAD_BYTES]:
        return None, "a binary file"
    return data.decode("utf-8", errors="replace"), None


def is_job_script(text):
    return any(kind_of(ln) for ln in text.replace("\r", "").split("\n"))


def read_paths(paths, tools, out):
    """Files, and folders read whole (3 levels): a file with a scheduler line is a script, else a document."""
    for p in paths:
        p = os.path.abspath(p)
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                depth = os.path.relpath(root, p).count(os.sep) + (0 if root == p else 1)
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and depth < 3
                                 and not os.path.islink(os.path.join(root, d)))
                for name in sorted(files):
                    if name.startswith("."):
                        continue
                    one_file(os.path.join(root, name), tools, out, documents=True)
        elif os.path.exists(p):
            one_file(p, tools, out, documents=False)
        else:
            out["errors"].append("%s does not exist" % p)


def one_file(path, tools, out, documents):
    text, why = read_file(path)
    if text is None:
        named = documents is True or (documents and path.lower().endswith(DOC_NAMES))
        if named and (why == "a binary file" or why.startswith("larger")):
            out["documents"].append({"file": path, "size": os.path.getsize(path), "note": why})
        else:
            out["skipped"].append({"file": path, "why": why})
        return
    if is_job_script(text):
        out["scripts"].append(read_script(path, text, tools))
    elif documents and is_shell_script(path, text):
        s = read_script(path, text, tools)
        s["kind"] = "shell"
        out["scripts"].append(s)
    elif documents and is_lammps_input(path, text):
        out.setdefault("lammps_inputs", []).append(lammps_input(path, text))
    elif documents and (documents is True or path.lower().endswith(DOC_NAMES)):
        out["documents"].append({"file": path, "size": len(text.encode("utf-8"))})
    elif documents:
        out.setdefault("passed_over", 0)
        out["passed_over"] += 1
    else:
        out["skipped"].append({"file": path, "why": "no scheduler line"})


def is_shell_script(path, text):
    """A shell script with no scheduler line: a #! line of a shell, or a shell script's name."""
    first = text.split("\n", 1)[0]
    return bool(SHEBANG.match(first)) or path.lower().endswith(SHELL_NAMES)


def is_lammps_input(path, text):
    name = os.path.basename(path)
    if name.startswith("in.") or name.endswith(".in"):
        return any(LAMMPS_START.match(l) for l in text.split("\n")[:400])
    return sum(1 for l in text.split("\n")[:400] if LAMMPS_START.match(l)) >= 2


def lammps_input(path, text):
    """The styles a LAMMPS input names, each with its line: {file, styles: [{command, name, line, text}]}."""
    styles = []
    for no, ln in enumerate(text.replace("\r", "").split("\n"), 1):
        m = LAMMPS_STYLE.match(ln)
        if m and "$" not in m.group(2):
            styles.append({"command": m.group(1), "name": m.group(2), "line": no, "text": ln.strip()[:200]})
    return {"file": path, "styles": styles}


def holds_software(path, names):
    """A folder of installed software: a conda root or environment, a Python virtual environment."""
    return "conda-meta" in names or "pyvenv.cfg" in names


def scan_home(home, skips, depth, tools, out, folder=False):
    """The home scan (folder=False: only files with a scheduler line in their first 4 KB), or a folder the user named
    (folder=True: with the same limits, every file read as read_paths reads a folder's files, documents by name)."""
    t0 = time.monotonic()
    home = os.path.abspath(home)
    skips = [os.path.abspath(s) for s in skips]
    scan = {"root": home, "depth": depth, "max_kb": MAX_BYTES // 1024, "head_bytes": HEAD_BYTES,
            "max_files": MAX_FILES, "budget_s": BUDGET_S, "files_seen": 0, "folders_seen": 0,
            "folders_skipped": 0, "stopped": None}
    if folder:
        scan["folder"] = True
        out.setdefault("folders", []).append(scan)
    else:
        out["scan"] = scan
    stack = [(home, 0)]
    while stack:
        d, level = stack.pop()
        if time.monotonic() - t0 > BUDGET_S:
            scan["stopped"] = "time"
            break
        try:
            entries = sorted(os.scandir(d), key=lambda e: e.name)
        except OSError:
            scan["folders_skipped"] += 1
            continue
        scan["folders_seen"] += 1
        names = {e.name for e in entries}
        if d != home and holds_software(d, names):
            scan["folders_skipped"] += 1
            continue
        subdirs = []
        for e in entries:
            if scan["files_seen"] >= MAX_FILES:
                scan["stopped"] = "files"
                break
            if e.name.startswith("."):
                if e.is_dir(follow_symlinks=False):
                    scan["folders_skipped"] += 1
                continue
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    p = e.path
                    if e.name in SKIP_DIRS or any(p == s or p.startswith(s + os.sep) for s in skips):
                        scan["folders_skipped"] += 1
                    elif level + 1 <= depth:
                        subdirs.append((p, level + 1))
                    else:
                        scan["folders_skipped"] += 1
                    continue
                if not e.is_file(follow_symlinks=False):
                    continue
                scan["files_seen"] += 1
                size = e.stat(follow_symlinks=False).st_size
                if size > MAX_BYTES or size == 0:
                    continue
                with open(e.path, "rb") as f:
                    head = f.read(HEAD_BYTES)
                if b"\0" in head or (not folder and not HAS_DIRECTIVE.search(head)):
                    continue
            except OSError:
                continue
            one_file(e.path, tools, out, documents="named" if folder else False)
        if scan["stopped"]:
            break
        stack.extend(reversed(subdirs))
    scan["seconds"] = round(time.monotonic() - t0, 2)


def main(argv):
    args = argv[1:]
    usage = ("usage: jobscripts.py --json [--tools DIR] PATH...\n"
             "       jobscripts.py --json --home DIR [--skip DIR]... [--depth N] [--tools DIR]\n"
             "       jobscripts.py --json --folder DIR [--folder DIR]... [--skip DIR]... [--depth N] [--tools DIR]")
    if "--json" not in args:
        print(usage, file=sys.stderr)
        return 2
    args.remove("--json")
    tools_dir = os.path.join(own_package(), "tools")
    home, skips, depth, paths, folders = None, [], DEFAULT_DEPTH, [], []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--tools", "--home", "--skip", "--depth", "--folder"):
            if i + 1 >= len(args):
                print(usage, file=sys.stderr)
                return 2
            v = args[i + 1]
            if a == "--tools":
                tools_dir = v
            elif a == "--home":
                home = v
            elif a == "--skip":
                skips.append(v)
            elif a == "--folder":
                folders.append(v)
            else:
                try:
                    depth = int(v)
                except ValueError:
                    print(usage, file=sys.stderr)
                    return 2
            i += 2
            continue
        if a.startswith("-"):
            print(usage, file=sys.stderr)
            return 2
        paths.append(a)
        i += 1
    if home is None and not paths and not folders:
        print(usage, file=sys.stderr)
        return 2
    tools = read_tools(tools_dir)
    out = {"jobscripts": FORMAT, "tools": tools_dir, "scripts": [], "documents": [], "skipped": [], "scan": None,
           "errors": []}
    if not tools:
        out["errors"].append("no program commands read from %s" % tools_dir)
    if paths:
        read_paths(paths, tools, out)
    for f in folders:
        if os.path.isdir(f):
            scan_home(f, skips, depth, tools, out, folder=True)
        else:
            out["errors"].append("%s is not a folder" % f)
    if home is not None:
        if os.path.isdir(home):
            scan_home(home, skips, depth, tools, out)
        else:
            out["errors"].append("%s is not a folder" % home)
    json.dump(out, sys.stdout, indent=1)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
