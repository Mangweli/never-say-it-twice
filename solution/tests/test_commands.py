import os
import subprocess
import sys
import unittest

PLUGIN = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def frontmatter(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert text.startswith("---\n"), path
    return text.split("---\n", 2)[1], text


class CommandFiles(unittest.TestCase):
    def check(self, rel):
        path = os.path.join(PLUGIN, rel)
        self.assertTrue(os.path.isfile(path), rel)
        fm, text = frontmatter(path)
        self.assertIn("description:", fm)
        self.assertIn("nsit.py", text)
        return fm, text

    def test_commands(self):
        for name in ("remember", "forget", "rules", "tidy"):
            fm, text = self.check("commands/%s.md" % name)
            self.assertIn("argument-hint:", fm)
            self.assertIn("$ARGUMENTS", text)

    def test_agent(self):
        fm, text = self.check("agents/memory-curator.md")
        self.assertIn("name: memory-curator", fm)
        self.assertIn("model: haiku", fm)
        self.assertIn("tools: Read, Bash", fm)

    def test_dry_run(self):
        r = subprocess.run([sys.executable, os.path.join(PLUGIN, "scripts", "run_scenarios.py"), "--dry-run"],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("[8]", r.stdout)
        self.assertNotIn("sk-ant", r.stdout)


if __name__ == "__main__":
    unittest.main()
