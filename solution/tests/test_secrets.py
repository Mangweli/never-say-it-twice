import contextlib
import io
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import nsit  # noqa: E402
import secrets_filter  # noqa: E402

_rnd = random.Random(1)
_RANDOM40 = "".join(_rnd.choice("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
                    for _ in range(40))
_RANDOM40 = "Q7" + _RANDOM40[2:]  # make sure it has a letter and a digit

# (name, full fake secret, the sensitive part that must never reach disk)
_PEM = "-----BEGIN " + "RSA PRIVATE KEY-----"
_BEARER_VAL = "abc.DEF_123-xyz~987654321"
_SECRETS = [
    ("sk", "sk-" + "ant-" + "x" * 30, "sk-" + "ant-" + "x" * 30),
    ("gh", "gh" + "p_" + "A1" * 18, "gh" + "p_" + "A1" * 18),
    ("aws", "AK" + "IA" + "ABCDEFGH12345678", "AK" + "IA" + "ABCDEFGH12345678"),
    ("slack", "xo" + "xb-" + "1234567890-abc", "xo" + "xb-" + "1234567890-abc"),
    ("pem", _PEM, _PEM),
    ("url", "https://" + "user" + ":" + "pa55word" + "@example.com/x", "pa55word"),
    ("bearer", "Bear" + "er " + _BEARER_VAL, _BEARER_VAL),
    ("assign", "password" + "=" + "hunter2hunter2", "hunter2hunter2"),
    ("dbpass", "DB_PASS" + "WORD=" + "s3cr3tvalue", "s3cr3tvalue"),
    ("phrase", "the api key is " + "Zx9" * 4, "Zx9" * 4),
    ("random", _RANDOM40, _RANDOM40),
    ("ghpat", "github_" + "pat_" + "A1b2" * 6, "github_" + "pat_" + "A1b2" * 6),
    ("json", '{"password": "' + "hunter2hunter2" + '"}', "hunter2hunter2"),
    ("yamlq", "'api_" + "key': '" + "abc12345xyz" + "'", "abc12345xyz"),
    ("redis", "redis://" + ":" + "pw12345" + "@h/0", "pw12345"),
    ("quoted", "password" + ': "correct horse battery staple"', "horse"),
    ("flag", "run --pass" + "word " + "hunter2hunter2", "hunter2hunter2"),
    ("dbpass2", "DB_" + "PASS=" + "abc12345", "abc12345"),
    ("jwt", "ey" + "Jhbgci" + "." + "ey" + "Jzdwii" + "." + "sig_part-1", "sig_part-1"),
    ("basic", "Authorization: Ba" + "sic " + "dTpwYXNz", "dTpwYXNz"),
    ("phraseq", "my password is " + '"hunter two"', "hunter two"),
]


_BS = "\\"
_Q = '"'
_ESCAPED = [
    ("esc1", "curl -d " + _Q + "{" + _BS + _Q + "pass" + "word" + _BS + _Q + ": " + _BS + _Q
     + "hunter2x" + _BS + _Q + "}" + _Q, "hunter2x"),
    ("esc2", "export PASS" + "WORD=" + _BS + _Q + "hunter2x" + _BS + _Q, "hunter2x"),
    ("esc3", "{" + _BS + _Q + "api_" + "key" + _BS + _Q + ":" + _BS + _Q + "abcdef12" + _BS + _Q + "}",
     "abcdef12"),
    ("esc4", "--pass" + "word " + _BS + _Q + "hunter2x" + _BS + _Q, "hunter2x"),
    ("esc5", "pass" + "word=" + _BS + "'hunter2x" + _BS + "'", "hunter2x"),
    ("esc6", "the pass" + "word is " + _BS + _Q + "hunter2x" + _BS + _Q, "hunter2x"),
]
_SECRETS += _ESCAPED
_SECRETS += [
    ("flag_db", "--db-" + "password " + "hunter2x", "hunter2x"),
    ("flag_cs", "--client-" + "secret " + "hunter2x", "hunter2x"),
    ("flag_at", "--auth-" + "token " + "hunter2x", "hunter2x"),
    ("flag_tab", "--pass" + "word\t" + "hunter2x", "hunter2x"),
    ("curl_u", "curl -u " + "alice:" + "hunter2x", "hunter2x"),
    ("curl_user", "curl --user " + "alice:" + "hunter2x", "hunter2x"),
    ("stripe", "sk_" + "live_" + "A1b2C3d4E5f6", "A1b2C3d4E5f6"),
    ("gitlab", "glp" + "at-" + "A1b2C3d4E5f6G7h8", "A1b2C3d4E5f6G7h8"),
    ("hf", "hf" + "_" + "A1b2C3d4E5" * 3, "A1b2C3d4E5" * 3),
    ("sendgrid", "SG" + "." + "A1b2C3d4E5f6G7h8" + "." + "H1i2J3k4L5m6N7o8", "H1i2J3k4L5m6N7o8"),
    ("authhdr", "Authorization: " + "tok" + "en " + "abcd1234efgh", "abcd1234efgh"),
    ("phrase_colon", "the pass" + "word is: " + "hunter2hunter2", "hunter2hunter2"),
    ("auth_kw", "au" + "th=" + "abc12345", "abc12345"),
    ("cred_kw", "cre" + "dentials: " + "abc12345", "abc12345"),
]


def run(project, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = nsit.main(["--project", project] + argv)
    return code, out.getvalue(), err.getvalue()


def all_disk_text(project):
    chunks = []
    for base, _dirs, files in os.walk(project):
        for name in files:
            with open(os.path.join(base, name), encoding="utf-8") as f:
                chunks.append(f.read())
    return "\n".join(chunks)


class MaskTests(unittest.TestCase):
    def test_each_secret_is_masked(self):
        for name, full, needle in _SECRETS:
            with self.subTest(name):
                masked, n = secrets_filter.mask("note: " + full + " end")
                self.assertGreaterEqual(n, 1)
                self.assertNotIn(needle, masked)
                self.assertIn(secrets_filter.MASK, masked)

    def test_full_private_key_block(self):
        block = _PEM + "\nMIIabc123\n-----END " + "RSA PRIVATE KEY-----"
        masked, n = secrets_filter.mask("a " + block + " b")
        self.assertEqual(masked, "a " + secrets_filter.MASK + " b")
        self.assertEqual(n, 1)

    def test_escaped_quote_forms_are_masked(self):
        for name, full, needle in _ESCAPED:
            with self.subTest(name):
                masked, n = secrets_filter.mask(full)
                self.assertGreaterEqual(n, 1)
                self.assertNotIn(needle, masked)

    def test_rest_of_line_leaks_from_review(self):
        _pw, _pwd, _tk, _sec = "pass" + "word", "p" + "wd", "to" + "ken", "sec" + "ret"
        cases = [
            (_pw + '="pa' + "'" + 'ssword123"', "ssword123"),
            (_pw.upper() + ': "my pa' + "'" + 'ss word"', "ss word"),
            (_pwd + "='ab" + '"' + "cdefghij'", "cdefghij"),
            (_sec + ': "it' + "'" + 's a secret!"', "a secret!"),
            (_pw + "=Pa" + "\\" + "ss1234", "ss1234"),
            (_pw + ": abc" + "\\" + "def123456", "def123456"),
            (_pw + "=hunter22" + "\\" + "!x", "!x"),
            (_tk + ': "ab' + "\\" + '"cdefghij"', "cdefghij"),
            (_sec + ' = "a' + "\\" + '"b' + "\\" + '"cdefgh"', "cdefgh"),
            (_pw + "=abcdefg(secretval)", "secretval"),
            (_pw + "=my(pass)word", "(pass)"),
        ]
        for text, needle in cases:
            with self.subTest(text):
                masked, n = secrets_filter.mask("a " + text)
                self.assertEqual(n, 1)
                self.assertNotIn(needle, masked)
                self.assertTrue(masked.endswith(secrets_filter.MASK), masked)

    def test_rest_of_line_exemptions_unchanged(self):
        for text in [(("to" + "ken") + ": str"), "pass" + "word = input()",
                     "self." + "to" + "ken = " + "to" + "ken", "pass = True",
                     "sec" + 'ret = os.environ["X"]', "api_" + 'key = os.getenv("API_KEY")',
                     "pass" + "word = getpass.getpass()", "pass" + 'word = ""']:
            with self.subTest(text):
                self.assertEqual(secrets_filter.mask(text), (text, 0))

    def test_rest_of_line_stops_at_newline_and_is_idempotent(self):
        text = "pass" + "word=hunter2hunter2\nnext line stays"
        masked, n = secrets_filter.mask(text)
        self.assertEqual(masked, "pass" + "word=" + secrets_filter.MASK + "\nnext line stays")
        self.assertEqual(secrets_filter.mask(masked), (masked, 0))
        again = "pass" + "word: " + '"' + secrets_filter.MASK + '"'
        self.assertEqual(secrets_filter.mask(again)[1], 0)

    def test_unterminated_private_key_masks_to_end(self):
        text = "see " + _PEM + "\nMIIabc\nmore lines"
        self.assertEqual(secrets_filter.mask(text), ("see " + secrets_filter.MASK, 1))

    def test_value_on_the_next_line_is_masked(self):
        pw, M = "pass" + "word", secrets_filter.MASK
        cases = [
            ("the " + pw + " is\nhunter2", "hunter2"),
            (pw + ":\n  hunter2", "hunter2"),
            (pw + ' = (\n "hunter2abc"\n)', "hunter2abc"),
            (pw + ' = """\nhunter2\n"""', "hunter2"),
            (pw + " = [\n  hunter2abc\n]", "hunter2abc"),
            (pw + " = \\\nhunter2abc", "hunter2abc"),
            (pw + ":\n\n   hunter2", "hunter2"),
        ]
        for text, needle in cases:
            with self.subTest(text):
                masked, n = secrets_filter.mask(text)
                self.assertGreaterEqual(n, 1)
                self.assertNotIn(needle, masked)
                self.assertEqual(secrets_filter.mask(masked)[0], masked)
        masked, _ = secrets_filter.mask(pw + ":\nhunter2\nthird line stays")
        self.assertEqual(masked, pw + ":\n" + M + "\nthird line stays")
        # a value on the same line does not reach into the next line
        masked, _ = secrets_filter.mask(pw + "=hunter2hunter2\nnext line stays")
        self.assertEqual(masked, pw + "=" + M + "\nnext line stays")
        # our own block markers are never masked as a "next line"
        text = "Use the " + pw + ":\n\n<!-- nsit:start -->\n- x\n<!-- nsit:end -->"
        self.assertEqual(secrets_filter.mask(text)[1], 0)

    def test_exemptions_must_match_the_whole_rest(self):
        pw, sec = "pass" + "word", "sec" + "ret"
        masked_cases = [
            pw + ' = os.environ["X"] or "hunter2hunter2"',
            pw + ' = os.getenv("X") or "hunter2hunter2"',
            sec + '=config.get("a", "hunter22")',
            pw + ' = getenv("X","hunter22")',
            pw + ' = input() + "hunter2"',
            pw + ' = getpass()+"hunter22"',
            pw + ' = os.environ["X"] + "hunter22"',
            pw + ' = os.environ["X"] if a else "hunter22"',
            sec + ' = os.environ["X"]  # real: hunter22',
            pw + ' = settings.PW or "hunter22"',
            pw + ' = settings.x("hunter22")',
            pw + " = admin",
            pw + ' = config["hunter22"]',
            pw + ' = getenv("hunter22")',
            pw + ' = input("hunter22")',
            sec + ": settings.SECRET_hunter2x",
        ]
        for text in masked_cases:
            with self.subTest(text):
                masked, n = secrets_filter.mask(text)
                self.assertEqual(n, 1)
                self.assertTrue(masked.endswith(secrets_filter.MASK), masked)
        exempt = ["to" + "ken: str", pw + " = input()", "self.to" + "ken = to" + "ken", "pass = True",
                  sec + ' = os.environ["X"]', "api_" + 'key = os.getenv("API_KEY")',
                  pw + " = getpass.getpass()", sec + ": settings.SECRET_NAME",
                  pw + " = self.value", "to" + "ken = null", pw + " = pwd", pw + ' = ""']
        for text in exempt:
            with self.subTest(text):
                self.assertEqual(secrets_filter.mask(text), (text, 0))

    def test_fullwidth_separators_and_zero_width_characters(self):
        pw = "pass" + "word"
        for text in [pw + "\uff1dhunter2hunter2", pw + "\uff1a hunter2hunter2",
                     "the " + pw + " \uff1d hunter2hunter2"]:
            with self.subTest(text):
                masked, n = secrets_filter.mask(text)
                self.assertEqual(n, 1)
                self.assertNotIn("hunter2", masked)
        zw = "\u200b\u200c\u200d\ufeff"
        masked, n = secrets_filter.mask("pass" + zw[0] + "word=hunter2hunter2" + zw[3])
        self.assertEqual((masked, n), (pw + "=" + secrets_filter.MASK, 1))
        self.assertEqual(secrets_filter.mask("a" + zw + "b")[0], "ab")

    def test_url_password_with_at_sign(self):
        text = "postgres://" + "bob:hu@nter22@" + "host/db"
        masked, n = secrets_filter.mask(text)
        self.assertEqual(masked, "postgres://" + secrets_filter.MASK + "@host/db")
        self.assertNotIn("nter22", masked)
        self.assertEqual(secrets_filter.mask("redis://" + ":pw1@h/0")[0],
                         "redis://" + secrets_filter.MASK + "@h/0")
        self.assertEqual(secrets_filter.mask("see https://example.com/a@b")[1], 0)

    def test_curl_attached_and_quoted_user(self):
        M = secrets_filter.MASK
        self.assertEqual(secrets_filter.mask("curl -ubob:" + "hunter22 x")[0], "curl -ubob:" + M + " x")
        self.assertEqual(secrets_filter.mask('curl -u "bob:' + 'hunter 22" x')[0],
                         'curl -u "bob:' + M + '" x')
        self.assertEqual(secrets_filter.mask("curl -u 'bob:" + "hunter 22' x")[0],
                         "curl -u 'bob:" + M + "' x")
        self.assertEqual(secrets_filter.mask("curl --user bob:" + "hunter22 x")[0],
                         "curl --user bob:" + M + " x")

    def test_yaml_block_scalars_and_comments(self):
        pw, M = "pass" + "word", secrets_filter.MASK
        for ind in ["|", ">", "|-", ">-", "|+", ">+", "# real value below", "#"]:
            with self.subTest(ind):
                masked, n = secrets_filter.mask(pw + ": " + ind + "\n  hunter2hunter2\nafter: x")
                self.assertEqual(masked, pw + ": " + ind + "\n  " + M + "\nafter: x")
                self.assertEqual(secrets_filter.mask(masked)[0], masked)

    def test_xml_tags(self):
        M = secrets_filter.MASK
        for tag in ["pass" + "word", "Secret", "api_" + "key", "Access-Key", "client_" + "secret"]:
            with self.subTest(tag):
                text = "<%s>hunter2 x</%s>" % (tag, tag)
                self.assertEqual(secrets_filter.mask(text), ("<%s>%s</%s>" % (tag, M, tag), 1))
        self.assertEqual(secrets_filter.mask("<name>hunter2</name>")[1], 0)

    def test_sshpass(self):
        M = secrets_filter.MASK
        self.assertEqual(secrets_filter.mask("sshpass -p " + "hunter22 ssh host")[0],
                         "sshpass -p " + M + " ssh host")
        self.assertEqual(secrets_filter.mask("sshpass -p" + "hunter22 ssh host")[0],
                         "sshpass -p" + M + " ssh host")
        self.assertEqual(secrets_filter.mask("sshpass -p '" + "hunter 22' ssh host")[0],
                         "sshpass -p '" + M + "' ssh host")
        self.assertEqual(secrets_filter.mask("ssh -p 2222 host")[1], 0)

    def test_pgp_private_key_block_header(self):
        header = "-----BEGIN " + "PGP PRIVATE KEY BLOCK-----"
        end = "-----END " + "PGP PRIVATE KEY BLOCK-----"
        self.assertEqual(secrets_filter.mask("a " + header + "\nabc\n" + end + " b"),
                         ("a " + secrets_filter.MASK + " b", 1))
        self.assertEqual(secrets_filter.mask("a " + header + "\nabc"),
                         ("a " + secrets_filter.MASK, 1))

    def test_entropy_still_masks_blobs(self):
        self.assertEqual(secrets_filter.mask("x " + _RANDOM40)[1], 1)
        rnd = random.Random(7)
        sha = "a1" + "".join(rnd.choice("0123456789abcdef") for _ in range(38))
        self.assertEqual(secrets_filter.mask("commit " + sha)[1], 1)
        mixed = "Ab1" + _RANDOM40[:20] + "-" + _RANDOM40[20:]
        self.assertEqual(secrets_filter.mask(mixed)[1], 1)

    def test_still_masks_code_like_literals(self):
        self.assertEqual(secrets_filter.mask("DB_PASS=abc12345")[1], 1)
        self.assertEqual(secrets_filter.mask("password=hunter2hunter2")[1], 1)
        self.assertEqual(secrets_filter.mask('token: "abc"')[1], 1)

    def test_bare_values_with_brackets(self):
        for text, needle in [("pass" + "word=my(pass)word", "my(pass)word"),
                             ("to" + "ken=abc[1]def", "abc[1]def"),
                             ("pass" + "word=hunter2x(1)", "hunter2x(1)"),
                             ("pass" + "word=hunter2!(x", "hunter2!(x"),
                             ("pass" + "word=Abc,12345", "12345"),
                             ("pass" + "word=pass;word123", "word123")]:
            with self.subTest(text):
                masked, n = secrets_filter.mask(text)
                self.assertEqual(n, 1)
                self.assertNotIn(needle, masked)
        self.assertEqual(secrets_filter.mask("pass" + "word=Abc,12345")[0],
                         "pass" + "word=" + secrets_filter.MASK)
        for text in ["pass" + "word = input()", "pass" + "word = getpass.getpass()",
                     "sec" + 'ret = os.environ["X"]', "pass" + 'word: os.environ.get("X")',
                     "to" + 'ken = config["DB_NAME"]', "the pass" + "word is input()"]:
            with self.subTest(text):
                self.assertEqual(secrets_filter.mask(text), (text, 0))

    def test_mysql_attached_password(self):
        masked, n = secrets_filter.mask("mysql -u root -p" + "hunter2x" + " mydb")
        self.assertEqual((masked, n), ("mysql -u root -p" + secrets_filter.MASK + " mydb", 1))
        masked, n = secrets_filter.mask("mysqldump --pass" + "word=hunter2x db")
        self.assertEqual(n, 1)
        self.assertNotIn("hunter2x", masked)
        masked, n = secrets_filter.mask("mariadb -p" + '"hunter two"' + " db")
        self.assertNotIn("hunter", masked)
        for text in ["mysql -u root -p mydb", "mysqldump -u root -p", "echo -ptext"]:
            self.assertEqual(secrets_filter.mask(text), (text, 0))

    def test_negatives_not_masked(self):
        for text in ["src/flask/sessions.py",
                     "python -m pytest tests/test_basic.py::test_url_for",
                     "never commit .env",
                     "docs/**",
                     "Tests are plain pytest functions, not classes.",
                     "session-refactor",
                     "task" + "-specific-configuration-notes",
                     "bypass the compass",
                     "tests passed",
                     "Basic setup steps",
                     "author: Jane Doe",
                     "authority = government",
                     "authentication: required",
                     "token: str",
                     "password = input()",
                     "self.token = token",
                     "pass = True",
                     'secret = os.environ["X"]',
                     "password = getpass.getpass()",
                     "application-configuration-management-service-v2",
                     "migration_20240101_add_user_table_index_v2_final",
                     "tests/test_very_long_module_name_for_checking_things_abc123.py",
                     "--bypass now",
                     "Authorization header is required",
                     ]:
            with self.subTest(text):
                self.assertEqual(secrets_filter.mask(text), (text, 0))

    def test_masked_objects_serialise_to_valid_json(self):
        import json
        obj = {"a": "x " + "password" + "=" + "hunter2hunter2" + " y", "b": ["to" + 'ken: "a\\"b"']}
        masked, n = secrets_filter.mask_obj(obj)
        self.assertGreaterEqual(n, 2)
        self.assertEqual(json.loads(json.dumps(masked)), masked)

    def test_mask_obj(self):
        obj = {"k": ["password" + "=" + "hunter2hunter2", 3], "n": None}
        out, n = secrets_filter.mask_obj(obj)
        self.assertEqual(n, 1)
        self.assertEqual(out["k"][1], 3)
        self.assertNotIn("hunter2", str(out))

    def test_is_secret_path(self):
        for p in [".env", ".env.local", "server.pem", "id_rsa", "credentials.json", "a/b/.netrc"]:
            self.assertTrue(secrets_filter.is_secret_path(p), p)
        for p in [".env.example", "src/app.py", "docs/environment.rst"]:
            self.assertFalse(secrets_filter.is_secret_path(p), p)


class EndToEndTests(unittest.TestCase):
    def test_newline_after_keyword_keeps_json_valid(self):
        import json
        for text in ["Set the token:\nrestart service", "pass" + "word=\nhunter2xyz"]:
            with self.subTest(text), tempfile.TemporaryDirectory() as d:
                for t in (text, "Second rule about different things"):
                    code, _, err = run(d, ["save", "--text", t, "--why", "w", "--source", "s",
                                           "--global"])
                    self.assertEqual(code, 0, err)
                with open(os.path.join(d, nsit.ENTRIES), encoding="utf-8") as f:
                    self.assertEqual(len(json.load(f)["entries"]), 2)
                with open(os.path.join(d, nsit.EVENTS), encoding="utf-8") as f:
                    for line in f.read().splitlines():
                        json.loads(line)
                self.assertEqual(run(d, ["list"])[0], 0)

    def test_token_newline_text_writes_claude_md(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            code, out, err = run(d, ["save", "--text", "Set the token:\nrestart service", "--why",
                                     "w", "--source", "s", "--global"])
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["warnings"], [])
            self.assertEqual(err, "")
            with open(os.path.join(d, "CLAUDE.md"), encoding="utf-8") as f:
                text = f.read()
            self.assertIn(nsit.START, text)
            self.assertIn("- Set the token: " + secrets_filter.MASK, text)
            with open(os.path.join(d, nsit.ENTRIES), encoding="utf-8") as f:
                json.load(f)

    def test_secret_never_reaches_disk(self):
        for name, full, needle in _SECRETS:
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                code, _, err = run(d, ["save", "--kind", "rule", "--text", "Rule about " + full,
                                       "--why", "because " + full, "--source", "quote: " + full,
                                       "--global"])
                self.assertEqual(code, 0, err)
                code, _, err = run(d, ["save", "--kind", "rule", "--text", "Different words here",
                                       "--why", "because " + full, "--source", "quote: " + full,
                                       "--path", "src/" + full])
                self.assertEqual(code, 0, err)
                text = all_disk_text(d)
                self.assertNotIn(needle, text)
                self.assertNotIn(full, text)
                import json
                with open(os.path.join(d, nsit.ENTRIES), encoding="utf-8") as f:
                    json.load(f)
                self.assertTrue(os.path.exists(os.path.join(d, "CLAUDE.md")))
                self.assertTrue(os.listdir(os.path.join(d, ".claude", "rules")))

    def test_rejected_save_leaks_nothing(self):
        for name, full, needle in _SECRETS:
            with self.subTest(name), tempfile.TemporaryDirectory() as d:
                code, _, _ = run(d, ["save", "--text", "Rule " + full, "--source", "x",
                                     "--global"])
                self.assertEqual(code, 2)
                events = os.path.join(d, nsit.EVENTS)
                self.assertTrue(os.path.exists(events))
                text = all_disk_text(d)
                self.assertNotIn(needle, text)
                self.assertIn("rejected", text)


if __name__ == "__main__":
    unittest.main()
