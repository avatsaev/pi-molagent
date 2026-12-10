#!/usr/bin/env python3
"""skill_feedback.py -- each user's own log of problems with skills.

<log> is $MOLAGENT_FEEDBACK_DIR (an absolute path; a relative one is refused), else <agent folder>/molagent/feedback, else <agent folder>/skill-feedback while it
exists and the new folder does not (the place before; move moves it once), the agent folder being
$PI_CODING_AGENT_DIR, else ~/.pi/agent. One file per problem, fixed fields, one
"key: value" per line: <log>/<skill>/open/<id>.md while the problem is open, <log>/<skill>/done/<id>.md once it
is closed. <skill> is a skill's name, or rules: the misses of no skill's text (the rule files, and what no text
covers); rules takes --type wrong, unclear, missing or ignored, and idea. A command that changes a record
rewrites only the lines of the fields it sets and keeps every other line where it stands. Ideas are lines of <log>/<skill>/ideas.md. After every change the script rewrites
<log>/<skill>/INDEX.md and <log>/INDEX.md: the open problems and the count of closed ones. The fixes of the
package are the rows of <package>/FIXES.md. Each command holds an exclusive lock on <log>.lock while it runs;
when that file cannot be opened, check without --repair, export, summary, sweep and fixed read the log without
the lock and write nothing to it.

  sweep [<skill>] [--package DIR]     close as verified each open problem that a FIXES.md row fixes
  add <skill> --type T --problem P --fix F [--found use|test] [--command C] [--error E] [--text X] [--project D]
      [--model M]   --text: the line that led there, word for word, with its file; under rules required for wrong,
                    unclear and ignored, refused for missing; the line of an entry of rules of the same type, open
                    (its text) or closed as fixed (its text or its proof), is a duplicate (same_line), unless the
                    two name their files by two different paths
  add <skill> --type idea --problem P [--fix F]   one line of ideas.md, no record
  add <skill> --type T --problem P --answer-no   the user's No: the fix is ANSWER_FIX until complete sets it
  seen <id> [--error E] [--skill S]   --skill: which record, when two records have the id; a problem closed as
                                      verified, or under rules as fixed, opens again as CAME_BACK, its fix in fixed_by
                                      (under rules after the fixes before it, joined by "; ")
  summary [<skill>] [--package DIR]   sweep, then the open problems; summary rules also the entries closed as fixed
  close <id> --reason R --proof P [--package DIR] [--skill S]   not-a-problem, or duplicate (the proof names
                                      the other record), or for rules fixed (the proof names the file and the new line)
  check [<skill>] [--repair] [--package DIR]   stale or broken entries, of one skill or all; changes
                                      nothing; --repair adds missing fields and rewrites INDEX.md
  export --out FILE [<skill>] [--all]   user names in ids and absolute paths replaced
  import FILE
  migrate [--package DIR]             once: records of the layout <log>/<skill>/<id>.md to open/, done/ and
                                      ideas.md, then sweep
  fixed <skill> --change C --ids ID,ID [--error E] [--package DIR]   (developers) a row of FIXES.md
  worked <skill> [--comment C]        one line of <log>/<skill>/worked.md: the time, the package version and commit,
                                      shipped or own (<agent folder>/skills/<skill>/.molagent-base.json), the comment
  complete <id> [--type T] [--problem P] [--fix F] [--command C] [--error E] [--skill S]   set these fields of an
                                      open problem (one opened by the user's No holds the fix ANSWER_FIX)
  run <skill> --script F (--exit N | --job STATE)   one line of <log>/<skill>/runs.md: the time, the package
                                      version and commit, shipped or own, ok or failed, exit N or job STATE, the
                                      script's file name (molagent writes it after each run of a skill's script)
  history [<skill>] [--package DIR]   per skill and package version: the times it worked and failed, and the runs,
                                      ok and failed; REGRESSION: it worked on an older version and fails on the
                                      version of DIR
  move [--lock-wait S]                once: <agent folder>/skill-feedback to <agent folder>/molagent/feedback, after
                                      a backup archive in <agent folder>/molagent/backups/; both checked file by file;
                                      the copy of a move cut short during the copy is removed first

Prints STATE=... lines. Exit 0 done, 2 usage error, 3 duplicate, 4 id not found, 6 check found stale entries,
7 the log holds records of the layout before open/ and done/. Stdlib only.
"""

import argparse
import datetime
import errno
import glob
import getpass
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import time

import os as _os, sys as _sys  # molagent lib/: the first folder above this file that holds lib/molagent_paths.py, else $MOLAGENT_PKG_ROOT
_up = _os.path.dirname(_os.path.realpath(__file__))
while _os.path.dirname(_up) != _up and not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.path.dirname(_up)
if not _os.path.isfile(_os.path.join(_up, "lib", "molagent_paths.py")):
    _up = _os.environ.get("MOLAGENT_PKG_ROOT") or _sys.exit("ERROR: no lib/molagent_paths.py above %s and MOLAGENT_PKG_ROOT is not set" % __file__)
_sys.path.insert(0, _os.path.join(_up, "lib"))
from molagent_paths import skill_dir  # noqa: E402
import molagent_paths  # noqa: E402

try:
    import fcntl
except ImportError:
    fcntl = None

FIELDS = ["id", "skill", "type", "found", "status", "seen", "first", "last", "user", "model", "version",
          "project", "command", "error", "text", "problem", "fix", "fixed_by", "closed", "proof"]
QUIET = {"text"}  # a record without these fields is whole: check names no such lack, only check --repair adds them
TYPES = ["bug", "wrong", "unclear", "missing", "workaround", "ignored"]
RULES = "rules"  # the log's name for the misses of no skill's text: the rule files and what no text covers
RULE_TYPES = ["wrong", "unclear", "missing", "ignored"]
FOUND = ["use", "test"]
PLACES = {"open": "open", "done": "closed"}  # folder of a record: its status
REASONS = ["not-a-problem", "duplicate", "fixed"]  # fixed: rules only, a line changed in the user's or a project's file
PKG = str(molagent_paths.PKG)  # the package that holds the lib/ found above
FIXES = "FIXES.md"
FIX_HEADER = ["fix", "date", "skill", "problem ids", "error removed", "change"]
FIXES_HEAD = ("# Fixes\n\nOne row per fix of logged problems, written by `skill_feedback.py fixed`. After an update, "
              "`skill_feedback.py sweep` closes in each user's log the problems a row names.\n\n| %s |\n|%s\n"
              % (" | ".join(FIX_HEADER), "---|" * len(FIX_HEADER)))
LIMITS = {"problem": 400, "fix": 300, "error": 300, "text": 400, "command": 500, "proof": 300, "change": 400,
          "model": 120, "project": 300, "comment": 300}
ID_RE = re.compile(r"^\d{8}-[a-z0-9]+-[0-9a-f]{4}$")
ID_IN_TEXT = re.compile(r"(?<![\w-])(\d{8}-[a-z0-9]+-[0-9a-f]{4}|[0-9a-f]{4})(?![\w-])")
USER_IN_ID = re.compile(r"(?<![\w-])(\d{8})-([a-z0-9]+)-([0-9a-f]{4})(?![\w-])")
ABS_PATH = re.compile(r"(?<![\w.~:/\\>}$-])/(?=[\w.~-])[^\s'\"`|;,()<>\[\]{}]*[^\s'\"`|;,()<>\[\]{}.:]")
CHECK_IN_TEXT = re.compile(r"\b[Cc]hecks? ([a-z][a-z0-9]*(?:-[a-z0-9]+)*?)-(\d+)\b((?:\s*(?:,\s*and|,|and|or)\s+-\d+\b)*)")
COMMIT_MARKED = re.compile(r"\(([0-9a-f]{7,40})\)|\bcommits? ([0-9a-f]{7,40})\b")
CHECK_CALL = re.compile(r"""^\s*check\(\s*(["'`])([^"'`]+)\1\s*,\s*(["'`])((?:\\.|(?!\3).)*)\3""", re.M)
CLOSED_RE = re.compile(r"^(verified|confirmed|not-a-problem|duplicate|fixed) (\d{4}-\d\d-\d\d)")
MOVE_TMP_RE = re.compile(r"^\.feedback\.[0-9a-f]{8}\.tmp$")
TMP_RE = re.compile(r"^(INDEX\.md|ideas\.md|\d{8}-[a-z0-9]+-[0-9a-f]{4}\.md)(\.[0-9a-f]{8})?\.tmp$")
INDEX = "INDEX.md"
IDEAS = "ideas.md"
WORKED = "worked.md"
RUNS = "runs.md"
# the fix of a problem opened by the user's No (the question after a skill's work), until complete sets the real one
ANSWER_FIX = "Not known yet: the user answered No; complete this record with what failed, the command and the error."
OPEN_DAYS = 30
LOCK_WAIT = 120


class Usage(Exception):
    pass


