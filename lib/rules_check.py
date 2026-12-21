#!/usr/bin/env python3
"""rules_check.py -- check rule files against rules-standard's references/standard.md.

Usage:
  rules_check.py FILE [FILE ...] [--shipped AGENTS_MD] [--config CONFIG_JSON]
  rules_check.py --loaded [DIR] [--shipped AGENTS_MD] [--config CONFIG_JSON]

A rule file is the package's AGENTS.md (an AGENTS.md with lib/rules_check.py next to it), the user's file in pi's
agent folder, or a project's AGENTS.md. The package's file has its own five sections (PACKAGE_SECTIONS), two of them
molagent's own text (PACKAGE_TEXT) and a paragraph under its title; any other file uses only the sections of SECTIONS
it needs and repeats no rule of the package's file (--shipped, by default the AGENTS.md of the package that holds
this script).

A pack's README.md (packs/<field>/<pack>/README.md of the package, or the user's own README of a pack) is checked for a
title first (rule 1), no history (4), no site value (5), no repeat in itself (6) and no repeat of the package (7): of
its AGENTS.md, and for the user's own README of a package's pack, of the package's README of that pack. Its sections
and its prose are its own (rules 2 and 3 do not apply).

Site values: with --config, else $MOLAGENT_EFFECTIVE_CONFIG when set, a line that holds the value of a site key of
site.json or molagent.json fails and names the key; patterns (#SBATCH lines, --account=, module load <name>, a key with its value)
run with or without a config, and in the package's file also absolute and home paths and numbers of cores, memory
or hours (the user's and a project's file keep their own folders and job sizes).

--loaded [DIR] checks the files pi loads for a session started in DIR (default: the current folder): the first of
AGENTS.override.md, AGENTS.md, AGENTS.MD, CLAUDE.md, CLAUDE.MD that is a readable file in the agent folder
($PI_CODING_AGENT_DIR, else ~/.pi/agent), then the same in every folder from / down to DIR, without the main
repository's file that the own file of the same name of a git worktree nested in it stands in for (pi 1.4.0,
dist/core/resource-loader.js, loadProjectContextFiles).

Prints one line per problem (its line number and the rule of the standard it breaks), VERDICT=PASS or
VERDICT=FAIL per file and a SUMMARY line. Exit 0 when every file passes, 1 when one fails, 2 on a usage error or a
file it cannot read (printed as ERROR:).
Stdlib only.
"""

import argparse
import difflib
import json
import os
import re
import sys
import urllib.parse

SECTIONS = ["Machine", "Jobs", "Programs", "Files", "Reporting"]
# the package's file: its sections, and those of molagent's own text (the fields and packs, the way down), no rules
PACKAGE_SECTIONS = ["How you work", "Fields and packs", "Going down", "The machine", "Files"]
PACKAGE_TEXT = ["Fields and packs", "Going down"]
# pi 1.4.0, dist/core/resource-loader.js, loadContextFileFromDir: the first of these that is a readable file
CONTEXT_NAMES = ["AGENTS.override.md", "AGENTS.md", "AGENTS.MD", "CLAUDE.md", "CLAUDE.MD"]
NEAR = 0.75        # word-level difflib ratio from which two rules are nearly the same
NEAR_WORDS = 6     # shorter rules are compared for equality only

README_MARK = re.compile(r"^<[^>]*>$")

RULE = {
    1: "a title first",
    2: "the five sections",
    3: "one rule a line",
    4: "no history",
    5: "no site value",
    6: "no repeat",
    7: "no repeat of the package",
}

# ---- rule 3: the form of a line ----------------------------------------------------------------------------------
HEADING = re.compile(r"^(#{1,6})\s+(\S.*?)\s*$")
MARKER = re.compile(r"<!--|-->|MOLAGENT:RULES", re.I)

# ---- rule 4: history ---------------------------------------------------------------------------------------------
MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?"
         r"|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
