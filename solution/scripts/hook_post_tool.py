#!/usr/bin/env python3
"""PostToolUse / PostToolUseFailure hook (job 4): failed commands become lessons.

Failures go to .claude/memory/pending_failures.json (through nsit.persist, so
the secret filter runs). When a later command in the same session with the same
core program succeeds, Claude is asked to save a lesson.
"""
import datetime
import json
import os
import re
import shlex
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nsit  # noqa: E402
import secrets_filter  # noqa: E402

PLUGIN_ROOT = os.path.dirname(HERE)
PENDING = os.path.join(".claude", "memory", "pending_failures.json")
MAX_ITEMS = 20
MAX_AGE = 24 * 3600
WRAPPERS = [["uv", "run"], ["poetry", "run"], ["pipenv", "run"], ["pdm", "run"], ["hatch", "run"],
            ["npx"], ["bunx"], ["pnpm", "exec"], ["yarn"], ["python", "-m"], ["python3", "-m"]]
PREFIXES = (".venv/bin/", "venv/bin/", "./")
EXIT_KEYS = ("exit_code", "exitCode", "returncode", "return_code")


def _root(data):
    return os.path.abspath(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or nsit.project_root())


def _words(command):
    try:
        return shlex.split(command)
    except ValueError:
        return command.split()


SUBCOMMAND_TOOLS = ("git", "npm", "yarn", "pnpm", "cargo", "go", "make", "docker", "kubectl",
                    "uv", "poetry")


def parse(command):
    """Return (core, subcommand, prefix) of a command.

    prefix is how the program is invoked (wrappers and the program itself, without its
    arguments), e.g. 'uv run pytest' for `uv run pytest -q`.
    """
    w = _words(command)
    while w and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", w[0]):
        w = w[1:]
    prefix = []
    changed = True
    while w and changed:
        changed = False
        for pre in WRAPPERS:
            if w[:len(pre)] == pre and len(w) > len(pre):
                prefix += pre
                w = w[len(pre):]
                changed = True
                break
        if w:
            for p in PREFIXES:
                if w[0].startswith(p) and len(w[0]) > len(p):
                    prefix.append(p)
                    w[0] = w[0][len(p):]
                    changed = True
    if not w:
        return "", "", ""
    if w[0] in ("python", "python3") and len(w) > 1 and not w[1].startswith("-"):
        return os.path.basename(w[1]), "", " ".join(prefix + w[:2])
    sub = ""
    if w[0] in SUBCOMMAND_TOOLS and len(w) > 1 and not w[1].startswith("-"):
        sub = w[1]
    return w[0], sub, " ".join(prefix + w[:1])


def core(command):
    return parse(command)[0]


def _is_failure(event, response):
    if event == "PostToolUseFailure":
        return True, None
    if isinstance(response, dict):
        for k in EXIT_KEYS:
            v = response.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0:
                return True, int(v)
        if response.get("is_error") is True or response.get("isError") is True:
            return True, None
    return False, None


def _error_info(text):
    """(exit_code or None, first useful line <= 200 chars) from the full, already masked text."""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    code = None
    if lines:
        m = re.match(r"Exit code (\d+)", lines[0], re.IGNORECASE)
        if m:
            code = int(m.group(1))
            lines = lines[1:]
    return code, (lines[0][:200] if lines else "")


def _utc(ts):
    return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def _load(root):
    path = os.path.join(root, PENDING)
    try:
        with open(path, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
        items = [i for i in items if isinstance(i, dict)]
    except Exception:
        return []
    now = datetime.datetime.now(datetime.timezone.utc)
    keep = []
    for i in items:
        try:
            if (now - _utc(i["at"])).total_seconds() <= MAX_AGE:
                keep.append(i)
        except Exception:
            pass
    return keep


def _save(root, items, before):
    items = items[-MAX_ITEMS:]
    if items != before:
        nsit.persist(os.path.join(root, PENDING), {"items": items})


def _touches_secret_path(command):
    return any(secrets_filter.is_secret_path(t) for t in _words(command))


def handle(root, data):
    if data.get("tool_name") != "Bash":
        return None
    tin = data.get("tool_input")
    command = tin.get("command") if isinstance(tin, dict) else None
    if not isinstance(command, str) or not command.strip():
        return None
    event = data.get("hook_event_name")
    response = data.get("tool_response")
    sid = str(data.get("session_id") or "")
    failed, code = _is_failure(event, response)
    raw_pending = os.path.join(root, PENDING)
    if not failed and not os.path.exists(raw_pending):
        return None
    items = _load(root)
    before = list(items)
    c, sub, prefix = parse(command)
    cmd_m = secrets_filter.mask(command)[0][:300]  # mask the whole command, then cut
    if failed:
        text = data.get("error")
        if not text and isinstance(response, dict):
            text = response.get("stderr") or response.get("error") or response.get("stdout")
        tcode, err = _error_info(secrets_filter.mask(str(text or ""))[0])
        if code is None:
            code = tcode
        if _touches_secret_path(command):
            err = "[not recorded]"
        items.append({"session_id": sid, "command": cmd_m, "core": c, "sub": sub, "prefix": prefix,
                      "exit_code": code, "error": err, "at": nsit.now_utc()})
        _save(root, items, before)
        same = [i for i in items if i.get("session_id") == sid and i.get("command") == cmd_m]
        if len(same) >= 2:
            return ("This command failed twice: `%s` (%s). If the project needs a different "
                    "command, save a lesson (see below)." % (cmd_m, err))
        return None
    if not c or c == "git":
        return None
    match = None
    for i in reversed(items):
        if (i.get("session_id") == sid and i.get("core") == c and i.get("sub", "") == sub
                and i.get("prefix") != prefix and i.get("command") != cmd_m):
            match = i
            break
    if match is None:
        return None
    items.remove(match)
    _save(root, items, before)
    failed_cmd = match.get("command", "")
    w = _words(failed_cmd)
    while w and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", w[0]):
        w = w[1:]
    n = 1
    for pre in WRAPPERS:
        if w[:len(pre)] == pre and len(w) > len(pre):
            n = len(pre) + 1
            break
    pattern = "^" + " ".join(re.escape(x) for x in w[:n])
    err = match.get("error", "")
    return (
        "never-say-it-twice: `%(f)s` failed earlier (%(e)s) and `%(ok)s` worked. Save this as a "
        "lesson so the next session uses the working command:\n"
        'python3 "%(root)s/scripts/nsit.py" save --kind lesson '
        '--text "In this project run %(core)s as \\`%(ok)s\\`, not \\`%(f)s\\`" '
        '--why "%(f)s fails: %(e)s" --who claude '
        '--source "failed command in session %(sid)s, %(ts)s" --global '
        "--block-tool Bash --block-pattern '%(pat)s'" % {
            "f": failed_cmd, "ok": cmd_m, "e": err, "root": PLUGIN_ROOT, "core": c,
            "sid": sid, "ts": match.get("at", ""), "pat": pattern})


def main():
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            return
        text = handle(_root(data), data)
        if text:
            event = data.get("hook_event_name") or "PostToolUse"
            print(json.dumps({"hookSpecificOutput": {"hookEventName": event,
                                                     "additionalContext": text}}))
    except BaseException:
        pass


if __name__ == "__main__":
    main()
    sys.exit(0)
