#!/usr/bin/env python3
"""skill_check.py -- check skills against skill-standard's references/standard.md.

Usage:
  skill_check.py SKILL_DIR [SKILL_DIR ...]
      the form; the writing rules in every line and table cell (what not to do, reasons,
      history, a sentence written twice, site values, also in the scripts); that every
      script, lib path and option the skill names exists in the scripts it runs, with the
      scripts' defaults; that Results holds every exit code, STATE, VERDICT and NEED of
      the skill's scripts; the reuse rules of the standard: a structure-file reader or
      writer, or an OpenBabel call, outside structure-convert, and a script that has the
      same name as a script of another skill
  skill_check.py SKILL_DIR --against OLD_SKILL_MD [--accept=TOKEN[,TOKEN...]]
      also: every option, file name, status word, exit code, number (step numbers
      left out), default, Results row, printed phrase and condition that opens a step
      of the old file is still in the new SKILL.md or its references/

Prints one line per problem and VERDICT=PASS or VERDICT=FAIL per skill.
Exit 0 when every skill passes, 1 when any fails, 2 on a usage error or a file it cannot read
(printed as ERROR:).
Stdlib only.
"""

import argparse
import ast
import glob
import os
import re
import sys

SECTIONS = ["Inputs", "Steps", "Results", "Options", "Outputs", "Limits"]
HEADERS = {
    "Inputs": ["input", "from", "default"],
    "Results": ["printed", "next action"],
    "Options": ["option", "default", "meaning"],
    "Outputs": ["file", "content"],
    "Limits": ["cannot do", "use instead"],
}
NEVER_EMPTY = {"Steps", "Results"}
FROM = {"user", "config", "file", "run", "default"}
KEYS = {"name", "description", "disable-model-invocation", "metadata"}
REQUIRES = re.compile(r"^  requires: [a-z0-9][a-z0-9_-]*(?: [a-z0-9][a-z0-9_-]*)*$")
OPTIONAL = re.compile(r"^  optional: [a-z0-9][a-z0-9_-]*(?: [a-z0-9][a-z0-9_-]*)*$")
META_RULE = ("frontmatter: metadata holds '  requires: <ids>', '  optional: <ids>' or both, in that order, "
             "lowercase ids separated by spaces")


def meta_lines(fm, i):
    """The metadata lines after fm[i] == 'metadata:': requires, then optional, each at most once."""
    out = []
    j = i + 1
    if j < len(fm) and REQUIRES.match(fm[j]):
        out.append(j)
        j += 1
    if j < len(fm) and OPTIONAL.match(fm[j]):
        out.append(j)
    return out
MAX_LINES = 150
MAX_DESC = 600
MAX_INTRO = 3

NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([\w+-]*)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
SEPARATOR = re.compile(r"^:?-{3,}:?$")
NARRATIVE = re.compile(r"\b(earlier version|previously|used to|that was wrong|"
                       r"we (?:found|discovered|fixed)|historically|in the past)\b", re.I)
PROHIBITION = re.compile(r"^\s*(?:[-*>]\s+|\d+\.\s+)?(?:\*\*)?(do not|don't|never)\b", re.I)
SITE = re.compile(r"--(?:account|partition|qos)[= ][\"']?(?![$<\"'`])[\w.-]+")
SITE_EQ = re.compile(r"--(?:account|partition|qos)=[\"']?(?![$<\"'`])[\w.-]+")
SKILL_PATH = re.compile(r"\$\{?MOLAGENT_SKILLS\}?/([a-z0-9-]+)/([\w./-]*[\w-])")
OLD_SKILL_PATH = re.compile(r"\$\{?MOLAGENT_PKG_ROOT\}?/skills/([a-z0-9-]+)/")
BARE_SCRIPT = re.compile(r"(?<![\w/.$-])scripts/[\w.-]+")
OPTION = re.compile(r"(?<![\w-])--[A-Za-z](?:[\w-]*\w)?")
OPTION_REF = re.compile(r"(?<![\w-])(--[A-Za-z](?:[\w-]*\w)?)(-?\*)?")
PLACEHOLDER = re.compile(r"(?<!@)<(?![<=-])([^<>\s'\"]+)>")
QUOTED = re.compile(r"'[^'\n]*'")
SHELL_VAR = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
ASSIGN = re.compile(r"(?:^|[\s;(&|])(?:export\s+|local\s+)?([A-Za-z_][A-Za-z0-9_]*)=", re.M)
LOOPVAR = re.compile(r"\b(?:for|read(?:\s+-\w+)*)\s+([A-Za-z_][A-Za-z0-9_]*)")
ENV_OK = {"MOLAGENT_PKG_ROOT", "MOLAGENT_SKILLS", "MOLAGENT_EFFECTIVE_CONFIG", "HOME", "USER", "PATH", "PWD", "TMPDIR", "SLURM_JOB_ID",
          "SLURM_SUBMIT_DIR", "SLURM_CPUS_PER_TASK", "SLURM_NTASKS"}
SHELL_LANGS = {"", "bash", "sh", "shell", "console"}
CODE_EXT = (".py", ".sh", ".slurm", ".in", ".mjs", ".js", ".ts", ".bash", ".tcl")
REFS = re.compile(r"references/([\w.-]+\.md)")
STATE_PRINTED = re.compile(r"\b(?:STATE|VERDICT)[=:]\s*([A-Z][A-Z_]{2,})\b")

# prose: a prohibition at the start of a clause, a reason, more history wording
CLAUSE_NO = re.compile(r"(?:[;:,.!?(|—–]|\*\*)\s*(?:\*\*)?(?:(?:and|or|then|but)\s+)?(?:\*\*)?"
                       r"(do not|don't|never)(?![\w-])(?:\*\*)?\s*([A-Za-z-]*)", re.I)
NOT_VERB = {"a", "an", "the", "any", "above", "below", "more", "less", "before", "after", "in", "on", "at", "to",
            "from", "with", "for", "by", "over", "under", "zero", "empty", "null", "ever", "again", "once", "both",
            "all", "been", "be", "is", "are", "was", "were"}
REASON = re.compile(r"(?<![\w-])because(?![\w-])|,\s*since(?![\w-])(?!\s+(?:the\s+(?:last|first)\b|\d|[0-9a-f]{7,40}\b))",
                    re.I)
HISTORY = re.compile(r"(?<![\w-])(superseded|motivated the)(?![\w-])", re.I)
QUOTE = re.compile(r"\"[^\"\n]*\"|\u201c[^\u201d\n]*\u201d")
PASSIVE = re.compile(r"(?:\b(?:be|is|are|was|were|been|being)\s+|[;:,(\u2014\u2013-]\s*|^\s*)$", re.I)
SENTENCE_WORDS = 8

