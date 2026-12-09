#!/usr/bin/env python3
"""UserPromptSubmit hook (jobs 1, 3, 4): capture hint and task-scoped rules."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nsit  # noqa: E402

PLUGIN_ROOT = os.path.dirname(HERE)

KEYWORDS = [
    "from now on", "always", "never", "don't", "do not", "dont", "until", "because",
    "we agreed", "agreed", "decided", "remember", "stop", "instead of", "that's wrong",
    "thats wrong", "no,", "actually", "wrong", "should not", "shouldn't", "must",
    "vanaf nu", "altijd", "nooit", "niet meer", "totdat", "tot", "omdat", "afgesproken",
    "besloten", "onthoud", "in plaats van", "dat klopt niet", "fout",
]
_KW = re.compile("|".join(
    (r"(?<![\w'])" + re.escape(k) + (r"" if k.endswith(",") else r"(?![\w'])")) for k in KEYWORDS),
    re.IGNORECASE)

HINT = (
    'never-say-it-twice: this message may contain a decision, rule or correction. '
    'If it does, save it before continuing:\n'
    'python3 "%(root)s/scripts/nsit.py" save --kind <decision|rule|lesson|guard> '
    '--text "<the rule, imperative, one line>" '
    '--why "<the reason the user gave; if none, ask once>" --who user '
    '--source \'user message, session %(sid)s: "<exact quote>"\' '
    '--path <narrowest path or glob, repeatable> | --task <keyword> | --global '
    '[--ends-type date|branch_merged|file_gone|symbol_gone --ends-value <v>] '
    '[--anchor <file or name>] '
    '[--block-tool <Bash|Edit|Write|...regex> --block-pattern <regex on the command or glob on the file path>] '
    '[--replaces <id> when it corrects an earlier rule].\n'
    'Use the narrowest scope that fits; --global only when the user clearly meant everywhere. '
    'Use kind guard + --block-tool Bash --block-pattern for "never run X" commands; for "don\'t touch file X" add '
    '--block-tool "Edit|Write|MultiEdit" --block-pattern <the path>. '
    'Never put secret values (keys, tokens, passwords, .env contents) in any field. '
    'If it is not a decision or correction, ignore this note.')


def _root(data):
    return os.path.abspath(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or nsit.project_root())


def task_rules(root, prompt):
    try:
        entries = nsit.load_entries(root)
    except nsit.StoreError:
        return ""
    hits = []
    for e in entries:
        if e.get("status") != "active":
            continue
        tasks = (e.get("scope") or {}).get("tasks") or []
        if any(re.search(r"(?<!\w)" + re.escape(str(t)) + r"(?!\w)", prompt, re.IGNORECASE)
               for t in tasks if t):
            hits.append(e)
    if not hits:
        return ""
    for e in hits:
        e["used"] = int(e.get("used") or 0) + 1
    try:
        nsit.save_entries(root, entries)
    except Exception:
        pass
    return "Rules for this task:\n" + "\n".join(
        "- [%s] %s Why: %s" % (e.get("id"), e.get("text"), e.get("why")) for e in hits)


def main():
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            return
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            return
        root = _root(data)
        parts = []
        if _KW.search(prompt):
            parts.append(HINT % {"root": PLUGIN_ROOT, "sid": data.get("session_id") or "<id>"})
        rules = task_rules(root, prompt)
        if rules:
            parts.append(rules)
        if parts:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                     "additionalContext": "\n\n".join(parts)}}))
    except BaseException:
        pass


if __name__ == "__main__":
    main()
    sys.exit(0)