def agent_dir():
    """pi's agent folder: $PI_CODING_AGENT_DIR with ~ expanded, else ~/.pi/agent."""
    return os.path.expanduser(os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent")


LOCAL = "-local"


def own_roots():
    """The user's own places of fixes and checks, each with its FIXES.md and tests/*.mjs: each pack of the user
    (<agent folder>/molagent/packs/<field>/<pack>/ with pack.json) and each local version of a shipped skill
    (<agent folder>/skills/<name>-local/ with SKILL.md), and each skill of the user's that the package does not ship
    (<agent folder>/skills/<name>/ with SKILL.md)."""
    def read():
        base = glob.escape(agent_dir())
        packs = glob.glob(os.path.join(base, "molagent", "packs", "*", "*", "pack.json"))
        local = glob.glob(os.path.join(base, "skills", "*" + LOCAL, "SKILL.md"))
        mine = [f for f in glob.glob(os.path.join(base, "skills", "*", "SKILL.md"))
                if not f.endswith(LOCAL + os.sep + "SKILL.md") and not shipped(PKG, os.path.basename(os.path.dirname(f)))]
        return [os.path.dirname(p) for p in sorted(packs) + sorted(local) + sorted(mine)]
    return cached(("own_roots", agent_dir()), read)


def log_name(skill):
    """The log folder of a skill: <skill>-local while the user's local version of it is in use
    (<agent folder>/skills/<skill>-local/SKILL.md), else <skill>; rules stays rules."""
    if skill != RULES and not skill.endswith(LOCAL) and os.path.isfile(os.path.join(agent_dir(), "skills", skill + LOCAL, "SKILL.md")):
        return skill + LOCAL
    return skill


def new_log_dir():
    return os.path.join(agent_dir(), "molagent", "feedback")


def old_log_dir():
    return os.path.join(agent_dir(), "skill-feedback")


def log_dir():
    """$MOLAGENT_FEEDBACK_DIR, else the new place, else the old one while it holds the log and the new one does not.
    A relative $MOLAGENT_FEEDBACK_DIR is refused: it would name another folder in each folder a command runs in."""
    if os.environ.get("MOLAGENT_FEEDBACK_DIR"):
        d = os.path.expanduser(os.environ["MOLAGENT_FEEDBACK_DIR"])
        if not os.path.isabs(d):
            raise Usage("$MOLAGENT_FEEDBACK_DIR is %r, a relative path: set it to an absolute path (or ~/...), the "
                        "same folder for every command wherever it runs" % os.environ["MOLAGENT_FEEDBACK_DIR"])
        return d
    new, old = new_log_dir(), old_log_dir()
    return old if os.path.isdir(old) and not os.path.lexists(new) else new


def lock_path(folder=None):
    return os.path.realpath(folder or log_dir()).rstrip(os.sep) + ".lock"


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
    end = time.time() + LOCK_WAIT
    LOCK["end"] = end
    while True:
        path = lock_path()
        LOCK["path"] = path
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
                        raise Usage("another command has held %s for %g s: run the command again" % (path, LOCK_WAIT))
                    time.sleep(0.05)
        except OSError as e:
            warn("%s: %s; the command runs without the lock" % (path, e.strerror))
            return True
        if same_file(fd, path) and lock_path() == path:
            LOCK["fd"] = fd
            return True
        # the lock file was removed or replaced, or the log moved (move), while this command waited: lock the new one
        os.close(fd)


def lock_held(path):
    """Refuse to write path when <log>.lock is no longer the file this command locked."""
    if LOCK["fd"] is not None and not same_file(LOCK["fd"], LOCK["path"]):
        raise Usage("the lock file %s was removed while this command ran; %s is not written, the files written "
                    "before it stay: look at the record before you run the command again" % (LOCK["path"], path))


def replace_file(path, text):
    """Write text to a temporary file of this process, then rename it to path, while the lock is still the
    one on <log>.lock."""
    tmp = "%s.%s.tmp" % (path, secrets.token_hex(4))
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    try:
        lock_held(path)
    except Usage:
        os.remove(tmp)
        raise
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


def alias(name):
    """The short hash that stands for a user name in an export."""
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:6]


def shared_id(text):
    """text with the user name in each problem id as its short hash: the form of the ids in an export and in
    FIXES.md."""
    return USER_IN_ID.sub(lambda m: "%s-%s-%s" % (m.group(1), alias(m.group(2)), m.group(3)), text)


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


_cache = {}


def cached(key, fn):
    if key not in _cache:
        _cache[key] = fn()
    return _cache[key]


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
    of its old lines, and each field the lines lack after the field before it (a field of QUIET only when rec
    holds it)."""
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
        if k in read or (k in QUIET and k not in rec):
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


def place_of(rec):
    """open or done: the folder of the record."""
    return os.path.basename(os.path.dirname(rec["_path"]))


def folder_of(rec):
    """The skill folder of the record."""
    return os.path.basename(os.path.dirname(os.path.dirname(rec["_path"])))


def free(target, path):
    """Refuse to move path to target when a file is there."""
    if os.path.exists(target):
        raise Usage("%s is there already: %s stays where it is" % (target, path))


def move_file(path, target):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    lock_held(target)
    os.replace(path, target)


def write_record(rec, place=None):
    """Write rec to its file. With place (open or done): set its status, rewrite the file where it is, then
    rename it into that folder of its skill."""
    path = rec["_path"]
    target = os.path.join(os.path.dirname(os.path.dirname(path)), place, os.path.basename(path)) if place else path
    if target != path:
        free(target, path)
    if place:
        rec["status"] = PLACES[place]
    text = render(rec)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    replace_file(path, text)
    if target != path:
        move_file(path, target)
    adopt(rec, text, target)


def broken(rec):
    """True for a record without its id or skill line: it is listed by check and changed by no command."""
    return not rec.get("id") or not rec.get("skill")


def name_of(rec):
    return rec.get("id") or os.path.basename(rec["_path"])[:-3]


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


def skill_folders():
    base = log_dir()
    return sorted(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))) if os.path.isdir(base) else []


def records(skill=None):
    """The records in open/ and done/ of one skill folder, or of all."""
    out = []
    for s in [skill] if skill else skill_folders():
        for place in PLACES:
            d = os.path.join(log_dir(), s, place)
            if os.path.isdir(d):
                out.extend(read_record(os.path.join(d, f)) for f in sorted(os.listdir(d)) if is_record_file(f))
    return out


def old_layout():
    """The record files <log>/<skill>/<id>.md of the layout before open/ and done/."""
    return [os.path.join(log_dir(), s, f) for s in skill_folders()
            for f in sorted(os.listdir(os.path.join(log_dir(), s))) if is_record_file(f)]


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
    """The resolver's rule (lib/molagent_paths.py): $MOLAGENT_SKILLS/<skill> when the view's .package
    names pkg, else the one packs/<field>/<pack>/<skill> of pkg."""
    view = os.environ.get("MOLAGENT_SKILLS")
    try:
        with open(os.path.join(view or "", ".package"), encoding="utf-8") as fh:
            ours = os.path.realpath(fh.read().strip()) == os.path.realpath(pkg)
    except OSError:
        ours = False
    if view and ours and os.path.isfile(os.path.join(view, skill, "SKILL.md")):
        return True
    if skill.endswith(LOCAL) and os.path.isfile(os.path.join(agent_dir(), "skills", skill, "SKILL.md")):
        return True
    return len(glob.glob(os.path.join(glob.escape(pkg), "packs", "*", "*", glob.escape(skill), "SKILL.md"))) == 1


def shipped(pkg, name):
    """True when the package ships a skill of this name (packs/<field>/<pack>/<name>/SKILL.md)."""
    return bool(glob.glob(os.path.join(glob.escape(pkg), "packs", "*", "*", glob.escape(name), "SKILL.md")))


def log_known(pkg, name):
    """True for a name the log takes: rules, or a skill (skill_exists)."""
    return name == RULES or skill_exists(pkg, name)


# ---------------- FIXES.md and sweep ----------------

def fix_rows(pkg):
    """Rows of <pkg>/FIXES.md, then of the FIXES.md of each of the user's own roots (own_roots), as dicts; a row of
    an own root has own: that root."""
    def read_file(folder, own):
        rows = []
        try:
            with open(os.path.join(folder, FIXES), encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        except (OSError, UnicodeDecodeError):
            return rows
        for ln in lines:
            if not ln.startswith("| F-"):
                continue
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))]
            if len(cells) >= 6:
                row = {"fix": cells[0], "date": cells[1], "skill": cells[2],
                       "ids": {i.strip() for i in cells[3].split(",") if i.strip()},
                       "error": cells[4], "change": cells[5]}
                if own:
                    row["own"] = own
                rows.append(row)
        return rows

    def read():
        rows = read_file(pkg, None)
        for root in own_roots():
            if os.path.realpath(root) != os.path.realpath(pkg):
                rows.extend(read_file(root, root))
        return rows
    return cached(("fixes", pkg), read)


def rows_of(pkg, skill):
    return [row for row in fix_rows(pkg) if row["skill"] == skill]


def commit_exists(pkg, sha):
    """True or False; None when pkg is not a git repository."""
    if cached(("git", pkg), lambda: git(pkg, "rev-parse", "--git-dir")[0]) != 0:
        return None
    return cached(("commit", pkg, sha), lambda: git(pkg, "cat-file", "-e", sha + "^{commit}")[0] == 0)


def seen_with_fix(pkg, row, rec):
    """True when the problem was last seen on a package version that already held the row: in its FIXES.md,
    or in its skills/<skill>/fixes.md for the versions before FIXES.md. When the version is no commit of pkg:
    True when the problem was last seen after the day of the row, as for every row of the user's own roots."""
    if row.get("own"):
        return rec.get("last", "")[:10] > row["date"]
    m = re.search(r"\+([0-9a-f]{4,40})$", rec.get("version", ""))
    if m and commit_exists(pkg, m.group(1)):
        for path in (FIXES, "skills/%s/fixes.md" % row["skill"]):
            spec = "%s:%s" % (m.group(1), path)
            if row["fix"] in cached(("show", pkg, spec), lambda: git(pkg, "show", spec)[1]):
                return True
        return False
    return rec.get("last", "")[:10] > row["date"]


