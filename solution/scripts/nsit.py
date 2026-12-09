#!/usr/bin/env python3
"""never-say-it-twice: the project memory store.

Keeps what was agreed in a project (decisions, rules, lessons, guards) in
.claude/memory/entries.json, and regenerates from it the short list in
CLAUDE.md (global rules) and one .claude/rules/nsit-<id>.md file per
path-scoped rule. Commands: save, render, list, forget.

No network, no model calls. Every write that persists goes through
`persist`, which runs the secret filter first.
"""
import argparse
import datetime
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secrets_filter  # noqa: E402

MEM_DIR = os.path.join(".claude", "memory")
ENTRIES = os.path.join(MEM_DIR, "entries.json")
EVENTS = os.path.join(MEM_DIR, "events.jsonl")
RULES_DIR = os.path.join(".claude", "rules")
CLAUDE_MD = "CLAUDE.md"

START = "<!-- nsit:start -->"
END = "<!-- nsit:end -->"
HEADER = ("## Project memory (kept by never-say-it-twice: "
          "change with /nsit:remember, /nsit:forget)")
MAX_BLOCK_LINES = 25

KINDS = ("decision", "rule", "lesson", "guard")
ENDS_TYPES = ("date", "branch_merged", "file_gone", "symbol_gone", "never")
STOPWORDS = set("the and for are was with that this from into not use uses used should "
                "must always never don't dont do any all our you your".split())


class StoreError(Exception):
    """entries.json exists but cannot be read."""


STORE_MESSAGE = ("nsit: .claude/memory/entries.json is unreadable; "
                 "fix or move it, nothing was changed")


# ---------------------------------------------------------------- basics