# Results against the scripts
EXIT_WORDS = re.compile(r"\bexit(?:s|\s+codes?)?\s*((?:\d+)(?:\s*(?:,|/|or|and)\s*\d+)*)", re.I)
EXIT_ECHO = re.compile(r"\b[A-Z_]*EXIT=(\d+)")
SH_EXIT = re.compile(r"(?:^|[;&|{(]|\bthen\b|\belse\b|\bdo\b)\s*exit\s+(\d+)\b")
JS_EXIT = re.compile(r"\bprocess\.exit(?:Code\s*=\s*|\()\s*(\d+)")
NEED_PRINTED = re.compile(r"(?:print\(\s*f?|echo\s+(?:-e\s+)?|printf\s+|[(+,]\s*)[\"']\s*NEED\s*[:=]")
STATUS_FORMAT = re.compile(r"\b(STATE|VERDICT)[=:]\s*(?:%s|\{)")
CAPS_VALUE = re.compile(r"^[A-Z][A-Z_]{2,}$")
PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", re.M)

# site values: account, partition and qos (writing rule 6)
SCHEDULER = re.compile(r"(?:\bsbatch|\bsrun|\bsalloc|#SBATCH)(?![\w-])([^\n|;&]*)")
LITERAL = re.compile(r"[\"']?(?![$<\"'`{_-])[\w.-]+[\"']?$")
SCRIPT_SITE = re.compile(r"--(?:account|partition|qos)=[\"']?(?![$<\"'`{_-])[\w.-]+|"
                         r"#SBATCH\s+--(?:account|partition|qos)[= ][\"']?(?![$<\"'`{_-])[\w.-]+")
LIB_PATH = re.compile(r"\$\{?MOLAGENT_PKG_ROOT\}?/lib/([\w./-]*[\w-])")

# compare mode: step numbers, Results rows
STEPREF = re.compile(r"\b[Ss]teps?[\s-]+\d+(?:\s*(?:,|and|or|to|-|–)\s*\d+)*")
HEADNUM = re.compile(r"^(#+\s+)\d+[.)]?", re.M)

# compare mode: the facts of a SKILL.md, by kind
FILE = re.compile(r"(?<![\w-])[\w-][\w.-]*\.(?:py|sh|slurm|in|json|jsonl|mol2|mol|sdf|lmp|data|com|gjf"
                  r"|log|out|txt|csv|md|png|xyz|pdb|chk|fchk|lammps|dat|mjs|ts|yaml|yml)\b")
STATUS = re.compile(r"\b(STATE|VERDICT|DETAIL|FINAL|NEXT|JOB|ROUTE|NEED)\s*[=:]\s*([A-Za-z_]+)")
COMMENT = re.compile(r"(?:^|\s)#")
CAPS = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*\b")
EXIT = re.compile(r"\bexit(?:s|\s+code)?\s+(?:with\s+)?(\d+)\b", re.I)
INLINE = re.compile(r"`([^`\n]+)`")
KEY = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z0-9_*]+)+$")
NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w]|\.\d)")
LISTMARK = re.compile(r"^(\s*)\d+\.\s", re.M)
KINDS = ["option", "file", "status", "word", "exit", "key", "number", "row", "phrase", "condition"]
CONDITION = re.compile(r"^\s*\d+\.\s+((?:if|when|unless|only when|only if|for a|for an|except)\b[^.;:,]*)", re.I)
PHRASE = re.compile(r"\b[A-Z]{2,}(?:[ \t]+[A-Z]{2,})+\b")
PRINTS = re.compile(r"\b(?:print|echo|printf|exit|raise|die|error|warn)\b", re.I)
ALWAYS_KEEP = {"NEED", "STOP"}


class ReadError(Exception):
    pass


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError as e:
        raise ReadError("cannot read %s: %s" % (path, e.strerror or e))


def readable(path):
    """The text of a file outside the skill, or '' when it cannot be read."""
    try:
        return read(path) if os.path.isfile(path) else ""
    except ReadError:
        return ""


def scan(lines):
    """Mark every line as code (True) or text; return the marks, the code blocks
    as (language, lines), and whether a fence was left open."""
    marks, blocks = [], []
    fence, lang, cur = None, "", []
    for ln in lines:
        if fence is None:
            m = FENCE.match(ln)
            if m:
                fence, lang, cur = m.group(1), m.group(2).lower(), []
            marks.append(bool(m))
            continue
        s = ln.strip()
        if s and set(s) == {fence[0]} and len(s) >= len(fence):
            blocks.append((lang, cur))
            fence = None
        else:
            cur.append(ln)
        marks.append(True)
    if fence is not None:
        blocks.append((lang, cur))
    return marks, blocks, fence is not None


def cells(row):
    s = row.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


def plain(cell):
    return re.sub(r"[`*]", "", cell).strip().lower()


def tables(seg):
    """Tables in a list of (line, is_code); each a list of rows, separator rows dropped."""
    out, cur = [], []
    for ln, code in list(seg) + [("", False)]:
        if not code and ln.strip().startswith("|"):
            row = cells(ln)
            if not all(SEPARATOR.match(c) for c in row):
                cur.append(row)
        elif cur:
            out.append(cur)
            cur = []
    return out


class Index:
    """Every script of the package, to answer 'does this option, file or name exist'."""

    def __init__(self, root):
        parts, self.files = [], set()
        for dp, dns, fns in os.walk(root):
            dns[:] = [x for x in dns if x not in ("node_modules", ".git", "__pycache__")]
            rel = os.path.relpath(dp, root).split(os.sep)
            code = rel[0] in ("lib", "extension", "packs")
            for f in fns:
                self.files.add(f)
                if code and f.endswith(CODE_EXT):
                    parts.append(readable(os.path.join(dp, f)))
        self.text = "\n".join(parts)
        self.options = set(OPTION.findall(self.text))

    def with_skill(self, skill_dir):
        """This index and the skill's own scripts: a skill of a user's pack is checked against its own options."""
        own = scripts_text(skill_dir)
        ix = Index.__new__(Index)
        ix.files = self.files | {os.path.basename(f) for f in skill_files(skill_dir)}
        ix.text = self.text + "\n" + own
        ix.options = self.options | set(OPTION.findall(own))
        return ix


def package_root(start):
    """The package of start: the first folder above it that holds lib/molagent_paths.py, else the package of
    this script, else $MOLAGENT_PKG_ROOT."""
    for d in (os.path.realpath(start), os.path.dirname(os.path.realpath(__file__))):
        while True:
            if os.path.isfile(os.path.join(d, "lib", "molagent_paths.py")):
                return d
            if os.path.dirname(d) == d:
                break
            d = os.path.dirname(d)
    return os.environ.get("MOLAGENT_PKG_ROOT", "")


def package_skills(root):
    """[(name, folder)] of the package's skills, packs/<field>/<pack>/<name>/SKILL.md, sorted by name."""
    if root not in SKILLS:
        found = glob.glob(os.path.join(glob.escape(root), "packs", "*", "*", "*", "SKILL.md"))
        SKILLS[root] = sorted((os.path.basename(os.path.dirname(p)), os.path.dirname(p)) for p in found)
    return SKILLS[root]


OWN = {"on": False}  # the skill checked is the user's own, outside the package: the skills it names may be too


