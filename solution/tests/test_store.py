import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
sys.path.insert(0, SCRIPTS)
import nsit  # noqa: E402

FIELDS = {"id", "kind", "text", "why", "who", "when", "source", "scope", "ends_when",
          "anchors", "block", "breaches", "used", "status", "status_reason", "supersedes"}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d = self._tmp.name
        self.addCleanup(self._tmp.cleanup)

    def run_nsit(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = nsit.main(["--project", self.d] + list(argv))
        return code, out.getvalue(), err.getvalue()

    def save(self, text, why="because we agreed", source="user said so", *extra):
        return self.run_nsit("save", "--text", text, "--why", why, "--source", source, *extra)

    def path(self, *parts):
        return os.path.join(self.d, *parts)

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8") as f:
            return f.read()

    def entries(self):
        return json.loads(self.read(".claude", "memory", "entries.json"))["entries"]

    def events(self):
        return [json.loads(line) for line in self.read(".claude", "memory", "events.jsonl").splitlines()]


class SaveTests(Base):
    def test_missing_why_rejected(self):
        code, _, err = self.run_nsit("save", "--text", "Do X", "--source", "s", "--global")
        self.assertEqual(code, 2)
        self.assertIn("nsit: not saved:", err)
        self.assertFalse(os.path.exists(self.path(".claude", "memory", "entries.json")))
        self.assertEqual(self.events()[0]["type"], "rejected")

    def test_missing_scope_rejected(self):
        code, _, err = self.save("Do X")
        self.assertEqual(code, 2)
        self.assertIn("scope: give --path, --task or --global", err)

    def test_bad_ends_date_rejected(self):
        code, _, _ = self.save("Do X", "w", "s", "--global", "--ends-type", "date",
                               "--ends-value", "tomorrow")
        self.assertEqual(code, 2)

    def test_block_needs_both(self):
        code, _, err = self.save("Do X", "w", "s", "--global", "--block-tool", "Bash")
        self.assertEqual(code, 2)

    def test_path_scoped_save(self):
        code, out, err = self.save("Do not edit sessions.py", "Jo is rewriting it", "quote",
                                   "--path", "src/flask/sessions.py", "--ends-type",
                                   "branch_merged", "--ends-value", "session-refactor",
                                   "--block-tool", "Edit|Write", "--block-pattern",
                                   "src/flask/sessions.py")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), {"action": "saved", "id": "r-0001", "masked": 0, "warnings": []})
        e = self.entries()[0]
        self.assertEqual(set(e), FIELDS)
        self.assertEqual(e["id"], "r-0001")
        self.assertEqual(e["scope"]["paths"], ["src/flask/sessions.py"])
        self.assertEqual(e["anchors"], ["src/flask/sessions.py"])
        self.assertEqual(e["ends_when"], {"type": "branch_merged", "value": "session-refactor"})
        self.assertEqual(e["used"], 0)
        rule = self.read(".claude", "rules", "nsit-r-0001.md")
        self.assertTrue(rule.startswith('---\npaths:\n  - "src/flask/sessions.py"\n---\n'))
        self.assertIn("- Ends when: branch_merged session-refactor", rule)
        self.assertIn("- Block: Edit|Write matching src/flask/sessions.py", rule)
        self.assertFalse(os.path.exists(self.path("CLAUDE.md")))

    def test_dir_path_gets_glob(self):
        self.save("Docs use rst", "w", "s", "--path", "docs/")
        self.assertEqual(self.entries()[0]["scope"]["paths"], ["docs/**"])
        os.makedirs(self.path("pkg"))
        self.save("Other thing entirely here", "w", "s", "--path", self.path("pkg"))
        self.assertEqual(self.entries()[1]["scope"]["paths"], ["pkg/**"])

    def test_json_input_and_override(self):
        raw = {"text": "From json", "why": "w", "source": "s", "scope": {"global": True}}
        fn = self.path("in.json")
        with open(fn, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        code, _, err = self.run_nsit("save", "--json", fn, "--kind", "lesson")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.entries()[0]["kind"], "lesson")


