#!/usr/bin/env python3
"""PreToolUse hook (jobs 3, 6): path context, first-hit reminder, later denial."""
import fnmatch
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nsit  # noqa: E402

FILE_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")


def _root(data):
    return os.path.abspath(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or nsit.project_root())


def _rel(root, path, cwd=None):
    """Path relative to root (posix), or None when it lies outside root."""
    path = str(path).replace("\\", "/")
    if not os.path.isabs(path):
        path = os.path.join(cwd if cwd and os.path.isabs(cwd) else root, path)
    real_root = os.path.realpath(root)
    r = os.path.relpath(os.path.realpath(path), real_root).replace(os.sep, "/")
    if r == ".." or r.startswith("../") or r == ".":
        return None
    return r


def _glob_match(rel, pat):
    pat = str(pat)
    if pat == rel or fnmatch.fnmatch(rel, pat):
        return True
    return pat.endswith("/**") and rel.startswith(pat[:-2])


def _tool_matches(spec, tool):
    try:
        return re.fullmatch(spec, tool) is not None
    except re.error:
        return tool in spec.split("|")


HEREDOC = re.compile(r"<<-?[ \t]*(?:'([^'\n]+)'|\"([^\"\n]+)\"|([A-Za-z0-9_]+))")


def split_shell(command, pipe_stages=False):
    """Split a shell line into segments at unquoted &&, ||, ; and newlines.

    pipe_stages=True: every pipe stage is its own segment.
    pipe_stages=False: an unquoted pipe drops the rest of its segment.
    Heredoc bodies (up to the line that is just the delimiter) are skipped.
    """
    segs, cur, quote, skip, i, n = [], [], None, False, 0, len(command)
    heredocs = []

    def flush():
        seg = "".join(cur).strip()
        if seg:
            segs.append(seg)
        del cur[:]

    while i < n:
        ch = command[i]
        if quote:
            if not skip:
                cur.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                i += 1
                if not skip:
                    cur.append(command[i])
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            if not skip:
                cur.append(ch)
        elif ch == "\\" and i + 1 < n:
            if not skip:
                cur.append(command[i:i + 2])
            i += 1
        elif command.startswith("<<<", i):
            if not skip:
                cur.append("<<<")
            i += 2
        elif command.startswith("<<", i):
            m = HEREDOC.match(command, i)
            if m:
                heredocs.append(m.group(1) or m.group(2) or m.group(3))
                if not skip:
                    cur.append(m.group(0))
                i = m.end() - 1
            elif not skip:
                cur.append("<<")
                i += 1
        elif command.startswith("&&", i) or command.startswith("||", i):
            flush()
            skip = False
            i += 1
        elif ch in ";\n":
            flush()
            skip = False
            if ch == "\n" and heredocs:
                j = i + 1
                for word in heredocs:
                    while j < n:
                        eol = command.find("\n", j)
                        line = command[j:eol if eol >= 0 else n]
                        j = eol + 1 if eol >= 0 else n
                        if line.strip() == word:
                            break
                heredocs = []
                i = j - 1
        elif ch == "|":
            if pipe_stages:
                flush()
            else:
                skip = True
        elif not skip:
            cur.append(ch)
        i += 1
    flush()
    return segs


_WRAP_WORDS = ("sudo", "env", "command", "exec", "time", "nohup")


def strip_prefixes(seg):
    """Drop leading VAR=value words, sudo/env/command/exec/time/nohup, '(' and '{ '."""
    seg = seg.strip()
    while True:
        if seg.startswith("("):
            seg = seg[1:].lstrip()
        elif seg.startswith("{ "):
            seg = seg[2:].lstrip()
        else:
            parts = seg.split(None, 1)
            if len(parts) == 2 and (re.match(r"[A-Za-z_][A-Za-z0-9_]*=\S*$", parts[0])
                                    or parts[0] in _WRAP_WORDS):
                seg = parts[1].lstrip()
            else:
                return seg


