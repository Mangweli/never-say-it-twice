#!/usr/bin/env python3
"""never-say-it-twice: lifecycle checks (job 2) and lint (job 5).

check(root): retire entries whose end condition is met, mark entries whose anchors
are gone as stale, revive stale entries whose anchors are back.
lint(root): report duplicates, contradictions and entries missing why/source/scope.
No network, no model calls. Writes only through nsit.save_entries / log_event.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsit  # noqa: E402

NEGATIONS = ("never", "not", "don't", "dont", "no", "avoid", "stop", "nooit", "niet")
GLOB_CHARS = "*?["


def _git(root, args):
    """Run git in root. Returns (returncode, stdout); (None, '') on any failure."""
    try:
        out = subprocess.run(["git"] + list(args), cwd=root, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=5, universal_newlines=True)
        return out.returncode, out.stdout
    except Exception:
        return None, ""


def _is_git_repo(root):
    code, _ = _git(root, ["rev-parse", "--git-dir"])
    return code == 0


def default_branch(root):
    code, out = _git(root, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    if code == 0 and out.strip():
        name = out.strip()
        return name[len("origin/"):] if name.startswith("origin/") else name
    for b in ("main", "master"):
        code, _ = _git(root, ["rev-parse", "--verify", "--quiet", "refs/heads/" + b])
        if code == 0:
            return b
    return None


def _ere_escape(text):
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", text)


def _is_ancestor(root, a, b):
    code, _ = _git(root, ["merge-base", "--is-ancestor", a, b])
    return code == 0


def _branch_merged(root, branch):
    """Name of the default branch if `branch` was merged into it by a merge commit."""
    default = default_branch(root)
    if not default or not branch or branch == default:
        return None
    code, _ = _git(root, ["rev-parse", "--verify", "--quiet", "refs/heads/" + branch])
    if code == 0:
        # a branch with no commits of its own, or a fast-forward, is not "merged"
        if not _is_ancestor(root, branch, default):
            return None
        c1, tip = _git(root, ["rev-parse", branch])
        c2, dtip = _git(root, ["rev-parse", default])
        if c1 != 0 or c2 != 0 or tip.strip() == dtip.strip():
            return None
        code, out = _git(root, ["rev-list", "--first-parent", "--merges", "-n", "200", default])
        for m in (out.split() if code == 0 else []):
            if _is_ancestor(root, branch, m) and not _is_ancestor(root, branch, m + "^1"):
                return default
        return None
    esc = _ere_escape(branch)
    code, out = _git(root, ["log", default, "--merges", "-E", "-n", "1", "--format=%H",
                            "--grep", "Merge branch '%s'" % esc,
                            "--grep", "Merge pull request .* from [^ ]*/%s$" % esc])
    if code == 0 and out.strip():
        return default
    return None


FILE_EXTS = (".py", ".js", ".ts", ".tsx", ".jsx", ".rb", ".go", ".rs", ".java", ".md", ".rst",
             ".txt", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini", ".html", ".css", ".sh",
             ".sql", ".c", ".h", ".cpp")


def _gone_from_code(root, value):
    """True when git grep finds `value` nowhere (our own memory files do not count)."""
    code, _ = _git(root, ["grep", "-q", "-F", "--untracked", "-e", value, "--", ".",
                          ":!.claude", ":!CLAUDE.md"])
    return code == 1


def _ends_reason(root, entry, git, today, ts):
    ends = entry.get("ends_when") or {}
    typ, value = ends.get("type"), str(ends.get("value") or "")
    if not value:
        return None
    if typ == "date":
        if value <= today:
            return "ends_when date %s reached (checked %s)" % (value, ts)
    elif typ == "branch_merged" and git:
        default = _branch_merged(root, value)
        if default:
            return "branch %s merged into %s (checked %s)" % (value, default, ts)
    elif typ == "file_gone":
        if not os.path.exists(os.path.join(root, value)):
            return "file %s is gone (checked %s)" % (value, ts)
    elif typ == "symbol_gone" and git:
        if _gone_from_code(root, value):
            return "%s no longer appears in the code (checked %s)" % (value, ts)
    return None


def _anchor_missing(root, anchor, git):
    if any(c in anchor for c in GLOB_CHARS):
        return False
    if "/" in anchor or anchor.lower().endswith(FILE_EXTS):
        return not os.path.exists(os.path.join(root, anchor))
    # a plain name (function, class, dotted name, ...): looked up in the code
    return git and _gone_from_code(root, anchor)


def check(root, now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    today = now.strftime("%Y-%m-%d")
    ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    result = {"retired": [], "stale": [], "revived": []}
    entries = nsit.load_entries(root)
    git = _is_git_repo(root)
    events = []
    for e in entries:
        if e.get("status") not in ("active", "stale"):
            continue
        reason = _ends_reason(root, e, git, today, ts)
        if reason:
            e["status"], e["status_reason"] = "retired", reason
            result["retired"].append((e.get("id"), e.get("text"), reason))
            events.append({"type": "retired", "id": e.get("id"), "reason": reason,
                           "text": e.get("text")})
            continue
        missing = [a for a in (e.get("anchors") or []) if isinstance(a, str) and a
                   and _anchor_missing(root, a, git)]
        if missing and e.get("status") == "active":
            reason = "anchor %s no longer exists; confirm or forget (checked %s)" % (missing[0], ts)
            e["status"], e["status_reason"] = "stale", reason
            result["stale"].append((e.get("id"), e.get("text"), reason))
            events.append({"type": "stale", "id": e.get("id"), "reason": reason})
        elif not missing and e.get("status") == "stale":
            e["status"], e["status_reason"] = "active", ""
            result["revived"].append((e.get("id"), e.get("text"), ""))
            events.append({"type": "revived", "id": e.get("id")})
    if events:
        nsit.save_entries(root, entries)
        for ev in events:
            nsit.log_event(root, ev)
        nsit.render(root)
    return result


# ------------------------------------------------------------------ lint

def _words(text):
    return re.findall(r"[a-z']+", (text or "").lower().replace("’", "'"))


def _has_negation(text):
    return any(w in NEGATIONS for w in _words(text))


def _stripped(text):
    return " ".join(w for w in _words(text) if w not in NEGATIONS)


def _scoped(e):
    return isinstance(e.get("scope"), dict)


def lint(root):
    entries = nsit.load_entries(root)
    out = []
    active = [e for e in entries if e.get("status") == "active"]
    for e in active:
        missing = [f for f in ("why", "source") if not str(e.get(f) or "").strip()]
        sc = e.get("scope")
        if not (isinstance(sc, dict) and (sc.get("paths") or sc.get("tasks") or sc.get("global"))):
            missing.append("scope")
        if missing:
            out.append({"type": "missing", "ids": [e.get("id")],
                        "detail": "missing " + ", ".join(missing)})
    scoped = [e for e in active if _scoped(e)]
    for i, a in enumerate(scoped):
        for b in scoped[i + 1:]:
            try:
                overlap = nsit._scope_overlap(a, b)
            except Exception:
                continue
            if not overlap:
                continue
            na, nb = _has_negation(a.get("text")), _has_negation(b.get("text"))
            if na != nb and nsit._jaccard(_stripped(a.get("text")), _stripped(b.get("text"))) >= 0.3:
                out.append({"type": "contradiction", "ids": [a.get("id"), b.get("id")],
                            "detail": "%s / %s" % (a.get("text"), b.get("text"))})
                continue
            try:
                dup = nsit.find_match([a], b) is not None
            except Exception:
                dup = False
            if dup:
                out.append({"type": "duplicate", "ids": [a.get("id"), b.get("id")],
                            "detail": "%s / %s" % (a.get("text"), b.get("text"))})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lifecycle")
    ap.add_argument("--project")
    ap.add_argument("cmd", choices=["check", "lint"])
    args = ap.parse_args(argv)
    root = nsit.project_root(args.project)
    try:
        res = check(root) if args.cmd == "check" else lint(root)
    except nsit.StoreError:
        sys.stderr.write(nsit.STORE_MESSAGE + "\n")
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
