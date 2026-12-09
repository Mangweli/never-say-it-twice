#!/usr/bin/env python3
"""SessionStart hook (job 2): run the lifecycle check, tell Claude what changed."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nsit  # noqa: E402
import lifecycle  # noqa: E402

MAX_CHARS = 1500


def _root(data):
    return os.path.abspath(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or nsit.project_root())


def _q(e):
    return '%s "%s"' % (e[0], e[1])


def build(root):
    if not os.path.exists(os.path.join(root, nsit.ENTRIES)):
        return None
    res = lifecycle.check(root)
    problems = lifecycle.lint(root)
    entries = nsit.load_entries(root)
    active = [e for e in entries if e.get("status") == "active"]
    lines = ["never-say-it-twice: %d active rules (global ones are in CLAUDE.md, "
             "path ones in .claude/rules/)." % len(active)]
    if res["retired"]:
        lines.append("Retired since last session: " + "; ".join(
            "%s — %s" % (_q(r), r[2]) for r in res["retired"]) + ".")
    stale = [e for e in entries if e.get("status") == "stale"]
    if stale:
        lines.append("Stale, ask the user to confirm or forget (nsit.py forget <id> --reason ...): "
                     + "; ".join('%s "%s" — %s' % (e.get("id"), e.get("text"),
                                                       e.get("status_reason", "")) for e in stale) + ".")
    pm = [p for p in problems if p["type"] in ("duplicate", "contradiction")]
    if pm:
        lines.append("Possible duplicates or contradictions: " + "; ".join(
            "%s (%s)" % (" + ".join(str(i) for i in p["ids"]), p["type"]) for p in pm)
            + ". Run /nsit:tidy to clean up.")
    tasks = [e for e in active if (e.get("scope") or {}).get("tasks")]
    if tasks:
        lines.append("Task rules (shown when the task comes up): " + "; ".join(
            "%s (%s)" % (e.get("id"), ", ".join(e["scope"]["tasks"])) for e in tasks))
    text = "\n".join(lines)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS - 3] + "..."
    return text


def main():
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            return
        text = build(_root(data))
        if text:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                     "additionalContext": text}}))
    except SystemExit as exc:
        if exc.code not in (0, None):
            pass
    except BaseException:
        pass


if __name__ == "__main__":
    main()
    sys.exit(0)
