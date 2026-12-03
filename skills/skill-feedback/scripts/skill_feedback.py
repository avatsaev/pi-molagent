#!/usr/bin/env python3
"""skill_feedback.py -- each user's own log of problems with skills.

One file per problem: <log>/<skill>/<id>.md, fixed fields, one "key: value" per line; a command that changes
a record rewrites only the lines of the fields it sets and keeps every other line where it stands. <log> is
$MOLAGENT_FEEDBACK_DIR, else ~/.pi/agent/skill-feedback. After every change the script rewrites
<log>/<skill>/INDEX.md and <log>/INDEX.md from the records. Each command holds an exclusive lock on <log>.lock
while it runs; when that file cannot be opened, check without --repair, export, summary and fixed read the log
without the lock and write nothing to it.

  add <skill> --type T --problem P --fix F [--found use|test] [--command C] [--error E] [--project D] [--model M]
  seen <id> [--error E] [--skill S]   --skill: which record, when two records have the id
  summary [<skill>] [--package DIR]   problems not closed; marks those the package has fixed
  close <id> --reason R --proof P [--package DIR] [--skill S]   verified (fixed problems only), not-a-problem,
                                      duplicate (the proof names the other record)
  check [<skill>] [--repair] [--package DIR]   stale or broken entries, of one skill or all; changes
                                      nothing; --repair adds missing fields and rewrites INDEX.md
  export --out FILE [<skill>] [--all]
  import FILE
  fixed <skill> --change C --ids ID,ID [--error E] [--package DIR]   (developers)

Prints STATE=... lines. Exit 0 done, 2 usage error, 3 duplicate, 4 id not found,
6 check found stale entries. Stdlib only.
"""

import argparse
import datetime
import errno
import getpass
import io
import json
import os
import re
import secrets
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:
    fcntl = None

FIELDS = ["id", "skill", "type", "found", "status", "seen", "first", "last", "user", "model", "version",
          "project", "command", "error", "problem", "fix", "fixed_by", "closed", "proof"]
TYPES = ["bug", "wrong", "unclear", "missing", "workaround", "idea"]
FOUND = ["use", "test"]
STATUSES = ["came-back", "open", "fixed", "closed"]
REASONS = ["verified", "confirmed", "not-a-problem", "duplicate"]
ORDER = {"came-back": 0, "open": 1, "fixed": 2, "closed": 3}
PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
FIX_HEADER = ["fix", "date", "problem ids", "error removed", "change"]
LIMITS = {"problem": 400, "fix": 300, "error": 300, "command": 500, "proof": 300, "change": 400,
          "model": 120, "project": 300}
ID_RE = re.compile(r"^\d{8}-[a-z0-9]+-[0-9a-f]{4}$")
ID_IN_TEXT = re.compile(r"(?<![\w-])(\d{8}-[a-z0-9]+-[0-9a-f]{4}|[0-9a-f]{4})(?![\w-])")
CHECK_IN_TEXT = re.compile(r"\b[Cc]hecks? ([a-z][a-z0-9]*(?:-[a-z0-9]+)*?)-(\d+)\b((?:\s*(?:,\s*and|,|and|or)\s+-\d+\b)*)")
COMMIT_MARKED = re.compile(r"\(([0-9a-f]{7,40})\)|\bcommits? ([0-9a-f]{7,40})\b")
CHECK_CALL = re.compile(r"""^\s*check\(\s*(["'`])([^"'`]+)\1\s*,\s*(["'`])((?:\\.|(?!\3).)*)\3""", re.M)
CLOSED_RE = re.compile(r"^(verified|confirmed|not-a-problem|duplicate) (\d{4}-\d\d-\d\d)")
TMP_RE = re.compile(r"^(INDEX\.md|\d{8}-[a-z0-9]+-[0-9a-f]{4}\.md)(\.[0-9a-f]{8})?\.tmp$")
INDEX = "INDEX.md"
OPEN_DAYS = 30
LOCK_WAIT = 120


class Usage(Exception):
    pass


def log_dir():
    return os.path.expanduser(os.environ.get("MOLAGENT_FEEDBACK_DIR") or "~/.pi/agent/skill-feedback")


LOCK = {"fd": None, "path": None, "error": None, "write": True}


def same_file(fd, path):
    try:
        a, b = os.fstat(fd), os.stat(path)
    except OSError:
        return False
    return (a.st_ino, a.st_dev) == (b.st_ino, b.st_dev)


def warn(text):
    print("WARNING: %s" % text, file=sys.stderr)


def lock_log():
    """Hold an exclusive lock on <log>.lock until the process ends. True: the command may write (it holds
    the lock, or the file system has no locks and a warning says so). False: the lock file cannot be opened."""
    path = os.path.realpath(log_dir()).rstrip(os.sep) + ".lock"
    LOCK["path"] = path
    end = time.time() + LOCK_WAIT
    while True:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        except OSError as e:
            LOCK["error"] = e.strerror
            return False
        if not fcntl:
            warn("%s: this Python has no fcntl; the command runs without the lock" % path)
            return True
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.time() > end:
                        raise Usage("another command has held %s for %d s: run the command again" % (path, LOCK_WAIT))
                    time.sleep(0.05)
        except OSError as e:
            warn("%s: %s; the command runs without the lock" % (path, e.strerror))
            return True
        if same_file(fd, path):
            LOCK["fd"] = fd
            return True
        os.close(fd)  # the lock file was removed or replaced while this command waited: lock the new one