MONTH_NOT_MAY = MONTH.replace("|May|", "|")
DATES = [
    re.compile(r"(?<![\w.-])(?:19|20)\d\d-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12]\d|3[01]))?(?![\w-])"),
    re.compile(r"(?<![\w.])\d{1,2}/\d{1,2}/(?:19|20)\d\d(?!\w)"),
    re.compile(r"\b%s\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:19|20)\d\d\b" % MONTH),
    re.compile(r"\b\d{1,2}(?:st|nd|rd|th)?\s+%s\b" % MONTH),
    re.compile(r"\b%s\.?\s+\d{1,2}(?:st|nd|rd|th)?\b" % MONTH_NOT_MAY),
    re.compile(r"\b(?:since|until)\s+(?:19|20)\d\d\b", re.I),
    re.compile(r"\((?:19|20)\d\d\)"),
]
STORY = re.compile(
    r"(?<![\w/-])(?:incidents?|war stor(?:y|ies)|stor(?:y|ies)|lessons? learned|learned the hard way|post-?mortem|"
    r"yesterday|last (?:week|month|year|time|night)|\d+\s+(?:minutes?|hours?|days?|weeks?|months?|years?)\s+ago|ago|"
    r"previously|formerly|originally|historically|in the past|back then|since then|"
    r"earlier version|turned out|cost (?:us|me|~?\d+)|"
    r"had to be (?:discarded|redone|rerun|re-run|cancell?ed|deleted|wiped)|silently (?:broke|corrupted|failed)|"
    r"(?:has|have) (?:moved|been moved|been replaced|been removed|been renamed)|(?:is|are) now|"
    r"migrat(?:ed|ion) (?:from|to)|(?:patched|fixed) in|"
    r"(?:I|we)(?:'ve| have)? (?:had|was|were|did|didn't|tried|ran|found|discovered|fixed|forgot|missed|lost|wasted|"
    r"broke|learned|realized|realised|saw|noticed|decided|piped|worked|should have|thought|assumed|spent|made|got|"
    r"went|used|wrote|changed|added|removed|moved|replaced)|my (?:mistake|fault)|"
    r"the user (?:had to|wasted|lost|was|were))(?![\w-])", re.I)
STORY_LABEL = re.compile(r"^\s*(?:-\s+)?(?:\*\*)?(?:Symptom|Cause|Date|Incident|Root cause|What happened)(?:\*\*)?\s*:", re.I)
USED_TO = re.compile(r"\bused to\b", re.I)
PASSIVE = re.compile(r"(?:\b(?:be|is|are|was|were|been|being)\s+|[;:,(\u2014\u2013-]\s*|^\s*(?:-\s+)?)$", re.I)

# ---- rule 5: site values -----------------------------------------------------------------------------------------
PLACEHOLDER = r"(?![<{$\"'`(\[])"
DIRECTIVE = re.compile(r"(?<![\w])#(?:SBATCH|PBS|BSUB)\b")
SCHED_LONG = (r"account|partition|qos|time|mem|mem-per-cpu|gres|constraint|cpus-per-task|ntasks|nodes|reservation|"
              r"clusters")
SCHED_OPTION = re.compile(r"(?<![\w-])--(%s)=%s([\w./:~+-]+)" % (SCHED_LONG, PLACEHOLDER))
SCHEDULER = re.compile(r"(?:\bsbatch|\bsrun|\bsalloc|\bqsub)(?![\w-])([^\n|;&`]*)")
MODULE = re.compile(r"\bmodule\s+(?:load|add|swap|switch)\s+" + PLACEHOLDER + r"([A-Za-z][\w.+-]*/[\w.+/-]+|[A-Za-z][\w.+-]*\d[\w.+-]*)(?![\w/])")
ABS_PATH = re.compile(r"(?<![\w.~:/$}>)\]-])(/(?!dev/|proc/|sys/|etc/)[\w.$+-]+(?:/[\w.$+-]+)+/?)")
HOME_PATH = re.compile(r"(?<![\w.~:/$}>)\]-])((?:~|\$HOME|\$\{HOME\})/(?!\.)[\w.$+-]+(?:/[\w.$+-]+)+/?)")
LIMIT = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s?-?(cores?|CPUs?|cpus?|GPUs?|gpus?|nodes?|GB|GiB|MB|MiB|TB|TiB|gb|mb|tb|"
                   r"h|hrs?|hours?|ns/day)(?!\w)")
SITE_KEYS = (r"account|qos|partition|partitions|default_partition|fallback_partitions|avoid_partitions|scratch_dir|"
             r"module_load_cmd|"
             r"extra_modules|extra_ld_library_path|lammps_module|gaussian_module|vasp_module|lammps_fallback|"
             r"gaussian_root|container|boss_dir|src_dir|conda_python|conda_profile|conda_env|max_walltime_h|"
             r"request_walltime_h|cpu_limit|gpu_limit|login_node_cpu_seconds|login_node_reserve_mb|allocation_cmd|"
             r"limits_cmd|queue_cmd")
KEY_VALUE = re.compile(r"\"(?:%s)\"\s*:\s*(?:\"[^\"]+\"|-?\d|\[\s*\")|(?<![\w.-])(?:%s)=%s[\w./~-]+|"
                       r"\b(?:runner|cluster|binaries|ligpargen|skills)\.(?:[\w]+\.)*(?:%s|vmd|lammps|gaussian|vasp|apptainer|python)"
                       r"\s*[=:]\s*[\"']?%s(?!(?:None|null)\b)[\w./~-]+" % (SITE_KEYS, SITE_KEYS, PLACEHOLDER, SITE_KEYS, PLACEHOLDER))