# a file of a skill, named before the move (skills/<name>/<rest>) or after it (packs/<field>/<pack>/<name>/<rest>):
# read as <name>/<rest>, the same file
SKILL_FILE = re.compile(r"(?:\bskills|\bpacks/[\w-]+/[\w-]+)/([a-z0-9]+(?:-[a-z0-9]+)*)/")


def same_files(text):
    return SKILL_FILE.sub(r"\1/", text)


def hits(row, rec):
    return rec["id"] in row["ids"] or shared_id(rec["id"]) in row["ids"] or bool(
        row["error"] and rec.get("error") and same_files(row["error"].lower()) in same_files(rec["error"].lower()))


def fix_for(pkg, rec):
    """The FIXES.md row of pkg that fixes the open problem rec, or None: the row names its id or its error, is
    not the fix the problem came back after, and the problem was last seen on a version without the row."""
    for row in rows_of(pkg, rec["skill"]):
        if row["fix"] != rec.get("fixed_by") and hits(row, rec) and not seen_with_fix(pkg, row, rec):
            return row
    return None


def sweep(pkg, recs, write=True):
    """Close as verified each open problem of recs that a FIXES.md row of pkg fixes, and move it to done/;
    with write False only in memory. [(record, row)] of the problems closed."""
    out = []
    for rec in recs:
        if place_of(rec) != "open" or broken(rec):
            continue
        row = fix_for(pkg, rec)
        if row:
            rec["closed"], rec["fixed_by"] = "verified %s" % now(), row["fix"]
            rec["proof"] = ("fixed by %s in %s" % (row["fix"], row["own"]) if row.get("own")
                            else "fixed by %s in the installed package" % row["fix"])
            if write:
                write_record(rec, "done")
            out.append((rec, row))
    return out


def print_swept(swept):
    for rec, row in swept:
        print("CLOSED %s | %s | %s" % (rec["id"], rec["skill"], rec["proof"]))


# ---------------- INDEX.md and ideas.md ----------------

def cell(text):
    return one_line(text).replace("|", "\\|")


def index_row(r, *first):
    return "| %s |" % " | ".join(list(first) + [name_of(r), r.get("first", "")[:10], r.get("type", ""),
                                                 r.get("found", "use"), r.get("seen", ""), cell(r.get("problem"))])


def open_sorted(recs):
    return sorted((r for r in recs if place_of(r) == "open"), key=lambda r: (r.get("first", ""), name_of(r)))


def render_index(skill, recs):
    opens = open_sorted(recs)
    lines = ["# %s: open problems" % skill, "", "Written by skill_feedback.py after every change.", "",
             "| id | first | type | found | seen | problem |", "|---|---|---|---|---|---|"]
    lines += [index_row(r) for r in opens]
    lines += ["", "Closed problems in done/: %d." % (len(recs) - len(opens))]
    return "\n".join(lines) + "\n"


def render_top(by_skill):
    rows, done = [], 0
    for skill in sorted(by_skill):
        opens = open_sorted(by_skill[skill])
        rows += [index_row(r, skill) for r in opens]
        done += len(by_skill[skill]) - len(opens)
    lines = ["# Skill problem log: open problems", "",
             "Written by skill_feedback.py after every change: one folder per skill, each with open/, done/, "
             "ideas.md and INDEX.md.", "",
             "| skill | id | first | type | found | seen | problem |", "|---|---|---|---|---|---|---|"]
    lines += rows + ["", "Closed problems in the done/ folders: %d." % done]
    return "\n".join(lines) + "\n"


def wanted_indexes():
    """{path: text} of every INDEX.md the records call for."""
    base = log_dir()
    if not os.path.isdir(base):
        return {}
    by_skill = {name: [] for name in skill_folders()}
    for rec in records():
        by_skill.setdefault(folder_of(rec), []).append(rec)
    out = {os.path.join(base, s, INDEX): render_index(s, rs) for s, rs in by_skill.items()}
    out[os.path.join(base, INDEX)] = render_top(by_skill)
    return out


def write_indexes():
    for path, text in wanted_indexes().items():
        replace_file(path, text)


def idea_line(date, text):
    return "- %s: %s\n" % (date, one_line(text))


def add_ideas(skill, lines):
    """Add each line that <log>/<skill>/ideas.md does not hold yet; the path."""
    path = os.path.join(log_dir(), skill, IDEAS)
    text = open(path, encoding="utf-8").read() if os.path.isfile(path) else "# %s: ideas\n\n" % skill
    for ln in lines:
        if ln not in text.splitlines(True):
            text += ln
    os.makedirs(os.path.dirname(path), exist_ok=True)
    replace_file(path, text)
    return path


def idea_of(rec):
    """The ideas.md line of an idea record: its date, text, fix and, when closed, how."""
    text = " ".join(t for t in (rec.get("problem"), rec.get("fix")) if t)
    if rec.get("fixed_by"):
        text += " Fixed by %s." % rec["fixed_by"]
    if rec.get("status") == "closed":
        text += " Closed %s: %s" % (rec.get("closed", ""), rec.get("proof", ""))
    return idea_line(rec.get("first", "")[:10], text)


def placed(rec):
    """Where an imported or migrated record goes: ideas, done or open. An open one gets status open, and one
    that was fixed and waited for its proof loses that fixed_by: sweep finds its row again."""
    if rec.get("type") == "idea":
        return "ideas"
    if rec.get("status") == "closed":
        return "done"
    if rec.get("status") == "fixed":
        rec["fixed_by"] = ""
    rec["status"] = "open"
    return "open"


# ---------------- worked.md ----------------

WORKED_LINE = re.compile(r"^- (\S+) \| (\S+) \| (shipped|own@\S+) \| (.*)$")


def copy_of(skill):
    """shipped, or own@<commit> for the user's own version <agent folder>/skills/<skill> when it is the one in use:
    the package commit its .molagent-base.json names, own@unknown without one."""
    own = os.path.join(agent_dir(), "skills", skill)
    if not os.path.isfile(os.path.join(own, "SKILL.md")):
        return "shipped"
    if os.environ.get("MOLAGENT_SKILLS"):
        try:
            if os.path.realpath(str(skill_dir(skill))) != os.path.realpath(own):
                return "shipped"
        except SystemExit:
            pass
    try:
        with open(os.path.join(own, ".molagent-base.json"), encoding="utf-8") as fh:
            c = str((json.load(fh).get("package") or {}).get("commit") or "")
    except (OSError, ValueError, AttributeError):
        c = ""
    return "own@%s" % (c[:7] if re.match(r"^[0-9a-f]{7,40}$", c) else "unknown")


def worked_records(skill=None):
    """The lines of <log>/<skill>/worked.md of one skill or of all: skill, n (line number), line, ok, and when ok
    time, version, copy, comment."""
    out = []
    for s in [skill] if skill else skill_folders():
        path = os.path.join(log_dir(), s, WORKED)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            for n, ln in enumerate(fh.read().splitlines(), 1):
                if ln.startswith("- "):
                    m = WORKED_LINE.match(ln)
                    w = {"skill": s, "n": n, "line": ln, "ok": bool(m)}
                    if m:
                        w.update(zip(("time", "version", "copy", "comment"), m.groups()))
                    out.append(w)
    return out


# ---------------- runs.md ----------------

RUN_LINE = re.compile(r"^- (\S+) \| (\S+) \| (shipped|own@\S+) \| (ok|failed) \| (exit \d+|job [A-Z][A-Z_]*) \| "
                      r"([A-Za-z0-9_][A-Za-z0-9._+-]*)$")
SCRIPT_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]{0,99}$")
JOB_STATE = re.compile(r"^[A-Z][A-Z_]{0,29}$")


def run_records(skill=None):
    """The lines of <log>/<skill>/runs.md of one skill or of all: skill, n (line number), line, valid, and when
    valid time, version, copy, result (ok or failed), how (exit N or job STATE), script."""
    out = []
    for s in [skill] if skill else skill_folders():
        path = os.path.join(log_dir(), s, RUNS)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as fh:
            for n, ln in enumerate(fh.read().splitlines(), 1):
                if ln.startswith("- "):
                    m = RUN_LINE.match(ln)
                    r = {"skill": s, "n": n, "line": ln, "valid": bool(m)}
                    if m:
                        r.update(zip(("time", "version", "copy", "result", "how", "script"), m.groups()))
                    out.append(r)
    return out


def failures(skill=None):
    """The problem records of one skill or of all, except those closed as not-a-problem or duplicate."""
    return [r for r in records(skill) if not broken(r) and not (
        place_of(r) == "done" and r.get("closed", "").split(" ")[0] in ("not-a-problem", "duplicate"))]


def sharing_feedback():
    """(on, file): sharing.feedback of the user's molagent.json ($MOLAGENT_CONFIG, else <agent folder>/molagent.json)."""
    path = os.path.expanduser(os.environ.get("MOLAGENT_CONFIG") or os.path.join(agent_dir(), "molagent.json"))
    try:
        with open(path, encoding="utf-8") as fh:
            j = json.load(fh)
        return (isinstance(j, dict) and isinstance(j.get("sharing"), dict) and j["sharing"].get("feedback") is True), path
    except (OSError, ValueError):
        return False, path