def replace_file(path, text):
    """Write text to a temporary file of this process, then rename it to path, while the lock is still the
    one on <log>.lock."""
    tmp = "%s.%s.tmp" % (path, secrets.token_hex(4))
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    if LOCK["fd"] is not None and not same_file(LOCK["fd"], LOCK["path"]):
        os.remove(tmp)
        raise Usage("the lock file %s was removed while this command ran; %s is not written, the files written "
                    "before it stay: look at the record before you run the command again" % (LOCK["path"], path))
    os.replace(tmp, path)


def today():
    return datetime.date.today().isoformat()


def now():
    """Local date and time with the UTC offset, to the minute: 2026-11-27T10:15-0700."""
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M%z")


def one_line(text):
    return " ".join(str(text or "").split())


def checked(name, text):
    """One line; refused when longer than the field's limit."""
    t = one_line(text)
    if len(t) > LIMITS[name]:
        raise Usage("--%s has %d characters; the limit is %d: shorten it" % (name, len(t), LIMITS[name]))
    return t


def user():
    u = re.sub(r"[^a-z0-9]", "", getpass.getuser().lower())
    return u or "user"


def git(pkg, *args):
    try:
        r = subprocess.run(["git", "-C", pkg] + list(args), stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, universal_newlines=True, timeout=30)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def version(pkg):
    v = "unknown"
    try:
        with open(os.path.join(pkg, "package.json"), encoding="utf-8") as fh:
            v = json.load(fh).get("version", v)
    except (OSError, ValueError):
        pass
    rc, sha = git(pkg, "rev-parse", "--short", "HEAD")
    return "%s+%s" % (v, sha) if rc == 0 and sha else v


def eol(raw):
    return raw[len(raw.rstrip("\r\n")):]


def parse_lines(lines):
    """(fields, layout, notes) of the lines of a record, each line with its line ending. A line "key: value"
    or "key:" of a field sets it the first time. A line that starts with a space or a tab, right after a
    field's line or its continuation, continues that field; its value is then the lines joined.
    layout: [line, kind, key] for every line, kind "field", "more" (a continuation) or "other".
    notes: each line that is not in the record format."""
    rec, layout, notes, more = {}, [], [], {}
    last = None
    for n, raw in enumerate(lines, 1):
        ln = raw.rstrip("\r\n")
        tight = re.match(r"^([a-z_]+):(\S.*)$", ln)
        if not ln.strip():
            layout.append([raw, "other", None])
            last = None
            continue
        if ln[0] in " \t" and last:
            kind, key = "more", last
        elif ": " in ln or ln.endswith(":") or (tight and tight.group(1) in FIELDS):
            if ": " in ln:
                k, v = ln.split(": ", 1)
            elif ln.endswith(":"):
                k, v = ln.strip()[:-1], ""
            else:
                k, v = tight.group(1), tight.group(2)
                notes.append("%s: no space after the colon" % k)
            if k in FIELDS and k not in rec:
                rec[k], last = v, k
                layout.append([raw, "field", k])
                continue
            notes.append("field %r is there twice" % k if k in FIELDS else "unknown field %r" % k)
            layout.append([raw, "other", None])
            last = None
            continue
        else:
            notes.append("line %d is not 'key: value'" % n)
            layout.append([raw, "other", None])
            last = None
            continue
        if key not in more:
            notes.append("%s runs over more than one line" % key)
            more[key] = []
        more[key].append(ln.strip())
        layout.append([raw, kind, key])
    for k, rest in more.items():
        rec[k] = " ".join([rec[k]] + rest).strip()
    return rec, layout, notes


def adopt(rec, text, path, parsed=None):
    """Give rec the lines of text, as the record at path now reads."""
    fields, layout, notes = parsed or parse_lines(io.StringIO(text, newline=""))
    rec["_path"], rec["_layout"], rec["_notes"] = path, layout, notes
    rec["_read"] = {k: fields[k] for k in FIELDS if k in fields}
    rec["_missing"] = [k for k in FIELDS if k not in fields]


def read_record(path):
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            text = fh.read()
    except UnicodeDecodeError:
        return {"found": "use", "_path": path, "_layout": None, "_read": {}, "_missing": list(FIELDS),
                "_notes": ["the file is not UTF-8 text"]}
    parsed = parse_lines(io.StringIO(text, newline=""))
    rec = dict(parsed[0])
    adopt(rec, text, path, parsed)
    rec.setdefault("found", "use")
    return rec


def render(rec):
    """The text of rec: the lines it was read from, each field whose value changed on its own line in place
    of its old lines, and each field the lines lack after the field before it."""
    layout = rec.get("_layout")
    if layout is None:
        return "".join("%s: %s\n" % (k, rec.get(k, "")) for k in FIELDS)
    read = rec.get("_read", {})
    changed = {k for k in read if rec.get(k, "") != read[k]}
    out = []
    for raw, kind, key in layout:
        if kind == "more" and key in changed:
            continue
        if kind == "field" and key in changed:
            raw = "%s: %s%s" % (key, rec.get(key, ""), eol(raw))
        out.append([raw, None if kind == "other" else key])
    for i, k in enumerate(FIELDS):
        if k in read:
            continue
        before = set(FIELDS[:i])
        at = max([j for j, (t, key) in enumerate(out) if key in before], default=None)
        if at is None:
            at = min([j for j, (t, key) in enumerate(out) if key], default=len(out)) - 1
        end = eol(out[at][0]) if at >= 0 else "\n"
        if at >= 0 and not end:
            out[at][0], end = out[at][0] + "\n", "\n"
        out.insert(at + 1, ["%s: %s%s" % (k, rec.get(k, ""), end), k])
    return "".join(t for t, _ in out)