# the words of each kind of site value: a value of letters only (a partition named like a common word) counts on a
# line that has a word of its kind; the site keys and their kinds are in site_values (extension/config.ts)
CUES = {
    "account": re.compile(r"(?<![\w-])(?:accounts?|allocations?)(?![\w-])|(?<![\w-])(?-i:-A|--account)(?![\w-])", re.I),
    "qos": re.compile(r"(?<![\w-])qos(?![\w-])|(?<![\w-])(?-i:-q|--qos)(?![\w-])", re.I),
    "partition": re.compile(r"(?<![\w-])(?:partitions?|queues?)(?![\w-])|(?<![\w-])(?-i:-p|--partition)(?![\w-])", re.I),
    "cluster": re.compile(r"(?<![\w-])(?:clusters?|sites?|machines?|hosts?|servers?|hpc|supercomputers?)(?![\w-])", re.I),
    "module": re.compile(r"(?<![\w-])modules?(?![\w-])", re.I),
    "env": re.compile(r"(?<![\w-])(?:conda|envs?|environments?|activate)(?![\w-])", re.I),
    "command": re.compile(r"(?<![\w-])(?:allocations?|limits?|quotas?|queues?|preflight|submit(?:s|ted|ting|ter)?)(?![\w-])", re.I),
}
# the units a number of the config is written with
UNITS = {
    "hours": r"(?:\s?-?(?:h|hrs?|hours?)(?!\w)|:\d\d:\d\d(?!\d))",
    "cores": r"\s?-?(?:cores?|CPUs?|cpus?|tasks?)(?!\w)",
    "gpus": r"\s?-?(?:GPUs?|gpus?)(?!\w)",
    "seconds": r"\s?-?(?:s|secs?|seconds?)(?!\w)",
    "mb": r"\s?-?(?:MB|MiB|mb)(?!\w)",
}
PATH_BINARIES = ["vmd", "lammps", "lammps_fallback", "gaussian", "gaussian_root", "vasp", "apptainer", "python"]
# the commands every site of a scheduler, MPI or module system has: no site value
PLAIN_COMMANDS = {"sbatch", "srun", "salloc", "squeue", "sacct", "sinfo", "scontrol", "sshare", "qsub", "qstat", "bsub",
                  "bjobs", "mpirun", "mpiexec", "module"}


class ReadError(Exception):
    pass


def read(path, what="file"):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError as e:
        raise ReadError("cannot read the %s %s: %s" % (what, path, e.strerror or e))


def get(node, path):
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def program(v):
    """The program a command of the config runs (its first word, '{account}' and the like after it); None for one of
    PLAIN_COMMANDS."""
    w = v.split()[0] if isinstance(v, str) and v.split() else None
    return None if w is None or w in PLAIN_COMMANDS else w


