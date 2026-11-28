#!/usr/bin/env python3
"""skill_feedback.py -- each user's own log of problems with skills.

One file per problem: <log>/<skill>/<id>.md, fixed fields, one "key: value" per line.
<log> is $MOLAGENT_FEEDBACK_DIR, else ~/.pi/agent/skill-feedback. After every change the
script rewrites <log>/<skill>/INDEX.md and <log>/INDEX.md from the records.

  add <skill> --type T --problem P --fix F [--found use|test] [--command C] [--error E] [--project D] [--model M]
  seen <id> [--error E]
  summary [<skill>] [--package DIR]   problems not closed; marks those the package has fixed
  close <id> --reason R [--proof P] [--package DIR]   verified (needs --proof; fixed problems only),
                                      not-a-problem, duplicate
  check [<skill>] [--repair] [--package DIR]   stale or broken entries, of one skill or all; --repair adds
                                      missing fields and rewrites INDEX.md
  export --out FILE [<skill>] [--all]
  import FILE
  fixed <skill> --change C --ids ID,ID [--error E] [--package DIR]   (developers)

Prints STATE=... lines. Exit 0 done, 2 usage error, 3 duplicate, 4 id not found,
6 check found stale entries. Stdlib only.
"""

import argparse
import datetime
import getpass
import json
import os
import re
import secrets
import subprocess
import sys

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
INDEX = "INDEX.md"
OPEN_DAYS = 30


class Usage(Exception):
    pass


def log_dir():
    return os.path.expanduser(os.environ.get("MOLAGENT_FEEDBACK_DIR") or "~/.pi/agent/skill-feedback")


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


def read_record(path):
    rec = {}
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            if ": " in ln:
                k, v = ln.rstrip("\n").split(": ", 1)
                rec[k] = v
            elif ln.rstrip("\n").endswith(":"):
                rec[ln.strip()[:-1]] = ""
    rec["_missing"] = [k for k in FIELDS if k not in rec]
    rec.setdefault("found", "use")
    rec["_path"] = path
    return rec


def write_record(rec, path=None):
    path = path or rec["_path"]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for k in FIELDS:
            fh.write("%s: %s\n" % (k, rec.get(k, "")))
    os.replace(tmp, path)
    rec["_path"] = path
    rec["_missing"] = []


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


def find(rid):
    for rec in records():
        if rec.get("id") == rid:
            return rec
    print("STATE=NOT_FOUND ID=%s" % rid)
    sys.exit(4)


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


def apply_fixes(pkg, recs):
    for rec in recs:
        if rec.get("status") not in ("open", "came-back"):
            continue
        for row in fixes(pkg, rec["skill"]):
            if row["fix"] == rec.get("fixed_by"):
                continue
            hit = rec["id"] in row["ids"] or (
                row["error"] and rec.get("error") and row["error"].lower() in rec["error"].lower())
            if hit and not seen_with_fix(pkg, rec["skill"], row, rec):
                rec["status"], rec["fixed_by"] = "fixed", row["fix"]
                write_record(rec)
                break


# ---------------- INDEX.md ----------------

def cell(text):
    return one_line(text).replace("|", "\\|")


def render_index(skill, recs):
    rs = sorted(recs, key=lambda r: (ORDER.get(r.get("status"), 9), r.get("first", ""), r["id"]))
    c = {s: sum(1 for r in rs if r.get("status") == s) for s in STATUSES}
    lines = ["# %s: problem log" % skill, "",
             "Written by skill_feedback.py from the records in this folder after every change.", "",
             "%d problems: came-back %d, open %d, fixed %d, closed %d." % (
                 len(rs), c["came-back"], c["open"], c["fixed"], c["closed"]), "",
             "| id | first | type | found | status | seen | fix | problem |", "|---|---|---|---|---|---|---|---|"]
    for r in rs:
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["id"], r.get("first", "")[:10], r.get("type", ""), r.get("found", "use"), r.get("status", ""),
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
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)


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
    for rec in records(a.skill):
        if rec.get("status") == "closed":
            continue
        if (err and rec.get("error", "").lower() == err) or rec.get("problem", "").lower() == problem.lower():
            print("STATE=DUPLICATE ID=%s FILE=%s" % (rec["id"], rec["_path"]))
            return 3
    rid = None
    while not rid or os.path.exists(os.path.join(log_dir(), a.skill, rid + ".md")):
        rid = "%s-%s-%s" % (today().replace("-", ""), user(), secrets.token_hex(2))
    t = now()
    rec = {"id": rid, "skill": a.skill, "type": a.type, "found": a.found, "status": "open", "seen": "1",
           "first": t, "last": t, "user": user(), "model": model, "version": version(PKG),
           "project": project, "command": command, "error": error, "problem": problem, "fix": fix}
    path = os.path.join(log_dir(), a.skill, rid + ".md")
    write_record(rec, path)
    write_indexes()
    print("STATE=LOGGED ID=%s FILE=%s" % (rid, path))
    return 0