def write_record(rec, path=None):
    path = path or rec["_path"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = render(rec)
    replace_file(path, text)
    adopt(rec, text, path)


def broken(rec):
    """True for a record without its id or skill line: it is listed by check and changed by no command."""
    return not rec.get("id") or not rec.get("skill")


def name_of(rec):
    return rec.get("id") or os.path.basename(rec["_path"])[:-3]


def folder_of(rec):
    return os.path.basename(os.path.dirname(rec["_path"]))


def seen_or_zero(rec):
    s = rec.get("seen") or "0"
    return int(s) if re.match(r"^[0-9]+$", s) else 0


def seen_number(rec, where):
    s = rec.get("seen") or "0"
    if not re.match(r"^[0-9]+$", s):
        raise Usage("seen is %r in %s: write a number there" % (s, where))
    return int(s)


def is_record_file(name):
    return name.endswith(".md") and bool(ID_RE.match(name[:-3]))


def records(skill=None):
    base = log_dir()
    skills = [skill] if skill else (sorted(os.listdir(base)) if os.path.isdir(base) else [])
    out = []
    for s in skills:
        d = os.path.join(base, s)
        if os.path.isdir(d):
            out.extend(read_record(os.path.join(d, f)) for f in sorted(os.listdir(d)) if is_record_file(f))
    return out


def find(rid, skill=None):
    """The one record with id rid (of skill, when given); exit 4 when there is none, exit 2 when two records
    hold the id or the record has no id or skill line."""
    hits_ = [r for r in records() if (r.get("id") == rid or (not r.get("id") and name_of(r) == rid))
             and (not skill or (r.get("skill") or folder_of(r)) == skill)]
    if not hits_:
        print("STATE=NOT_FOUND ID=%s" % rid)
        sys.exit(4)
    if len(hits_) > 1:
        raise Usage("%d records have the id %s: %s; give --skill with the skill of the one meant" % (
            len(hits_), rid, ", ".join(r["_path"] for r in hits_)))
    rec = hits_[0]
    if broken(rec):
        raise Usage("%s has no %s line: correct the record by hand (check lists it)" % (
            rec["_path"], "id" if not rec.get("id") else "skill"))
    return rec


def new_id(taken):
    rid = None
    while not rid or rid in taken:
        rid = "%s-%s-%s" % (today().replace("-", ""), user(), secrets.token_hex(2))
    return rid


def skill_exists(pkg, skill):
    return os.path.isfile(os.path.join(pkg, "skills", skill, "SKILL.md"))


def fixes(pkg, skill):
    """Rows of <pkg>/skills/<skill>/fixes.md as dicts."""
    path = os.path.join(pkg, "skills", skill, "fixes.md")
    rows = []
    if not os.path.isfile(path):
        return rows
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            if not ln.startswith("| F-"):
                continue
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))]
            if len(cells) >= 5:
                rows.append({"fix": cells[0], "date": cells[1],
                             "ids": {i.strip() for i in cells[2].split(",") if i.strip()},
                             "error": cells[3], "change": cells[4]})
    return rows


def seen_with_fix(pkg, skill, row, rec):
    """True when the problem was last seen on a package version that already held the fix."""
    m = re.search(r"\+([0-9a-f]{4,40})$", rec.get("version", ""))
    rc, out = git(pkg, "log", "--format=%H", "-S", row["fix"], "--", "skills/%s/fixes.md" % skill)
    if m and rc == 0 and out:
        rc2, _ = git(pkg, "merge-base", "--is-ancestor", out.split("\n")[-1], m.group(1))
        if rc2 in (0, 1):
            return rc2 == 0
    return rec.get("last", "")[:10] > row["date"]


def hits(row, rec):
    return rec["id"] in row["ids"] or bool(
        row["error"] and rec.get("error") and row["error"].lower() in rec["error"].lower())


def apply_fixes(pkg, recs, write=True):
    """Mark fixed each open record that a fixes.md row of pkg names; write it unless write is False."""
    for rec in recs:
        if rec.get("status") not in ("open", "came-back") or broken(rec):
            continue
        for row in fixes(pkg, rec["skill"]):
            if row["fix"] == rec.get("fixed_by"):
                continue
            if hits(row, rec) and not seen_with_fix(pkg, rec["skill"], row, rec):
                rec["status"], rec["fixed_by"] = "fixed", row["fix"]
                if write:
                    write_record(rec)
                break


# ---------------- INDEX.md ----------------

def cell(text):
    return one_line(text).replace("|", "\\|")


def render_index(skill, recs):
    rs = sorted(recs, key=lambda r: (ORDER.get(r.get("status"), 9), r.get("first", ""), name_of(r)))
    c = {s: sum(1 for r in rs if r.get("status") == s) for s in STATUSES}
    lines = ["# %s: problem log" % skill, "",
             "Written by skill_feedback.py from the records in this folder after every change.", "",
             "%d problems: came-back %d, open %d, fixed %d, closed %d." % (
                 len(rs), c["came-back"], c["open"], c["fixed"], c["closed"]), "",
             "| id | first | type | found | status | seen | fix | problem |", "|---|---|---|---|---|---|---|---|"]
    for r in rs:
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            name_of(r), r.get("first", "")[:10], r.get("type", ""), r.get("found", "use"), r.get("status", ""),
            r.get("seen", ""), r.get("fixed_by", ""), cell(r.get("problem"))))
    return "\n".join(lines) + "\n"