def site_values(cfg):
    """[(key, value, kind)]: the site values set in cfg, each with the key it came from."""
    out = []

    def add(key, value, kind):
        if isinstance(value, bool) or value is None or value == "" or value == 0:
            return
        if isinstance(value, (int, float)):
            out.append((key, value, kind))
        elif isinstance(value, str):
            out.append((key, value.strip(), kind))
        elif isinstance(value, list):
            for v in value:
                add(key, v, kind)

    for key in ("runner.slurm.account",):
        add(key, get(cfg, key), "account")
    add("runner.slurm.qos", get(cfg, "runner.slurm.qos"), "qos")
    for key in ("runner.slurm.default_partition", "runner.slurm.fallback_partitions", "runner.slurm.avoid_partitions",
                "skills.polymer_csp.default_partition"):
        add(key, get(cfg, key), "partition")
    for key in ("runner.slurm.max_walltime_h", "runner.slurm.request_walltime_h"):
        add(key, get(cfg, key), "hours")
    add("runner.local.ntasks", get(cfg, "runner.local.ntasks"), "cores")
    for key in ("runner.slurm.submitter", "runner.local.mpirun"):
        add(key, program(get(cfg, key)), "command")
    add("cluster.module_load_cmd", program(get(cfg, "cluster.module_load_cmd")), "module")
    add("cluster.name", get(cfg, "cluster.name") if get(cfg, "cluster.name") != "unknown" else None, "cluster")
    accounts = get(cfg, "cluster.accounts")
    for a in accounts if isinstance(accounts, list) else []:
        if isinstance(a, dict):
            add("cluster.accounts[].name", a.get("name"), "account")
            add("cluster.accounts[].partitions", a.get("partitions"), "partition")
            qos = a.get("qos")
            if isinstance(qos, dict):
                add("cluster.accounts[].qos", list(qos.values()), "qos")
                add("cluster.accounts[].qos", list(qos.keys()), "partition")
    parts = get(cfg, "cluster.partitions")
    for name, p in parts.items() if isinstance(parts, dict) else []:
        add("cluster.partitions", name, "partition")
        if isinstance(p, dict):
            add("cluster.partitions.%s.cpu_limit" % name, p.get("cpu_limit"), "cores")
            add("cluster.partitions.%s.gpu_limit" % name, p.get("gpu_limit"), "gpus")
            add("cluster.partitions.%s.max_walltime_h" % name, p.get("max_walltime_h"), "hours")
    for key in ("allocation_cmd", "limits_cmd", "queue_cmd"):
        add("cluster.preflight." + key, program(get(cfg, "cluster.preflight." + key)), "command")
    add("cluster.login_node_cpu_seconds", get(cfg, "cluster.login_node_cpu_seconds"), "seconds")
    add("cluster.login_node_reserve_mb", get(cfg, "cluster.login_node_reserve_mb"), "mb")
    add("cluster.scratch_dir", get(cfg, "cluster.scratch_dir"), "path")
    add("cluster.extra_modules", get(cfg, "cluster.extra_modules"), "module")
    add("cluster.extra_ld_library_path", get(cfg, "cluster.extra_ld_library_path"), "path")
    for b in PATH_BINARIES:
        v = get(cfg, "binaries." + b)
        if isinstance(v, str) and "/" in v:
            add("binaries." + b, v, "path")
    for b in ("lammps_module", "gaussian_module", "vasp_module"):
        add("binaries." + b, get(cfg, "binaries." + b), "module")
    for key in ("container", "boss_dir", "src_dir", "conda_python", "conda_profile"):
        add("ligpargen." + key, get(cfg, "ligpargen." + key), "path")
    add("ligpargen.conda_env", get(cfg, "ligpargen.conda_env"), "env")
    resolved = get(cfg, "_resolvedEnv.binaries")
    for name, r in resolved.items() if isinstance(resolved, dict) else []:
        if isinstance(r, dict) and isinstance(r.get("resolvedPath"), str) and "/" in r["resolvedPath"]:
            add("binaries.%s (as found)" % name, r["resolvedPath"], "path")
    seen, uniq = set(), []
    for k, v, kind in out:
        if (k, str(v), kind) not in seen:
            seen.add((k, str(v), kind))
            uniq.append((k, v, kind))
    return uniq


def value_matchers(values):
    """[(key, value, kind, regex, cue)]: how each site value is found in a line."""
    out = []
    for key, v, kind in values:
        if isinstance(v, (int, float)):
            num = ("%g" % v).replace(".", r"\.")
            out.append((key, v, kind, re.compile(r"(?<![\w.])%s(?:\.0+)?%s" % (num, UNITS[kind])), None))
        elif kind == "path":
            out.append((key, v, kind, re.compile(r"(?<![\w./~$-])%s(?![\w-]|\.\w)" % re.escape(v.rstrip("/"))), None))
        else:
            cue = CUES[kind] if re.fullmatch(r"[A-Za-z]+", v) else None
            out.append((key, v, kind, re.compile(r"(?<![\w./~$-])%s(?![\w/-]|\.\w)" % re.escape(v), re.I), cue))
    return out


def history(text):
    """The first date or word of a story in a line, or None."""
    for rx in DATES:
        m = rx.search(text)
        if m:
            return "a date '%s'" % m.group(0)
    if STORY_LABEL.match(text):
        return "an incident record '%s'" % STORY_LABEL.match(text).group(0).strip(" -*")
    for m in USED_TO.finditer(text):
        if not PASSIVE.search(text[:m.start()]):
            return "the words of a story '%s'" % m.group(0)
    m = STORY.search(text)
    if m:
        return "the words of a story '%s'" % m.group(0)
    return None


def scheduler_words(text):
    """A literal value given to sbatch, srun, salloc or qsub as -A, -p, -q or a long option and a space."""
    for m in SCHEDULER.finditer(text):
        words = m.group(1).split()
        k = 0
        while k < len(words) and words[k].startswith("-"):
            w = words[k]
            if w in ("-A", "-p", "-q") or re.fullmatch(r"--(?:%s)" % SCHED_LONG, w):
                if k + 1 < len(words) and re.match(r"^[\w.:/~-]+$", words[k + 1]):
                    return "%s %s" % (w, words[k + 1])
                k += 2
                continue
            if re.match(r"^-[Apq][\w.-]+$", w):
                return w
            k += 1
    return None