def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def project_root(explicit=None):
    path = explicit or os.environ.get("NSIT_PROJECT_DIR") or os.environ.get("CLAUDE_PROJECT_DIR")
    if not path:
        try:
            out = subprocess.run(["git", "rev-parse", "--show-toplevel"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 timeout=5, universal_newlines=True)
            if out.returncode == 0 and out.stdout.strip():
                path = out.stdout.strip()
        except Exception:
            path = None
    return os.path.abspath(path or os.getcwd())


def _p(root, rel):
    return os.path.join(root, rel)


# ------------------------------------------------------ the one write path

def persist(path, data, append=False):
    """The ONLY function that writes content that persists. Masks secrets first.

    str data (CLAUDE.md, rule files): masked as text, written as is.
    Anything else (dict or list, for entries.json and event lines): masked field by
    field with mask_obj, then serialised here, so the filter never runs over JSON text.
    Returns the number of masks applied.
    """
    if isinstance(data, str):
        text, n = secrets_filter.mask(data)
    else:
        obj, n = secrets_filter.mask_obj(data)
        if append:
            text = json.dumps(obj, ensure_ascii=False)
        else:
            text = json.dumps(obj, indent=2, ensure_ascii=False)
        if json.loads(text) != obj:
            raise ValueError("refusing to write JSON that does not round-trip")
        text += "\n"
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    if append:
        with open(path, "a", encoding="utf-8", newline="") as f:
            f.write(text)
    else:
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".nsit-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    return n


def remove_file(path):
    """Deleting a stale generated file is allowed: it writes no content."""
    try:
        os.remove(path)
    except OSError:
        pass


def _read(path):
    try:
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


# ----------------------------------------------------------------- store

def load_entries(root):
    """Missing file -> []. Unreadable or corrupt file -> StoreError (never overwritten)."""
    path = _p(root, ENTRIES)
    if not os.path.exists(path):
        return []
    try:
        data = json.loads(_read(path))
        if isinstance(data, dict):
            data = data.get("entries", [])
        if not isinstance(data, list):
            raise ValueError("entries is not a list")
    except Exception:
        raise StoreError(path)
    return [e for e in data if isinstance(e, dict)]


def save_entries(root, entries):
    persist(_p(root, ENTRIES), {"version": 1, "entries": entries})


def log_event(root, event):
    ev = {"at": now_utc()}
    ev.update(event)
    persist(_p(root, EVENTS), ev, append=True)


# --------------------------------------------------- normalise / validate

def _s(value):
    return value.strip() if isinstance(value, str) else ("" if value is None else str(value).strip())


def _list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def normalise_path(p, root=None):
    p = _s(p).replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    if root and os.path.isabs(p):
        absroot = os.path.abspath(root)
        try:
            rel = os.path.relpath(p, absroot)
        except ValueError:
            rel = p
        if rel == "." or not (rel == ".." or rel.startswith("../")):
            p = "" if rel == "." else rel.replace(os.sep, "/")
    if p.endswith("/"):
        p += "**"
    elif root and p and "*" not in p and os.path.isdir(os.path.join(root, p)):
        p += "/**"
    return p


def normalise(raw, root=None):
    raw = raw if isinstance(raw, dict) else {}
    scope_raw = raw.get("scope") if isinstance(raw.get("scope"), dict) else {}
    paths = [normalise_path(p, root) for p in _list(scope_raw.get("paths"))]
    paths = [p for p in paths if p]
    tasks = [_s(t).lower() for t in _list(scope_raw.get("tasks")) if _s(t)]
    ends_raw = raw.get("ends_when") if isinstance(raw.get("ends_when"), dict) else {}
    ends = {"type": _s(ends_raw.get("type")) or "never", "value": _s(ends_raw.get("value"))}
    anchors = [_s(a) for a in _list(raw.get("anchors")) if _s(a)]
    if not anchors:
        anchors = [p for p in paths if "*" not in p]
    block = raw.get("block")
    if isinstance(block, dict) and (_s(block.get("tool")) or _s(block.get("pattern"))):
        block = {"tool": _s(block.get("tool")), "pattern": _s(block.get("pattern"))}
    else:
        block = None
    return {
        "id": _s(raw.get("id")),
        "kind": _s(raw.get("kind")) or "rule",
        "text": _s(raw.get("text")),
        "why": _s(raw.get("why")),
        "who": _s(raw.get("who")) or "user",
        "when": _s(raw.get("when")) or now_utc(),
        "source": _s(raw.get("source")),
        "scope": {"paths": paths, "tasks": tasks, "global": bool(scope_raw.get("global"))},
        "ends_when": ends,
        "anchors": anchors,
        "block": block,
        "breaches": 0,
        "used": 0,
        "status": "active",
        "status_reason": "",
        "supersedes": None,
    }


def validate(entry):
    errors = []
    for field in ("text", "why", "source"):
        if not entry.get(field):
            errors.append("missing %s" % field)
    scope = entry.get("scope") or {}
    if not scope.get("paths") and not scope.get("tasks") and not scope.get("global"):
        errors.append("scope: give --path, --task or --global")
    if entry.get("kind") not in KINDS:
        errors.append("kind must be one of " + ", ".join(KINDS))
    ends = entry.get("ends_when") or {}
    if ends.get("type") not in ENDS_TYPES:
        errors.append("ends type must be one of " + ", ".join(ENDS_TYPES))
    elif ends["type"] == "date":
        try:
            datetime.datetime.strptime(ends.get("value", ""), "%Y-%m-%d")
        except ValueError:
            errors.append("ends value for type date must be YYYY-MM-DD")
    block = entry.get("block")
    if block is not None and not (block.get("tool") and block.get("pattern")):
        errors.append("block needs both tool and pattern")
    return errors


# ----------------------------------------------------------------- dedupe

def _tokens(text):
    out = set()
    for w in re.findall(r"[a-z0-9_./-]+", (text or "").lower()):
        w = w.strip("./-")
        if len(w) >= 3 and w not in STOPWORDS:
            out.add(w)
    return out


def _jaccard(a, b):
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def _scope_overlap(a, b):
    if a["scope"].get("global") and b["scope"].get("global"):
        return True
    pa, pb = a["scope"].get("paths", []), b["scope"].get("paths", [])
    if set(pa) & set(pb):
        return True
    for x in pa:
        for y in pb:
            if fnmatch.fnmatch(x, y) or fnmatch.fnmatch(y, x):
                return True
    return bool(set(a["scope"].get("tasks", [])) & set(b["scope"].get("tasks", [])))


def find_match(entries, new):
    for e in entries:
        if e.get("status") not in ("active", "stale"):
            continue
        if not _scope_overlap(e, new):
            continue
        if _jaccard(e.get("text"), new.get("text")) >= 0.5:
            return e
        eb, nb = e.get("block"), new.get("block")
        if eb and nb and eb.get("pattern") and eb.get("pattern") == nb.get("pattern"):
            return e
        if e.get("kind") == new.get("kind") and set(e.get("anchors", [])) & set(new.get("anchors", [])):
            return e
    return None


def _next_id(entries):
    nums = [int(m.group(1)) for e in entries
            for m in [re.match(r"r-(\d+)$", str(e.get("id", "")))] if m]
    return "r-%04d" % ((max(nums) if nums else 0) + 1)


UPDATE_FIELDS = ("kind", "text", "why", "who", "when", "source", "scope",
                 "ends_when", "anchors", "block")


def save_entry(root, raw, replaces=None):
    """Save one entry. Returns (exit_code, result_dict)."""
    entries = load_entries(root)  # first: a corrupt store must stop everything
    raw, masked = secrets_filter.mask_obj(raw)
    new = normalise(raw, root)
    errors = validate(new)
    if errors:
        log_event(root, {"type": "rejected", "errors": errors, "text": new["text"]})
        return 2, {"error": "; ".join(errors)}
    match = None
    if replaces:
        match = next((e for e in entries if e.get("id") == replaces), None)
        if match is None:
            return 2, {"error": "no entry with id %s" % replaces}
    else:
        match = find_match(entries, new)
    if match is not None:
        old = {"text": match.get("text"), "why": match.get("why"),
               "scope": match.get("scope"), "source": match.get("source")}
        for f in UPDATE_FIELDS:
            match[f] = new[f]
        match["status"] = "active"
        match["status_reason"] = ""
        match["supersedes"] = match["id"]
        match.setdefault("breaches", 0)
        match.setdefault("used", 0)
        action, eid = "updated", match["id"]
        save_entries(root, entries)
        log_event(root, {"type": "updated", "id": eid, "old": old, "new_text": new["text"]})
    else:
        new["id"] = _next_id(entries)
        entries.append(new)
        action, eid = "saved", new["id"]
        save_entries(root, entries)
        log_event(root, {"type": "saved", "id": eid, "text": new["text"]})
    warnings = render(root)
    return 0, {"action": action, "id": eid, "masked": masked, "warnings": warnings}


# ----------------------------------------------------------------- render

def _one_line(s):
    return " ".join(str(s).split())


def _global_block(entries):
    glob = [e for e in entries if e.get("status") == "active" and e["scope"].get("global")]
    if not glob:
        return None
    cap = MAX_BLOCK_LINES - 3
    more = None
    if len(glob) > cap:
        glob.sort(key=lambda e: e.get("when", ""), reverse=True)
        glob.sort(key=lambda e: (e.get("kind") != "guard",
                                 not (e.get("used", 0) + e.get("breaches", 0) > 0)))
        kept = glob[:cap - 1]
        more = "- (%d more: run /nsit:rules or see .claude/memory/entries.json)" % (len(glob) - len(kept))
        glob = kept
    glob.sort(key=lambda e: e.get("id", ""))
    lines = [START, HEADER]
    for e in glob:
        lines.append(secrets_filter.mask(
            "- %s Why: %s [%s]" % (_one_line(e["text"]), _one_line(e["why"]), e["id"]))[0])
    if more:
        lines.append(more)
    lines.append(END)
    return "\n".join(lines)


def _skip_claude_md(root, warnings, message, reason):
    sys.stderr.write("nsit: CLAUDE.md not updated: %s\n" % message)
    log_event(root, {"type": "claude_md_skipped", "reason": reason})
    warnings.append("CLAUDE.md not updated: %s" % message)


def _render_claude_md(root, entries):
    """Rewrite the nsit block in CLAUDE.md. Returns a list of warning strings."""
    warnings = []
    path = _p(root, CLAUDE_MD)
    content = None
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8", newline="") as f:
                content = f.read()
        except (OSError, UnicodeDecodeError):
            _skip_claude_md(root, warnings, "it cannot be read", "unreadable")
            return warnings
    block = _global_block(entries)
    new = None
    s = content.find(START) if content is not None else -1
    e = content.find(END, s) if s >= 0 else -1
    if s >= 0 and e >= 0:
        end_idx = e + len(END)
        if block:
            new = content[:s] + block + content[end_idx:]
        else:
            before, after = content[:s], content[end_idx:]
            if after.startswith("\n"):
                after = after[1:]
            if before.endswith("\n\n"):
                before = before[:-1]
            elif before == "" and after.startswith("\n"):
                after = after[1:]
            new = before + after
    elif block:
        if not content:
            new = block + "\n"
        else:
            sep = "" if content.endswith("\n\n") else ("\n" if content.endswith("\n") else "\n\n")
            new = content + sep + block + "\n"
    if new is not None and new != content:
        # never rewrite the user's own text: if the filter would change anything, leave it
        if secrets_filter.mask(new)[0] != new:
            _skip_claude_md(root, warnings, "text outside the nsit block looks like a secret",
                            "text outside the nsit block looks like a secret")
        else:
            persist(path, new)
    return warnings


def _rule_file(e):
    lines = ["---", "paths:"]
    for p in e["scope"]["paths"]:
        lines.append("  - " + json.dumps(p, ensure_ascii=False))
    lines += ["---", "# %s: %s" % (e.get("kind", "rule").capitalize(), _one_line(e["text"])), "",
              "- Why: %s" % _one_line(e["why"]),
              "- Source: %s (%s, %s)" % (_one_line(e["source"]), e.get("who", ""), e.get("when", ""))]
    ends = e.get("ends_when") or {}
    if ends.get("type") and ends["type"] != "never":
        lines.append("- Ends when: %s %s" % (ends["type"], ends.get("value", "")))
    if e.get("block"):
        lines.append("- Block: %s matching %s" % (e["block"]["tool"], e["block"]["pattern"]))
    # mask line by line first, so the generated file is already stable under the filter
    return "\n".join(secrets_filter.mask(line)[0] for line in lines) + "\n"


def _render_rules(root, entries):
    wanted = {}
    for e in entries:
        if (e.get("status") == "active" and e["scope"].get("paths")
                and not e["scope"].get("global")):
            wanted["nsit-%s.md" % e["id"]] = _rule_file(e)
    rules = _p(root, RULES_DIR)
    for name, content in wanted.items():
        path = os.path.join(rules, name)
        if _read(path) != content:
            persist(path, content)
    if os.path.isdir(rules):
        for name in os.listdir(rules):
            if re.match(r"nsit-.*\.md$", name) and name not in wanted:
                remove_file(os.path.join(rules, name))


def render(root):
    entries = load_entries(root)
    warnings = _render_claude_md(root, entries)
    _render_rules(root, entries)
    return warnings


# -------------------------------------------------------------------- CLI

def _fail(msg):
    sys.stderr.write("nsit: %s\n" % msg)
    return 2


def _entry_matches_path(e, path):
    if e["scope"].get("global"):
        return True
    return any(path == pat or fnmatch.fnmatch(path, pat) for pat in e["scope"].get("paths", []))


def _format_entry(e):
    sc = e["scope"]
    scope = "global" if sc.get("global") else "; ".join(
        x for x in ("paths: " + ", ".join(sc["paths"]) if sc.get("paths") else "",
                    "tasks: " + ", ".join(sc["tasks"]) if sc.get("tasks") else "") if x)
    ends = e.get("ends_when") or {}
    ends_s = "never" if ends.get("type", "never") == "never" else "%s %s" % (ends["type"], ends.get("value", ""))
    lines = ["%s [%s, %s] %s" % (e["id"], e.get("kind"), e.get("status"), _one_line(e["text"])),
             "    why: %s" % _one_line(e["why"]),
             "    source: %s" % _one_line(e["source"]),
             "    scope: %s" % scope,
             "    ends: %s" % ends_s]
    if e.get("status_reason"):
        lines.append("    status_reason: %s" % e["status_reason"])
    return "\n".join(lines)


def cmd_save(args, root):
    raw = {}
    if args.json:
        try:
            if args.json == "-":
                data = sys.stdin.read()
            else:
                with open(args.json, encoding="utf-8") as f:
                    data = f.read()
            raw = json.loads(data)
            if not isinstance(raw, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as exc:
            return _fail("cannot read --json input: %s" % exc)
    for flag in ("kind", "text", "why", "source", "who", "when"):
        if getattr(args, flag) is not None:
            raw[flag] = getattr(args, flag)
    scope = dict(raw["scope"]) if isinstance(raw.get("scope"), dict) else {}
    if args.path:
        scope["paths"] = args.path
    if args.task:
        scope["tasks"] = args.task
    if args.glob:
        scope["global"] = True
    raw["scope"] = scope
    if args.ends_type is not None or args.ends_value is not None:
        ends = dict(raw["ends_when"]) if isinstance(raw.get("ends_when"), dict) else {}
        if args.ends_type is not None:
            ends["type"] = args.ends_type
        if args.ends_value is not None:
            ends["value"] = args.ends_value
        raw["ends_when"] = ends
    if args.anchor:
        raw["anchors"] = args.anchor
    if (args.block_tool is None) != (args.block_pattern is None):
        return _fail("--block-tool and --block-pattern go together")
    if args.block_tool is not None:
        raw["block"] = {"tool": args.block_tool, "pattern": args.block_pattern}
    code, result = save_entry(root, raw, args.replaces)
    if code:
        sys.stderr.write("nsit: not saved: %s\n" % result["error"])
        return code
    print(json.dumps(result))
    return 0


def cmd_list(args, root):
    entries = load_entries(root)
    if not args.all:
        entries = [e for e in entries if e.get("status") == "active"]
    if args.path:
        path = normalise_path(args.path, root)
        entries = [e for e in entries if _entry_matches_path(e, path)]
    if args.json:
        print(json.dumps(entries, indent=2, ensure_ascii=False))
    else:
        for e in entries:
            print(_format_entry(e))
    return 0


def cmd_forget(args, root):
    entries = load_entries(root)
    entry = next((e for e in entries if e.get("id") == args.id), None)
    if entry is None:
        return _fail("no entry with id %s" % args.id)
    when = now_utc()
    reason, _ = secrets_filter.mask(args.reason)
    entry["status"] = "retired"
    entry["status_reason"] = "forgotten by user: %s (%s)" % (reason, when)
    save_entries(root, entries)
    log_event(root, {"type": "retired", "id": entry["id"], "reason": entry["status_reason"],
                     "text": entry.get("text")})
    render(root)
    return 0


def build_parser():
    ap = argparse.ArgumentParser(prog="nsit", description="never-say-it-twice project memory")
    ap.add_argument("--project", help="project folder (default: git root or current folder)")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    sp = sub.add_parser("save", help="save or update an entry")
    for flag in ("kind", "text", "why", "source", "who", "when", "ends-type", "ends-value",
                 "block-tool", "block-pattern", "replaces", "json"):
        sp.add_argument("--" + flag, dest=flag.replace("-", "_"))
    sp.add_argument("--path", action="append")
    sp.add_argument("--task", action="append")
    sp.add_argument("--anchor", action="append")
    sp.add_argument("--global", dest="glob", action="store_true")
    sub.add_parser("render", help="regenerate CLAUDE.md block and rule files")
    lp = sub.add_parser("list", help="list entries")
    lp.add_argument("--all", action="store_true")
    lp.add_argument("--path")
    lp.add_argument("--json", action="store_true")
    fp = sub.add_parser("forget", help="retire an entry")
    fp.add_argument("id")
    fp.add_argument("--reason", required=True)
    sub.add_parser("check", help="retire entries whose end condition is met, mark stale anchors")
    sub.add_parser("lint", help="report duplicates, contradictions and incomplete entries")
    return ap


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        root = project_root(args.project)
        if args.cmd == "save":
            return cmd_save(args, root)
        if args.cmd == "render":
            render(root)
            return 0
        if args.cmd == "list":
            return cmd_list(args, root)
        if args.cmd == "forget":
            return cmd_forget(args, root)
        if args.cmd in ("check", "lint"):
            import lifecycle  # same folder; imported late because lifecycle imports nsit
            return lifecycle.main(["--project", root, args.cmd])
        return 2
    except StoreError:
        sys.stderr.write(STORE_MESSAGE + "\n")
        return 2
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # never a traceback for the user
        sys.stderr.write("nsit: error: %s\n" % exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
