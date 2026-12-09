import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, SCRIPTS)
import nsit  # noqa: E402

HOOKS = ["hook_session_start.py", "hook_prompt.py", "hook_pre_tool.py", "hook_post_tool.py"]


def entry(eid, text, **kw):
    raw = {"text": text, "why": "the maintainers prefer it", "source": "user message, session s1",
           "kind": "rule", "scope": kw.pop("scope", {"global": True})}
    raw.update(kw)
    e = nsit.normalise(raw)
    e["id"] = eid
    return e


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, *entries):
        nsit.save_entries(self.root, list(entries))

    def get(self, eid):
        return next(e for e in nsit.load_entries(self.root) if e["id"] == eid)

    def run_hook(self, script, stdin):
        if not isinstance(stdin, str):
            stdin = json.dumps(stdin)
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root)
        p = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)], input=stdin,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if p.stdout.strip() else None

    def ctx(self, out):
        return out["hookSpecificOutput"]["additionalContext"]


class RobustnessTests(Base):
    def test_bad_input_prints_nothing(self):
        for script in HOOKS:
            for stdin in ("", "garbage{", "[]", "{}", '{"tool_name": 5, "tool_input": 3}',
                          '{"prompt": null}'):
                self.assertIsNone(self.run_hook(script, stdin), (script, stdin))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude")))

    def test_corrupt_store_is_silent(self):
        os.makedirs(os.path.join(self.root, ".claude", "memory"))
        with open(os.path.join(self.root, nsit.ENTRIES), "w") as f:
            f.write("{not json")
        self.assertIsNone(self.run_hook("hook_session_start.py", {"source": "startup"}))
        self.assertIsNone(self.run_hook("hook_pre_tool.py", {
            "tool_name": "Bash", "tool_input": {"command": "ls"}}))


class SessionStartTests(Base):
    def test_no_store_nothing(self):
        self.assertIsNone(self.run_hook("hook_session_start.py", {"source": "startup"}))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude")))

    def test_retired_and_stale(self):
        self.put(entry("r-0001", "old rule", ends_when={"type": "date", "value": "2020-01-01"}),
                 entry("r-0002", "helper rule", scope={"paths": ["gone.py"]}, anchors=["gone.py"]),
                 entry("r-0003", "release rule", scope={"tasks": ["release"]}))
        out = self.run_hook("hook_session_start.py", {"source": "startup", "session_id": "s2"})
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        text = self.ctx(out)
        self.assertIn("Retired since last session: r-0001", text)
        self.assertIn("Stale, ask the user", text)
        self.assertIn('r-0002 "helper rule"', text)
        self.assertIn("Task rules", text)
        self.assertIn("r-0003", text)
        self.assertLessEqual(len(text), 1500)


class PromptTests(Base):
    def test_capture_hint(self):
        out = self.run_hook("hook_prompt.py", {
            "prompt": "From now on, tests go in tests/ because maintainers prefer it",
            "session_id": "abc"})
        text = self.ctx(out)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("nsit.py", text)
        self.assertIn("save --kind", text)
        self.assertIn("session abc", text)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude")))

    def test_dutch_and_plain(self):
        self.assertIsNotNone(self.run_hook("hook_prompt.py", {"prompt": "Vanaf nu altijd tests in tests/"}))
        self.assertIsNone(self.run_hook("hook_prompt.py", {"prompt": "hello"}))
        self.assertIsNone(self.run_hook("hook_prompt.py", {"prompt": "add a test for url_for"}))

    def test_task_rule(self):
        self.put(entry("r-0001", "Changelog entries need a PR number", scope={"tasks": ["release"]}))
        out = self.run_hook("hook_prompt.py", {"prompt": "prepare the release notes"})
        self.assertIn("Rules for this task:\n- [r-0001] Changelog entries need a PR number Why: "
                      "the maintainers prefer it", self.ctx(out))
        self.assertEqual(self.get("r-0001")["used"], 1)
        self.assertIsNone(self.run_hook("hook_prompt.py", {"prompt": "fix the releases page"}))
        self.assertEqual(self.get("r-0001")["used"], 1)


