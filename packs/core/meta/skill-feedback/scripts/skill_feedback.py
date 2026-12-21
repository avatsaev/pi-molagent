#!/usr/bin/env python3
"""skill_feedback.py: the user's log of how each skill worked, in <agent folder>/molagent/skill-logs/<skill>/.

  problem <skill> --title T --what W --where X --done D [--change C]   one log file of a problem met in a skill's work
  fix <skill> --title T --what W --where X --done D --fixes F [F ...]  one log file of a fix, naming the logs it fixes
  answer <skill> yes|no [--comment C]                                  the user's answer whether the skill did what they needed

Each log file goes in <skill>/<YYYY-MM-DD>/<title>.md (-2, -3 added when the name exists) and gets one line in
<skill>/summary.md: date and time | kind | text | file. Nothing is read to write a log; old lines are never changed.
<skill> is `rules` for a problem with a rule file or one no text covers; any other name must be a skill of
$MOLAGENT_SKILLS when that is set.
Prints STATE=LOGGED, then FILE= (a log file) and SUMMARY=. Exit 0 logged, 2 usage error. Stdlib only.
"""
import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PARTS = (("what", "What happened"), ("where", "Where"), ("done", "What was done"))


def fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


def agent_dir():
    return Path(os.path.expanduser(os.environ.get("PI_CODING_AGENT_DIR") or "~/.pi/agent"))


def one_line(text, limit):
    t = " ".join(str(text).split()).replace("|", "/")
    return t if len(t) <= limit else t[: limit - 3] + "..."


def version(skill):
    """own: the user's skill or own copy in <agent folder>/skills; else the package's version."""
    if skill != "rules" and (agent_dir() / "skills" / skill / "SKILL.md").is_file():
        return "own"
    root = os.environ.get("MOLAGENT_PKG_ROOT") or str(Path(__file__).resolve().parents[5])
    try:
        return "package " + json.loads((Path(root) / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "package unknown"


def add_line(folder, now, kind, text, file):
    folder.mkdir(parents=True, exist_ok=True)
    summary = folder / "summary.md"
    with open(summary, "a", encoding="utf-8") as fh:
        fh.write(f"{now} | {kind} | {one_line(text, 200) or '-'} | {file or '-'}\n")
    return summary


def new_file(day, title):
    """A new file in day named from the title, -2, -3 added while the name exists (created at once: no two writers share it)."""
    day.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-") or "log"
    for n in range(1, 1000):
        path = day / (f"{stem}.md" if n == 1 else f"{stem}-{n}.md")
        try:
            return path, os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            continue
    fail(f"1000 logs named {stem} in {day}")


def write_log(a, kind):
    folder = agent_dir() / "molagent" / "skill-logs" / a.skill
    missing = [f"--{k}" for k, _ in PARTS if not (getattr(a, k) or "").strip()]
    if not a.title.strip():
        missing.insert(0, "--title")
    if missing:
        fail(f"a log needs {', '.join(missing)}: write each part, then run the command again")
    fixes = []
    if kind == "fix":
        for f in a.fixes:
            rel = Path(f)
            if rel.is_absolute():
                try:
                    rel = rel.relative_to(folder)
                except ValueError:
                    pass
            if rel.is_absolute() or ".." in rel.parts or len(rel.parts) != 2 or not (folder / rel).is_file():
                fail(f"--fixes {f}: no log file {rel} in {folder}; name each log as summary.md does (<date>/<file>.md)")
            fixes.append(str(rel))
    stamp = datetime.datetime.now()
    now = stamp.strftime("%Y-%m-%d %H:%M")
    title = one_line(a.title, 100)
    path, fd = new_file(folder / stamp.strftime("%Y-%m-%d"), title)
    text = [f"# {title}", "", f"- date: {now}", f"- skill: {a.skill}", f"- kind: {kind}",
            f"- version: {version(a.skill)}", f"- model: {os.environ.get('PI_MODEL') or 'unknown'}", ""]
    for key, head in PARTS:
        text += [f"## {head}", "", getattr(a, key).strip(), ""]
    if kind == "fix":
        text += ["## Fixes", "", *[f"- {f}" for f in fixes], ""]
    elif (a.change or "").strip():
        text += ["## What should change", "", a.change.strip(), ""]
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(text))
    rel = path.relative_to(folder)
    summary = add_line(folder, now, kind, title, rel)
    print(f"STATE=LOGGED\nFILE={path}\nSUMMARY={summary}")


def answer(a):
    folder = agent_dir() / "molagent" / "skill-logs" / a.skill
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    summary = add_line(folder, now, "worked" if a.answer == "yes" else "did not work", a.comment or "", None)
    print(f"STATE=LOGGED\nSUMMARY={summary}")


def main():
    ap = argparse.ArgumentParser(description="The user's log of how each skill worked.", allow_abbrev=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("problem", "fix"):
        p = sub.add_parser(cmd, allow_abbrev=False)
        p.add_argument("skill")
        p.add_argument("--title", required=True)
        p.add_argument("--what", required=True)
        p.add_argument("--where", required=True)
        p.add_argument("--done", required=True)
        if cmd == "problem":
            p.add_argument("--change")
        else:
            p.add_argument("--fixes", nargs="+", required=True)
    p = sub.add_parser("answer", allow_abbrev=False)
    p.add_argument("skill")
    p.add_argument("answer", choices=("yes", "no"))
    p.add_argument("--comment")
    a = ap.parse_args()
    if not NAME.match(a.skill):
        fail(f"{a.skill}: a skill name is lowercase letters, digits and hyphens, or rules")
    view = os.environ.get("MOLAGENT_SKILLS")
    if view and a.skill != "rules" and not (Path(view) / a.skill / "SKILL.md").is_file():
        fail(f"{a.skill}: no skill of that name in $MOLAGENT_SKILLS ({view}); log under the skill's name, or under rules")
    if a.cmd == "answer":
        answer(a)
    else:
        write_log(a, a.cmd)


if __name__ == "__main__":
    main()