def own_skill(name):
    """The user's own skill name: in the session's skills view, else in the agent folder's skills/; or None."""
    for base in (os.environ.get("MOLAGENT_SKILLS"),
                 os.path.join(os.path.expanduser(os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent"), "skills")):
        if base and os.path.isfile(os.path.join(base, name, "SKILL.md")):
            return os.path.realpath(os.path.join(base, name))
    return None


def skill_folder(root, name):
    """The one folder of the skill name in the package root; for a skill outside the package also a skill of the
    user's own (own_skill); or None."""
    hits = [d for n, d in package_skills(root) if n == name]
    if len(hits) == 1:
        return hits[0]
    return own_skill(name) if OWN["on"] and not hits else None


SKILLS = {}


def scripts_text(skill_dir):
    parts = []
    for dp, dns, fns in os.walk(os.path.join(skill_dir, "scripts")):
        dns[:] = [x for x in dns if x != "__pycache__"]
        parts.extend(readable(os.path.join(dp, f)) for f in fns if f.endswith(CODE_EXT))
    return "\n".join(parts)


def references(skill_dir):
    d = os.path.join(skill_dir, "references")
    if not os.path.isdir(d):
        return {}
    return {f: read(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".md")}


def masked(lines, marks):
    """Each line with inline code replaced by x's, also code that runs on to the next line; code lines empty."""
    out, inside = [], False
    for ln, code in zip(lines, marks):
        if code or not ln.strip():
            out.append("")
            inside = False
            continue
        buf = []
        for ch in ln:
            if ch == "`":
                inside = not inside
                buf.append(" ")
            else:
                buf.append("x" if inside else ch)
        out.append(QUOTE.sub(lambda m: "x" * len(m.group(0)), "".join(buf)))
    return out


def prohibition(text):
    """The first 'do not' or 'never' at the start of a clause, when it forbids an action."""
    for m in CLAUSE_NO.finditer(text):
        word, nxt = m.group(1).lower(), m.group(2).lower()
        if word != "never" or (nxt and nxt not in NOT_VERB and not nxt.endswith("ed") and not re.fullmatch("x+", nxt)
                               and not (nxt.endswith("s") and not nxt.endswith("ss"))):
            return m.group(0).strip(" *|")
    return None


def scheduler_site(line):
    """A literal account, partition or qos given to sbatch, srun or salloc as -A, -p or -q,
    read up to the first word that is not an option (the script or program) or --wrap."""
    for m in SCHEDULER.finditer(line):
        words = m.group(1).split()
        k = 0
        while k < len(words) and words[k].startswith("-") and not words[k].startswith("--wrap"):
            w = words[k]
            if w in ("-A", "-p", "-q"):
                if k + 1 < len(words) and LITERAL.match(words[k + 1]):
                    return "%s %s" % (w, words[k + 1])
                k += 2
                continue
            if re.match(r"^-[Apq][\w.-]+$", w) and LITERAL.match(w[2:]):
                return w
            k += 1
    return None


def narrative(line):
    """The history words of the old list in a line; 'used to' after a form of 'be' or a clause start is plain."""
    for m in NARRATIVE.finditer(line):
        if m.group(0).lower() == "used to" and PASSIVE.search(line[:m.start()]):
            continue
        return m
    return None


def text_rules(label, lines, marks, probs, offset=0):
    """Rules for every line a skill holds, SKILL.md and references alike."""
    prose = masked(lines, marks)
    for i, ln in enumerate(lines):
        where = "%s line %d" % (label, offset + i + 1)
        if not marks[i]:
            m = narrative(ln)
            if m:
                probs.append("%s: history or narrative (%r)" % (where, m.group(0)))
            # a table row's first cell names the case (a printed line, an option, a file): left out
            rest = "|" + prose[i].split("|", 2)[2] if prose[i].lstrip().startswith("|") and prose[i].count("|") > 1 \
                else prose[i]
            if PROHIBITION.match(ln):
                probs.append("%s: says what not to do; state what to do" % where)
            else:
                p = prohibition(rest)
                if p:
                    probs.append("%s: says what not to do (%r); state what to do" % (where, p))
            m = HISTORY.search(rest)
            if m and not narrative(ln):
                probs.append("%s: history or narrative (%r)" % (where, m.group(0)))
            m = REASON.search(rest)
            if m:
                probs.append("%s: gives a reason (%r); state the instruction only" % (where, m.group(0).strip(", ")))
        if SITE.search(ln) if marks[i] else any(SITE_EQ.search(s) for s in INLINE.findall(ln)):
            probs.append("%s: site value written in the skill" % where)
        elif scheduler_site(ln) if marks[i] else any(scheduler_site(s) for s in INLINE.findall(ln)):
            probs.append("%s: site value written in the skill" % where)


def sentences(label, lines, marks, offset=0):
    """(normalized sentence, where) of every prose sentence of at least SENTENCE_WORDS words;
    tables and headings are left out, a paragraph may span lines."""
    out, para = [], []

    def flush():
        cur, line, inside = [], None, False
        for ch, i in para + [("\n", None)]:
            if line is None and not ch.isspace():
                line = i
            cur.append(ch)
            if ch == "`":
                inside = not inside
            if ch == "\n" or (not inside and ch.isspace() and len(cur) > 1 and cur[-2] in ".!?"):
                n = " ".join(re.sub(r"[*]", "", "".join(cur)).lower().split()).rstrip(".;:")
                if line is not None and len(n.split()) >= SENTENCE_WORDS:
                    out.append((n, "%s line %d" % (label, offset + line + 1)))
                cur, line = [], None

    for i, (ln, code) in enumerate(list(zip(lines, marks)) + [("", False)]):
        s = ln.strip()
        item = re.match(r"^(?:[-*>]\s+|\d+\.\s+)", s)
        if code or not s or s.startswith(("|", "#")) or item:
            if para:
                flush()
            para = []
            if not code and item:
                para = [(ch, i) for ch in s[item.end():] + " "]
            continue
        para += [(ch, i) for ch in s + " "]
    return out


def repeated(groups, probs):
    """Report a sentence that appears a second time in SKILL.md or its references."""
    first = {}
    for n, where in groups:
        if n in first:
            probs.append("%s: the same sentence as %s; write each fact once" % (where, first[n]))
        else:
            first[n] = where


def code_rules(label, blocks, probs, opts):
    for lang, blk in blocks:
        txt = "\n".join(blk)
        for logical in txt.replace("\\\n", " ").split("\n"):
            if "MOLAGENT_SKILLS/" in logical:
                opts.update(OPTION_REF.findall(logical))
        for ph in sorted(set(PLACEHOLDER.findall(txt))):
            if not re.match(r"^[a-z0-9_.-]+$", ph):
                probs.append("%s: placeholder <%s>; write it as <lowercase_name>" % (label, ph))
        if BARE_SCRIPT.search(SKILL_PATH.sub(" ", txt)):
            probs.append("%s: path to a skill file not in full ($MOLAGENT_SKILLS/<name>/...)" % label)
        if lang in SHELL_LANGS:
            defined = set(ASSIGN.findall(txt)) | set(LOOPVAR.findall(txt)) | ENV_OK
            for v in sorted(set(SHELL_VAR.findall(QUOTED.sub(" ", txt))) - defined):
                probs.append("%s: code block uses $%s without defining it in the same block" % (label, v))


FILES = {}


def skill_files(skill_dir, ext=CODE_EXT):
    """{path relative to the skill: text} of the files under scripts/."""
    key = (os.path.abspath(skill_dir), ext)
    if key not in FILES:
        FILES[key] = read_scripts(skill_dir, ext)
    return FILES[key]


def read_scripts(skill_dir, ext):
    """A link that points nowhere is left out."""
    out = {}
    for dp, dns, fns in os.walk(os.path.join(skill_dir, "scripts")):
        dns[:] = sorted(x for x in dns if x != "__pycache__")
        for f in sorted(fns):
            p = os.path.join(dp, f)
            if f.endswith(ext) and os.path.isfile(p):
                out[os.path.relpath(p, skill_dir)] = read(p)
    return out


TREES = {}


def py_tree(text):
    if text not in TREES:
        try:
            TREES[text] = ast.parse(text)
        except (SyntaxError, ValueError):
            TREES[text] = None
    return TREES[text]


def exit_value(node, consts=None):
    """The exit codes an argument of sys.exit() gives: an int, a module constant, 1 for a message,
    both sides of an if."""
    if isinstance(node, ast.Name) and consts and node.id in consts:
        return [consts[node.id]]
    if node is None:
        return [0]
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return []
        if isinstance(node.value, int):
            return [node.value]
        if isinstance(node.value, str):
            return [1]
        return [0] if node.value is None else []
    if isinstance(node, ast.JoinedStr) or (isinstance(node, ast.BinOp) and isinstance(node.left, ast.Constant)
                                           and isinstance(node.left.value, str)):
        return [1]
    if isinstance(node, ast.IfExp):
        return exit_value(node.body, consts) + exit_value(node.orelse, consts)
    return []


def int_constants(tree):
    """{name: int} of the module-level assignments of an int."""
    return {tg.id: n.value.value for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, int) and not isinstance(n.value.value, bool)
            for tg in n.targets if isinstance(tg, ast.Name)}


def main_block(tree):
    """(first, last) line of the module's `if __name__ == "__main__":` blocks."""
    return [(n.lineno, getattr(n, "end_lineno", n.lineno)) for n in tree.body if isinstance(n, ast.If)
            and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"]


def func_name(call):
    f = call.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def py_exits(tree):
    """[(code, line)] that a Python script returns: sys.exit, SystemExit, os._exit, parser.error,
    and the int returns of the function given to sys.exit()."""
    out, defs, parsers = [], {}, set()
    consts = int_constants(tree)
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs[n.name] = n
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and \
                func_name(n.value) in ("ArgumentParser", "add_parser"):
            parsers.update(t.id for t in n.targets if isinstance(t, ast.Name))

    def returns(fn):
        res, todo = [], list(fn.body)
        while todo:
            n = todo.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
                continue
            if isinstance(n, ast.Return):
                res += [(c, n.lineno) for c in exit_value(n.value, consts)]
            todo.extend(ast.iter_child_nodes(n))
        return res

    for n in ast.walk(tree):
        arg, line, given = None, getattr(n, "lineno", 0), False
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "error" and \
                isinstance(n.func.value, ast.Name) and n.func.value.id in parsers:
            out.append((2, line))
            continue
        if isinstance(n, ast.Call) and (
                (isinstance(n.func, ast.Attribute) and n.func.attr in ("exit", "_exit")
                 and isinstance(n.func.value, ast.Name) and n.func.value.id in ("sys", "os"))
                or (isinstance(n.func, ast.Name) and n.func.id in ("exit", "quit", "SystemExit"))):
            arg, given = (n.args[0] if n.args else None), True
        elif isinstance(n, ast.Raise) and isinstance(n.exc, ast.Name) and n.exc.id == "SystemExit":
            given = True
        if not given:
            continue
        if isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name) and arg.func.id in defs:
            out += returns(defs[arg.func.id])
        else:
            out += [(c, line) for c in exit_value(arg, consts)]
    return out


def sh_exits(text):
    """[(code, line)] of the literal exit codes of a shell script; a here-document's body is left out."""
    out, until = [], None
    for i, ln in enumerate(text.split("\n")):
        if until is not None:
            if ln.strip() == until:
                until = None
            continue
        if ln.lstrip().startswith("#"):
            continue
        out += [(int(c), i + 1) for c in SH_EXIT.findall(ln) + JS_EXIT.findall(ln)]
        m = re.search(r"<<-?\s*[\"']?(\w+)[\"']?", ln)
        if m:
            until = m.group(1)
    return out


def file_exits(rel, text):
    if rel.endswith(".py"):
        tree = py_tree(text)
        return py_exits(tree) if tree else []
    return sh_exits(text)


def py_defaults(tree):
    """{option: [default]} of every add_argument with a literal default (store_true: False)."""
    out = {}
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and func_name(n) == "add_argument"):
            continue
        names = [a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        kw = {k.arg: k.value for k in n.keywords}
        if "default" in kw:
            if not isinstance(kw["default"], ast.Constant):
                continue
            val = kw["default"].value
        elif isinstance(kw.get("action"), ast.Constant) and kw["action"].value in ("store_true", "store_false"):
            val = kw["action"].value == "store_false"
        else:
            continue
        for o in names:
            if o.startswith("--"):
                out.setdefault(o, []).append(val)
    return out


def formatted_states(tree):
    """STATE and VERDICT values a script prints through a format inside print(): the capital strings of
    the format expression, and the capital strings assigned to a name it uses."""
    def literal(expr):
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str) and CAPS_VALUE.match(expr.value):
            return {expr.value}
        if isinstance(expr, ast.IfExp):
            return literal(expr.body) | literal(expr.orelse)
        if isinstance(expr, ast.BoolOp):
            return set().union(*(literal(v) for v in expr.values))
        return set()

    assigned = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name) and literal(n.value):
                    assigned.setdefault(t.id, set()).update(literal(n.value))
    out = set()

    def values(expr):
        for x in ast.walk(expr):
            if isinstance(x, ast.Constant) and isinstance(x.value, str) and CAPS_VALUE.match(x.value):
                out.add(x.value)
            elif isinstance(x, ast.Name):
                out.update(assigned.get(x.id, ()))

    printed = [x for c in ast.walk(tree) if isinstance(c, ast.Call) and func_name(c) == "print"
               for a in c.args for x in ast.walk(a)]
    for n in printed:
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Mod) and isinstance(n.left, ast.Constant) \
                and isinstance(n.left.value, str) and STATUS_FORMAT.search(n.left.value):
            right = n.right.elts if isinstance(n.right, ast.Tuple) else [n.right]
            first = len(re.findall(r"%[^%]", n.left.value[:STATUS_FORMAT.search(n.left.value).end()])) - 1
            if 0 <= first < len(right):
                values(right[first])
        elif isinstance(n, ast.JoinedStr):
            parts = n.values
            for k in range(len(parts) - 1):
                if isinstance(parts[k], ast.Constant) and isinstance(parts[k].value, str) and \
                        re.search(r"\b(?:STATE|VERDICT)[=:]\s*$", parts[k].value) and \
                        isinstance(parts[k + 1], ast.FormattedValue):
                    values(parts[k + 1].value)
    return out