def site_patterns(text, package):
    """What of a site's setup a line holds by its form alone, with the key it belongs to; or None. Paths and numbers of
    cores, memory or hours count in the package's file only: the user's and a project's file keep their own folders
    and job sizes, which no key of the settings holds."""
    m = DIRECTIVE.search(text)
    if m:
        return "a job script line '%s': job settings come from site.json (runner.slurm); working job scripts go to " \
               "<agent folder>/molagent/site/" % m.group(0)
    m = SCHED_OPTION.search(text)
    if m:
        key = {"account": "runner.slurm.account", "partition": "runner.slurm.default_partition", "qos": "runner.slurm.qos"}
        return "a scheduler option '%s': it belongs in site.json (%s)" % (
            m.group(0).strip().rstrip(".,;:"), key.get(m.group(1), "runner.slurm, cluster.partitions"))
    s = scheduler_words(text)
    if s:
        return "a scheduler option '%s': it belongs in site.json (runner.slurm)" % s
    m = MODULE.search(text)
    if m:
        return "a module name '%s': it belongs in molagent.json (binaries.<program>_module) or site.json (cluster.extra_modules)" % \
            m.group(1).rstrip(".,;:")
    m = KEY_VALUE.search(text)
    if m:
        return "a key of the settings with its value '%s': it belongs in its file (site.json for runner.* and cluster.*, " \
               "molagent.json for the rest)" % m.group(0).strip().rstrip(".,;:")
    if not package:
        return None
    m = ABS_PATH.search(text) or HOME_PATH.search(text)
    if m:
        return "a path '%s': program paths belong in molagent.json (binaries.*, ligpargen.*)" % m.group(1).rstrip(".,;:")
    m = LIMIT.search(text)
    if m:
        return "a number of cores, memory or hours '%s': a site's limits belong in site.json (cluster.partitions.<name>, " \
               "runner.slurm.max_walltime_h), a job's size in the skill that submits it" % m.group(0).strip()
    return None


def site_value(text, matchers, package):
    """The site values of the config that a line holds, named by their keys; else what its form shows (site_patterns,
    package: a line of the package's file); or None."""
    hits = {}
    for key, v, kind, rx, cue in matchers:
        m = rx.search(text)
        if m and (cue is None or cue.search(text)):
            keys = hits.setdefault(m.group(0), [])
            if key not in keys:
                keys.append(key)
    if hits:
        files = sorted({"site.json" if k.split(".")[0] in ("runner", "cluster") else "molagent.json"
                        for keys in hits.values() for k in keys})
        return "holds %s: it belongs in %s" % ("; ".join(
            "'%s', the value of %s" % (found, ", ".join(keys)) for found, keys in hits.items()), " and ".join(files))
    return site_patterns(text, package)


def words(text):
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).split()


def similar(a, b):
    """1.0 for the same words; else the word-level ratio when both have NEAR_WORDS words or more; else 0."""
    if a == b:
        return 1.0
    if min(len(a), len(b)) < NEAR_WORDS or 2.0 * min(len(a), len(b)) / (len(a) + len(b)) < NEAR:
        return 0.0
    return max(difflib.SequenceMatcher(None, a, b, autojunk=False).ratio(),
               difflib.SequenceMatcher(None, b, a, autojunk=False).ratio())


def repeat_problem(r, where):
    if r == 1.0:
        return "the same rule as %s" % where
    return "nearly the same as %s (ratio %.2f): keep one" % (where, r)


def rule_lines(text):
    """[(line number, words)] of the '- ' lines of a file."""
    return [(i, words(ln[2:])) for i, ln in enumerate(text.split("\n"), 1) if ln.startswith("- ") and ln[2:].strip()]


def is_package_file(path):
    folder = os.path.dirname(os.path.abspath(path))
    return os.path.basename(path) == "AGENTS.md" and os.path.isfile(os.path.join(folder, "lib", "rules_check.py"))


def readme_of(path):
    """For a README.md: ("package", None) for a package's pack, ("own", the package's README.md of the same pack or
    None) for any other; None for a file of another name."""
    if os.path.basename(path) != "README.md":
        return None
    a = os.path.abspath(path)
    pack_dir = os.path.dirname(a)
    field_dir = os.path.dirname(pack_dir)
    packs = os.path.dirname(field_dir)
    root = os.path.dirname(packs)
    if os.path.basename(packs) == "packs" and os.path.isfile(os.path.join(root, "lib", "rules_check.py")):
        return ("package", None)
    pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    theirs = os.path.join(pkg, "packs", os.path.basename(field_dir), os.path.basename(pack_dir), "README.md")
    return ("own", theirs if os.path.basename(packs) == "packs" and os.path.isfile(theirs) else None)