def render_top(by_skill):
    lines = ["# Skill problem log", "",
             "Written by skill_feedback.py after every change: one folder per skill, one file per problem, "
             "and an INDEX.md in each folder.", "",
             "| skill | came-back | open | fixed | closed |", "|---|---|---|---|---|"]
    for skill in sorted(by_skill):
        rs = by_skill[skill]
        lines.append("| %s | %s |" % (skill, " | ".join(str(sum(1 for r in rs if r.get("status") == s))
                                                         for s in STATUSES)))
    return "\n".join(lines) + "\n"


def wanted_indexes():
    """{path: text} of every INDEX.md the records call for."""
    base = log_dir()
    if not os.path.isdir(base):
        return {}
    by_skill = {}
    for name in sorted(os.listdir(base)):
        if os.path.isdir(os.path.join(base, name)):
            by_skill[name] = []
    for rec in records():
        by_skill.setdefault(os.path.basename(os.path.dirname(rec["_path"])), []).append(rec)
    out = {os.path.join(base, s, INDEX): render_index(s, rs) for s, rs in by_skill.items()}
    out[os.path.join(base, INDEX)] = render_top(by_skill)
    return out


def write_indexes():
    for path, text in wanted_indexes().items():
        replace_file(path, text)


# ---------------- commands ----------------

def cmd_add(a):
    if not skill_exists(PKG, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, PKG))
    problem, fix = checked("problem", a.problem), checked("fix", a.fix)
    if not problem or not fix:
        raise Usage("--problem and --fix need one sentence each")
    error, command = checked("error", a.error), checked("command", a.command)
    model = checked("model", a.model or os.environ.get("PI_MODEL") or "unknown")
    project = checked("project", a.project or os.getcwd())
    err = error.lower()
    same = [rec for rec in records(a.skill) if not broken(rec) and (
        (err and rec.get("error", "").lower() == err) or rec.get("problem", "").lower() == problem.lower())]
    if same:
        rec = min(same, key=lambda r: (r.get("status") == "closed", r.get("closed", "").startswith("duplicate")))
        print("STATE=DUPLICATE ID=%s FILE=%s" % (rec["id"], rec["_path"]))
        return 3
    every = records()
    rid = new_id({r.get("id") for r in every} | {name_of(r) for r in every})
    t = now()
    rec = {"id": rid, "skill": a.skill, "type": a.type, "found": a.found, "status": "open", "seen": "1",
           "first": t, "last": t, "user": user(), "model": model, "version": version(PKG),
           "project": project, "command": command, "error": error, "problem": problem, "fix": fix}
    path = os.path.join(log_dir(), a.skill, rid + ".md")
    write_record(rec, path)
    write_indexes()
    print("STATE=LOGGED ID=%s FILE=%s" % (rid, path))
    return 0


def original_of(rec, every):
    """The record that the proof of a record closed as duplicate names, or None."""
    named = set(ID_IN_TEXT.findall(rec.get("proof", "")))
    others = [r for r in every if not broken(r) and r["id"] != rec.get("id")]
    for pick in ([r for r in others if r["id"] in named], [r for r in others if r["id"][-4:] in named]):
        if pick:
            return ([r for r in pick if r.get("skill") == rec.get("skill")] or pick)[0]
    return None


def cmd_seen(a):
    rec = find(a.id, a.skill)
    every = records()
    for _ in range(10):  # a record closed as duplicate counts on the record its proof names
        orig = original_of(rec, every) if rec.get("status") == "closed" and \
            rec.get("closed", "").startswith("duplicate") else None
        if orig is None:
            break
        rec = orig
    rec["seen"] = str(seen_number(rec, rec["_path"]) + 1)
    rec["last"], rec["version"] = now(), version(PKG)
    if a.error:
        rec["error"] = checked("error", a.error)
    status, reason = rec.get("status"), rec.get("closed", "").split(" ")[0]
    reopened = status == "closed" and reason in ("not-a-problem", "duplicate")
    came_back = status in ("fixed", "closed", "came-back") and not reopened
    if came_back or reopened:
        rec["status"], rec["closed"], rec["proof"] = "came-back" if came_back else "open", "", ""
    write_record(rec)
    write_indexes()
    print("STATE=%s ID=%s SEEN=%s%s" % ("CAME_BACK" if came_back else "SEEN", rec["id"], rec["seen"],
                                         " FIXED_BY=%s" % rec.get("fixed_by") if came_back else ""))
    return 0


def cmd_summary(a):
    recs = records(a.skill)
    apply_fixes(a.package, recs, write=LOCK["write"])
    count = {s: 0 for s in ORDER}
    by_skill = {}
    for rec in recs:
        if rec.get("status") in count:
            count[rec["status"]] += 1
        by_skill.setdefault(rec.get("skill") or folder_of(rec), []).append(rec)
    for skill in sorted(by_skill):
        rs = by_skill[skill]
        c = {s: sum(1 for r in rs if r.get("status") == s) for s in ORDER}
        print("SKILL %s: came-back=%d open=%d fixed=%d closed=%d  FILES=%s" % (
            skill, c["came-back"], c["open"], c["fixed"], c["closed"], os.path.join(log_dir(), skill)))
        for r in sorted(rs, key=lambda r: (ORDER.get(r.get("status"), 9), -seen_or_zero(r), name_of(r))):
            if r.get("status") == "closed":
                continue
            if broken(r):
                print("  %s | not readable: %s; check lists it" % (name_of(r), (
                    r["_notes"][0] if r["_layout"] is None else "no %s line" % ("id" if not r.get("id") else "skill"))))
                continue
            print("  %s | %s | %s | seen %s | last %s | %s%s" % (
                name_of(r), r.get("type"), r.get("status"), r.get("seen"), r.get("last"), r.get("problem"),
                " | fixed by %s" % r.get("fixed_by", "") if r.get("status") == "fixed" else ""))
    if LOCK["write"]:
        write_indexes()
    print("STATE=SUMMARY SKILLS=%d CAME_BACK=%d OPEN=%d FIXED=%d CLOSED=%d" % (
        len(by_skill), count["came-back"], count["open"], count["fixed"], count["closed"]))
    return 0