def local_modules(path, skill_dir):
    """Python files of the skill that the script at path imports, and theirs."""
    seen, todo = set(), [path]
    while todo:
        p = todo.pop()
        for a, b in PY_IMPORT.findall(read(p)):
            mod = (a or b).replace(".", os.sep)
            for base in (os.path.dirname(p), os.path.join(skill_dir, "scripts")):
                q = os.path.join(base, mod + ".py")
                if os.path.isfile(q) and q not in seen and q != path:
                    seen.add(q)
                    todo.append(q)
    return seen


def results_rules(name, skill_dir, root, alltext, results, files, probs):
    """Every exit code, NEED and STATE/VERDICT value of the skill's scripts in Results. Returns the
    scripts the skill's options may come from."""
    run = set()
    for s, f in SKILL_PATH.findall(alltext):
        p = os.path.join(skill_dir, f.rstrip("."))
        if s == name and f.startswith("scripts/") and os.path.isfile(p):
            run.add(p)
            if p.endswith(".py"):
                run |= local_modules(p, skill_dir)
    listed = {int(c) for grp in EXIT_WORDS.findall(results) for c in re.findall(r"\d+", grp)} | \
        {int(c) for c in EXIT_ECHO.findall(results)}
    for p in sorted(run):
        rel = os.path.relpath(p, skill_dir)
        main = rel in {os.path.relpath(os.path.join(skill_dir, f.rstrip(".")), skill_dir)
                       for s, f in SKILL_PATH.findall(alltext) if s == name}
        text = read(p)
        tree = py_tree(text) if p.endswith(".py") else None
        if p.endswith(".py") and not main and tree is not None:
            skip = main_block(tree) + [(fn.lineno, getattr(fn, "end_lineno", fn.lineno)) for fn in ast.walk(tree)
                                       if isinstance(fn, ast.FunctionDef) and fn.name == "main"]
            codes = [(c, ln) for c, ln in py_exits(tree) if not any(a <= ln <= b for a, b in skip)]
        else:
            codes = file_exits(rel, text)
        for c in sorted({c for c, _ in codes} - listed - {0}):
            ln = min(x for k, x in codes if k == c)
            probs.append("Results: exit %d, returned by %s line %d, is not covered" % (c, rel, ln))
    # the skill's own scripts, those of the skills its commands name, and the lib files it names
    pool = dict(files)
    for s in sorted(set(s for s, _ in SKILL_PATH.findall(alltext)) - {name}):
        sd = skill_folder(root, s)
        pool.update({s + "/" + k: v for k, v in (skill_files(sd) if sd else {}).items()})
    for f in sorted(set(re.findall(r"\b([\w-]+\.(?:py|sh))\b", alltext + "\n".join(files.values())))):
        if os.path.isfile(os.path.join(root, "lib", f)):
            pool["lib/" + f] = readable(os.path.join(root, "lib", f))
    needs = sorted(rel for rel, text in files.items() if NEED_PRINTED.search(text))
    if needs and not re.search(r"\bNEED\b", results):
        probs.append("Results: NEED lines, printed by %s, are not covered" % needs[0])
    shown = set()
    for rel, text in files.items():
        tree = py_tree(text) if rel.endswith(".py") else None
        if tree is not None:
            shown |= formatted_states(tree)
    literal = set(STATE_PRINTED.findall("\n".join(files.values())))
    for v in sorted(shown | literal):
        if re.search(r"\b%s\b" % v, alltext) and not re.search(r"\b%s\b" % v, results):
            probs.append("Results: %s, printed by the scripts, is not covered" % v)
        elif v not in literal and not re.search(r"\b%s\b" % v, alltext):
            probs.append("Results: %s, printed by the scripts, is not covered" % v)
    return pool