# ---------------- the line of a miss of the rules ----------------

# a note or a prefix that names a file: a .md file, the word file, or a path
FILE_NAMED = re.compile(r"\.md\b|\bfile\b|(?:^|\s)~?/\S")
NOTE_AT_END = re.compile(r"\s*[(\[]([^()\[\]]*)[)\]]$")
FILE_BEFORE = re.compile(r"^([^:]{1,200})(?::\d+(?:[-:]\d+)?)*:\s+")  # <file>: , or <file>:12: as grep -n gives it
QUOTES = "\"'`“”‘’ "
SAME_WORDS = 6  # a shorter line is the same line only when the whole texts are equal, as rules_check.py's NEAR_WORDS
PATH_IN = re.compile(r"(?:^|\s)(~?/[^\s'\"`]+)")
LINE_NUMBER = re.compile(r"(?::\d+(?:[-:]\d+)?)+$")  # a line number after a path: :12, :12-14, :12:5


def line_of(text):
    """The rule line a --text or a proof quotes, lower case: without a note in brackets after it that names a file,
    without the file named before it (`<file>: `, at most 6 words), without quotes around it and a `- ` before it."""
    t = one_line(text).lower()
    m = NOTE_AT_END.search(t)
    if m and FILE_NAMED.search(m.group(1)):
        t = t[:m.start()]
    t = t.strip(QUOTES)
    for _ in range(2):
        m = FILE_BEFORE.match(t)
        if m and FILE_NAMED.search(m.group(1)) and len(m.group(1).split()) <= 6:
            t = t[m.end():].strip(QUOTES)
    if t.startswith("- "):
        t = t[2:].strip(QUOTES)
    return t


def file_of(text):
    """The path of the file a --text or a proof names, in the note in brackets after its line or before it
    (`<file>: `), without a line number after it (`:12`, `:12-14`, `:12:5`), ~ expanded, links resolved;
    "" when it names no path that starts with / or ~/."""
    def path(named):
        m = PATH_IN.search(named)
        p = LINE_NUMBER.sub("", m.group(1).rstrip(".,;:")) if m else ""
        return os.path.realpath(os.path.expanduser(p)) if p else ""
    t = one_line(text)
    m = NOTE_AT_END.search(t)
    if m and FILE_NAMED.search(m.group(1).lower()):
        if path(m.group(1)):
            return path(m.group(1))
        t = t[:m.start()]
    t = t.strip(QUOTES)
    for _ in range(2):
        m = FILE_BEFORE.match(t)
        if m and FILE_NAMED.search(m.group(1).lower()) and len(m.group(1).split()) <= 6:
            if path(m.group(1)):
                return path(m.group(1))
            t = t[m.end():].strip(QUOTES)
    return ""


def same_line(old, new):
    """True when old and new quote the same line: equal but for the case, or the same line_of of at least
    SAME_WORDS words. A line that is only a part of the other is no match, nor are two whose files are named
    by two different paths (file_of)."""
    if not old or not new:
        return False
    if old.lower() == new.lower():
        return True
    fo, fn = file_of(old), file_of(new)
    if fo and fn and fo != fn:
        return False
    o, n = line_of(old), line_of(new)
    return o == n and len(n.split()) >= SAME_WORDS


def with_fix(fixes, proof):
    """fixes, the fixes of an entry joined by "; ", with proof after them; proof already among them: fixes."""
    if not proof or ("; %s; " % proof) in ("; %s; " % fixes):
        return fixes
    return "%s; %s" % (fixes, proof) if fixes else proof


def closed_as(rec):
    """The reason a record of done/ was closed for (verified, fixed, ...); "" for an open record."""
    return rec.get("closed", "").split(" ")[0] if place_of(rec) == "done" else ""


# ---------------- commands ----------------

def cmd_add(a):
    a.skill = log_name(a.skill)
    if not log_known(PKG, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, PKG))
    problem, fix, text = checked("problem", a.problem), checked("fix", a.fix), checked("text", a.text)
    if a.skill == RULES and a.type not in RULE_TYPES + ["idea"]:
        raise Usage("rules takes --type %s, or idea: %s is a type of a skill's problem" % (
            ", ".join(RULE_TYPES[:-1]) + " or " + RULE_TYPES[-1], a.type))
    if a.skill == RULES and a.type in ("wrong", "unclear", "ignored") and not text:
        raise Usage("--type %s of rules needs --text: the line that led there, word for word, and its file" % a.type)
    if text and (a.type == "idea" or (a.skill == RULES and a.type == "missing")):
        raise Usage("--type %s takes no --text%s" % (a.type, ": no text covers it" if a.type == "missing" else ""))
    if a.answer_no:
        if a.type == "idea" or fix:
            raise Usage("--answer-no takes no --fix and no --type idea: complete sets the fix later")
        fix = ANSWER_FIX
    if a.type == "idea":
        if not problem:
            raise Usage("--problem needs one sentence: the idea")
        path = add_ideas(a.skill, [idea_line(today(), " ".join(t for t in (problem, fix) if t))])
        write_indexes()
        print("STATE=IDEA FILE=%s" % path)
        return 0
    if not problem or not fix:
        raise Usage("--problem and --fix need one sentence each")
    error, command = checked("error", a.error), checked("command", a.command)
    model = checked("model", a.model or os.environ.get("PI_MODEL") or "unknown")
    project = checked("project", a.project or os.getcwd())
    err = error.lower()

    def same_miss(rec):
        """Under rules: an entry of the same type, open with the line as its text, or closed as fixed with the
        line as its text or its proof (the line the fix wrote)."""
        if a.skill != RULES or not text or rec.get("type") != a.type:
            return False
        if place_of(rec) == "open":
            return same_line(rec.get("text", ""), text)
        return closed_as(rec) == "fixed" and (same_line(rec.get("text", ""), text) or same_line(rec.get("proof", ""), text))
    same = [rec for rec in records(a.skill) if not broken(rec) and (
        (err and rec.get("error", "").lower() == err) or rec.get("problem", "").lower() == problem.lower() or
        same_miss(rec))]
    if same:
        rec = min(same, key=lambda r: (place_of(r) == "done", r.get("closed", "").startswith("duplicate")))
        print("STATE=DUPLICATE ID=%s FILE=%s" % (rec["id"], rec["_path"]))
        return 3
    every = records()
    rid = new_id({r.get("id") for r in every} | {name_of(r) for r in every})
    t = now()
    rec = {"id": rid, "skill": a.skill, "type": a.type, "found": a.found, "status": "open", "seen": "1",
           "first": t, "last": t, "user": user(), "model": model, "version": version(PKG),
           "project": project, "command": command, "error": error, "text": text, "problem": problem, "fix": fix,
           "_path": os.path.join(log_dir(), a.skill, "open", rid + ".md")}
    write_record(rec)
    write_indexes()
    print("STATE=LOGGED ID=%s FILE=%s" % (rid, rec["_path"]))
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
        orig = original_of(rec, every) if place_of(rec) == "done" and \
            rec.get("closed", "").startswith("duplicate") else None
        if orig is None:
            break
        rec = orig
    rec["seen"] = str(seen_number(rec, rec["_path"]) + 1)
    rec["last"], rec["version"] = now(), version(PKG)
    if a.error:
        rec["error"] = checked("error", a.error)
    came_back = closed_as(rec) in ("verified", "confirmed", "fixed")
    if closed_as(rec) == "fixed":  # an entry of rules: its proof, the file and the line the fix wrote, is its fix
        rec["fixed_by"] = with_fix(rec.get("fixed_by", ""), rec.get("proof", ""))
    if place_of(rec) == "done":
        rec["closed"], rec["proof"] = "", ""
        write_record(rec, "open")
    else:
        write_record(rec)
    write_indexes()
    print("STATE=%s ID=%s SEEN=%s%s" % ("CAME_BACK" if came_back else "SEEN", rec["id"], rec["seen"],
                                         " FIXED_BY=%s" % rec.get("fixed_by") if came_back else ""))
    return 0


def cmd_sweep(a):
    recs = records(a.skill)
    swept = sweep(a.package, recs, write=LOCK["write"])
    print_swept(swept)
    if LOCK["write"]:
        write_indexes()
    print("STATE=SWEPT CLOSED=%d OPEN=%d" % (
        len(swept), sum(1 for r in recs if place_of(r) == "open") - (0 if LOCK["write"] else len(swept))))
    return 0