_cache = {}


def cached(key, fn):
    if key not in _cache:
        _cache[key] = fn()
    return _cache[key]


def is_date(text):
    try:
        datetime.date.fromisoformat((text or "")[:10])
        return True
    except ValueError:
        return False


def checks_of(pkg, skill):
    """{check id: description} of the check(...) lines of <pkg>/test/skills/<skill>/check.mjs, the first of
    each id; None when pkg has no test/skills."""
    def read():
        if not os.path.isdir(os.path.join(pkg, "test", "skills")):
            return None
        found = {}
        try:
            with open(os.path.join(pkg, "test", "skills", skill, "check.mjs"), encoding="utf-8") as fh:
                for m in CHECK_CALL.finditer(fh.read()):
                    found.setdefault(m.group(2), m.group(4))
        except (OSError, UnicodeDecodeError):
            pass
        return found
    return cached(("checks", pkg, skill), read)


def names_id(text, rid):
    """True when text names the problem rid by its id or by the id's last four characters."""
    return any(t in (rid, rid[-4:]) for t in ID_IN_TEXT.findall(text))


def check_refs(pkg, text):
    """(skill, check id) for each check of a skill of pkg that text names after the word check:
    check <skill>-3, or checks <skill>-2 and -3."""
    out = []
    for m in CHECK_IN_TEXT.finditer(text):
        if skill_exists(pkg, m.group(1)):
            out.extend((m.group(1), "%s-%s" % (m.group(1), n)) for n in [m.group(2)] + re.findall(r"-(\d+)", m.group(3)))
    return out


def commit_exists(pkg, sha):
    """True or False; None when pkg is not a git repository."""
    if cached(("git", pkg), lambda: git(pkg, "rev-parse", "--git-dir")[0]) != 0:
        return None
    return cached(("commit", pkg, sha), lambda: git(pkg, "cat-file", "-e", sha + "^{commit}")[0] == 0)


def proof_findings(pkg, rec, reason, proof, ids):
    """One line for each thing wrong with the proof of a record closed for reason; ids: the ids of the log."""
    if not proof:
        return ["closed as %s without proof" % reason]
    out, rid = [], rec.get("id", "")
    if reason == "duplicate":
        named = set(ID_IN_TEXT.findall(proof))
        if not any(i != rid and (i in named or i[-4:] in named) for i in ids):
            out.append("closed as duplicate, but the proof names no other record of the log")
    for skill, cid in check_refs(pkg, proof):
        cs = checks_of(pkg, skill)
        if cs is not None and cid not in cs:
            out.append("the proof names check %s, which is not in %s" % (
                cid, os.path.join(pkg, "test", "skills", skill, "check.mjs")))
        elif cs is not None and reason in ("verified", "confirmed") and not names_id(cs[cid], rid):
            out.append("the proof names check %s, which does not name %s" % (cid, rid[-4:]))
    for sha in sorted({x or y for x, y in COMMIT_MARKED.findall(proof)}):
        if not sha.isdigit() and commit_exists(pkg, sha) is False:
            out.append("the proof names commit %s, which is not in %s" % (sha, pkg))
    return out


def closed_findings(pkg, rec, ids):
    """One line for each thing wrong with a closed record: its closed field, fix and proof."""
    m = CLOSED_RE.match(rec.get("closed", ""))
    if not m or not is_date(m.group(2)):
        return ["closed is %r" % rec.get("closed", "")]
    out = []
    if m.group(1) in ("verified", "confirmed"):
        fb = rec.get("fixed_by", "")
        if not fb:
            out.append("closed as %s without fixed_by" % m.group(1))
        elif fb not in {row["fix"] for row in fixes(pkg, rec["skill"])}:
            out.append("closed as %s, fixed by %s, which is not in %s" % (m.group(1), fb, pkg))
    return out + proof_findings(pkg, rec, m.group(1), rec.get("proof", ""), ids)


def commits_naming(pkg, rid, seen_at):
    """Short ids of the commits of pkg whose message names rid, except those in seen_at's history."""
    def read():
        rc, out = git(pkg, "log", "--format=%h%x1f%B%x1e")
        return [c.strip().split("\x1f", 1) for c in out.split("\x1e") if "\x1f" in c] if rc == 0 else []
    return [sha for sha, msg in cached(("log", pkg), read) if rid in msg and not (
        seen_at and git(pkg, "merge-base", "--is-ancestor", sha, seen_at)[0] == 0)]