def site_rules(skill_dir, probs):
    """Site values written in the skill's scripts."""
    for rel, text in skill_files(skill_dir, CODE_EXT + (".tmpl",)).items():
        for i, ln in enumerate(text.split("\n")):
            m = SCRIPT_SITE.search(ln)
            found = m.group(0) if m else scheduler_site(ln)
            if found:
                probs.append("%s line %d: site value written in the script (%r)" % (rel, i + 1, found))


def option_rules(name, skill_dir, root, blocks_all, spans, rows, pool, known, probs):
    """Options of a command in the scripts of the skill it runs; Options rows in the scripts the
    skill runs; each default equal to the script's. Options in no script of the package (known)
    are reported by check_skill already."""
    libs = "\n".join(v for k, v in pool.items() if k.startswith("lib/"))
    own = {os.path.basename(k) for k in skill_files(skill_dir)}
    mine = set(OPTION.findall("\n".join(skill_files(skill_dir).values()) + libs))
    for sp in spans:
        sp = re.split(r"\s*(?:\|\||&&|;|\|)\s*", sp)[0]
        words = sp.split()
        if words and words[0] in own:
            for o in OPTION.findall(sp):
                if o not in mine and o != "--help":
                    probs.append("option %s is in no script of %s" % (o, name))
    for txt in blocks_all:
        for logical in txt.replace("\\\n", " ").split("\n"):
            for m in SKILL_PATH.finditer(logical):
                s, f = m.group(1), m.group(2)
                sd = skill_dir if s == name else skill_folder(root, s)
                if not sd or not os.path.isdir(sd):
                    continue
                have = set(OPTION.findall("\n".join(skill_files(sd).values()) + libs))
                # the command's own options: up to a pipe, && or ;, and before a lone -- that starts a wrapped command
                for o in OPTION.findall(re.split(r"\s*(?:\||\|\||&&|;)\s*|\s--(?=\s|$)", logical[m.end():])[0]):
                    if o in known and o not in have and o != "--help":
                        probs.append("option %s is in no script of %s" % (o, s))
    have = set(OPTION.findall("\n".join(pool.values())))
    defaults = {}
    for rel, text in pool.items():
        tree = py_tree(text) if rel.endswith(".py") else None
        if tree is not None:
            for o, vals in py_defaults(tree).items():
                defaults.setdefault(o, []).extend((v, rel) for v in vals)
    for opt, default in rows:
        if opt not in have:
            if opt in known:
                probs.append("option %s is in no script the skill runs" % opt)
            continue
        cell = re.sub(r"[`*]", "", default).strip().strip("\"'")
        if re.fullmatch(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?", cell):
            cell = cell.replace(",", "")
        vals = [v for v, _ in defaults.get(opt, []) if not isinstance(v, bool) and v is not None]
        if not vals or " " in cell or cell.lower() in ("—", "-", "", "none", "off", "on", "empty") or \
                re.search(r"[$<{]", cell) or any(not k.endswith(".py") and opt in v for k, v in pool.items()):
            continue
        num = re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", cell)
        same = any((float(cell) == float(v)) if num and isinstance(v, (int, float)) else str(v) == cell
                   for v in vals)
        if not same:
            probs.append("Options: the default of %s is %s; %s has %s" % (
                opt, cell, defaults[opt][0][1], ", ".join(sorted({repr(v) for v in vals}))))


# Reuse: steps owned by structure-convert (references/standard.md, Reuse).
OWNER_IO = "structure-convert"
IO_DEF = re.compile(r"^\s*def\s+((?:\w+_)?(?:read|parse|load|write)_?(?:mol2|sdf|pdb|xyz|lammps|lmp|data|dump|poscar|cif|gro|final_lmp)\w*)\s*\(", re.M)
# a call of the obabel program or an import of the OpenBabel module; a word in a message is no call
OBABEL = re.compile(r"(?:^|[;&|(`]|\$\(|\bthen|\bdo)\s*obabel\s+-|\b(?:from|import)\s+(?:openbabel|pybel)\b")
SHARED_NAMES = {"__init__.py"}
QUOTES = ('"' * 3, "'" * 3)


def code_lines(text):
    """Lines of a script that are not blank, a comment or a docstring delimiter."""
    return [ln for ln in text.split("\n")
            if ln.strip() and not ln.strip().startswith("#") and not ln.strip().startswith(QUOTES)]


MOLIO_CALL = re.compile(r"\b(molio\.|lammps_full\.|mol2_rows\(|fmt_mol2\.|fmt_lammps\.|Chem\.MolFrom\w*File\()")


def uses_molio(text, func):
    """True when the body of `func` in `text` reads or writes through molio, or reads an RDKit
    molecule with RDKit's own file reader."""
    m = re.search(r"^(\s*)def\s+%s\s*\(" % re.escape(func), text, re.M)
    if not m:
        return False
    indent, body = len(m.group(1)), []
    for ln in text[m.end():].split("\n")[1:]:
        if ln.strip() and len(ln) - len(ln.lstrip()) <= indent:
            break
        body.append(ln)
    return bool(MOLIO_CALL.search("\n".join(body)))


def reuse_rules(name, skill_dir, root, probs):
    """A step another skill owns, done here; a script name another skill also uses."""
    if name != OWNER_IO:
        for rel, text in sorted(skill_files(skill_dir).items()):
            for f in IO_DEF.findall(text):
                if uses_molio(text, f):
                    continue
                probs.append("reuse: %s defines %s; read and write structure files with %s's molio"
                             % (rel, f, OWNER_IO))
            if any(OBABEL.search(ln) for ln in code_lines(text)):
                probs.append("reuse: %s runs OpenBabel; convert with %s's convert.py" % (rel, OWNER_IO))
    mine = {os.path.basename(r) for r in skill_files(skill_dir)}
    for other, od in package_skills(root):
        if other == name or not os.path.isdir(os.path.join(od, "scripts")):
            continue
        for f in sorted((mine & {os.path.basename(r) for r in skill_files(od)}) - SHARED_NAMES):
            probs.append("reuse: scripts/%s has the same name as %s's; call %s's script, "
                         "or name this one for what it does" % (f, other, other))


def check_skill(skill_dir, index):
    name = os.path.basename(os.path.abspath(skill_dir))
    path = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(path):
        return name, ["no SKILL.md"]
    probs = []
    text = read(path)
    lines = text.rstrip("\n").split("\n")
    fm0 = lines[1:lines.index("---", 1)] if lines[0] == "---" and "---" in lines[1:] else []
    meta = 0
    for i, ln in enumerate(fm0):
        if ln == "metadata:" and meta_lines(fm0, i):
            meta = 1 + len(meta_lines(fm0, i))
            break
    if len(lines) - meta > MAX_LINES:
        probs.append("length: %d lines, at most %d" % (len(lines) - meta, MAX_LINES))

    # frontmatter
    if lines[0] != "---" or "---" not in lines[1:]:
        return name, probs + ["frontmatter: not enclosed in '---' lines"]
    end = lines.index("---", 1)
    keys = {}
    fm = lines[1:end]
    skip = set()
    for i, ln in enumerate(fm):
        if i in skip:
            continue
        if ln == "metadata:":
            if "metadata" in keys:
                probs.append("frontmatter: key 'metadata' twice")
            elif not meta_lines(fm, i):
                probs.append(META_RULE)
            skip.update(meta_lines(fm, i))
            keys["metadata"] = ""
            continue
        m = re.match(r"^([A-Za-z-]+): (\S.*)$", ln)
        if m and m.group(1) == "metadata":
            probs.append(META_RULE)
            keys.setdefault("metadata", "")
            continue
        if not m:
            probs.append("frontmatter: not one 'key: value' line: %r" % ln[:60])
        elif m.group(1) in keys:
            probs.append("frontmatter: key '%s' twice" % m.group(1))
        else:
            keys[m.group(1)] = m.group(2)
    for k in sorted(set(keys) - KEYS):
        probs.append("frontmatter: key '%s' is not allowed" % k)
    if keys.get("name") != name:
        probs.append("name: %r is not the folder name %r" % (keys.get("name"), name))
    if not NAME.match(name) or len(name) > 64:
        probs.append("name: lowercase letters, digits and single hyphens, at most 64 characters")
    desc = keys.get("description", "")
    if not desc:
        probs.append("description: missing")
    else:
        if len(desc) > MAX_DESC:
            probs.append("description: %d characters, at most %d" % (len(desc), MAX_DESC))
        if not desc[0].isalpha():
            probs.append("description: does not start with a letter")
        if "Use when" not in desc:
            probs.append("description: no 'Use when'")
        for bad in (": ", " #"):
            if bad in desc:
                probs.append("description: contains %r, which breaks the frontmatter" % bad)
        if desc.endswith(":"):
            probs.append("description: ends with ':'")
    if keys.get("disable-model-invocation", "true") != "true":
        probs.append("disable-model-invocation: the only allowed value is true")

    # body
    body = lines[end + 1:]
    marks, blocks, unclosed = scan(body)
    if unclosed:
        probs.append("a code block is never closed")
    opts = set()
    for i, ln in enumerate(body):
        if not marks[i]:
            opts.update(OPTION_REF.findall(" ".join(s for s in INLINE.findall(ln) if s.startswith("--"))))
    heads = []
    for i, ln in enumerate(body):
        m = None if marks[i] else HEADING.match(ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    top = [(lvl, t) for _, lvl, t in heads if lvl <= 2]
    want = [(1, name)] + [(2, s) for s in SECTIONS]
    if top != want:
        probs.append("sections: found [%s]; the standard is [# %s, ## %s]" % (
            ", ".join("#" * lvl + " " + t for lvl, t in top), name, ", ## ".join(SECTIONS)))
    first = next((ln for ln in body if ln.strip()), "")
    if first.strip() != "# " + name:
        probs.append("body: the first line is not '# %s'" % name)
    tops = [(i, lvl, t) for i, lvl, t in heads if lvl <= 2] + [(len(body), 0, "")]
    results, rows = "", []
    for k in range(len(tops) - 1):
        i, lvl, t = tops[k]
        seg = [(body[x], marks[x]) for x in range(i + 1, tops[k + 1][0])]
        content = [ln.strip() for ln, _ in seg if ln.strip()]
        if t == "Results":
            results = "\n".join(ln for ln, _ in seg)
        if lvl == 1:
            if not content or len(content) > MAX_INTRO:
                probs.append("intro: one sentence under '# %s' (found %d lines)" % (name, len(content)))
            continue
        if t not in SECTIONS:
            continue
        if not content:
            probs.append("%s: empty; write None." % t)
            continue
        if content == ["None."]:
            if t in NEVER_EMPTY:
                probs.append("%s: cannot be None." % t)
            continue
        if t in HEADERS:
            tabs = tables(seg)
            if not tabs:
                probs.append("%s: no table" % t)
            for tab in tabs:
                if t in ("Inputs", "Options"):
                    for row in tab[1:]:
                        opts.update(OPTION_REF.findall(row[0]))
                        std = t == "Options" and [plain(c) for c in tab[0]] == HEADERS[t] and len(row) > 1
                        rows += [(o, row[1] if std else "") for o, star in OPTION_REF.findall(row[0]) if not star]
                hdr = [plain(c) for c in tab[0]]
                if hdr != HEADERS[t]:
                    probs.append("%s: table header [%s]; the standard is [%s]" % (
                        t, " | ".join(hdr), " | ".join(HEADERS[t])))
                elif t == "Inputs":
                    for row in tab[1:]:
                        if len(row) < 2 or plain(row[1]) not in FROM:
                            probs.append("Inputs: 'from' of %r is %r; use user, config, file, run or default" % (
                                row[0], row[1] if len(row) > 1 else ""))
        if t == "Steps" and not any(re.match(r"^1\.\s", ln) for ln, code in seg if not code):
            probs.append("Steps: not a numbered list starting at '1.'")

    text_rules("SKILL.md", body, marks, probs, offset=end + 1)
    code_rules("SKILL.md", blocks, probs, opts)
    said = sentences("SKILL.md", body, marks, offset=end + 1)
    code_all = ["\n".join(blk) for _, blk in blocks]

    # references: each named file exists, each file is named
    refs = references(skill_dir)
    named = set(REFS.findall(text))
    for f in sorted(named - set(refs)):
        probs.append("references/%s is named but does not exist" % f)
    for f in sorted(set(refs) - named):
        probs.append("references/%s is never named in SKILL.md" % f)
    for f, rtext in refs.items():
        rl = rtext.rstrip("\n").split("\n")
        rm, rb, ru = scan(rl)
        if ru:
            probs.append("references/%s: a code block is never closed" % f)
        text_rules("references/" + f, rl, rm, probs)
        code_rules("references/" + f, rb, probs, opts)
        said += sentences("references/" + f, rl, rm)
        code_all += ["\n".join(blk) for _, blk in rb]
        for i, ln in enumerate(rl):
            if not rm[i]:
                opts.update(OPTION_REF.findall(" ".join(s for s in INLINE.findall(ln) if s.startswith("--"))))
    repeated(said, probs)

    # everything named exists
    alltext = text + "\n" + "\n".join(refs.values())
    root = package_root(skill_dir)
    OWN["on"] = os.path.commonpath([os.path.realpath(skill_dir), os.path.realpath(os.path.join(root, "packs"))]) != \
        os.path.realpath(os.path.join(root, "packs"))
    for label, t in [("SKILL.md", text)] + [("references/" + f, refs[f]) for f in sorted(refs)]:
        for i, ln in enumerate(t.split("\n"), 1):
            for s in sorted(set(OLD_SKILL_PATH.findall(ln))):
                probs.append("%s line %d: $MOLAGENT_PKG_ROOT/skills/%s/ is the old form: write $MOLAGENT_SKILLS/%s/" % (label, i, s, s))
    for s, f in sorted(set(SKILL_PATH.findall(alltext))):
        f = f.rstrip(".")
        sd = skill_dir if s == name else skill_folder(root, s)
        if not sd or not os.path.exists(os.path.join(sd, f)):
            probs.append("path not found: $MOLAGENT_SKILLS/%s/%s" % (s, f))
    for opt, star in sorted(opts):
        found = any(o.startswith(opt) for o in index.options) if star else opt in index.options
        if not found:
            probs.append("option %s%s is in no script" % (opt, star))
    for v in sorted(set(STATE_PRINTED.findall(scripts_text(skill_dir)))):
        if not re.search(r"\b%s\b" % v, alltext):
            probs.append("Results: %s, printed by the scripts, is not covered" % v)
    for f in sorted(set(LIB_PATH.findall(alltext))):
        if not os.path.exists(os.path.join(root, "lib", f.rstrip("."))):
            probs.append("path not found: lib/%s" % f.rstrip("."))
    files = skill_files(skill_dir)
    pool = results_rules(name, skill_dir, root, alltext, results, files, probs)
    spans = [s for ln, c in zip(body, marks) if not c for s in INLINE.findall(ln)]
    for rtext in refs.values():
        rl = rtext.split("\n")
        spans += [s for ln, c in zip(rl, scan(rl)[0]) if not c for s in INLINE.findall(ln)]
    option_rules(name, skill_dir, root, code_all, spans, rows, pool, index.options, probs)
    site_rules(skill_dir, probs)
    reuse_rules(name, skill_dir, root, probs)
    return name, probs


def norm(cell):
    return " ".join(re.sub(r"[`*]", "", cell).split()).lower()


def clean(s):
    """Text without file names, options, <placeholders> and $variables."""
    s = OPTION.sub(" ", FILE.sub(" ", s))
    s = re.sub(r"<[^<>\n]*>", " ", s)
    return re.sub(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", " ", s)


def facts(text):
    lines = text.split("\n")
    marks, _, _ = scan(lines)
    tabs = tables(list(zip(lines, marks)))
    f = {k: set() for k in KINDS}
    f["option"] = set(OPTION.findall(text))
    f["file"] = set(FILE.findall(text))
    f["status"] = {"%s=%s" % m for m in STATUS.findall(text)}
    f["exit"] = {"exit %s" % n for n in EXIT.findall(text) + EXIT_ECHO.findall(text)}
    for tab in tabs:
        if plain(tab[0][0]) in ("exit", "exit code", "rc"):
            for row in tab[1:]:
                f["exit"].update("exit %s" % n for n in re.findall(r"\d+", row[0]))
    f["key"] = {s.strip() for s in INLINE.findall(text) if KEY.match(s.strip()) and not FILE.fullmatch(s.strip())}
    rest = clean(text)
    # Words: every capitalized word of code (blocks and `spans`); in prose only
    # names with an underscore and NEED/STOP, since prose capitals are emphasis.
    # Names a code block assigns (MONOMER=...) are the old procedure's variables.
    # A comment inside a code block (# ...) counts as prose.
    split = [COMMENT.split(ln, 1) + [""] for ln, c in zip(lines, marks) if c]
    code = "\n".join([s[0] for s in split] + INLINE.findall(text))
    prose = INLINE.sub(" ", "\n".join([ln for ln, c in zip(lines, marks) if not c] + [s[1] for s in split]))
    f["word"] = ({w for w in CAPS.findall(clean(code)) if len(w) >= 3}
                 | {w for w in CAPS.findall(clean(prose)) if "_" in w or w in ALWAYS_KEEP}) - set(ASSIGN.findall(code))
    f["number"] = set(NUMBER.findall(STEPREF.sub(" ", HEADNUM.sub(r"\1", LISTMARK.sub(r"\1", rest)))))
    f["phrase"] = set(PHRASE.findall(prose))
    f["condition"] = {norm(m.group(1)) for ln, c in zip(lines, marks) if not c for m in [CONDITION.match(ln)] if m}
    f["row"] = set(results_rows(text))
    defaults = {}
    for tab in tabs:
        hdr = [plain(c) for c in tab[0]]
        if "default" in hdr:
            k = hdr.index("default")
            for row in tab[1:]:
                if k < len(row):
                    for opt in OPTION.findall(row[0]):
                        defaults[opt] = norm(row[k])
    return f, defaults


def results_rows(text):
    """Each row of the Results table, as the status words and exit codes of its printed cell."""
    sec = text.split("\n## Results", 1)[1].split("\n## ", 1)[0] if "\n## Results" in text else ""
    lines = sec.split("\n")
    out = []
    for tab in tables(list(zip(lines, scan(lines)[0]))):
        if [plain(c) for c in tab[0]] != HEADERS["Results"]:
            continue
        for row in tab[1:]:
            key = {"%s=%s" % m for m in STATUS.findall(row[0])} | \
                  {"exit%s" % c for grp in EXIT_WORDS.findall(row[0]) for c in re.findall(r"\d+", grp)} | \
                  {"exit%s" % c for c in EXIT_ECHO.findall(row[0])}
            if key:
                out.append("+".join(sorted(key)))
    return out


def present(kind, tok, nf, ntext):
    if kind == "phrase":
        return tok in ntext
    if kind == "condition":
        return tok in norm(ntext)
    if kind == "status":
        key, val = tok.split("=", 1)
        return bool(re.search(r"\b%s\b" % key, ntext) and re.search(r"\b%s\b" % re.escape(val), ntext))
    if kind in ("file", "key"):
        return tok in nf[kind] or tok in ntext
    if kind == "word":
        return bool(re.search(r"\b%s\b" % re.escape(tok), ntext))
    return tok in nf[kind]


def in_code(kind, tok, index):
    if kind == "option":
        return tok in index.options
    if kind == "file":
        return tok in index.files or tok in index.text
    if kind == "word":
        return tok in ALWAYS_KEEP or tok in index.text
    if kind == "key":
        return tok.split(".")[0] in index.text
    if kind == "phrase":
        word = re.compile(r"\b%s\b" % re.escape(tok))
        return any(PRINTS.search(ln) and word.search(ln) for ln in index.text.split("\n") if tok in ln)
    return True


def kept_rows(old, new):
    """Old Results rows that a new row keeps: one with all of its tokens, or one with some of them
    that no other old row has."""
    kept = set()
    for r in old:
        rs = set(r.split("+"))
        for n in new:
            ns = set(n.split("+"))
            if rs <= ns or (ns <= rs and not any(ns <= set(o.split("+")) for o in old if o != r)):
                kept.add(r)
    return kept


def compare(old_text, new_text, accept, index):
    of, od = facts(old_text)
    nf, nd = facts(new_text)
    out, bad = [], 0
    kept = kept_rows(of["row"], nf["row"])
    for kind in KINDS:
        for tok in sorted(of[kind]):
            if (tok in kept) if kind == "row" else present(kind, tok, nf, new_text):
                continue
            if kind == "phrase" and not in_code(kind, tok, index):
                continue
            if tok in accept:
                out.append("  accepted  %-7s %s" % (kind, tok))
            elif not in_code(kind, tok, index):
                out.append("  stale     %-7s %s   (in no script; dropping it is right)" % (kind, tok))
            else:
                out.append("  lost      %-7s %s" % (kind, tok))
                bad += 1
    for opt in sorted(set(od) & set(nd)):
        if od[opt] != nd[opt]:
            tok = "default:" + opt
            if tok in accept:
                out.append("  accepted  default %s: %s -> %s" % (opt, od[opt], nd[opt]))
            else:
                out.append("  changed   default %s: %s -> %s" % (opt, od[opt], nd[opt]))
                bad += 1
    return out, bad


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description="Check skills against the skill standard.")
    ap.add_argument("skills", nargs="+", metavar="SKILL_DIR")
    ap.add_argument("--against", metavar="OLD_SKILL_MD", help="old SKILL.md: report what the new one lacks")
    ap.add_argument("--accept", action="append", default=[], metavar="TOKEN[,TOKEN...]",
                    help="tokens of the old file that are dropped on purpose; "
                         "write --accept=TOKEN,... when the first token starts with --")
    a = ap.parse_args()
    if a.against and len(a.skills) != 1:
        ap.error("--against takes exactly one SKILL_DIR")
    for d in a.skills:
        if not os.path.isdir(d):
            ap.error("not a directory: %s" % d)
    try:
        return run(a)
    except ReadError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2


def run(a):
    old_text = None
    if a.against:
        if not os.path.isfile(a.against):
            raise ReadError("cannot read %s: not a file" % a.against)
        old_text = read(a.against)
    index = Index(package_root(a.skills[0]))
    failed = 0
    for d in a.skills:
        ix = index.with_skill(d)
        name, probs = check_skill(d, ix)
        print("CHECK %s" % name)
        for p in probs:
            print("  FAIL  %s" % p)
        bad = len(probs)
        if a.against:
            refs = references(d)
            new_text = read(os.path.join(d, "SKILL.md")) + "\n" + "\n".join(refs.values())
            accept = {t.strip() for x in a.accept for t in x.split(",") if t.strip()}
            out, lost = compare(old_text, new_text, accept, ix)
            print("COMPARE %s against %s" % (name, a.against))
            print("\n".join(out) if out else "  nothing lost")
            bad += lost
        print("VERDICT=%s %s%s" % ("PASS" if not bad else "FAIL", name,
                                   "" if not bad else " (%d problem%s)" % (bad, "s" if bad > 1 else "")))
        failed += bool(bad)
    if len(a.skills) > 1:
        print("SUMMARY pass=%d fail=%d" % (len(a.skills) - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