class PreToolTests(Base):
    def pre(self, tool, **tin):
        return self.run_hook("hook_pre_tool.py", {"tool_name": tool, "tool_input": tin,
                                                  "hook_event_name": "PreToolUse"})

    def test_path_context(self):
        self.put(entry("r-0001", "docs use reStructuredText", scope={"paths": ["docs/**"]}))
        out = self.pre("Edit", file_path=os.path.join(self.root, "docs", "index.rst"))
        self.assertIn("[r-0001] docs use reStructuredText Why: the maintainers prefer it "
                      "(source: user message, session s1)", self.ctx(out))
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
        self.assertEqual(self.get("r-0001")["used"], 1)
        self.assertIsNone(self.pre("Edit", file_path=os.path.join(self.root, "src/flask/app.py")))
        self.assertIsNotNone(self.pre("Read", file_path="docs/a/b/c.rst"))

    def test_block_reminder_then_deny(self):
        self.put(entry("r-0001", "Do not edit sessions.py until the refactor is merged",
                       scope={"paths": ["src/flask/sessions.py"]},
                       block={"tool": "Edit|Write", "pattern": "src/flask/sessions.py"}))
        path = os.path.join(self.root, "src/flask/sessions.py")
        out = self.pre("Edit", file_path=path)
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
        self.assertIn("This is the first time", self.ctx(out))
        self.assertEqual(self.get("r-0001")["breaches"], 1)
        out = self.pre("Write", file_path=path)
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "deny")
        reason = hso["permissionDecisionReason"]
        self.assertIn("Do not edit sessions.py until the refactor is merged", reason)
        self.assertIn("the maintainers prefer it", reason)
        self.assertIn("user message, session s1", reason)
        self.assertEqual(self.get("r-0001")["breaches"], 2)
        out = self.pre("Read", file_path=path)  # Read is not blocked, only shown
        self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
        with open(os.path.join(self.root, nsit.EVENTS)) as f:
            events = [json.loads(x) for x in f if x.strip()]
        self.assertEqual([e["decision"] for e in events if e["type"] == "breach"],
                         ["reminded", "denied"])

    def test_path_resolution(self):
        self.put(entry("r-0001", "no edits", kind="guard", scope={"paths": ["src/x.py"]},
                       block={"tool": "Edit", "pattern": "src/x.py"}))
        os.makedirs(os.path.join(self.root, "src"))
        out = self.run_hook("hook_pre_tool.py", {"tool_name": "Edit", "cwd": os.path.join(self.root, "src"),
                                                 "tool_input": {"file_path": "x.py"}})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")  # cwd/src + x.py
        self.assertIsNone(self.run_hook("hook_pre_tool.py", {
            "tool_name": "Edit", "cwd": self.root, "tool_input": {"file_path": "x.py"}}))
        out = self.run_hook("hook_pre_tool.py", {"tool_name": "Edit", "cwd": self.root,
                                                 "tool_input": {"file_path": "src/x.py"}})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        # a file elsewhere with the same name, and a basename-only match, are not blocked
        self.assertIsNone(self.pre("Edit", file_path="/somewhere/else/src/x.py"))
        self.assertIsNone(self.pre("Edit", file_path=os.path.join(self.root, "other", "src", "x.py")))

    def test_nsit_command_not_blocked(self):
        self.put(entry("r-0001", "Never run git push", kind="guard",
                       block={"tool": "Bash", "pattern": "git push"}))
        self.assertIsNone(self.pre("Bash", command='python3 /p/scripts/nsit.py forget r-0001 --reason "git push ok"'))
        self.assertIsNotNone(self.pre("Bash", command="git push"))

    def test_guard_denies_first_time(self):
        self.put(entry("r-0001", "Never run git push", kind="guard",
                       block={"tool": "Bash", "pattern": "^git push"}))
        out = self.pre("Bash", command="git push origin main")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.pre("Bash", command="git status"))

    def test_lesson_never_denies(self):
        self.put(entry("r-0001", "In this project run pytest as `uv run pytest`", kind="lesson",
                       block={"tool": "Bash", "pattern": "^pytest"}))
        for _ in range(3):
            out = self.pre("Bash", command="pytest -q")
            self.assertNotIn("permissionDecision", out["hookSpecificOutput"])
            self.assertIn("Lesson [r-0001]: In this project run pytest as `uv run pytest`",
                          self.ctx(out))
        self.assertIsNone(self.pre("Bash", command="uv run pytest"))

    def test_invalid_regex_falls_back(self):
        self.put(entry("r-0001", "no bad things", kind="guard",
                       block={"tool": "Bash", "pattern": "rm (-rf"}))
        out = self.pre("Bash", command="sudo rm (-rf /tmp/x")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")