class GlobalTests(Base):
    def test_global_block_preserves_existing(self):
        original = "# My project\n\nSome rules.\n"
        with open(self.path("CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(original)
        code, _, err = self.save("Run tests with uv run pytest", "env is managed", "user", "--global")
        self.assertEqual(code, 0, err)
        text = self.read("CLAUDE.md")
        self.assertTrue(text.startswith(original))
        self.assertIn(nsit.START, text)
        self.assertEqual(len([l for l in text.splitlines() if l.startswith("- ")]), 1)
        self.assertIn("Why: env is managed [r-0001]", text)

    def test_global_creates_claude_md(self):
        self.save("Run tests with uv run pytest", "env", "user", "--global")
        text = self.read("CLAUDE.md")
        self.assertTrue(text.startswith(nsit.START))
        self.assertTrue(text.rstrip("\n").endswith(nsit.END))

    def test_scenario_6_update_in_place(self):
        self.save("Tests use pytest classes.", "habit", "user said", "--global")
        code, out, _ = self.save("Tests are plain pytest functions, not classes.",
                                 "maintainers prefer it", "no, plain functions", "--global")
        self.assertEqual(json.loads(out)["action"], "updated")
        entries = self.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], "r-0001")
        self.assertIn("plain pytest functions", entries[0]["text"])
        self.assertEqual(entries[0]["supersedes"], "r-0001")
        self.assertNotIn("pytest classes.", self.read(".claude", "memory", "entries.json"))
        lines = [l for l in self.read("CLAUDE.md").splitlines() if l.startswith("- ")]
        self.assertEqual(len(lines), 1)
        ev = self.events()
        self.assertEqual([e["type"] for e in ev], ["saved", "updated"])
        self.assertEqual(ev[1]["old"]["text"], "Tests use pytest classes.")

    def test_replaces_forces_update(self):
        self.save("Tests use pytest classes.", "w", "s", "--global")
        code, out, _ = self.save("Completely different wording", "w2", "s2", "--global",
                                 "--replaces", "r-0001")
        self.assertEqual(json.loads(out)["action"], "updated")
        self.assertEqual(len(self.entries()), 1)
        code, _, err = self.save("x y z", "w", "s", "--global", "--replaces", "r-0099")
        self.assertEqual(code, 2)

    def test_same_block_pattern_matches(self):
        self.save("Never run git push", "w", "s", "--global", "--block-tool", "Bash",
                  "--block-pattern", "git push")
        code, out, _ = self.save("Pushing is forbidden here", "w", "s", "--global",
                                 "--block-tool", "Bash", "--block-pattern", "git push")
        self.assertEqual(json.loads(out)["action"], "updated")

    def test_cap(self):
        words = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel",
                 "india", "juliet", "kilo", "lima", "mike", "november", "oscar", "papa",
                 "quebec", "romeo", "sierra", "tango", "uniform", "victor", "whiskey",
                 "xray", "yankee", "zulu", "apple", "banana", "cherry", "damson"]
        for i, w in enumerate(words):
            code, _, err = self.save("Topic %s %sword %sthing" % (w, w, w), "reason", "src",
                                     "--global")
            self.assertEqual(code, 0, err)
        self.assertEqual(len(self.entries()), 30)
        block = self.read("CLAUDE.md").splitlines()
        self.assertLessEqual(len(block), 25)
        self.assertEqual(block[0], nsit.START)
        self.assertEqual(block[-1], nsit.END)
        self.assertTrue(any(re.match(r"- \(\d+ more:", l) for l in block))

    def test_forget(self):
        self.save("Docs use rst", "w", "s", "--path", "docs/")
        self.save("Run tests with uv run pytest", "env", "user", "--global")
        self.assertTrue(os.path.exists(self.path(".claude", "rules", "nsit-r-0001.md")))
        code, _, err = self.run_nsit("forget", "r-0001", "--reason", "no longer true")
        self.assertEqual(code, 0, err)
        e = self.entries()[0]
        self.assertEqual(e["status"], "retired")
        self.assertTrue(e["status_reason"].startswith("forgotten by user: no longer true ("))
        self.assertFalse(os.path.exists(self.path(".claude", "rules", "nsit-r-0001.md")))
        self.assertEqual(self.events()[-1]["type"], "retired")
        self.run_nsit("forget", "r-0002", "--reason", "gone")
        self.assertNotIn(nsit.START, self.read("CLAUDE.md"))
        code, _, err = self.run_nsit("forget", "r-0099", "--reason", "x")
        self.assertEqual(code, 2)

    def test_forget_keeps_other_rule_files(self):
        os.makedirs(self.path(".claude", "rules"))
        with open(self.path(".claude", "rules", "mine.md"), "w", encoding="utf-8") as f:
            f.write("mine\n")
        self.save("Docs use rst", "w", "s", "--path", "docs/")
        self.run_nsit("forget", "r-0001", "--reason", "x")
        self.assertTrue(os.path.exists(self.path(".claude", "rules", "mine.md")))

    def test_render_idempotent(self):
        self.save("Docs use rst", "w", "s", "--path", "docs/")
        self.save("Run tests with uv run pytest", "env", "user", "--global")
        files = [self.path("CLAUDE.md"), self.path(".claude", "rules", "nsit-r-0001.md")]
        before = [(self.read(os.path.relpath(f, self.d)), os.stat(f).st_mtime_ns) for f in files]
        code, out, _ = self.run_nsit("render")
        self.assertEqual((code, out), (0, ""))
        after = [(self.read(os.path.relpath(f, self.d)), os.stat(f).st_mtime_ns) for f in files]
        self.assertEqual(before, after)