def cmd_seen(a):
    rec = find(a.id)
    rec["seen"] = str(int(rec.get("seen") or 0) + 1)
    rec["last"], rec["version"] = now(), version(PKG)
    if a.error:
        rec["error"] = checked("error", a.error)
    came_back = rec.get("status") in ("fixed", "closed", "came-back")
    if came_back:
        rec["status"], rec["closed"], rec["proof"] = "came-back", "", ""
    write_record(rec)
    write_indexes()
    print("STATE=%s ID=%s SEEN=%s%s" % ("CAME_BACK" if came_back else "SEEN", rec["id"], rec["seen"],
                                         " FIXED_BY=%s" % rec.get("fixed_by") if came_back else ""))
    return 0


def cmd_summary(a):
    recs = records(a.skill)
    apply_fixes(a.package, recs)
    count = {s: 0 for s in ORDER}
    by_skill = {}
    for rec in recs:
        count[rec.get("status", "open")] = count.get(rec.get("status", "open"), 0) + 1
        by_skill.setdefault(rec["skill"], []).append(rec)
    for skill in sorted(by_skill):
        rs = by_skill[skill]
        c = {s: sum(1 for r in rs if r.get("status") == s) for s in ORDER}
        print("SKILL %s: came-back=%d open=%d fixed=%d closed=%d  FILES=%s" % (
            skill, c["came-back"], c["open"], c["fixed"], c["closed"], os.path.join(log_dir(), skill)))
        for r in sorted(rs, key=lambda r: (ORDER.get(r.get("status"), 9), -int(r.get("seen") or 0), r["id"])):
            if r.get("status") == "closed":
                continue
            print("  %s | %s | %s | seen %s | last %s | %s%s" % (
                r["id"], r.get("type"), r.get("status"), r.get("seen"), r.get("last"), r.get("problem"),
                " | fixed by %s" % r["fixed_by"] if r.get("status") == "fixed" else ""))
    write_indexes()
    print("STATE=SUMMARY SKILLS=%d CAME_BACK=%d OPEN=%d FIXED=%d CLOSED=%d" % (
        len(by_skill), count["came-back"], count["open"], count["fixed"], count["closed"]))
    return 0


def cmd_close(a):
    rec = find(a.id)
    apply_fixes(a.package, [rec])
    reason = "verified" if a.reason == "confirmed" else a.reason
    proof = checked("proof", a.proof)
    if reason == "verified":
        if rec.get("status") != "fixed":
            raise Usage("%s is %s: only a fixed problem can be closed as verified" % (rec["id"], rec.get("status")))
        if not proof:
            raise Usage("--reason verified needs --proof: one sentence on how the fix was checked")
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
                if f != INDEX and not is_record_file(f):
                    stale.append("STALE %s/%s: not a record" % (name, f))
        elif name != INDEX:
            stale.append("STALE %s: not a skill folder" % name)
    recs = records()
    apply_fixes(pkg, recs)
    if skill:
        recs = [r for r in recs if r.get("skill") == skill or os.path.basename(os.path.dirname(r["_path"])) == skill]
    today_d = datetime.date.today()
    open_text = {}
    for r in recs:
        rid, folder = r.get("id", "?"), os.path.basename(os.path.dirname(r["_path"]))
        if r["_missing"]:
            fixable.append("OLD %s: fields missing: %s" % (rid, ", ".join(r["_missing"])))
        if rid + ".md" != os.path.basename(r["_path"]) or r.get("skill") != folder:
            stale.append("STALE %s: file %s/%s holds skill %s" % (rid, folder, os.path.basename(r["_path"]), r.get("skill")))
        for field, allowed in (("type", TYPES), ("found", FOUND), ("status", STATUSES)):
            if r.get(field) not in allowed:
                stale.append("STALE %s: %s is %r" % (rid, field, r.get(field)))
        status = r.get("status")
        if status == "fixed":
            if r.get("fixed_by") not in {row["fix"] for row in fixes(pkg, r.get("skill", ""))}:
                stale.append("STALE %s: fixed by %s, which is not in %s" % (rid, r.get("fixed_by"), pkg))
            else:
                stale.append("STALE %s: fixed by %s, not verified: close it with --reason verified --proof"
                             % (rid, r.get("fixed_by")))
        if status == "closed" and r.get("closed", "").startswith("verified") and not r.get("proof"):
            stale.append("STALE %s: closed as verified without proof" % rid)
        if status in ("open", "came-back"):
            try:
                age = (today_d - datetime.date.fromisoformat(r.get("first", "")[:10])).days
            except ValueError:
                age = 0
                stale.append("STALE %s: first is %r" % (rid, r.get("first")))
            if age > OPEN_DAYS:
                stale.append("STALE %s: open for %d days: fix it or close it" % (rid, age))
            for key in (r.get("problem", "").lower(), r.get("error", "").lower()):
                if key and (r.get("skill"), key) in open_text:
                    stale.append("STALE %s: same problem as %s" % (rid, open_text[(r.get("skill"), key)]))
                elif key:
                    open_text[(r.get("skill"), key)] = rid
    for path, text in wanted_indexes().items():
        if skill and path != os.path.join(base, skill, INDEX):
            continue
        old = open(path, encoding="utf-8").read() if os.path.isfile(path) else None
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
            if r["_missing"]:
                write_record(r)
        write_indexes()
        for f in fixable:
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
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write("# Skill problems exported %s by %s, package %s\n" % (today(), user(), version(PKG)))
        for r in recs:
            fh.write("\n=== %s ===\n" % r["id"])
            for k in FIELDS:
                fh.write("%s: %s\n" % (k, r.get(k, "")))
    print("STATE=EXPORTED COUNT=%d FILE=%s" % (len(recs), os.path.abspath(a.out)))
    return 0