class PostToolTests(Base):
    def fail(self, cmd, error="ModuleNotFoundError: No module named flask", sid="s1"):
        return self.run_hook("hook_post_tool.py", {
            "hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "session_id": sid,
            "tool_input": {"command": cmd}, "error": error})

    def ok(self, cmd, sid="s1", response=None):
        return self.run_hook("hook_post_tool.py", {
            "hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": sid,
            "tool_input": {"command": cmd},
            "tool_response": response if response is not None else {"stdout": "ok", "stderr": ""}})

    def pending(self):
        with open(os.path.join(self.root, ".claude", "memory", "pending_failures.json")) as f:
            return json.load(f)["items"]

    def test_failure_then_success_gives_lesson(self):
        self.assertIsNone(self.fail("pytest"))
        item = self.pending()[0]
        self.assertEqual((item["core"], item["command"], item["session_id"]), ("pytest", "pytest", "s1"))
        self.assertIn("No module named flask", item["error"])
        out = self.ok("uv run pytest")
        text = self.ctx(out)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("`pytest` failed earlier", text)
        self.assertIn("`uv run pytest` worked", text)
        self.assertIn("--kind lesson", text)
        self.assertIn("--block-pattern '^pytest'", text)
        self.assertEqual(self.pending(), [])

    def test_other_session_or_core_gives_nothing(self):
        self.fail("pytest")
        self.assertIsNone(self.ok("uv run pytest", sid="other"))
        self.assertIsNone(self.ok("ls"))
        self.assertEqual(len(self.pending()), 1)

    def test_success_without_pending_creates_nothing(self):
        self.assertIsNone(self.ok("pytest"))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".claude")))

    def test_exit_code_failure_in_post_tool_use(self):
        out = self.ok("python -m pytest", response={"exit_code": 1, "stderr": "boom\nmore"})
        self.assertIsNone(out)
        self.assertEqual(self.pending()[0]["core"], "pytest")
        self.assertEqual(self.pending()[0]["exit_code"], 1)

    def test_same_command_twice(self):
        self.fail("make test")
        out = self.fail("make test")
        self.assertIn("This command failed twice: `make test`", self.ctx(out))

    def test_secret_not_on_disk(self):
        fake = "sk-" + "ant-" + "x1" * 20
        self.fail("pytest", error="auth failed with key " + fake)
        with open(os.path.join(self.root, ".claude", "memory", "pending_failures.json")) as f:
            self.assertNotIn(fake, f.read())
        self.fail("cat .env", error="whatever", sid="s2")
        self.assertEqual([i for i in self.pending() if i["session_id"] == "s2"][0]["error"],
                         "[not recorded]")

    def test_caps_at_20(self):
        for i in range(25):
            self.fail("cmd%d" % i, sid="s%d" % i)
        self.assertEqual(len(self.pending()), 20)

    def test_args_only_difference_no_lesson(self):
        self.fail("pytest tests/a")
        self.assertIsNone(self.ok("pytest tests/b"))
        self.assertEqual(len(self.pending()), 1)

    def test_git_never_lesson_and_subcommand_must_match(self):
        self.fail("git push")
        self.assertIsNone(self.ok("git -C . push"))
        self.fail("uv sync", sid="s2")
        self.assertIsNone(self.ok("uv run pytest", sid="s2"))
        self.fail("npm test", sid="s3")
        self.assertIsNone(self.ok("npx npm install", sid="s3"))
        self.fail("npm test", sid="s4")
        self.assertIsNotNone(self.ok("npx npm test", sid="s4"))

    def test_exit_code_line_parsed(self):
        self.fail("pytest", error="Exit code 2\n\nModuleNotFoundError: No module named flask")
        item = self.pending()[0]
        self.assertEqual(item["exit_code"], 2)
        self.assertEqual(item["error"], "ModuleNotFoundError: No module named flask")

    def test_masked_before_truncation(self):
        fake = "sk-" + "ant-" + "x1" * 20
        cmd = "echo " + "a " * 135 + fake
        self.assertGreater(len(cmd), 300)
        self.fail(cmd[:], error="e " * 95 + fake)
        with open(os.path.join(self.root, ".claude", "memory", "pending_failures.json")) as f:
            text = f.read()
        self.assertNotIn("sk-", text)
        self.assertNotIn("ant-x1", text)

    def test_core(self):
        sys.path.insert(0, SCRIPTS)
        import hook_post_tool
        for cmd, want in [("uv run pytest -q", "pytest"), ("python -m pytest", "pytest"),
                          ("pytest", "pytest"), ("FOO=1 ./run.sh x", "run.sh"),
                          ("python3 tools/build.py --x", "build.py"), (".venv/bin/pytest", "pytest")]:
            self.assertEqual(hook_post_tool.core(cmd), want, cmd)


class HooksJsonTests(unittest.TestCase):
    def test_hooks_json(self):
        p = os.path.join(SCRIPTS, "..", "hooks", "hooks.json")
        with open(p) as f:
            hooks = json.load(f)["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "UserPromptSubmit", "PreToolUse",
                                      "PostToolUse", "PostToolUseFailure"})
        for groups in hooks.values():
            for g in groups:
                for h in g["hooks"]:
                    script = h["command"].split("/scripts/")[1].rstrip('"')
                    self.assertTrue(os.path.exists(os.path.join(SCRIPTS, script)))


if __name__ == "__main__":
    unittest.main()