def cmd_summary(a):
    recs = records(a.skill)
    swept = sweep(a.package, recs, write=LOCK["write"])
    print_swept(swept)
    gone = {id(r) for r, _ in swept}
    by_skill = {a.skill: []} if a.skill else {}
    done = 0
    for rec in recs:
        if place_of(rec) == "open" and id(rec) not in gone:
            by_skill.setdefault(folder_of(rec), []).append(rec)
        else:
            done += 1
    for skill in sorted(by_skill):
        rs = by_skill[skill]
        print("SKILL %s: open=%d done=%d  FILES=%s" % (
            skill, len(rs), sum(1 for r in recs if folder_of(r) == skill) - len(rs), os.path.join(log_dir(), skill)))
        for r in sorted(rs, key=lambda r: (-seen_or_zero(r), name_of(r))):
            if broken(r):
                print("  %s | not readable: %s; check lists it" % (name_of(r), (
                    r["_notes"][0] if r["_layout"] is None else "no %s line" % ("id" if not r.get("id") else "skill"))))
                continue
            print("  %s | %s | seen %s | last %s | %s" % (
                name_of(r), r.get("type"), r.get("seen"), r.get("last"), r.get("problem")))
            if r.get("text"):
                print("    text: %s" % r["text"])
    if a.skill == RULES:  # the misses fixed: one that happens again is counted on its entry (seen)
        fixed = [r for r in recs if not broken(r) and closed_as(r) == "fixed" and id(r) not in gone]
        for r in sorted(fixed, key=lambda r: (r.get("closed", ""), name_of(r)), reverse=True):
            print("  %s | fixed %s | %s | seen %s | %s" % (
                name_of(r), (r["closed"].split(" ", 1) + [""])[1][:10], r.get("type"), r.get("seen"), r.get("problem")))
            if r.get("text"):
                print("    text: %s" % r["text"])
            print("    fix: %s" % r.get("proof", ""))
    if LOCK["write"]:
        write_indexes()
    print("STATE=SUMMARY SKILLS=%d OPEN=%d DONE=%d" % (
        sum(1 for s in by_skill if by_skill[s]), sum(len(v) for v in by_skill.values()), done))
    return 0


def is_date(text):
    try:
        datetime.date.fromisoformat((text or "")[:10])
        return True
    except ValueError:
        return False


def checks_of(pkg, skill):
    """{check id: description} of the check(...) lines of <pkg>/test/skills/<skill>/check.mjs, then of the checks
    <skill>-<n> in tests/*.mjs of the user's own roots (own_roots), the first of each id; None when pkg has no
    test/skills and no own root has such a check."""
    def read():
        found = None
        if os.path.isdir(os.path.join(pkg, "test", "skills")):
            found = {}
            try:
                with open(os.path.join(pkg, "test", "skills", skill, "check.mjs"), encoding="utf-8") as fh:
                    for m in CHECK_CALL.finditer(fh.read()):
                        found.setdefault(m.group(2), m.group(4))
            except (OSError, UnicodeDecodeError):
                pass
        own = re.compile(r"^%s-\d+$" % re.escape(skill))
        for root in own_roots():
            for path in sorted(glob.glob(os.path.join(glob.escape(root), "tests", "*.mjs"))):
                try:
                    with open(path, encoding="utf-8") as fh:
                        text = fh.read()
                except (OSError, UnicodeDecodeError):
                    continue
                for m in CHECK_CALL.finditer(text):
                    if own.match(m.group(2)):
                        found = {} if found is None else found
                        found.setdefault(m.group(2), m.group(4))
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
        elif fb not in {row["fix"] for row in rows_of(pkg, rec["skill"])}:
            out.append("closed as %s, fixed by %s, which is not in %s" % (m.group(1), fb, os.path.join(pkg, FIXES)))
    return out + proof_findings(pkg, rec, m.group(1), rec.get("proof", ""), ids)


def commits_naming(pkg, rid, seen_at):
    """Short ids of the commits of pkg whose message names rid, except those in seen_at's history."""
    def read():
        rc, out = git(pkg, "log", "--format=%h%x1f%B%x1e")
        return [c.strip().split("\x1f", 1) for c in out.split("\x1e") if "\x1f" in c] if rc == 0 else []
    return [sha for sha, msg in cached(("log", pkg), read) if rid in msg and not (
        seen_at and git(pkg, "merge-base", "--is-ancestor", sha, seen_at)[0] == 0)]


def delivered_findings(pkg, rec):
    """Where pkg names an open problem that no FIXES.md row names: a check, or a commit after its version."""
    if any(hits(row, rec) for row in rows_of(pkg, rec["skill"])):
        return []
    m = re.search(r"\+([0-9a-f]{4,40})$", rec.get("version", ""))
    seen_at = m.group(1) if m else None
    out = []
    for cid, desc in sorted((checks_of(pkg, rec["skill"]) or {}).items()):
        if names_id(desc, rec["id"]):
            rc, old = git(pkg, "show", "%s:test/skills/%s/check.mjs" % (seen_at, rec["skill"])) if seen_at else (1, "")
            if not (rc == 0 and any(c.group(2) == cid and names_id(c.group(4), rec["id"])
                                    for c in CHECK_CALL.finditer(old))):
                out.append("open, but check %s names it and no FIXES.md row does" % cid)
    out.extend("open, but commit %s names it and no FIXES.md row does" % sha
               for sha in commits_naming(pkg, rec["id"], seen_at))
    return out


def cmd_close(a):
    rec = find(a.id, a.skill)
    if a.reason == "fixed" and rec["skill"] != RULES:
        raise Usage("--reason fixed is for rules only: a fix of %s is a row of FIXES.md (fixed), and sweep closes the "
                    "problem" % rec["skill"])
    proof = checked("proof", a.proof)
    if not proof:
        raise Usage("--reason %s needs --proof: %s" % (a.reason, {
            "not-a-problem": "one sentence on why",
            "duplicate": "one sentence with the id of the record it repeats",
            "fixed": "one sentence naming the file and the new line"}[a.reason]))
    bad = proof_findings(a.package, rec, a.reason, proof, {r["id"] for r in records() if not broken(r)})
    if bad:
        raise Usage("%s: correct --proof" % "; ".join(bad))
    rec["closed"], rec["proof"] = "%s %s" % (a.reason, now()), proof
    write_record(rec, "done")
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
            if not log_known(pkg, name):
                stale.append("STALE %s: folder of a skill that is not in %s" % (name, pkg))
            if not records(name) and not any(os.path.isfile(os.path.join(path, f)) for f in (IDEAS, WORKED, RUNS)):
                stale.append("STALE %s: folder without records" % name)
            for f in sorted(os.listdir(path)):
                sub = os.path.join(path, f)
                if f in PLACES and os.path.isdir(sub):
                    for g in sorted(os.listdir(sub)):
                        if TMP_RE.match(g):
                            fixable.append("TMP %s/%s/%s: left by a command that stopped" % (name, f, g))
                        elif not is_record_file(g):
                            stale.append("STALE %s/%s/%s: not a record" % (name, f, g))
                elif TMP_RE.match(f):
                    fixable.append("TMP %s/%s: left by a command that stopped" % (name, f))
                elif f == WORKED:
                    stale.extend("STALE %s/%s line %d: not '- <time> | <version> | <copy> | <comment>'" % (name, f, w["n"])
                                 for w in worked_records(name) if not w["ok"])
                elif f == RUNS:
                    stale.extend("STALE %s/%s line %d: not '- <time> | <version> | <copy> | ok or failed | exit <code> or "
                                 "job <state> | <script>'" % (name, f, r["n"]) for r in run_records(name) if not r["valid"])
                elif f != INDEX and f != IDEAS:
                    stale.append("STALE %s/%s: not a record" % (name, f))
        elif TMP_RE.match(name) and name.startswith(INDEX):
            fixable.append("TMP %s: left by a command that stopped" % name)
        elif name != INDEX:
            stale.append("STALE %s: not a skill folder" % name)
    every = records()
    recs = [r for r in every if not skill or r.get("skill") == skill or folder_of(r) == skill]
    ids = {r["id"] for r in every if not broken(r)}
    today_d = datetime.date.today()
    open_text = {}
    for r in recs:
        rid, folder, place = name_of(r), folder_of(r), place_of(r)
        if broken(r):
            where = "%s/%s/%s" % (folder, place, os.path.basename(r["_path"]))
            stale.extend("STALE %s: %s" % (where, n) for n in ["no %s line" % ("id" if not r.get("id") else "skill")]
                         + r["_notes"])
            continue
        stale.extend("STALE %s: %s" % (rid, n) for n in r["_notes"])
        lack = [k for k in r["_missing"] if k not in QUIET]
        if lack:
            fixable.append("OLD %s: fields missing: %s" % (rid, ", ".join(lack)))
        if rid + ".md" != os.path.basename(r["_path"]) or r.get("skill") != folder:
            stale.append("STALE %s: file %s/%s/%s holds skill %s" % (
                rid, folder, place, os.path.basename(r["_path"]), r.get("skill")))
        for field, allowed in (("type", TYPES), ("found", FOUND)):
            if r.get(field) not in allowed:
                stale.append("STALE %s: %s is %r" % (rid, field, r.get(field)))
        if r.get("status") != PLACES[place]:
            stale.append("STALE %s: status is %r in %s/" % (rid, r.get("status"), place))
        if "seen" in r and not re.match(r"^[0-9]+$", r["seen"]):
            stale.append("STALE %s: seen is %r" % (rid, r["seen"]))
        for field in ("first", "last"):
            if field in r and not is_date(r[field]):
                stale.append("STALE %s: %s is %r" % (rid, field, r[field]))
        if place == "done":
            stale.extend("STALE %s: %s" % (rid, f) for f in closed_findings(pkg, r, ids))
            continue
        age = (today_d - datetime.date.fromisoformat(r["first"][:10])).days if is_date(r.get("first")) else 0
        if age > OPEN_DAYS:
            stale.append("STALE %s: open for %d days: fix it or close it" % (rid, age))
        for key in (r.get("problem", "").lower(), r.get("error", "").lower()):
            if key and (r.get("skill"), key) in open_text:
                stale.append("STALE %s: same problem as %s" % (rid, open_text[(r.get("skill"), key)]))
            elif key:
                open_text[(r.get("skill"), key)] = rid
        row = fix_for(pkg, r)
        if row:
            stale.append("STALE %s: open, but FIXES.md row %s fixes it: run sweep" % (rid, row["fix"]))
        if r.get("fix") == ANSWER_FIX:
            stale.append("STALE %s: opened by the user's No and not completed: run complete" % rid)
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
        if not log_known(a.package, a.skill):
            raise Usage("no skill named %r in %s, and no folder of that name in the log" % (a.skill, a.package))
        print("STATE=CLEAN")
        return 0
    stale, fixable = check_findings(a.package, a.skill)
    quiet = [r for r in records(a.skill) if r["_missing"] and not broken(r)] if a.repair else []
    if a.repair and (fixable or quiet):
        for r in quiet:
            for k in QUIET:
                r.setdefault(k, "")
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


