#!/usr/bin/env python3
"""skill_check.py -- check skills against skills/skill-standard/references/standard.md.

Usage:
  skill_check.py SKILL_DIR [SKILL_DIR ...]
      the form, and that every script and option the skill names exists
  skill_check.py SKILL_DIR --against OLD_SKILL_MD [--accept=TOKEN[,TOKEN...]]
      also: every option, file name, status word, exit code, number and default
      of the old file is still in the new SKILL.md or its references/

Prints one line per problem and VERDICT=PASS or VERDICT=FAIL per skill.
Exit 0 when every skill passes, 1 when any fails, 2 on a usage error.
Stdlib only.
"""

import argparse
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
KEYS = {"name", "description", "disable-model-invocation"}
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
SKILL_PATH = re.compile(r"\$\{?MOLAGENT_PKG_ROOT\}?/skills/([a-z0-9-]+)/([\w./-]*[\w-])")
BARE_SCRIPT = re.compile(r"(?<![\w/.$-])scripts/[\w.-]+")
OPTION = re.compile(r"(?<![\w-])--[A-Za-z](?:[\w-]*\w)?")
OPTION_REF = re.compile(r"(?<![\w-])(--[A-Za-z](?:[\w-]*\w)?)(-?\*)?")
PLACEHOLDER = re.compile(r"(?<!@)<(?![<=-])([^<>\s'\"]+)>")
QUOTED = re.compile(r"'[^'\n]*'")
SHELL_VAR = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
ASSIGN = re.compile(r"(?:^|[\s;(&|])(?:export\s+|local\s+)?([A-Za-z_][A-Za-z0-9_]*)=", re.M)
LOOPVAR = re.compile(r"\b(?:for|read(?:\s+-\w+)*)\s+([A-Za-z_][A-Za-z0-9_]*)")
ENV_OK = {"MOLAGENT_PKG_ROOT", "MOLAGENT_EFFECTIVE_CONFIG", "HOME", "USER", "PATH", "PWD", "TMPDIR", "SLURM_JOB_ID",
          "SLURM_SUBMIT_DIR", "SLURM_CPUS_PER_TASK", "SLURM_NTASKS"}
SHELL_LANGS = {"", "bash", "sh", "shell", "console"}
CODE_EXT = (".py", ".sh", ".slurm", ".in", ".mjs", ".js", ".ts", ".bash", ".tcl")
REFS = re.compile(r"references/([\w.-]+\.md)")
STATE_PRINTED = re.compile(r"\b(?:STATE|VERDICT)[=:]\s*([A-Z][A-Z_]{2,})\b")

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
KINDS = ["option", "file", "status", "word", "exit", "key", "number"]
ALWAYS_KEEP = {"NEED", "STOP"}