def delivered_findings(pkg, rec):
    """Where pkg names an open problem that no fixes.md row names: a check, or a commit after its version."""
    if any(hits(row, rec) for row in fixes(pkg, rec["skill"])):
        return []
    m = re.search(r"\+([0-9a-f]{4,40})$", rec.get("version", ""))
    seen_at = m.group(1) if m else None
    out = []
    for cid, desc in sorted((checks_of(pkg, rec["skill"]) or {}).items()):
        if names_id(desc, rec["id"]):
            rc, old = git(pkg, "show", "%s:test/skills/%s/check.mjs" % (seen_at, rec["skill"])) if seen_at else (1, "")
            if not (rc == 0 and any(c.group(2) == cid and names_id(c.group(4), rec["id"])
                                    for c in CHECK_CALL.finditer(old))):
                out.append("open, but check %s names it and no fixes.md row does" % cid)
    out.extend("open, but commit %s names it and no fixes.md row does" % sha
               for sha in commits_naming(pkg, rec["id"], seen_at))
    return out


def cmd_close(a):
    rec = find(a.id, a.skill)
    apply_fixes(a.package, [rec], write=False)
    reason = "verified" if a.reason == "confirmed" else a.reason
    proof = checked("proof", a.proof)
    if reason == "verified" and rec.get("status") != "fixed":
        raise Usage("%s is %s: only a fixed problem can be closed as verified" % (rec["id"], rec.get("status")))
    if not proof:
        raise Usage("--reason %s needs --proof: %s" % (reason, {
            "verified": "one sentence on how the fix was checked", "not-a-problem": "one sentence on why",
            "duplicate": "one sentence with the id of the record it repeats"}[reason]))
    bad = proof_findings(a.package, rec, reason, proof, {r["id"] for r in records() if not broken(r)})
    if bad:
        raise Usage("%s: correct --proof" % "; ".join(bad))
    rec["status"], rec["closed"], rec["proof"] = "closed", "%s %s" % (reason, now()), proof
    write_record(rec)
    write_indexes()
    print("STATE=CLOSED ID=%s" % rec["id"])
    return 0


def check_findings(pkg, skill=None):
    """(stale, fixable): lists of one-line findings about the log, or about one skill's folder."""
    base = log_dir()
    stale, fixable = [], []
    if not os.path.isdir(base):
        return stale, fixable
    for name in sorted(os.listdir(base)):
        if skill and name != skill:
            continue
        path = os.path.join(base, name)
        if os.path.isdir(path):
            if not skill_exists(pkg, name):
                stale.append("STALE %s: folder of a skill that is not in %s" % (name, pkg))
            if not any(is_record_file(f) for f in os.listdir(path)):
                stale.append("STALE %s: folder without records" % name)
            for f in sorted(os.listdir(path)):
                if TMP_RE.match(f):
                    fixable.append("TMP %s/%s: left by a command that stopped" % (name, f))
                elif f != INDEX and not is_record_file(f):
                    stale.append("STALE %s/%s: not a record" % (name, f))
        elif TMP_RE.match(name) and name.startswith(INDEX):
            fixable.append("TMP %s: left by a command that stopped" % name)
        elif name != INDEX:
            stale.append("STALE %s: not a skill folder" % name)
    every = records()
    recs = [r for r in every if not skill or r.get("skill") == skill or folder_of(r) == skill]
    apply_fixes(pkg, recs, write=False)
    ids = {r["id"] for r in every if not broken(r)}
    today_d = datetime.date.today()
    open_text = {}
    for r in recs:
        rid, folder = name_of(r), folder_of(r)
        if broken(r):
            where = "%s/%s" % (folder, os.path.basename(r["_path"]))
            stale.extend("STALE %s: %s" % (where, n) for n in ["no %s line" % ("id" if not r.get("id") else "skill")]
                         + r["_notes"])
            continue
        stale.extend("STALE %s: %s" % (rid, n) for n in r["_notes"])
        if r["_missing"]:
            fixable.append("OLD %s: fields missing: %s" % (rid, ", ".join(r["_missing"])))
        if rid + ".md" != os.path.basename(r["_path"]) or r.get("skill") != folder:
            stale.append("STALE %s: file %s/%s holds skill %s" % (rid, folder, os.path.basename(r["_path"]), r.get("skill")))
        for field, allowed in (("type", TYPES), ("found", FOUND), ("status", STATUSES)):
            if r.get(field) not in allowed:
                stale.append("STALE %s: %s is %r" % (rid, field, r.get(field)))
        if "seen" in r and not re.match(r"^[0-9]+$", r["seen"]):
            stale.append("STALE %s: seen is %r" % (rid, r["seen"]))
        for field in ("first", "last"):
            if field in r and not is_date(r[field]):
                stale.append("STALE %s: %s is %r" % (rid, field, r[field]))
        status = r.get("status")
        if status == "fixed":
            if r.get("fixed_by") not in {row["fix"] for row in fixes(pkg, r.get("skill", ""))}:
                stale.append("STALE %s: fixed by %s, which is not in %s" % (rid, r.get("fixed_by"), pkg))
            else:
                stale.append("STALE %s: fixed by %s, not verified: close it with --reason verified --proof"
                             % (rid, r.get("fixed_by")))
        if status == "closed":
            stale.extend("STALE %s: %s" % (rid, f) for f in closed_findings(pkg, r, ids))
        if status in ("open", "came-back"):
            age = (today_d - datetime.date.fromisoformat(r["first"][:10])).days if is_date(r.get("first")) else 0
            if age > OPEN_DAYS:
                stale.append("STALE %s: open for %d days: fix it or close it" % (rid, age))
            for key in (r.get("problem", "").lower(), r.get("error", "").lower()):
                if key and (r.get("skill"), key) in open_text:
                    stale.append("STALE %s: same problem as %s" % (rid, open_text[(r.get("skill"), key)]))
                elif key:
                    open_text[(r.get("skill"), key)] = rid
            stale.extend("STALE %s: %s" % (rid, f) for f in delivered_findings(pkg, r))
    holders = {}
    for r in every:
        if not broken(r):
            holders.setdefault(r["id"], []).append(r)
    for rid in sorted(holders):
        if len(holders[rid]) > 1 and any(r in recs for r in holders[rid]):
            stale.append("STALE %s: %d records have this id: %s" % (rid, len(holders[rid]), ", ".join(
                os.path.relpath(r["_path"], base) for r in holders[rid])))
    for path, text in wanted_indexes().items():
        if skill and path != os.path.join(base, skill, INDEX):
            continue
        old = open(path, encoding="utf-8", errors="replace").read() if os.path.isfile(path) else None
        if old != text:
            fixable.append("INDEX %s: %s" % (os.path.relpath(path, base), "missing" if old is None else "out of date"))
    return stale, fixable