def redact(text):
    """text with each absolute path as <path>, and the user name in each id and in the user field as its
    short hash."""
    text = shared_id(ABS_PATH.sub("<path>", text))
    return re.sub(r"^user: (\S.*?)[ \t]*$", lambda m: "user: " + alias(m.group(1)), text, flags=re.M)


def cmd_export(a):
    recs = [r for r in records(a.skill) if a.all or place_of(r) == "open"]
    bad = [r["_path"] for r in recs if broken(r)]
    if bad:
        raise Usage("%s has no id or no skill line: correct it by hand (check lists it)" % bad[0])
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("# Skill problems exported %s by %s, package %s\n" % (today(), alias(user()), version(PKG)))
        on, cfg = sharing_feedback()
        worked = [w for w in worked_records(a.skill) if w["ok"]] if on else []
        for w in worked:
            fh.write(redact("worked: %s | %s | %s | %s | %s\n" % (w["skill"], w["time"], w["version"], w["copy"], w["comment"])))
        runs = [r for r in run_records(a.skill) if r["valid"]] if on else []
        for r in runs:
            fh.write(redact("run: %s | %s | %s | %s | %s | %s | %s\n" % (
                r["skill"], r["time"], r["version"], r["copy"], r["result"], r["how"], r["script"])))
        for r in recs:
            text = render(r).replace("\r\n", "\n").replace("\r", "\n")
            fh.write(redact("\n=== %s ===\n%s" % (r["id"], text if text.endswith("\n") else text + "\n")))
    print("RUN RECORDS=%d SHARING=%s" % (len(runs), "on" if on else "off"))
    print("WORKED RECORDS=%d SHARING=%s CONFIG=%s" % (len(worked), "on" if on else "off", cfg))
    print("STATE=EXPORTED COUNT=%d FILE=%s" % (len(recs), os.path.abspath(a.out)))
    return 0


