#!/usr/bin/env python3
"""chat_facts.py -- the facts of a pi chat for the brief of a skill made from it.

Usage:
  chat_facts.py [--file SESSION_JSONL] [--max-chars N]

Reads pi's session file (default $PI_SESSION_FILE) line by line and follows the current branch: from the last
entry of the file back to its root through parentId, the entries before a compaction too. Prints, in the chat's
order, one line each:
  USER <n>: <the user's message, on one line, at most 300 characters>
  RAN <ok|failed>: <a bash command, at most 200 characters>
  TYPED: "<question>" -> <the answer the user typed to a question>
A TYPED line comes from a result of ask_user_question whose details mark an answer `custom`, or whose text says
the answer was typed. Over --max-chars (default 12000) every USER and TYPED line stays; of the RAN lines the failed
ones stay first, then the latest; one line CUT RAN=<n> counts those left out.
The last line: STATE=FACTS USER=<n> RAN=<n> FAILED=<n> TYPED=<n> FILE=<path>; the counts are the branch's.
No session file: STATE=NO_SESSION, exit 3. A file it cannot read: ERROR:, exit 2. Stdlib only.
"""

import argparse
import json
import os
import re
import sys

USER_MAX = 300
RAN_MAX = 200
TYPED_MAX = 300
ASK = "ask_user_question"
TYPED_TEXT = re.compile(r"\(typed\):\s*(.*)", re.S)


def one_line(text, limit):
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[:limit - 3] + "..."


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        if not parts and any(isinstance(b, dict) and b.get("type") == "image" for b in content):
            return "[image]"
        return " ".join(parts)
    return ""


def facts_of(msg, calls):
    """The fact lines of one message, as (kind, text); calls maps a tool call id to its arguments."""
    role = msg.get("role")
    if role == "user":
        return [("USER", one_line(text_of(msg.get("content")), USER_MAX))]
    if role == "assistant":
        for b in msg.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "toolCall" and b.get("name") in ("bash", ASK):
                args = b.get("arguments") if isinstance(b.get("arguments"), dict) else {}
                calls[b.get("id")] = (b.get("name"), args)
        return []
    if role == "bashExecution":
        ok = msg.get("exitCode") == 0 and not msg.get("cancelled")
        return [("RAN", "RAN %s: %s" % ("ok" if ok else "failed", one_line(msg.get("command", ""), RAN_MAX)))]
    if role != "toolResult":
        return []
    name, args = calls.pop(msg.get("toolCallId"), (msg.get("toolName"), {}))
    name = msg.get("toolName") or name
    if name == "bash":
        state = "failed" if msg.get("isError") else "ok"
        return [("RAN", "RAN %s: %s" % (state, one_line(args.get("command", ""), RAN_MAX)))]
    if name != ASK:
        return []
    out = []
    details = msg.get("details") if isinstance(msg.get("details"), dict) else {}
    for a in details.get("answers") or []:
        if isinstance(a, dict) and a.get("kind") == "custom":
            out.append(("TYPED", 'TYPED: "%s" -> %s' % (one_line(a.get("question", ""), TYPED_MAX),
                                                        one_line(a.get("answer", ""), TYPED_MAX))))
    if not out:
        m = TYPED_TEXT.search(text_of(msg.get("content")))
        if m:
            out.append(("TYPED", 'TYPED: "%s" -> %s' % (one_line(args.get("question", ""), TYPED_MAX),
                                                        one_line(m.group(1), TYPED_MAX))))
    return out


def read_branch(path):
    """The fact lines of the current branch, in the chat's order."""
    parent, facts, calls = {}, {}, {}
    last, prev = None, None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict) or e.get("type") == "session":
                continue
            eid = e.get("id") or "#%d" % n
            parent[eid] = e.get("parentId") if "id" in e else prev
            prev = last = eid
            if e.get("type") == "message" and isinstance(e.get("message"), dict):
                f = facts_of(e["message"], calls)
                if f:
                    facts[eid] = f
    branch, cur, seen = [], last, set()
    while cur is not None and cur in parent and cur not in seen:
        seen.add(cur)
        branch.append(cur)
        cur = parent[cur]
    out, users = [], 0
    for eid in reversed(branch):
        for kind, text in facts.get(eid, []):
            if kind == "USER":
                users += 1
                text = "USER %d: %s" % (users, text)
            out.append((kind, text))
    return out


def cut(lines, max_chars):
    """Keep every USER and TYPED line, then the failed RAN lines, then the latest; the indexes kept."""
    used = sum(len(t) + 1 for k, t in lines if k != "RAN")
    ran = [i for i, (k, _) in enumerate(lines) if k == "RAN"]
    if used + sum(len(lines[i][1]) + 1 for i in ran) <= max_chars:
        return set(range(len(lines)))
    used += len("CUT RAN=%d" % len(ran)) + 1
    order = [i for i in reversed(ran) if lines[i][1].startswith("RAN failed")] + \
            [i for i in reversed(ran) if lines[i][1].startswith("RAN ok")]
    keep = {i for i, (k, _) in enumerate(lines) if k != "RAN"}
    for i in order:
        if used + len(lines[i][1]) + 1 > max_chars:
            break
        used += len(lines[i][1]) + 1
        keep.add(i)
    return keep


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False, description="The facts of a pi chat: the user's messages, the bash commands run, "
                                             "the answers the user typed.")
    ap.add_argument("--file", default=os.environ.get("PI_SESSION_FILE", ""),
                    help="pi's session file (default $PI_SESSION_FILE)")
    ap.add_argument("--max-chars", type=int, default=12000, help="the size limit of the fact lines (default 12000)")
    a = ap.parse_args()
    if a.max_chars < 1:
        ap.error("--max-chars must be at least 1")
    if not a.file or not os.path.isfile(a.file):
        print("STATE=NO_SESSION FILE=%s" % (a.file or "-"))
        sys.exit(3)
    path = os.path.abspath(a.file)
    try:
        lines = read_branch(path)
    except OSError as e:
        print("ERROR: cannot read %s: %s" % (path, e.strerror or e))
        sys.exit(2)
    keep = cut(lines, a.max_chars)
    for i, (_, text) in enumerate(lines):
        if i in keep:
            print(text)
    ran = [t for k, t in lines if k == "RAN"]
    left = sum(1 for i, (k, _) in enumerate(lines) if k == "RAN" and i not in keep)
    if left:
        print("CUT RAN=%d" % left)
    print("STATE=FACTS USER=%d RAN=%d FAILED=%d TYPED=%d FILE=%s" % (
        sum(1 for k, _ in lines if k == "USER"), len(ran), sum(1 for t in ran if t.startswith("RAN failed")),
        sum(1 for k, _ in lines if k == "TYPED"), path))


if __name__ == "__main__":
    main()
