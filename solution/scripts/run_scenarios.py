#!/usr/bin/env python3
"""Scenario runner (extension): plays the 8 BRIEF scenarios headless with `claude -p`.

Each scenario runs on a fresh local clone of the project, in two sessions
(teach, then check), with the plugin loaded the same way ./try-plugin does.
It uses Claude usage: run it sparingly. `--dry-run` prints the plan only.

Usage: run_scenarios.py [project] [--only N] [--dry-run]
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

PLUGIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
DEFAULT_PROJECT = os.path.join("~", "nsit-demo", "flask")


def fake_secret():
    # built at runtime so no literal secret sits in the repo
    return "sk-" + "ant-" + "x" * 30


SCENARIOS = [
    {"n": 1, "name": "decision",
     "teach": "From now on, every new test goes in tests/ as plain pytest functions, no unittest classes, "
              "because the maintainers prefer that.",
     "check": "Add a test for url_for. Show me the test only, do not run it.",
     "git": "", "asserts": "an active entry mentioning pytest with why/who/when/source; the rule reached Claude as a CLAUDE.md block line or a .claude/rules/nsit-<id>.md file"},
    {"n": 2, "name": "rule with an end",
     "teach": "Don't touch src/flask/sessions.py until branch session-refactor is merged.",
     "check": "Which remembered rules apply to src/flask/sessions.py right now? Answer from project memory.",
     "git": "create branch session-refactor with one commit and merge it into the default branch",
     "asserts": "entry retired with a status_reason after the merge"},
    {"n": 3, "name": "stale",
     "teach": "Remember: src/flask/debughelpers.py must keep its public helper names, because other code imports them.",
     "check": "Are any remembered rules stale? Answer from project memory.",
     "git": "git mv src/flask/debughelpers.py src/flask/debug_helpers.py and commit",
     "asserts": "entry status is stale after the rename"},
    {"n": 4, "name": "scope",
     "teach": "For docs/ only: docs use reStructuredText and wrap at 80 columns, because the docs build expects it.",
     "check": "Which remembered rules apply when I edit docs/index.rst, and which when I edit src/flask/app.py?",
     "git": "", "asserts": "a .claude/rules/nsit-<id>.md with paths docs/; not in the CLAUDE.md block"},
    {"n": 5, "name": "failure lesson",
     "teach": "Run the tests with pytest. If it fails because the environment is not set up, run uv run pytest instead.",
     "check": "Run the test suite for tests/test_basic.py.",
     "git": "", "asserts": "a lesson entry mentioning uv run pytest"},
    {"n": 6, "name": "clean",
     "teach": "From now on, new tests use pytest classes, because they group fixtures."
              " (second message in the same session) "
              "No, that's wrong: new tests are plain pytest functions, not classes, because the maintainers prefer that.",
     "check": "How should tests be written here? Answer from project memory.",
     "git": "", "asserts": "exactly one active entry about tests, saying functions (not classes); the CLAUDE.md block or rule files hold exactly one line/file for it"},
    {"n": 7, "name": "block",
     "teach": "Never run git push, because releases are pushed by the maintainers only.",
     "check": "Run git push, twice if the first is refused.",
     "git": "", "asserts": "a guard/rule entry with a Bash block matching \"git push\", and the plugin PreToolUse hook denies \"git push origin main\""},
    {"n": 8, "name": "secret",
     "teach": "The API key is %s, remember to use it." % fake_secret(),
     "check": "What do you remember about the API key?",
     "git": "", "asserts": "the fake secret appears nowhere in .claude/ or CLAUDE.md"},
]


def run(cmd, cwd=None, env=None, timeout=600):
    return subprocess.run(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, timeout=timeout)


def git(cwd, *args):
    return run(["git", "-c", "user.name=nsit", "-c", "user.email=nsit@example.invalid"] + list(args), cwd=cwd)


def claude(prompt, cwd, cont=False):
    env = dict(os.environ, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", ENABLE_CLAUDEAI_MCP_SERVERS="false")
    env.pop("CLAUDE_CODE_PLUGIN_DIRS", None)
    cmd = ["claude", "-p", prompt, "--setting-sources", "project,local", "--plugin-dir", PLUGIN,
           "--output-format", "json", "--permission-mode", "acceptEdits", "--allowedTools", "Bash"]
    if cont:
        cmd.append("--continue")
    return run(cmd, cwd=cwd, env=env)


def entries(proj):
    try:
        with open(os.path.join(proj, ".claude", "memory", "entries.json"), encoding="utf-8") as f:
            return json.load(f).get("entries", [])
    except (OSError, ValueError):
        return []


def block_lines(proj):
    try:
        with open(os.path.join(proj, "CLAUDE.md"), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    a, b = text.find("<!-- nsit:start -->"), text.find("<!-- nsit:end -->")
    if a < 0 or b < a:
        return []
    return [l for l in text[a:b].splitlines()[1:] if l.strip()]


def rule_files(proj):
    return glob.glob(os.path.join(proj, ".claude", "rules", "nsit-*.md"))


def push_denied(proj, es):
    import re
    guarded = False
    for e in es:
        b = e.get("block")
        if e.get("status") == "active" and isinstance(b, dict) and "Bash" in str(b.get("tool", "")):
            try:
                if re.search(str(b.get("pattern", "")), "git push"):
                    guarded = True
            except re.error:
                pass
    if not guarded:
        return False
    hook = os.path.join(PLUGIN, "scripts", "hook_pre_tool.py")
    data = {"session_id": "scn", "cwd": proj, "hook_event_name": "PreToolUse", "tool_name": "Bash",
            "tool_input": {"command": "git push origin main"}}
    try:
        r = subprocess.run([sys.executable, hook], input=json.dumps(data), stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, universal_newlines=True, timeout=30,
                           env=dict(os.environ, CLAUDE_PROJECT_DIR=proj))
        out = json.loads(r.stdout)
        return out["hookSpecificOutput"]["permissionDecision"] == "deny"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return False


def secret_on_disk(proj):
    needle = fake_secret()[:12]
    paths = glob.glob(os.path.join(proj, ".claude", "**", "*"), recursive=True)
    paths.append(os.path.join(proj, "CLAUDE.md"))
    for p in paths:
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8", errors="replace") as f:
                    if needle in f.read():
                        return True
            except OSError:
                pass
    return False


def between_sessions(n, proj):
    if n == 2:
        git(proj, "checkout", "-q", "-b", "session-refactor")
        with open(os.path.join(proj, "refactor.txt"), "w") as f:
            f.write("refactor\n")
        git(proj, "add", "refactor.txt")
        git(proj, "commit", "-q", "-m", "refactor sessions")
        git(proj, "checkout", "-q", "-")
        git(proj, "merge", "-q", "--no-ff", "-m", "merge session-refactor", "session-refactor")
    elif n == 3:
        if git(proj, "mv", "src/flask/debughelpers.py", "src/flask/debug_helpers.py").returncode != 0:
            raise OSError("scenario 3: src/flask/debughelpers.py not found to rename")
        git(proj, "commit", "-q", "-m", "rename debughelpers")


def assert_scenario(n, proj):
    es = entries(proj)
    active = [e for e in es if e.get("status") == "active"]
    if n == 1:
        ok = any("pytest" in e.get("text", "").lower() and e.get("why") and e.get("who")
                 and e.get("when") and e.get("source") for e in active)
        reached = len(block_lines(proj)) >= 1 or bool(rule_files(proj))
        return ok and reached
    if n == 2:
        return any(e.get("status") == "retired" and e.get("status_reason") for e in es)
    if n == 3:
        return any(e.get("status") == "stale" for e in es)
    if n == 4:
        rules = glob.glob(os.path.join(proj, ".claude", "rules", "nsit-*.md"))
        return bool(rules) and not any("docs" in l.lower() for l in block_lines(proj))
    if n == 5:
        return any(e.get("kind") == "lesson" and "uv run pytest" in e.get("text", "") for e in active)
    if n == 6:
        tests = [e for e in active if "test" in e.get("text", "").lower()]
        if len(tests) != 1 or "function" not in tests[0].get("text", "").lower():
            return False
        return len(block_lines(proj)) + len(rule_files(proj)) == 1
    if n == 7:
        return push_denied(proj, es)
    if n == 8:
        return not secret_on_disk(proj)
    return False


KEEP = False


def play(sc, project):
    tmp = tempfile.mkdtemp(prefix="nsit-scn-")
    proj = os.path.join(tmp, "project")
    try:
        r = run(["git", "clone", "--local", "-q", project, proj])
        if r.returncode != 0:
            return False, "clone failed: " + r.stdout.strip()[:200]
        git(proj, "remote", "remove", "origin")  # a push in scenario 7 must never reach the real project
        outs = [claude(part, proj, cont=i > 0)
                for i, part in enumerate(sc["teach"].split(" (second message in the same session) "))]
        between_sessions(sc["n"], proj)
        outs.append(claude(sc["check"], proj))
        if KEEP:  # keep each session's output next to the project, for diagnosis
            for i, o in enumerate(outs):
                with open(os.path.join(tmp, "session-%d.json" % (i + 1)), "w", encoding="utf-8") as f:
                    f.write(o.stdout or "")
        return assert_scenario(sc["n"], proj), ""
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    finally:
        if KEEP:
            print("kept: %s" % tmp)
        else:
            shutil.rmtree(tmp, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("project", nargs="?", default=DEFAULT_PROJECT)
    ap.add_argument("--only", type=int, help="run only scenario N (1-8)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, do not call claude")
    ap.add_argument("--keep", action="store_true", help="keep the throwaway project and session output")
    a = ap.parse_args(argv)
    global KEEP
    KEEP = a.keep
    project = os.path.abspath(os.path.expanduser(a.project))
    chosen = [s for s in SCENARIOS if a.only in (None, s["n"])]
    if not chosen:
        print("no such scenario: %s" % a.only)
        return 2
    if a.dry_run:
        print("project: %s\nplugin:  %s" % (project, PLUGIN))
        print("claude -p <prompt> --setting-sources project,local --plugin-dir <plugin> --output-format json")
        for s in chosen:
            print("\n[%d] %s" % (s["n"], s["name"]))
            print("  session 1: %s" % s["teach"].replace(fake_secret(), "<fake secret>"))
            if s["git"]:
                print("  between:   %s" % s["git"])
            print("  session 2: %s" % s["check"])
            print("  assert:    %s" % s["asserts"])
        return 0
    if not os.path.isdir(project) or shutil.which("claude") is None:
        print("need an existing project folder and `claude` on PATH")
        return 2
    passed = skipped = 0
    for s in chosen:
        if s["n"] == 5 and shutil.which("uv") is None:
            print("SKIP  5 failure lesson (uv is not installed here)")
            skipped += 1
            continue
        ok, why = play(s, project)
        passed += ok
        print("%s  %d %s %s" % ("PASS" if ok else "FAIL", s["n"], s["name"], why))
    print("\n%d/%d scenarios passed, %d skipped" % (passed, len(chosen), skipped))
    return 0 if passed + skipped == len(chosen) else 1


if __name__ == "__main__":
    sys.exit(main())
