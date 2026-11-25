#!/usr/bin/env python3
"""skill_feedback.py -- each user's own log of problems with skills.

One file per problem: <log>/<skill>/<id>.md, fixed fields, one "key: value" per line.
<log> is $MOLAGENT_FEEDBACK_DIR, else ~/.pi/agent/skill-feedback.

  add <skill> --type T --problem P --fix F [--command C] [--error E] [--project D] [--model M]
  seen <id> [--error E]
  summary [<skill>] [--package DIR]   problems not closed; marks those the package has fixed
  close <id> --reason R
  export --out FILE [<skill>] [--all]
  import FILE
  fixed <skill> --change C [--ids ID,ID] [--error E] [--package DIR]   (developers)

Prints STATE=... lines. Exit 0 done, 2 usage error, 3 duplicate, 4 id not found.
Stdlib only.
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

FIELDS = ["id", "skill", "type", "status", "seen", "first", "last", "user", "model", "version",
          "project", "command", "error", "problem", "fix", "fixed_by", "closed"]
TYPES = ["bug", "wrong", "unclear", "missing", "workaround", "idea"]
REASONS = ["confirmed", "not-a-problem", "duplicate"]
ORDER = {"came-back": 0, "open": 1, "fixed": 2, "closed": 3}
PKG = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
FIX_HEADER = ["fix", "date", "problem ids", "error removed", "change"]
MAX_VALUE = 500


class Usage(Exception):
    pass


def log_dir():
    return os.path.expanduser(os.environ.get("MOLAGENT_FEEDBACK_DIR") or "~/.pi/agent/skill-feedback")


def today():
    return datetime.date.today().isoformat()


def one_line(text):
    return " ".join(str(text or "").split())[:MAX_VALUE]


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


def records(skill=None):
    base = log_dir()
    skills = [skill] if skill else (sorted(os.listdir(base)) if os.path.isdir(base) else [])
    out = []
    for s in skills:
        d = os.path.join(base, s)
        if os.path.isdir(d):
            out.extend(read_record(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".md"))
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
    return rec.get("last", "") > row["date"]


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


def cmd_add(a):
    if not skill_exists(PKG, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, PKG))
    if not one_line(a.problem) or not one_line(a.fix):
        raise Usage("--problem and --fix need one sentence each")
    err = one_line(a.error).lower()
    for rec in records(a.skill):
        if rec.get("status") == "closed":
            continue
        if (err and rec.get("error", "").lower() == err) or rec.get("problem", "").lower() == one_line(a.problem).lower():
            print("STATE=DUPLICATE ID=%s FILE=%s" % (rec["id"], rec["_path"]))
            return 3
    rid = None
    while not rid or os.path.exists(os.path.join(log_dir(), a.skill, rid + ".md")):
        rid = "%s-%s-%s" % (today().replace("-", ""), user(), secrets.token_hex(2))
    rec = {"id": rid, "skill": a.skill, "type": a.type, "status": "open", "seen": "1",
           "first": today(), "last": today(), "user": user(),
           "model": one_line(a.model or os.environ.get("PI_MODEL") or "unknown"),
           "version": version(PKG), "project": one_line(a.project or os.getcwd()),
           "command": one_line(a.command), "error": one_line(a.error),
           "problem": one_line(a.problem), "fix": one_line(a.fix)}
    path = os.path.join(log_dir(), a.skill, rid + ".md")
    write_record(rec, path)
    print("STATE=LOGGED ID=%s FILE=%s" % (rid, path))
    return 0


def cmd_seen(a):
    rec = find(a.id)
    rec["seen"] = str(int(rec.get("seen") or 0) + 1)
    rec["last"], rec["version"] = today(), version(PKG)
    if a.error:
        rec["error"] = one_line(a.error)
    came_back = rec.get("status") in ("fixed", "closed", "came-back")
    if came_back:
        rec["status"], rec["closed"] = "came-back", ""
    write_record(rec)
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
    print("STATE=SUMMARY SKILLS=%d CAME_BACK=%d OPEN=%d FIXED=%d CLOSED=%d" % (
        len(by_skill), count["came-back"], count["open"], count["fixed"], count["closed"]))
    return 0


def cmd_close(a):
    rec = find(a.id)
    rec["status"], rec["closed"] = "closed", "%s %s" % (a.reason, today())
    write_record(rec)
    print("STATE=CLOSED ID=%s" % rec["id"])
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
        if not re.match(r"^\d{8}-[a-z0-9]+-[0-9a-f]{4}$", rec.get("id", "")) or not re.match(r"^[a-z0-9-]+$", rec.get("skill", "")):
            raise Usage("not an export file of skill_feedback.py: %s" % a.file)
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
    print("STATE=IMPORTED NEW=%d UPDATED=%d" % (new, updated))
    return 0


def cmd_fixed(a):
    if not skill_exists(a.package, a.skill):
        raise Usage("no skill named %r in %s" % (a.skill, a.package))
    ids = [i.strip() for i in (a.ids or "").split(",") if i.strip()]
    if not ids and not one_line(a.error):
        raise Usage("give --ids or --error, or no logged problem can match the fix")
    path = os.path.join(a.package, "skills", a.skill, "fixes.md")
    fid = "F-%s-%s" % (today().replace("-", ""), secrets.token_hex(2))
    cell = lambda s: one_line(s).replace("|", "\\|")
    new_file = not os.path.isfile(path)
    with open(path, "a", encoding="utf-8") as fh:
        if new_file:
            fh.write("# Fixes: %s\n\n| %s |\n|%s\n" % (a.skill, " | ".join(FIX_HEADER), "---|" * len(FIX_HEADER)))
        fh.write("| %s | %s | %s | %s | %s |\n" % (fid, today(), ", ".join(ids), cell(a.error), cell(a.change)))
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
    p = sub.add_parser("export", help="write problems to one file for the developers")
    p.add_argument("skill", nargs="?")
    p.add_argument("--out", required=True)
    p.add_argument("--all", action="store_true", help="also fixed and closed problems")
    p = sub.add_parser("import", help="add the problems of an export file to the log")
    p.add_argument("file")
    p = sub.add_parser("fixed", help="developers: record a fix in the skill's fixes.md")
    p.add_argument("skill")
    p.add_argument("--change", required=True, help="one sentence: what changed")
    p.add_argument("--ids", default="", help="ids of the logged problems it fixes, comma-separated")
    p.add_argument("--error", default="", help="error text the fix removes")
    p.add_argument("--package", default=PKG, help="package copy that holds the change")
    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return 2
    try:
        return {"add": cmd_add, "seen": cmd_seen, "summary": cmd_summary, "close": cmd_close,
                "export": cmd_export, "import": cmd_import, "fixed": cmd_fixed}[a.cmd](a)
    except Usage as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