def cmd_check(a):
    if a.skill and not os.path.isdir(os.path.join(log_dir(), a.skill)):
        if not skill_exists(a.package, a.skill):
            raise Usage("no skill named %r in %s, and no folder of that name in the log" % (a.skill, a.package))
        print("STATE=CLEAN")
        return 0
    stale, fixable = check_findings(a.package, a.skill)
    if a.repair and fixable:
        for r in records(a.skill):
            if r["_missing"] and not broken(r):
                write_record(r)
        if LOCK["fd"] is not None:
            for f in fixable:
                m = re.match(r"^TMP (\S+):", f)
                if m:
                    os.remove(os.path.join(log_dir(), m.group(1)))
        write_indexes()
        for f in fixable:
            if LOCK["fd"] is not None or not f.startswith("TMP "):
                print("REPAIRED %s" % f)
        stale, fixable = check_findings(a.package, a.skill)
    for f in stale + fixable:
        print(f)
    if stale or fixable:
        print("STATE=STALE COUNT=%d FIXABLE=%d" % (len(stale) + len(fixable), len(fixable)))
        return 6
    print("STATE=CLEAN")
    return 0


def cmd_export(a):
    recs = [r for r in records(a.skill) if a.all or r.get("status") in ("open", "came-back")]
    bad = [r["_path"] for r in recs if broken(r)]
    if bad:
        raise Usage("%s has no id or no skill line: correct it by hand (check lists it)" % bad[0])
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("# Skill problems exported %s by %s, package %s\n" % (today(), user(), version(PKG)))
        for r in recs:
            text = render(r).replace("\r\n", "\n").replace("\r", "\n")
            fh.write("\n=== %s ===\n%s" % (r["id"], text if text.endswith("\n") else text + "\n"))
    print("STATE=EXPORTED COUNT=%d FILE=%s" % (len(recs), os.path.abspath(a.out)))
    return 0


