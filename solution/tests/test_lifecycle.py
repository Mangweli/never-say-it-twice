import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import lifecycle  # noqa: E402
import nsit  # noqa: E402


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false"] + list(args), cwd=root, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def entry(eid, text, **kw):
    raw = {"text": text, "why": "because tests say so", "source": "user message", "kind": "rule",
           "scope": kw.pop("scope", {"global": True})}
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

    def init_repo(self):
        git(self.root, "init", "-q", "-b", "main")
        with open(os.path.join(self.root, ".git", "info", "exclude"), "a") as f:
            f.write(".claude/\n")
        self.write("src/a.py", "def hello_symbol():\n    pass\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "init")

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def put(self, *entries):
        nsit.save_entries(self.root, list(entries))

    def get(self, eid):
        return next(e for e in nsit.load_entries(self.root) if e["id"] == eid)


class CheckTests(Base):
    def test_date_retire(self):
        self.put(entry("r-0001", "old", ends_when={"type": "date", "value": "2020-01-01"}),
                 entry("r-0002", "future", ends_when={"type": "date", "value": "2999-01-01"}))
        res = lifecycle.check(self.root)
        self.assertEqual([r[0] for r in res["retired"]], ["r-0001"])
        self.assertEqual(self.get("r-0001")["status"], "retired")
        self.assertIn("ends_when date 2020-01-01 reached", self.get("r-0001")["status_reason"])
        self.assertEqual(self.get("r-0002")["status"], "active")

    def test_branch_merged(self):
        self.init_repo()
        self.put(entry("r-0001", "x", ends_when={"type": "branch_merged", "value": "session-refactor"}))
        git(self.root, "checkout", "-q", "-b", "session-refactor")
        self.write("src/b.py", "x = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        git(self.root, "checkout", "-q", "main")
        self.assertEqual(lifecycle.check(self.root)["retired"], [])
        self.assertEqual(self.get("r-0001")["status"], "active")
        git(self.root, "merge", "-q", "--no-ff", "-m", "Merge branch 'session-refactor'", "session-refactor")
        res = lifecycle.check(self.root)
        self.assertEqual([r[0] for r in res["retired"]], ["r-0001"])
        self.assertIn("branch session-refactor merged into main", self.get("r-0001")["status_reason"])

    def test_branch_deleted_after_merge(self):
        self.init_repo()
        self.put(entry("r-0001", "x", ends_when={"type": "branch_merged", "value": "session-refactor"}))
        git(self.root, "checkout", "-q", "-b", "session-refactor")
        self.write("src/b.py", "x = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "-m", "Merge branch 'session-refactor'", "session-refactor")
        git(self.root, "branch", "-q", "-D", "session-refactor")
        self.assertEqual([r[0] for r in lifecycle.check(self.root)["retired"]], ["r-0001"])

    def test_fresh_branch_not_retired(self):
        self.init_repo()
        self.put(entry("r-0001", "x", ends_when={"type": "branch_merged", "value": "session-refactor"}))
        git(self.root, "branch", "session-refactor")
        self.assertEqual(lifecycle.check(self.root)["retired"], [])

    def test_deleted_branch_needs_exact_name(self):
        self.init_repo()
        self.put(entry("r-0001", "x", ends_when={"type": "branch_merged", "value": "session"}))
        git(self.root, "checkout", "-q", "-b", "session-refactor")
        self.write("src/b.py", "x = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "work")
        git(self.root, "checkout", "-q", "main")
        git(self.root, "merge", "-q", "--no-ff", "-m", "Merge branch 'session-refactor'", "session-refactor")
        git(self.root, "branch", "-q", "-D", "session-refactor")
        self.assertEqual(lifecycle.check(self.root)["retired"], [])

    def test_dotted_name_anchor_uses_grep(self):
        self.init_repo()
        self.write("src/a.py", "app.config = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "cfg")
        self.put(entry("r-0001", "x", anchors=["app.config"]), entry("r-0002", "y", anchors=["app.gone_zz"]))
        self.assertEqual([r[0] for r in lifecycle.check(self.root)["stale"]], ["r-0002"])

    def test_own_files_and_untracked_in_grep(self):
        self.init_repo()
        self.put(entry("r-0001", "mentions only_here_zz", ends_when={"type": "symbol_gone", "value": "only_here_zz"}),
                 entry("r-0002", "y", ends_when={"type": "symbol_gone", "value": "untracked_zz"}))
        self.write("CLAUDE.md", "only_here_zz\n")
        self.write("new_untracked.py", "untracked_zz = 1\n")
        res = lifecycle.check(self.root)
        self.assertEqual([r[0] for r in res["retired"]], ["r-0001"])

    def test_file_gone(self):
        self.write("docs/x.rst", "x")
        self.put(entry("r-0001", "x", ends_when={"type": "file_gone", "value": "docs/x.rst"}))
        self.assertEqual(lifecycle.check(self.root)["retired"], [])
        os.remove(os.path.join(self.root, "docs/x.rst"))
        self.assertEqual([r[0] for r in lifecycle.check(self.root)["retired"]], ["r-0001"])

    def test_symbol_gone(self):
        self.init_repo()
        self.put(entry("r-0001", "x", ends_when={"type": "symbol_gone", "value": "hello_symbol"}),
                 entry("r-0002", "y", ends_when={"type": "symbol_gone", "value": "no_such_name_zz"}))
        res = lifecycle.check(self.root)
        self.assertEqual([r[0] for r in res["retired"]], ["r-0002"])
        self.assertIn("no longer appears in the code", self.get("r-0002")["status_reason"])

    def test_anchor_stale_then_revived(self):
        self.init_repo()
        self.write("src/debughelpers.py", "x = 1\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "add")
        self.put(entry("r-0001", "keep helpers tidy", scope={"paths": ["src/debughelpers.py"]},
                       anchors=["src/debughelpers.py"]))
        self.assertEqual(lifecycle.check(self.root), {"retired": [], "stale": [], "revived": []})
        git(self.root, "mv", "src/debughelpers.py", "src/debug_helpers.py")
        git(self.root, "commit", "-q", "-m", "rename")
        res = lifecycle.check(self.root)
        self.assertEqual([r[0] for r in res["stale"]], ["r-0001"])
        self.assertEqual(self.get("r-0001")["status"], "stale")
        self.assertIn("src/debughelpers.py no longer exists", self.get("r-0001")["status_reason"])
        git(self.root, "mv", "src/debug_helpers.py", "src/debughelpers.py")
        res = lifecycle.check(self.root)
        self.assertEqual([r[0] for r in res["revived"]], ["r-0001"])
        self.assertEqual(self.get("r-0001")["status"], "active")
        with open(os.path.join(self.root, nsit.EVENTS)) as f:
            events = f.read()
        self.assertIn('"stale"', events)
        self.assertIn('"revived"', events)

    def test_not_a_git_repo(self):
        self.put(entry("r-0001", "x", ends_when={"type": "branch_merged", "value": "b"}),
                 entry("r-0002", "y", ends_when={"type": "symbol_gone", "value": "zzz"}),
                 entry("r-0003", "z", scope={"paths": ["gone.txt"]}, anchors=["gone.txt"]))
        res = lifecycle.check(self.root)
        self.assertEqual(res["retired"], [])
        self.assertEqual([r[0] for r in res["stale"]], ["r-0003"])

    def test_nothing_changed_writes_nothing(self):
        self.put(entry("r-0001", "x"))
        path = os.path.join(self.root, nsit.ENTRIES)
        before = os.stat(path).st_mtime_ns
        lifecycle.check(self.root)
        self.assertEqual(os.stat(path).st_mtime_ns, before)


class LintTests(Base):
    def test_duplicate(self):
        self.put(entry("r-0001", "new tests go in tests/ as plain pytest functions"),
                 entry("r-0002", "every new test goes in tests/ as plain pytest functions"))
        res = lifecycle.lint(self.root)
        self.assertEqual([r["type"] for r in res], ["duplicate"])
        self.assertEqual(res[0]["ids"], ["r-0001", "r-0002"])

    def test_contradiction(self):
        self.put(entry("r-0001", "tests use pytest classes"),
                 entry("r-0002", "never use pytest classes"))
        res = lifecycle.lint(self.root)
        self.assertEqual([r["type"] for r in res], ["contradiction"])

    def test_clean(self):
        self.put(entry("r-0001", "docs use reStructuredText", scope={"paths": ["docs/**"]}),
                 entry("r-0002", "never run git push --force"))
        self.assertEqual(lifecycle.lint(self.root), [])

    def test_missing(self):
        bad = entry("r-0001", "x")
        bad["why"] = ""
        bad["scope"] = {"paths": [], "tasks": [], "global": False}
        self.put(bad)
        res = lifecycle.lint(self.root)
        self.assertEqual(res[0]["type"], "missing")
        self.assertIn("why", res[0]["detail"])
        self.assertIn("scope", res[0]["detail"])


class CliTests(Base):
    def test_cli(self):
        self.put(entry("r-0001", "x"))
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "lifecycle.py")
        out = subprocess.run([sys.executable, script, "--project", self.root, "lint"],
                             stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(json.loads(out.stdout), [])


if __name__ == "__main__":
    unittest.main()