def readme_units(text):
    """[(line number, words)] of a README's lines of text: list items and prose, not headings, tables, marks or code."""
    out, code = [], False
    for i, ln in enumerate(text.split("\n"), 1):
        s = ln.strip()
        if s.startswith("```"):
            code = not code
            continue
        if code or not s or s.startswith("#") or s.startswith("|") or README_MARK.match(s):
            continue
        out.append((i, words(s[2:] if s.startswith("- ") else s)))
    return out


def check_readme(text, package, shipped_rules, theirs, matchers):
    """[(line, rule number, what)] of a pack's README.md: rules 1, 4, 5, 6 and 7."""
    probs = []
    lines = text.split("\n")
    nonblank = [(i, ln) for i, ln in enumerate(lines, 1) if ln.strip()]
    if not nonblank:
        return [(1, 1, "the file is empty: write '# <title>' first")]
    m = HEADING.match(nonblank[0][1])
    if not (m and m.group(1) == "#"):
        probs.append((nonblank[0][0], 1, "the first line is not a title '# <title>'"))
    for i, ln in nonblank:
        what = history(ln)
        if what:
            probs.append((i, 4, what + ": the reason for a rule lives in its commit message or its test"))
        what = site_value(ln, matchers, package)
        if what:
            probs.append((i, 5, what))
    mine = readme_units(text)
    for k, (i, a) in enumerate(mine):
        r, j = closest(a, mine[:k])
        if r >= NEAR:
            probs.append((i, 6, repeat_problem(r, "line %d" % j)))
            continue
        r, j = closest(a, shipped_rules)
        if r >= NEAR:
            probs.append((i, 7, repeat_problem(r, "the package's AGENTS.md line %d" % j) + "; the package's rules reach every session"))
            continue
        r, j = closest(a, theirs)
        if r >= NEAR:
            probs.append((i, 7, repeat_problem(r, "the package's README.md of this pack, line %d" % j) +
                          "; molagent shows that README before this one"))
    return sorted(probs)


def check_text(text, package, shipped_rules, matchers):
    """[(line, rule number, what)] of a rule file's text."""
    probs = []
    lines = text.split("\n")
    nonblank = [(i, ln) for i, ln in enumerate(lines, 1) if ln.strip()]
    if not nonblank:
        return [(1, 1, "the file is empty: write '# <title>' first")]
    first_no, first = nonblank[0]
    m = HEADING.match(first)
    if not (m and m.group(1) == "#"):
        probs.append((first_no, 1, "the first line is not a title '# <title>'"))
    names = PACKAGE_SECTIONS if package else SECTIONS
    seen, order, section, rules_in = [], -1, None, {}
    # the package's file: one paragraph under its title, before the first section
    intro = package
    for i, ln in nonblank:
        h = HEADING.match(ln)
        title = (i == first_no and h and h.group(1) == "#")
        if h and h.group(1) == "##":
            intro = False
            name = h.group(2)
            section = (i, name)
            if name not in names:
                probs.append((i, 2, "'## %s' is no section of the standard (%s)" % (name, ", ".join(names))))
                continue
            if name in seen:
                probs.append((i, 2, "'## %s' a second time" % name))
            elif names.index(name) < order:
                probs.append((i, 2, "'## %s' after '## %s': the order is %s" % (name, names[order], ", ".join(names))))
            seen.append(name)
            order = max(order, names.index(name))
            if not (package and name in PACKAGE_TEXT):
                rules_in[section] = 0
            continue
        text_part = package and ((intro and not h) or (section is not None and section[1] in PACKAGE_TEXT))
        if title:
            pass
        elif text_part:
            if MARKER.search(ln):
                probs.append((i, 3, "a marker or comment"))
        elif h:
            probs.append((i, 3, "a heading '%s': a file has one title and the five '## ' sections" % ln.strip()[:60]))
        elif ln.startswith("- ") and ln[2:].strip():
            if MARKER.search(ln):
                probs.append((i, 3, "a marker or comment in a rule"))
            if section is None:
                probs.append((i, 2, "a rule outside the sections"))
            elif section in rules_in:
                rules_in[section] += 1
        elif MARKER.search(ln):
            probs.append((i, 3, "a marker or comment, no rule"))
        elif ln[:1].isspace():
            probs.append((i, 3, "an indented line (a continuation or a sub-item): write each rule on one line, '- ' first"))
        elif ln.strip() == "-":
            probs.append((i, 3, "an empty rule"))
        else:
            probs.append((i, 3, "a line that is no rule: write '- ' and one line saying what to do"))
        what = history(ln)
        if what:
            probs.append((i, 4, what + ": the reason for a rule lives in its commit message or its test"))
        what = site_value(ln, matchers, package)
        if what:
            probs.append((i, 5, what))
    for (i, name), n in rules_in.items():
        if n == 0:
            probs.append((i, 2, "'## %s' holds no rule: leave out a section that is not used" % name))
    if package:
        for name in PACKAGE_SECTIONS:
            if name not in seen:
                probs.append((first_no, 2, "the package's file lacks '## %s'" % name))
    mine = rule_lines(text)
    for k, (i, a) in enumerate(mine):
        r, j = closest(a, mine[:k])
        if r >= NEAR:
            probs.append((i, 6, repeat_problem(r, "line %d" % j)))
        if not package:
            r, j = closest(a, shipped_rules)
            if r >= NEAR:
                probs.append((i, 7, repeat_problem(r, "the package's AGENTS.md line %d" % j) +
                              "; the package's rules reach every session"))
    return sorted(probs)