def cmd_import(a):
    try:
        with open(a.file, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as e:
        raise Usage("cannot read %s: %s" % (a.file, getattr(e, "strerror", None) or e))
    todo, where, again, ideas = [], {}, 0, {}
    held = {}
    for r in records():
        if not broken(r):
            held.setdefault(r["id"], []).append(r)
    for b in re.split(r"^=== \S+ ===$", text, flags=re.M)[1:]:
        block = b.strip("\r\n") + "\n"
        parsed = parse_lines(io.StringIO(block, newline=""))
        rec = dict(parsed[0])
        if not ID_RE.match(rec.get("id", "")) or not re.match(r"^[a-z0-9-]+$", rec.get("skill", "")):
            raise Usage("not an export file of skill_feedback.py: %s" % a.file)
        rec.setdefault("found", "use")
        for field, allowed in (("type", TYPES + ["idea"]), ("found", FOUND),
                               ("status", ["open", "closed", "fixed", "came-back"])):
            if rec.get(field) not in allowed:
                raise Usage("%s in %s: %s is %r, not one of %s; nothing imported" % (
                    rec["id"], a.file, field, rec.get(field), ", ".join(allowed)))
        seen_number(rec, "%s of %s" % (rec["id"], a.file))
        mine = [r for r in held.get(rec["id"], []) if r["skill"] == rec["skill"]]
        if held.get(rec["id"]) and not mine:
            raise Usage("%s of %s is already the id of %s; nothing imported" % (
                rec["id"], a.file, ", ".join(sorted(r["_path"] for r in held[rec["id"]]))))
        place = placed(rec)
        if place == "ideas":
            ideas.setdefault(rec["skill"], []).append(idea_of(rec))
            continue
        key = (rec["skill"], rec["id"])
        if key in where:  # the same record again in this file: it updates the record of its first block
            first, old = todo[where[key]]
            target = old or first
            target["seen"] = str(max(seen_number(target, a.file), seen_number(rec, a.file)))
            target["last"] = max(target.get("last", ""), rec.get("last", ""))
            again += 1
            continue
        for p in PLACES:
            path = os.path.join(log_dir(), rec["skill"], p, rec["id"] + ".md")
            if os.path.exists(path) and broken(read_record(path)):
                raise Usage("%s has no id or no skill line: correct it by hand; nothing imported" % path)
        old = mine[0] if mine else None
        if old:
            seen_number(old, old["_path"])
        adopt(rec, block, os.path.join(log_dir(), rec["skill"], place, rec["id"] + ".md"), parsed)
        where[key] = len(todo)
        todo.append((rec, old))
    new, updated = 0, again
    for rec, old in todo:
        if old:
            old["seen"] = str(max(seen_number(old, old["_path"]), seen_number(rec, a.file)))
            old["last"] = max(old.get("last", ""), rec.get("last", ""))
            write_record(old)
            updated += 1
        else:
            write_record(rec)
            new += 1
    for skill, lines in sorted(ideas.items()):
        add_ideas(skill, lines)
    write_indexes()
    print("STATE=IMPORTED NEW=%d UPDATED=%d IDEAS=%d" % (new, updated, sum(len(v) for v in ideas.values())))
    return 0


def cmd_migrate(a):
    flat = old_layout()
    before, after, ideas, idea_files = {}, {"open": 0, "done": 0, "ideas": 0}, {}, []
    for path in flat:
        rec = read_record(path)
        kind = "%s_%s" % ("idea" if rec.get("type") == "idea" else "problem", rec.get("status") or "none")
        before[kind] = before.get(kind, 0) + 1
        skill = os.path.basename(os.path.dirname(path))
        place = "open" if broken(rec) else placed(rec)
        after[place] += 1
        if place == "ideas":
            ideas.setdefault(skill, []).append(idea_of(rec))
            idea_files.append(path)
            continue
        target = os.path.join(log_dir(), skill, place, os.path.basename(path))
        free(target, path)
        if place == "open" and not broken(rec):
            write_record(rec)  # status open; a fixed record without the fixed_by that marked it
        move_file(path, target)
    for skill, lines in sorted(ideas.items()):
        add_ideas(skill, lines)
    for path in idea_files:
        os.remove(path)
    swept = sweep(a.package, records(), write=LOCK["write"])
    print_swept(swept)
    if LOCK["write"]:
        write_indexes()
    left = records()
    print("BEFORE RECORDS=%d %s" % (len(flat), " ".join("%s=%d" % kv for kv in sorted(before.items()))))
    print("MOVED OPEN=%d DONE=%d IDEAS=%d" % (after["open"], after["done"], after["ideas"]))
    print("STATE=MIGRATED RECORDS=%d OPEN=%d DONE=%d IDEAS=%d SWEPT=%d" % (
        len(flat), sum(1 for r in left if place_of(r) == "open"), sum(1 for r in left if place_of(r) == "done"),
        after["ideas"], len(swept)))
    return 0


def tree(root):
    """{relative path: ("f", bytes) | ("l", target) | ("d", None)} of everything under root, links not followed."""
    out = {}
    for here, dirs, files in os.walk(root):
        rel = os.path.relpath(here, root)
        for name in sorted(dirs) + sorted(files):
            p, r = os.path.join(here, name), os.path.normpath(os.path.join(rel, name))
            if os.path.islink(p):
                out[r] = ("l", os.readlink(p))
            elif os.path.isdir(p):
                out[r] = ("d", None)
            else:
                with open(p, "rb") as fh:
                    out[r] = ("f", fh.read())
    return out


def archive_tree(path, top):
    """tree() of what the archive holds under its folder top."""
    out = {}
    with tarfile.open(path, "r:gz") as t:
        for m in t.getmembers():
            if m.name == top:
                continue
            r = os.path.normpath(m.name[len(top) + 1:]) if m.name.startswith(top + "/") else None
            if r is None:
                out["../" + m.name] = ("?", None)
            elif m.issym():
                out[r] = ("l", m.linkname)
            elif m.isdir():
                out[r] = ("d", None)
            elif m.isfile():
                out[r] = ("f", t.extractfile(m).read())
            else:
                out[r] = ("?", None)
    return out


def hold_lock(path):
    """An exclusive lock on path, held until the process ends (a second log's lock, for move). The wait ends when
    the wait for the first lock ends: all locks of a command together wait at most LOCK_WAIT."""
    if not fcntl:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    end = LOCK.get("end") or time.time() + LOCK_WAIT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            LOCK.setdefault("more", []).append(fd)
            return
        except BlockingIOError:
            if time.time() > end:
                raise Usage("another command has held %s for %d s: run the command again" % (path, LOCK_WAIT))
            time.sleep(0.05)


def not_covered(old, new):
    """The files of the tree old that the tree new lacks or holds otherwise. INDEX.md files are left out (the script
    writes them from the records), and an ideas.md, worked.md or runs.md is covered when the new one starts with the old one's bytes."""
    out = []
    for r, k in sorted(old.items()):
        if k[0] == "d" or os.path.basename(r) == INDEX:
            continue
        n = new.get(r)
        if n == k or (os.path.basename(r) in (IDEAS, WORKED, RUNS) and n and n[0] == k[0] == "f" and n[1].startswith(k[1])):
            continue
        out.append(r)
    return out


def cmd_move(a):
    old, new = old_log_dir(), new_log_dir()
    if not os.path.isdir(old) or os.path.islink(old):
        print("STATE=NOTHING_TO_MOVE OLD=%s NEW=%s" % (old, new))
        return 0
    if os.environ.get("MOLAGENT_FEEDBACK_DIR"):
        raise Usage("$MOLAGENT_FEEDBACK_DIR is set (%s): every command reads the log there, so %s is not moved"
                    % (os.environ["MOLAGENT_FEEDBACK_DIR"], old))
    for path in sorted({lock_path(old), lock_path(new)} - {LOCK["path"]}):
        hold_lock(path)
    # the copy of a move cut short during the copy: no other move runs while both locks are held
    parent = os.path.dirname(new)
    for n in sorted(os.listdir(parent)) if os.path.isdir(parent) else []:
        stray = os.path.join(parent, n)
        if MOVE_TMP_RE.match(n) and os.path.isdir(stray) and not os.path.islink(stray):
            shutil.rmtree(stray)
            print("REMOVED %s: the copy of a move cut short" % stray)
    before = tree(old)
    copied = os.path.lexists(new)
    if copied and (not os.path.isdir(new) or os.path.islink(new)):
        raise Usage("%s is there and is not a folder: nothing moved or removed; %s stays as it is" % (new, old))
    if copied:
        # a move cut short: the new folder holds the log already, maybe with records added since
        missing = not_covered(before, tree(new))
        if missing:
            raise Usage("%s holds %d %s that %s lacks or holds otherwise: %s. Nothing was moved or removed; the commands "
                        "read the log in %s" % (old, len(missing), "file" if len(missing) == 1 else "files", new,
                                                  ", ".join(missing[:10]) + (" and %d more" % (len(missing) - 10) if len(missing) > 10 else ""), new))
    backups = os.path.join(agent_dir(), "molagent", "backups")
    os.makedirs(backups, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    archive = os.path.join(backups, "skill-feedback.%s.tar.gz" % stamp)
    n = 2
    while os.path.lexists(archive):
        archive = os.path.join(backups, "skill-feedback.%s-%d.tar.gz" % (stamp, n))
        n += 1
    tmp = "%s.%s.tmp" % (archive, secrets.token_hex(4))
    with tarfile.open(tmp, "w:gz") as t:
        t.add(old, arcname="skill-feedback")
    os.replace(tmp, archive)
    if archive_tree(archive, "skill-feedback") != before:
        raise Usage("the backup archive %s does not hold every file of %s as it is: nothing moved" % (archive, old))
    if not copied:
        os.makedirs(os.path.dirname(new), exist_ok=True)
        tmp = os.path.join(os.path.dirname(new), ".feedback.%s.tmp" % secrets.token_hex(4))
        shutil.copytree(old, tmp, symlinks=True)
        if tree(tmp) != before:
            shutil.rmtree(tmp, ignore_errors=True)
            raise Usage("the copy of %s differs from it: nothing moved; the backup is %s" % (old, archive))
        os.rename(tmp, new)
    if tree(old) != before or not_covered(before, tree(new)) or (not copied and tree(new) != before):
        raise Usage("%s and %s differ after the copy: %s stays; the backup is %s" % (old, new, old, archive))
    shutil.rmtree(old)
    files = sum(1 for k in before.values() if k[0] != "d")
    recs = sum(1 for r, k in before.items() if k[0] == "f" and os.path.basename(os.path.dirname(r)) in PLACES
               and is_record_file(os.path.basename(r)))
    print("CHECKED FILES=%d RECORDS=%d: the archive and %s hold each file of %s, same names and same bytes%s"
          % (files, recs, new, old, "; the move cut short before is finished" if copied else ""))
    print("STATE=MOVED FROM=%s TO=%s FILES=%d RECORDS=%d BACKUP=%s" % (old, new, files, recs, archive))
    return 0


def cmd_fixed(a):
    if not log_known(a.package, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, a.package))
    own = None
    if a.own:
        own = os.path.realpath(os.path.expanduser(a.own))
        if own not in {os.path.realpath(r) for r in own_roots()}:
            raise Usage("--own %s is no pack of yours (<agent folder>/molagent/packs/<field>/<pack>/ with pack.json), "
                        "no local version (<agent folder>/skills/<name>-local/ with SKILL.md) and no skill of yours "
                        "(<agent folder>/skills/<name>/ with SKILL.md)" % a.own)
    elif a.skill != RULES and not shipped(a.package, a.skill):
        raise Usage("%s is a skill of yours, not of the package: record its fix with --own <the folder that holds the "
                    "change>" % a.skill)
    ids = [i.strip() for i in (a.ids or "").split(",") if i.strip()]
    if not ids:
        raise Usage("--ids is required: log each problem the change fixes with add first")
    logged = {r.get("id") for r in records(a.skill)}
    unknown = [i for i in ids if i not in logged]
    if unknown:
        raise Usage("no logged problem of %s with id %s: log it with add first" % (a.skill, ", ".join(unknown)))
    change, error = checked("change", a.change), checked("error", a.error)
    path = os.path.join(own or a.package, FIXES)
    taken = {row["fix"] for row in fix_rows(a.package)}
    fid = None
    while not fid or fid in taken:
        fid = "F-%s-%s" % (today().replace("-", ""), secrets.token_hex(2))
    new_file = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8") as fh:
        if new_file:
            fh.write(FIXES_HEAD)
        # the user's own ids in their shared form, as an export writes them; the ids of imported records have it
        shared = [shared_id(i) if i.split("-")[1:2] == [user()] else i for i in ids]
        fh.write("| %s | %s | %s | %s | %s | %s |\n" % (fid, today(), a.skill, ", ".join(shared), cell(error), cell(change)))
    print("STATE=FIX_ADDED FIX=%s FILE=%s" % (fid, path))
    return 0


def cmd_worked(a):
    a.skill = log_name(a.skill)
    if not skill_exists(PKG, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, PKG))
    comment = checked("comment", a.comment)
    path = os.path.join(log_dir(), a.skill, WORKED)
    text = open(path, encoding="utf-8").read() if os.path.isfile(path) else "# %s: worked\n\n" % a.skill
    if text and not text.endswith("\n"):
        text += "\n"
    ver, copy = version(PKG), copy_of(a.skill)
    text += "- %s | %s | %s | %s\n" % (now(), ver, copy, cell(comment) or "-")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    replace_file(path, text)
    write_indexes()
    print("STATE=WORKED SKILL=%s VERSION=%s COPY=%s FILE=%s" % (a.skill, ver, copy, path))
    return 0


def cmd_run(a):
    a.skill = log_name(a.skill)
    if not skill_exists(PKG, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, PKG))
    if not SCRIPT_NAME.match(a.script or ""):
        raise Usage("--script takes the file name of the script only, no folder and no argument: %r" % a.script)
    if (a.exit is None) == (a.job is None):
        raise Usage("give one of --exit and --job")
    if a.exit is not None:
        if not 0 <= a.exit <= 255:
            raise Usage("--exit takes the exit code, 0 to 255: %d" % a.exit)
        how, ok = "exit %d" % a.exit, a.exit == 0
    else:
        if not JOB_STATE.match(a.job):
            raise Usage("--job takes the job's end state as the scheduler names it (COMPLETED, FAILED, ...): %r" % a.job)
        how, ok = "job %s" % a.job, a.job == "COMPLETED"
    folder = os.path.join(log_dir(), a.skill)
    path = os.path.join(folder, RUNS)
    ver, copy = version(PKG), copy_of(a.skill)
    line = "- %s | %s | %s | %s | %s | %s\n" % (now(), ver, copy, "ok" if ok else "failed", how, a.script)
    os.makedirs(folder, exist_ok=True)
    lock_held(path)
    # one line appended under the lock; a file without its last newline gets one first
    with open(path, "ab+") as fh:
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            text = "# %s: runs\n\n%s" % (a.skill, line)
        else:
            fh.seek(-1, os.SEEK_END)
            text = ("" if fh.read(1) == b"\n" else "\n") + line
        fh.write(text.encode("utf-8"))
    if not os.path.isfile(os.path.join(folder, INDEX)):
        write_indexes()
    print("STATE=RUN SKILL=%s RESULT=%s HOW=%s VERSION=%s COPY=%s FILE=%s" % (
        a.skill, "ok" if ok else "failed", how.replace(" ", "_"), ver, copy, path))
    return 0


def cmd_complete(a):
    rec = find(a.id, a.skill)
    if place_of(rec) != "open":
        raise Usage("%s is closed; seen opens it again" % rec["id"])
    given = {k: getattr(a, k) for k in ("type", "problem", "fix", "command", "error") if getattr(a, k) is not None}
    if not given:
        raise Usage("give at least one of --type, --problem, --fix, --command, --error")
    for k, v in given.items():
        rec[k] = v if k == "type" else checked(k, v)
    if not rec.get("problem") or not rec.get("fix"):
        raise Usage("--problem and --fix cannot be empty")
    write_record(rec)
    write_indexes()
    print("STATE=COMPLETED ID=%s FILE=%s" % (rec["id"], rec["_path"]))
    return 0