class ListTests(Base):
    def test_list_path_filter(self):
        self.save("Docs use rst", "w", "s", "--path", "docs/")
        self.save("Flask source rule here", "w", "s", "--path", "src/flask/app.py")
        self.save("Run tests with uv run pytest", "env", "user", "--global")
        _, out, _ = self.run_nsit("list", "--path", "docs/index.rst", "--json")
        ids = [e["id"] for e in json.loads(out)]
        self.assertEqual(ids, ["r-0001", "r-0003"])
        _, out, _ = self.run_nsit("list", "--path", "src/flask/app.py", "--json")
        self.assertEqual([e["id"] for e in json.loads(out)], ["r-0002", "r-0003"])

    def test_list_text_and_all(self):
        self.save("Docs use rst", "w", "s", "--path", "docs/")
        self.run_nsit("forget", "r-0001", "--reason", "x")
        _, out, _ = self.run_nsit("list")
        self.assertEqual(out, "")
        _, out, _ = self.run_nsit("list", "--all")
        self.assertIn("r-0001 [rule, retired] Docs use rst", out)
        self.assertIn("    why: w", out)
        self.assertIn("    status_reason: forgotten by user: x", out)


class RobustnessTests(Base):
    def test_corrupt_entries_stop_every_command(self):
        os.makedirs(self.path(".claude", "memory"))
        fn = self.path(".claude", "memory", "entries.json")
        with open(fn, "w", encoding="utf-8") as f:
            f.write("{not json")
        with self.assertRaises(nsit.StoreError):
            nsit.load_entries(self.d)
        for argv in (["save", "--text", "x", "--why", "w", "--source", "s", "--global"],
                     ["save", "--text", "x"],
                     ["forget", "r-0001", "--reason", "x"],
                     ["render"], ["list"]):
            code, out, err = self.run_nsit(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("entries.json is unreadable; fix or move it, nothing was changed", err)
        self.assertEqual(self.read(".claude", "memory", "entries.json"), "{not json")
        self.assertFalse(os.path.exists(self.path(".claude", "memory", "events.jsonl")))
        self.assertFalse(os.path.exists(self.path("CLAUDE.md")))

    def test_claude_md_with_user_secret_left_alone(self):
        fake = "-----BEGIN " + "RSA PRIVATE KEY-----"
        original = "# Notes\n" + fake + "\n"
        with open(self.path("CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(original)
        code, _, err = self.save("Run tests with uv run pytest", "env", "user", "--global")
        self.assertEqual(code, 0)
        self.assertIn("nsit: CLAUDE.md not updated", err)
        self.assertEqual(self.read("CLAUDE.md"), original)
        self.assertIn("claude_md_skipped", [e["type"] for e in self.events()])

    def test_newline_after_keyword_in_user_text_keeps_markers(self):
        with open(self.path("CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write("Notes\nUse the password:\n")
        self.save("Run tests with uv run pytest", "env", "user", "--global")
        self.save("Docs are written in plain restructuredtext", "style", "user", "--global")
        text = self.read("CLAUDE.md")
        self.assertTrue(text.startswith("Notes\nUse the password:\n"))
        self.assertEqual(text.count(nsit.START), 1)
        self.assertEqual(text.count(nsit.END), 1)
        self.assertEqual(len([l for l in text.splitlines() if l.startswith("- ")]), 2)

    def test_rule_text_ending_in_token_equals_masks_next_line(self):
        # the value of "token =" may be on the next line, so the filter masks that line
        self.save("Never log the token =", "reason here", "user said", "--path", "src/a.py")
        rule = self.read(".claude", "rules", "nsit-r-0001.md")
        self.assertIn("# Rule: Never log the token =\n", rule)
        self.assertTrue(rule.startswith("---\npaths:"))
        self.assertNotIn("reason here", rule)

    def test_claude_md_unreadable_is_never_replaced(self):
        raw = b"\xff\xfe not utf-8 \xff\n"
        with open(self.path("CLAUDE.md"), "wb") as f:
            f.write(raw)
        code, out, err = self.save("Run tests with uv run pytest", "env", "user", "--global")
        self.assertEqual(code, 0)
        with open(self.path("CLAUDE.md"), "rb") as f:
            self.assertEqual(f.read(), raw)
        self.assertIn("cannot be read", err)
        self.assertEqual(len(json.loads(out)["warnings"]), 1)
        skipped = [e for e in self.events() if e["type"] == "claude_md_skipped"]
        self.assertEqual(skipped[0]["reason"], "unreadable")

    def test_render_leaves_user_text_that_looks_secret(self):
        original = "# Notes\n" + "pass" + "word: hunter2hunter2\n"
        with open(self.path("CLAUDE.md"), "w", encoding="utf-8") as f:
            f.write(original)
        code, out, err = self.save("Run tests with uv run pytest", "env", "user", "--global")
        self.assertEqual(code, 0)
        self.assertIn("text outside the nsit block looks like a secret", err)
        self.assertEqual(self.read("CLAUDE.md"), original)
        self.assertEqual(len(json.loads(out)["warnings"]), 1)
        self.assertEqual(self.events()[-1]["type"], "claude_md_skipped")

    def test_save_warnings_empty_by_default(self):
        _, out, _ = self.save("Use X", "w", "s", "--global")
        self.assertEqual(json.loads(out)["warnings"], [])

    def test_no_warnings_under_python_w_error(self):
        import subprocess
        proc = subprocess.run(
            [sys.executable, "-W", "error", os.path.join(SCRIPTS, "nsit.py"), "--project", self.d,
             "save", "--text", "Use X", "--why", "w", "--source", "s", "--global"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""), proc.stderr)

    def test_bare_list_accepted(self):
        os.makedirs(self.path(".claude", "memory"))
        with open(self.path(".claude", "memory", "entries.json"), "w", encoding="utf-8") as f:
            f.write("[]")
        self.assertEqual(nsit.load_entries(self.d), [])

    def test_persist_is_the_only_serialiser(self):
        with open(os.path.join(SCRIPTS, "nsit.py"), encoding="utf-8") as f:
            src = f.read()
        for name in ("save_entries", "log_event"):
            body = src.split("def %s(" % name)[1].split("\ndef ")[0]
            self.assertNotIn("json.dumps", body)
            self.assertIn("persist(", body)

    def test_no_unfiltered_writes_in_source(self):
        for fname in ("nsit.py", "secrets_filter.py"):
            with open(os.path.join(SCRIPTS, fname), encoding="utf-8") as f:
                lines = f.read().splitlines()
            in_persist = False
            for line in lines:
                if line.startswith("def "):
                    in_persist = line.startswith("def persist(")
                writes = re.search(r"""\b(?:open|fdopen)\(.*["'](?:[rwax]?[wax][+b]?)["']""", line)
                if writes or "write_text" in line or "write_bytes" in line:
                    self.assertTrue(in_persist,
                                    "write outside persist: " + line)
            # f.write must also only appear inside persist
            in_persist = False
            for line in lines:
                if line.startswith("def "):
                    in_persist = line.startswith("def persist(")
                if re.search(r"\.write\(", line) and not in_persist:
                    self.assertIn("sys.stderr.write", line, "write outside persist: " + line)


if __name__ == "__main__":
    unittest.main()