def closest(a, others):
    """(ratio, line) of the most similar rule of others, the earliest on a tie; (0.0, 0) for none."""
    best = (0.0, 0)
    for j, b in others:
        r = similar(a, b)
        if r > best[0]:
            best = (r, j)
    return best


# ---- --loaded: pi 1.4.0's own steps, function by function -----------------------------------------------------------
# the white space JavaScript's trim() removes
JS_SPACE = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029" \
           "\u202f\u205f\u3000\ufeff"


def resolve(base, p):
    """node's path.resolve(base, p) on POSIX: p from the absolute folder base, '.', '..' and repeated '/' resolved."""
    parts = []
    for seg in (p if p.startswith("/") else base + "/" + p).split("/"):
        if seg == "..":
            parts = parts[:-1]
        elif seg not in ("", "."):
            parts.append(seg)
    return "/" + "/".join(parts)


def canonical(p):
    """dist/utils/paths.js canonicalizePath: the real path, links followed; the path as given when it cannot be resolved."""
    try:
        os.stat(p)
    except (OSError, ValueError):
        return p
    return os.path.realpath(p)


def normalize(p):
    """dist/utils/paths.js normalizePath: '~' and '~/' from the home folder, a file:// URL as its path."""
    home = os.path.expanduser("~")
    if p == "~":
        return home
    if p.startswith("~/"):
        return os.path.normpath(home + "/" + p[2:])
    if p.startswith("file://"):
        u = urllib.parse.urlsplit(p)
        if u.netloc in ("", "localhost"):
            return urllib.parse.unquote(u.path)
    return p


def agent_dir(cwd):
    """dist/config.js getAgentDir, resolved as a session in cwd resolves it: $PI_CODING_AGENT_DIR, else ~/.pi/agent."""
    env = os.environ.get("PI_CODING_AGENT_DIR")
    return resolve(cwd, normalize(normalize(env) if env else os.path.join(os.path.expanduser("~"), ".pi", "agent")))


def context_file(folder):
    """loadContextFileFromDir: the first name of CONTEXT_NAMES that is a file pi can read; or None."""
    for name in CONTEXT_NAMES:
        p = os.path.join(folder, name)
        if os.path.exists(p) and os.path.isfile(p):
            try:
                with open(p, "rb"):
                    return p
            except OSError:
                continue
    return None


def git_paths(cwd):
    """dist/core/footer-data-provider.js findGitPaths: (the folder of the nearest .git from cwd up, the repository's
    common git folder); None when there is none or its HEAD is missing."""
    d = cwd
    while True:
        g = os.path.join(d, ".git")
        if os.path.exists(g):
            try:
                if os.path.isfile(g):
                    with open(g, encoding="utf-8", errors="replace") as fh:
                        content = fh.read().strip(JS_SPACE)
                    if content.startswith("gitdir: "):
                        gitdir = resolve(d, content[8:].strip(JS_SPACE))
                        if not os.path.exists(os.path.join(gitdir, "HEAD")):
                            return None
                        common = os.path.join(gitdir, "commondir")
                        if not os.path.exists(common):
                            return d, gitdir
                        with open(common, encoding="utf-8", errors="replace") as fh:
                            return d, resolve(gitdir, fh.read().strip(JS_SPACE))
                elif os.path.isdir(g):
                    return (d, g) if os.path.exists(os.path.join(g, "HEAD")) else None
            except (OSError, ValueError):
                return None
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def shadowed_file(cwd):
    """findShadowedContextFile: the main repository's context file that the own file of the same name of a linked
    worktree nested in it stands in for, as a real path; or None."""
    g = git_paths(cwd)
    if not g:
        return None
    common, root = canonical(g[1]), canonical(g[0])
    main = os.path.dirname(common)
    if not root.startswith(main + os.sep) or canonical(os.path.join(main, ".git")) != common:
        return None
    own = context_file(root)
    return os.path.join(main, os.path.basename(own)) if own else None