def cmd_import(a):
    try:
        with open(a.file, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        raise Usage("cannot read %s: %s" % (a.file, getattr(e, "strerror", None) or e))
    todo, where, again = [], {}, 0
    held = {}
    for r in records():
        if not broken(r):
            held.setdefault(r["id"], set()).add(r["_path"])
    for b in re.split(r"^=== \S+ ===$", text, flags=re.M)[1:]:
        block = b.strip("\r\n") + "\n"
        parsed = parse_lines(io.StringIO(block, newline=""))
        rec = dict(parsed[0])
        if not ID_RE.match(rec.get("id", "")) or not re.match(r"^[a-z0-9-]+$", rec.get("skill", "")):
            raise Usage("not an export file of skill_feedback.py: %s" % a.file)
        path = os.path.join(log_dir(), rec["skill"], rec["id"] + ".md")
        if rec["id"] in held and path not in held[rec["id"]]:
            raise Usage("%s of %s is already the id of %s; nothing imported" % (
                rec["id"], a.file, ", ".join(sorted(held[rec["id"]]))))
        adopt(rec, block, path, parsed)
        rec.setdefault("found", "use")
        for field, allowed in (("type", TYPES), ("found", FOUND), ("status", STATUSES)):
            if rec.get(field) not in allowed:
                raise Usage("%s in %s: %s is %r, not one of %s; nothing imported" % (
                    rec["id"], a.file, field, rec.get(field), ", ".join(allowed)))
        seen_number(rec, "%s of %s" % (rec["id"], a.file))
        if path in where:  # the same record again in this file: it updates the record of its first block
            first, _, old = todo[where[path]]
            target = old or first
            target["seen"] = str(max(seen_number(target, path), seen_number(rec, a.file)))
            target["last"] = max(target.get("last", ""), rec.get("last", ""))
            again += 1
            continue
        old = read_record(path) if os.path.exists(path) else None
        if old and broken(old):
            raise Usage("%s has no id or no skill line: correct it by hand; nothing imported" % path)
        if old:
            seen_number(old, path)
        where[path] = len(todo)
        todo.append((rec, path, old))
    new, updated = 0, again
    for rec, path, old in todo:
        if old:
            old["seen"] = str(max(seen_number(old, path), seen_number(rec, a.file)))
            old["last"] = max(old.get("last", ""), rec.get("last", ""))
            write_record(old)
            updated += 1
        else:
            write_record(rec, path)
            new += 1
    write_indexes()
    print("STATE=IMPORTED NEW=%d UPDATED=%d" % (new, updated))
    return 0


def cmd_fixed(a):
    if not skill_exists(a.package, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, a.package))
    ids = [i.strip() for i in (a.ids or "").split(",") if i.strip()]
    if not ids:
        raise Usage("--ids is required: log each problem the change fixes with add first")
    logged = {r.get("id") for r in records(a.skill)}
    unknown = [i for i in ids if i not in logged]
    if unknown:
        raise Usage("no logged problem of %s with id %s: log it with add first" % (a.skill, ", ".join(unknown)))
    change, error = checked("change", a.change), checked("error", a.error)
    path = os.path.join(a.package, "skills", a.skill, "fixes.md")
    taken = {row["fix"] for s in os.listdir(os.path.join(a.package, "skills")) for row in fixes(a.package, s)}
    fid = None
    while not fid or fid in taken:
        fid = "F-%s-%s" % (today().replace("-", ""), secrets.token_hex(2))
    new_file = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8") as fh:
        if new_file:
            fh.write("# Fixes: %s\n\n| %s |\n|%s\n" % (a.skill, " | ".join(FIX_HEADER), "---|" * len(FIX_HEADER)))
        fh.write("| %s | %s | %s | %s | %s |\n" % (fid, today(), ", ".join(ids), cell(error), cell(change)))
    print("STATE=FIX_ADDED FIX=%s FILE=%s" % (fid, path))
    return 0


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description="Each user's log of problems with skills.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("add", allow_abbrev=False, help="log a new problem")
    p.add_argument("skill")
    p.add_argument("--type", required=True, choices=TYPES)
    p.add_argument("--problem", required=True, help="one sentence: what went wrong, as observed")
    p.add_argument("--fix", required=True, help="one sentence: what to change in the skill")
    p.add_argument("--found", default="use", choices=FOUND,
                   help="use: in real work (default); test: while testing a change before its release")
    p.add_argument("--command", default="", help="the exact command that failed")
    p.add_argument("--error", default="", help="the last error line, verbatim")
    p.add_argument("--project", default="", help="project folder (default: current folder)")
    p.add_argument("--model", default="", help="AI model (default: $PI_MODEL)")
    p = sub.add_parser("seen", allow_abbrev=False, help="the same problem happened again")
    p.add_argument("id")
    p.add_argument("--error", default="")
    p.add_argument("--skill", default="", help="the skill of the record, when two records have the id")
    p = sub.add_parser("summary", allow_abbrev=False, help="problems not closed, per skill")
    p.add_argument("skill", nargs="?")
    p.add_argument("--package", default=PKG, help="package whose fixes.md files are read")
    p = sub.add_parser("close", allow_abbrev=False, help="close a problem")
    p.add_argument("id")
    p.add_argument("--reason", required=True, choices=REASONS)
    p.add_argument("--proof", default="", help="one sentence: how the fix was checked, or why it is no problem")
    p.add_argument("--skill", default="", help="the skill of the record, when two records have the id")
    p.add_argument("--package", default=PKG, help="package whose fixes.md files are read")
    p = sub.add_parser("check", allow_abbrev=False, help="list stale or broken entries of the log")
    p.add_argument("skill", nargs="?", help="only this skill's folder")
    p.add_argument("--repair", action="store_true", help="add missing fields and rewrite INDEX.md")
    p.add_argument("--package", default=PKG, help="package whose skills and fixes.md files are read")
    p = sub.add_parser("export", allow_abbrev=False, help="write problems to one file for the developers")
    p.add_argument("skill", nargs="?")
    p.add_argument("--out", required=True)
    p.add_argument("--all", action="store_true", help="also fixed and closed problems")
    p = sub.add_parser("import", allow_abbrev=False, help="add the problems of an export file to the log")
    p.add_argument("file")
    p = sub.add_parser("fixed", allow_abbrev=False, help="developers: record a fix in the skill's fixes.md")
    p.add_argument("skill")
    p.add_argument("--change", required=True, help="one sentence: what changed")
    p.add_argument("--ids", default="", help="ids of the logged problems it fixes, comma-separated (required)")
    p.add_argument("--error", default="", help="error text the fix removes")
    p.add_argument("--package", default=PKG, help="package copy that holds the change")
    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        reads = a.cmd in ("check", "export", "summary", "fixed") and not getattr(a, "repair", False)
        base = log_dir()
        folders = [base] + [os.path.join(base, s) for s in os.listdir(base)] if os.path.isdir(base) else []
        if a.cmd not in ("add", "import") and not folders:
            LOCK["write"] = False  # no log yet: nothing to lock, nothing to write
        elif reads and not all(os.access(d, os.W_OK) for d in folders if os.path.isdir(d)):
            LOCK["write"] = False
            warn("cannot write the log %s; the command reads it and writes nothing to it" % base)
        elif not lock_log():
            if not reads:
                raise Usage("cannot open the lock file %s: %s; a command that changes the log needs it"
                            % (LOCK["path"], LOCK["error"]))
            LOCK["write"] = False
            warn("cannot open the lock file %s: %s; the command reads the log without the lock and writes "
                 "nothing to it" % (LOCK["path"], LOCK["error"]))
        return {"add": cmd_add, "seen": cmd_seen, "summary": cmd_summary, "close": cmd_close,
                "check": cmd_check, "export": cmd_export, "import": cmd_import, "fixed": cmd_fixed}[a.cmd](a)
    except Usage as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2
    except OSError as e:
        if e.errno not in (errno.EACCES, errno.EPERM, errno.EROFS, errno.ENOSPC, errno.EDQUOT):
            raise
        print("ERROR: cannot write %s: %s" % (e.filename, e.strerror), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