def _segments(command):
    out = []
    for sg in split_shell(command, pipe_stages=True):
        out.append(sg)
        stripped = strip_prefixes(sg)
        if stripped != sg:
            out.append(stripped)
    return out


def _pattern_matches(pat, tool, command, rel):
    if tool == "Bash":
        try:
            rx = re.compile(pat)
        except re.error:
            return pat in command
        return rx.search(command) is not None or any(rx.search(sg) for sg in _segments(command))
    return rel is not None and (fnmatch.fnmatch(rel, pat) or pat == rel
                                or (pat.endswith("/**") and rel.startswith(pat[:-2])))


def decide(root, data):
    tool = data.get("tool_name")
    tin = data.get("tool_input")
    if not isinstance(tool, str) or not isinstance(tin, dict):
        return None
    rel, command = None, ""
    if tool in FILE_TOOLS:
        fp = tin.get("file_path") or tin.get("notebook_path")
        if not isinstance(fp, str) or not fp:
            return None
        rel = _rel(root, fp, data.get("cwd"))
        if rel is None:
            return None
    elif tool == "Bash":
        command = tin.get("command")
        if not isinstance(command, str) or not command:
            return None
    else:
        return None
    if not os.path.exists(os.path.join(root, nsit.ENTRIES)):
        return None
    entries = nsit.load_entries(root)
    lines, denies, events = [], [], []
    changed = False
    for e in entries:
        if e.get("status") != "active":
            continue
        scope = e.get("scope") or {}
        if rel is not None and any(_glob_match(rel, p) for p in (scope.get("paths") or [])):
            lines.append("[%s] %s Why: %s (source: %s)" % (e.get("id"), e.get("text"),
                                                           e.get("why"), e.get("source")))
            e["used"] = int(e.get("used") or 0) + 1
            changed = True
        block = e.get("block")
        if not (isinstance(block, dict) and block.get("tool") and block.get("pattern")):
            continue
        if not _tool_matches(str(block["tool"]), tool):
            continue
        if not _pattern_matches(str(block["pattern"]), tool, command, rel):
            continue
        if tool == "Bash" and "nsit.py" in command:
            continue  # saving or forgetting a rule must not be blocked by that rule
        kind = e.get("kind")
        breaches = int(e.get("breaches") or 0)
        if kind == "lesson":
            lines.append("Lesson [%s]: %s Why: %s" % (e.get("id"), e.get("text"), e.get("why")))
            events.append({"type": "breach", "id": e.get("id"), "tool": tool, "decision": "reminded"})
        elif kind != "guard" and breaches == 0:
            lines.append("Reminder [%s]: %s Why: %s. Source: %s. This is the first time; "
                         "next time this action will be blocked." % (
                             e.get("id"), e.get("text"), e.get("why"), e.get("source")))
            e["breaches"] = 1
            changed = True
            events.append({"type": "breach", "id": e.get("id"), "tool": tool, "decision": "reminded"})
        else:
            denies.append("Blocked by project rule [%s] (%s): %s Why: %s. Source: %s, %s, %s. "
                          "If the rule no longer applies, ask the user, then run nsit.py forget %s "
                          '--reason "...".' % (e.get("id"), kind, e.get("text"), e.get("why"),
                                               e.get("source"), e.get("who"), e.get("when"),
                                               e.get("id")))
            e["breaches"] = breaches + 1
            changed = True
            events.append({"type": "breach", "id": e.get("id"), "tool": tool, "decision": "denied"})
    if changed:
        nsit.save_entries(root, entries)
    for ev in events:
        nsit.log_event(root, ev)
    if denies:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                       "permissionDecisionReason": " ".join(denies)}}
    if lines:
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "additionalContext": "\n".join(lines)}}
    return None


def main():
    try:
        data = json.loads(sys.stdin.read())
        if not isinstance(data, dict):
            return
        out = decide(_root(data), data)
        if out:
            print(json.dumps(out))
    except BaseException:
        pass


if __name__ == "__main__":
    main()
    sys.exit(0)