def loaded_files(start):
    """loadProjectContextFiles for a session started in start (its cwd the real path, as process.cwd() gives it):
    [(path, 'agent folder' or 'project')] in pi's order; and the lines that say where a new file would go."""
    cwd = os.path.realpath(start)
    agent = agent_dir(cwd)
    out, notes, seen = [], [], set()
    f = context_file(agent)
    if f:
        out.append((f, "agent folder"))
        seen.add(f)
    else:
        notes.append("LOADED none in the agent folder %s: a rule for all the user's work goes to %s" %
                     (agent, os.path.join(agent, "AGENTS.md")))
    shadowed = shadowed_file(cwd)
    chain, d = [], cwd
    while True:
        f = context_file(d)
        hidden = shadowed is not None and f is not None and \
            os.path.join(canonical(d), os.path.basename(f)) == shadowed
        if f and not hidden and f not in seen:
            chain.insert(0, (f, "project"))
            seen.add(f)
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    out += chain
    if not context_file(cwd):
        notes.append("LOADED none in %s: a rule for this project goes to %s" % (cwd, os.path.join(cwd, "AGENTS.md")))
    return out, notes


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description="Check rule files against the rule standard.")
    ap.add_argument("files", nargs="*", metavar="FILE")
    ap.add_argument("--shipped", metavar="AGENTS_MD", help="the package's AGENTS.md that other files repeat no rule of")
    ap.add_argument("--config", metavar="CONFIG_JSON", help="the effective molagent.json (default $MOLAGENT_EFFECTIVE_CONFIG)")
    ap.add_argument("--loaded", nargs="?", const=".", metavar="DIR", help="check the files pi loads for a session in DIR")
    a = ap.parse_args()
    if not a.files and a.loaded is None:
        ap.error("give a FILE or --loaded")
    if a.loaded is not None and not os.path.isdir(a.loaded):
        ap.error("not a directory: %s" % a.loaded)
    try:
        return run(a)
    except ReadError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2


def run(a):
    pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    shipped = a.shipped or os.path.join(pkg, "AGENTS.md")
    config = a.config or os.environ.get("MOLAGENT_EFFECTIVE_CONFIG") or None
    files = [(f, None) for f in a.files]
    if a.loaded is not None:
        found, notes = loaded_files(a.loaded)
        for p, where in found:
            print("LOADED %s (%s)" % (p, where))
        for n in notes:
            print(n)
        files += [(p, where) for p, where in found if p not in a.files]
    for f, _ in files:
        if not os.path.isfile(f):
            raise ReadError("cannot read the file %s: not a file" % f)
    texts = [(f, read(f)) for f, _ in files]
    matchers = []
    if config:
        try:
            cfg = json.loads(read(config, "config"))
        except ValueError as e:
            raise ReadError("cannot read the config %s: %s" % (config, e))
        matchers = value_matchers(site_values(cfg if isinstance(cfg, dict) else {}))
        print("CONFIG %s (%d site values)" % (config, len(matchers)))
    else:
        print("CONFIG none: site values by their patterns only")
    shipped_rules = None
    failed = 0
    for f, text in texts:
        readme = readme_of(f)
        package = readme[0] == "package" if readme else is_package_file(f)
        if (readme or not package) and shipped_rules is None:
            shipped_rules = rule_lines(read(shipped, "package's AGENTS.md"))
            print("SHIPPED %s (%d rules)" % (shipped, len(shipped_rules)))
        if readme:
            theirs = readme_units(read(readme[1], "package's README.md")) if readme[1] else []
            probs = check_readme(text, package, shipped_rules or [], theirs, matchers)
            kind = "a pack's README of the package" if package else \
                ("the user's own README of the package's pack" if readme[1] else "the README of a user's own pack")
        else:
            probs = check_text(text, package, shipped_rules or [], matchers)
            kind = "the package's file" if package else "a user's or a project's file"
        print("CHECK %s (%s)" % (f, kind))
        for line, rule, what in probs:
            print("  FAIL  line %d: rule %d %s: %s" % (line, rule, RULE[rule], what))
        print("VERDICT=%s %s%s" % ("PASS" if not probs else "FAIL", f,
                                   "" if not probs else " (%d problem%s)" % (len(probs), "s" if len(probs) > 1 else "")))
        failed += bool(probs)
    print("SUMMARY pass=%d fail=%d" % (len(texts) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