def cmd_history(a):
    cur = version(a.package)
    worked = [w for w in worked_records(a.skill) if w["ok"]]
    failed = failures(a.skill)
    runs = [r for r in run_records(a.skill) if r["valid"]]
    by = {}  # (skill, version): [worked, failed, runs ok, runs failed]
    for w in worked:
        by.setdefault((w["skill"], w["version"]), [0, 0, 0, 0])[0] += 1
    for r in failed:
        by.setdefault((r["skill"], r.get("version") or "unknown"), [0, 0, 0, 0])[1] += 1
    for r in runs:
        by.setdefault((r["skill"], r["version"]), [0, 0, 0, 0])[2 if r["result"] == "ok" else 3] += 1
    for w in worked:
        print("WORKED %s | %s | %s | %s | %s" % (w["skill"], w["time"], w["version"], w["copy"], w["comment"]))
    for (s, v), (nw, nf, ro, rf) in sorted(by.items()):
        print("HISTORY %s | %s | worked %d | failed %d | runs %d: ok %d, failed %d" % (s, v, nw, nf, ro + rf, ro, rf))
    regs = []
    for s in sorted({s for s, _ in by}):
        # worked on another version: a Yes or a run that ended ok; fails on this one: an open problem of this
        # version or at least 2 runs that failed, and neither a Yes nor an ok run on it
        older = [(w["time"], w["version"]) for w in worked if w["skill"] == s and w["version"] != cur] + \
                [(r["time"], r["version"]) for r in runs if r["skill"] == s and r["version"] != cur and r["result"] == "ok"]
        here = by.get((s, cur), [0, 0, 0, 0])
        fails = here[3] >= 2 or any(r["skill"] == s and place_of(r) == "open" and r.get("version") == cur for r in failed)
        if older and fails and not here[0] and not here[2]:
            regs.append((s, max(older)[1]))
    for s, w in regs:
        print("REGRESSION %s WORKED=%s FAILED=%s" % (s, w, cur))
    print("STATE=HISTORY SKILLS=%d WORKED=%d FAILED=%d REGRESSIONS=%d RUNS=%d RUNS_OK=%d RUNS_FAILED=%d" % (
        len({s for s, _ in by}), len(worked), len(failed), len(regs), len(runs),
        sum(1 for r in runs if r["result"] == "ok"), sum(1 for r in runs if r["result"] != "ok")))
    return 0


def main():
    global LOCK_WAIT
    ap = argparse.ArgumentParser(allow_abbrev=False, description="Each user's log of problems with skills.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("sweep", allow_abbrev=False, help="close the open problems the package has fixed")
    p.add_argument("skill", nargs="?")
    p.add_argument("--package", default=PKG, help="package whose FIXES.md is read")
    p.add_argument("--lock-wait", type=float, default=LOCK_WAIT, help="seconds to wait for the log's lock (default %d)" % LOCK_WAIT)
    p = sub.add_parser("add", allow_abbrev=False, help="log a new problem, or an idea")
    p.add_argument("skill", help="the skill, or rules: a miss of no skill's text")
    p.add_argument("--type", required=True, choices=TYPES + ["idea"])
    p.add_argument("--problem", required=True, help="one sentence: what went wrong, as observed; or the idea")
    p.add_argument("--fix", default="", help="one sentence: what to change in the skill (required for a problem)")
    p.add_argument("--found", default="use", choices=FOUND,
                   help="use: in real work (default); test: while testing a change before its release")
    p.add_argument("--command", default="", help="the exact command that failed")
    p.add_argument("--error", default="", help="the last error line, verbatim")
    p.add_argument("--text", default="", help="the line that led there, word for word, and its file")
    p.add_argument("--project", default="", help="project folder (default: current folder)")
    p.add_argument("--model", default="", help="AI model (default: $PI_MODEL)")
    p.add_argument("--answer-no", action="store_true",
                   help="the user's No to the question after a skill's work: the fix is ANSWER_FIX until complete")
    p = sub.add_parser("seen", allow_abbrev=False, help="the same problem happened again")
    p.add_argument("id")
    p.add_argument("--error", default="")
    p.add_argument("--skill", default="", help="the skill of the record, when two records have the id")
    p = sub.add_parser("summary", allow_abbrev=False, help="sweep, then the open problems, per skill")
    p.add_argument("skill", nargs="?")
    p.add_argument("--package", default=PKG, help="package whose FIXES.md is read")
    p = sub.add_parser("close", allow_abbrev=False, help="close a problem")
    p.add_argument("id")
    p.add_argument("--reason", required=True, choices=REASONS)
    p.add_argument("--proof", default="", help="one sentence: why it is no problem, the record it repeats, or (fixed) "
                   "the file and the new line")
    p.add_argument("--skill", default="", help="the skill of the record, when two records have the id")
    p.add_argument("--package", default=PKG, help="package whose checks and commits a proof may name")
    p = sub.add_parser("check", allow_abbrev=False, help="list stale or broken entries of the log")
    p.add_argument("skill", nargs="?", help="only this skill's folder")
    p.add_argument("--repair", action="store_true", help="add missing fields and rewrite INDEX.md")
    p.add_argument("--package", default=PKG, help="package whose skills and FIXES.md are read")
    p = sub.add_parser("export", allow_abbrev=False, help="write the open problems to one file for the developers")
    p.add_argument("skill", nargs="?")
    p.add_argument("--out", required=True)
    p.add_argument("--all", action="store_true", help="also the closed problems")
    p = sub.add_parser("import", allow_abbrev=False, help="add the problems of an export file to the log")
    p.add_argument("file")
    p = sub.add_parser("migrate", allow_abbrev=False, help="once: move the log's records to open/, done/ and ideas.md")
    p.add_argument("--package", default=PKG, help="package whose FIXES.md the sweep reads")
    p = sub.add_parser("fixed", allow_abbrev=False, help="developers: record a fix in the package's FIXES.md")
    p.add_argument("skill")
    p.add_argument("--change", required=True, help="one sentence: what changed")
    p.add_argument("--ids", default="", help="ids of the logged problems it fixes, comma-separated (required)")
    p.add_argument("--error", default="", help="error text the fix removes")
    p.add_argument("--package", default=PKG, help="package copy that holds the change")
    p.add_argument("--own", default="", help="a pack of yours or a local version (<name>-local): its FIXES.md gets the row")
    p = sub.add_parser("worked", allow_abbrev=False, help="the user's yes: the skill did what was needed")
    p.add_argument("skill")
    p.add_argument("--comment", default="", help="the user's comment, one line")
    p = sub.add_parser("run", allow_abbrev=False, help="molagent: one run of a skill's script, ok or failed")
    p.add_argument("skill")
    p.add_argument("--script", required=True, help="the script's file name, no folder")
    p.add_argument("--exit", type=int, help="the exit code of the call")
    p.add_argument("--job", help="the end state of the job the call submitted (COMPLETED, FAILED, ...)")
    p.add_argument("--lock-wait", type=float, default=LOCK_WAIT, help="seconds to wait for the log's lock (default %d)" % LOCK_WAIT)
    p = sub.add_parser("complete", allow_abbrev=False, help="set fields of an open problem")
    p.add_argument("id")
    p.add_argument("--type", choices=TYPES)
    for f in ("problem", "fix", "command", "error"):
        p.add_argument("--" + f)
    p.add_argument("--skill", default="", help="the skill of the record, when two records have the id")
    p = sub.add_parser("history", allow_abbrev=False, help="per skill and version: the times it worked and failed, the runs ok and failed")
    p.add_argument("skill", nargs="?")
    p.add_argument("--package", default=PKG, help="package whose version a REGRESSION line names")
    p = sub.add_parser("move", allow_abbrev=False, help="once: move the log from <agent folder>/skill-feedback to "
                       "<agent folder>/molagent/feedback, after a checked backup archive")
    p.add_argument("--lock-wait", type=float, default=LOCK_WAIT, help="seconds to wait for the locks of both log folders together (default %d)" % LOCK_WAIT)
    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return 2
    if getattr(a, "lock_wait", None) is not None:
        LOCK_WAIT = max(0.0, a.lock_wait)
    try:
        base = log_dir()
        if a.cmd not in ("migrate", "move"):
            flat = old_layout()
            if flat:
                print("STATE=OLD_LAYOUT COUNT=%d LOG=%s NEXT=python3 %s migrate" % (len(flat), base, os.path.abspath(__file__)))
                return 7
        reads = a.cmd in ("check", "export", "summary", "sweep", "fixed") and not getattr(a, "repair", False)
        folders = [base] + [os.path.join(base, s, p) for s in skill_folders() for p in ("",) + tuple(PLACES)]
        if a.cmd == "history":
            LOCK["write"] = False  # reads only, without the lock: the session start runs it
        elif a.cmd not in ("add", "import", "worked", "run") and not os.path.isdir(base):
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
        return {"sweep": cmd_sweep, "add": cmd_add, "seen": cmd_seen, "summary": cmd_summary, "close": cmd_close,
                "check": cmd_check, "export": cmd_export, "import": cmd_import, "migrate": cmd_migrate,
                "fixed": cmd_fixed, "move": cmd_move, "worked": cmd_worked, "run": cmd_run, "complete": cmd_complete,
                "history": cmd_history}[a.cmd](a)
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