def cmd_import(a):
    new = updated = 0
    blocks = re.split(r"^=== \S+ ===$", open(a.file, encoding="utf-8").read(), flags=re.M)[1:]
    for b in blocks:
        rec = {}
        for ln in b.strip().split("\n"):
            if ": " in ln:
                k, v = ln.split(": ", 1)
                rec[k] = v
        if not ID_RE.match(rec.get("id", "")) or not re.match(r"^[a-z0-9-]+$", rec.get("skill", "")):
            raise Usage("not an export file of skill_feedback.py: %s" % a.file)
        rec.setdefault("found", "use")
        path = os.path.join(log_dir(), rec["skill"], rec["id"] + ".md")
        if os.path.exists(path):
            old = read_record(path)
            old["seen"] = str(max(int(old.get("seen") or 0), int(rec.get("seen") or 0)))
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
    logged = {r["id"] for r in records(a.skill)}
    unknown = [i for i in ids if i not in logged]
    if unknown:
        raise Usage("no logged problem of %s with id %s: log it with add first" % (a.skill, ", ".join(unknown)))
    change, error = checked("change", a.change), checked("error", a.error)
    path = os.path.join(a.package, "skills", a.skill, "fixes.md")
    fid = "F-%s-%s" % (today().replace("-", ""), secrets.token_hex(2))
    new_file = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8") as fh:
        if new_file:
            fh.write("# Fixes: %s\n\n| %s |\n|%s\n" % (a.skill, " | ".join(FIX_HEADER), "---|" * len(FIX_HEADER)))
        fh.write("| %s | %s | %s | %s | %s |\n" % (fid, today(), ", ".join(ids), cell(error), cell(change)))
    print("STATE=FIX_ADDED FIX=%s FILE=%s" % (fid, path))
    return 0


def main():
    ap = argparse.ArgumentParser(description="Each user's log of problems with skills.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("add", help="log a new problem")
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
    p = sub.add_parser("seen", help="the same problem happened again")
    p.add_argument("id")
    p.add_argument("--error", default="")
    p = sub.add_parser("summary", help="problems not closed, per skill")
    p.add_argument("skill", nargs="?")
    p.add_argument("--package", default=PKG, help="package whose fixes.md files are read")
    p = sub.add_parser("close", help="close a problem")
    p.add_argument("id")
    p.add_argument("--reason", required=True, choices=REASONS)
    p.add_argument("--proof", default="", help="one sentence: how the fix was checked, or why it is no problem")
    p.add_argument("--package", default=PKG, help="package whose fixes.md files are read")
    p = sub.add_parser("check", help="list stale or broken entries of the log")
    p.add_argument("skill", nargs="?", help="only this skill's folder")
    p.add_argument("--repair", action="store_true", help="add missing fields and rewrite INDEX.md")
    p.add_argument("--package", default=PKG, help="package whose skills and fixes.md files are read")
    p = sub.add_parser("export", help="write problems to one file for the developers")
    p.add_argument("skill", nargs="?")
    p.add_argument("--out", required=True)
    p.add_argument("--all", action="store_true", help="also fixed and closed problems")
    p = sub.add_parser("import", help="add the problems of an export file to the log")
    p.add_argument("file")
    p = sub.add_parser("fixed", help="developers: record a fix in the skill's fixes.md")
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
        return {"add": cmd_add, "seen": cmd_seen, "summary": cmd_summary, "close": cmd_close,
                "check": cmd_check, "export": cmd_export, "import": cmd_import, "fixed": cmd_fixed}[a.cmd](a)
    except Usage as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