def read(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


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
            code = rel[0] in ("lib", "extension", "skills")
            for f in fns:
                self.files.add(f)
                if code and f.endswith(CODE_EXT):
                    parts.append(read(os.path.join(dp, f)))
        self.text = "\n".join(parts)
        self.options = set(OPTION.findall(self.text))


def scripts_text(skill_dir):
    parts = []
    for dp, dns, fns in os.walk(os.path.join(skill_dir, "scripts")):
        dns[:] = [x for x in dns if x != "__pycache__"]
        parts.extend(read(os.path.join(dp, f)) for f in fns if f.endswith(CODE_EXT))
    return "\n".join(parts)


def references(skill_dir):
    d = os.path.join(skill_dir, "references")
    if not os.path.isdir(d):
        return {}
    return {f: read(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".md")}


def text_rules(label, lines, marks, probs, offset=0):
    """Rules for every line a skill holds, SKILL.md and references alike."""
    for i, ln in enumerate(lines):
        where = "%s line %d" % (label, offset + i + 1)
        if not marks[i]:
            m = NARRATIVE.search(ln)
            if m:
                probs.append("%s: history or narrative (%r)" % (where, m.group(0)))
            if PROHIBITION.match(ln):
                probs.append("%s: says what not to do; state what to do" % where)
        if SITE.search(ln) if marks[i] else any(SITE_EQ.search(s) for s in INLINE.findall(ln)):
            probs.append("%s: site value written in the skill" % where)


def code_rules(label, blocks, probs, opts):
    for lang, blk in blocks:
        txt = "\n".join(blk)
        for logical in txt.replace("\\\n", " ").split("\n"):
            if "MOLAGENT_PKG_ROOT/skills/" in logical:
                opts.update(OPTION_REF.findall(logical))
        for ph in sorted(set(PLACEHOLDER.findall(txt))):
            if not re.match(r"^[a-z0-9_.-]+$", ph):
                probs.append("%s: placeholder <%s>; write it as <lowercase_name>" % (label, ph))
        if BARE_SCRIPT.search(SKILL_PATH.sub(" ", txt)):
            probs.append("%s: path to a skill file not in full ($MOLAGENT_PKG_ROOT/skills/<name>/...)" % label)
        if lang in SHELL_LANGS:
            defined = set(ASSIGN.findall(txt)) | set(LOOPVAR.findall(txt)) | ENV_OK
            for v in sorted(set(SHELL_VAR.findall(QUOTED.sub(" ", txt))) - defined):
                probs.append("%s: code block uses $%s without defining it in the same block" % (label, v))


def check_skill(skill_dir, index):
    name = os.path.basename(os.path.normpath(skill_dir))
    path = os.path.join(skill_dir, "SKILL.md")
    if not os.path.isfile(path):
        return name, ["no SKILL.md"]
    probs = []
    text = read(path)
    lines = text.rstrip("\n").split("\n")
    if len(lines) > MAX_LINES:
        probs.append("length: %d lines, at most %d" % (len(lines), MAX_LINES))

    # frontmatter
    if lines[0] != "---" or "---" not in lines[1:]:
        return name, probs + ["frontmatter: not enclosed in '---' lines"]
    end = lines.index("---", 1)
    keys = {}
    for ln in lines[1:end]:
        m = re.match(r"^([A-Za-z-]+): (\S.*)$", ln)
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
    for k in range(len(tops) - 1):
        i, lvl, t = tops[k]
        seg = [(body[x], marks[x]) for x in range(i + 1, tops[k + 1][0])]
        content = [ln.strip() for ln, _ in seg if ln.strip()]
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
        for i, ln in enumerate(rl):
            if not rm[i]:
                opts.update(OPTION_REF.findall(" ".join(s for s in INLINE.findall(ln) if s.startswith("--"))))

    # everything named exists
    alltext = text + "\n" + "\n".join(refs.values())
    root = os.path.dirname(os.path.dirname(os.path.abspath(skill_dir)))
    for s, f in sorted(set(SKILL_PATH.findall(alltext))):
        f = f.rstrip(".")
        if not os.path.exists(os.path.join(root, "skills", s, f)):
            probs.append("path not found: skills/%s/%s" % (s, f))
    for opt, star in sorted(opts):
        found = any(o.startswith(opt) for o in index.options) if star else opt in index.options
        if not found:
            probs.append("option %s%s is in no script" % (opt, star))
    for v in sorted(set(STATE_PRINTED.findall(scripts_text(skill_dir)))):
        if not re.search(r"\b%s\b" % v, alltext):
            probs.append("Results: %s, printed by the scripts, is not covered" % v)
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
    f["exit"] = {"exit %s" % n for n in EXIT.findall(text)}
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
    f["number"] = set(NUMBER.findall(LISTMARK.sub(r"\1", rest)))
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


def present(kind, tok, nf, ntext):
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
    return True


def compare(old_text, new_text, accept, index):
    of, od = facts(old_text)
    nf, nd = facts(new_text)
    out, bad = [], 0
    for kind in KINDS:
        for tok in sorted(of[kind]):
            if present(kind, tok, nf, new_text):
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
    ap = argparse.ArgumentParser(description="Check skills against the skill standard.")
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
    root = os.path.dirname(os.path.dirname(os.path.abspath(a.skills[0])))
    index = Index(root)
    failed = 0
    for d in a.skills:
        name, probs = check_skill(d, index)
        print("CHECK %s" % name)
        for p in probs:
            print("  FAIL  %s" % p)
        bad = len(probs)
        if a.against:
            refs = references(d)
            new_text = read(os.path.join(d, "SKILL.md")) + "\n" + "\n".join(refs.values())
            accept = {t.strip() for x in a.accept for t in x.split(",") if t.strip()}
            out, lost = compare(read(a.against), new_text, accept, index)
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
