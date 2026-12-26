import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from tests.helpers import SCRIPTS, load_script

journal = load_script("journal")

# Fake secrets assembled at runtime so no secret-looking literal sits in the repository.
FAKE_GH = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
FAKE_AWS = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
FAKE_SK = "sk-" + "ant-" + "abcdefghijklmnop1234567890"
FAKE_JWT = "ey" + "JhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "dozjgNryP4J3jVmNHl0w5N"


class RedactionTests(unittest.TestCase):
    def assertScrubbed(self, raw: str, secret: str):
        cleaned = journal.clean_text(raw)
        self.assertNotIn(secret, cleaned)
        self.assertIn("REDACTED", cleaned)

    def test_github_token(self):
        self.assertScrubbed(f"use token {FAKE_GH} to push", FAKE_GH)

    def test_aws_key(self):
        self.assertScrubbed(f"key is {FAKE_AWS}", FAKE_AWS)

    def test_api_key_assignment(self):
        self.assertScrubbed("set API_KEY=hunter2hunter2 in the config", "hunter2hunter2")

    def test_password_assignment(self):
        self.assertScrubbed('password: "correct horse battery"', "correct horse battery")

    def test_anthropic_style_key(self):
        self.assertScrubbed(f"here: {FAKE_SK}", FAKE_SK)

    def test_jwt(self):
        self.assertScrubbed(f"Authorization header was {FAKE_JWT}", FAKE_JWT)

    def test_bearer(self):
        self.assertScrubbed("curl -H 'Bearer abcdef0123456789abcdef'", "abcdef0123456789abcdef")

    def test_url_credentials(self):
        cleaned = journal.clean_text("clone https://alice:s3cretpass@example.com/repo.git")
        self.assertNotIn("s3cretpass", cleaned)

    def test_private_key_block(self):
        block = "-----BEGIN RSA PRIVATE KEY-----\nMIIEabc123\n-----END RSA PRIVATE KEY-----"
        cleaned = journal.clean_text(f"my key {block} thanks")
        self.assertNotIn("MIIEabc123", cleaned)

    def test_email(self):
        cleaned = journal.clean_text("send it to jane.doe@example.org please")
        self.assertNotIn("jane.doe@example.org", cleaned)
        self.assertIn("[EMAIL]", cleaned)

    def test_long_hex_digest(self):
        digest = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
        self.assertNotIn(digest, journal.clean_text(f"checksum {digest}"))

    def test_secret_is_not_cut_in_half_by_truncation(self):
        raw = ("word " * 58) + FAKE_GH  # the token straddles the 300 character limit
        cleaned = journal.clean_text(raw)
        self.assertNotIn(FAKE_GH[:12], cleaned)
        self.assertLessEqual(len(cleaned), journal.MAX_TEXT)

    def test_normal_text_is_untouched(self):
        text = "refactor the pricing module and add tests"
        self.assertEqual(journal.clean_text(text), text)

    def test_truncation(self):
        cleaned = journal.clean_text("a " * 500)
        self.assertLessEqual(len(cleaned), journal.MAX_TEXT)


class JournalTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": self.tmp.name}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CT_JOURNAL", None)

    def run_cli(self, argv, stdin=""):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out):
            code = journal.main(argv)
        return code, out.getvalue()

    def entries(self):
        path = Path(self.tmp.name) / "journal.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class HookTests(JournalTestCase):
    def test_log_prompt_writes_trimmed_redacted_entry_with_folder_name_only(self):
        payload = {
            "prompt": f"build a login page, token {FAKE_GH} " + "x " * 400,
            "cwd": "/some/long/path/to/acme-shop",
            "session_id": "session-1",
        }
        with mock.patch.dict(os.environ, {"CT_JOURNAL_TEXT": "on"}):
            code, out = self.run_cli(["log-prompt"], json.dumps(payload))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")  # a hook must print nothing: stdout would reach the model
        (entry,) = self.entries()
        self.assertEqual(entry["type"], "prompt")
        self.assertEqual(entry["project"], "acme-shop")
        self.assertNotIn("/some/long", json.dumps(entry))
        self.assertNotIn(FAKE_GH, entry["text"])
        self.assertLessEqual(len(entry["text"]), 300)
        self.assertNotIn("session-1", json.dumps(entry))  # only a hash of the session id is kept

    def test_windows_style_cwd(self):
        payload = {"prompt": "hello there", "cwd": "C:\\Work\\demo-app"}
        self.run_cli(["log-prompt"], json.dumps(payload))
        self.assertEqual(self.entries()[0]["project"], "demo-app")

    def test_log_skill(self):
        payload = {"tool_name": "Skill", "tool_input": {"skill": "pdf"}, "cwd": "/x/demo", "session_id": "s"}
        code, out = self.run_cli(["log-skill"], json.dumps(payload))
        self.assertEqual((code, out), (0, ""))
        (entry,) = self.entries()
        self.assertEqual((entry["type"], entry["skill"], entry["project"]), ("skill", "pdf", "demo"))

    def test_off_switch(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            self.run_cli(["log-prompt"], json.dumps({"prompt": "hello", "cwd": "/x/y"}))
            self.run_cli(["log-skill"], json.dumps({"tool_input": {"skill": "pdf"}}))
        self.assertEqual(self.entries(), [])

    def test_garbage_input_never_fails(self):
        for stdin in ["", "not json", "[]", "null", '{"prompt": 5}', '{"tool_input": "x"}']:
            for command in ("log-prompt", "log-skill"):
                code, out = self.run_cli([command], stdin)
                self.assertEqual((code, out), (0, ""), msg=f"{command} / {stdin!r}")
        self.assertEqual(self.entries(), [])

    def test_unwritable_directory_never_fails(self):
        blocker = Path(self.tmp.name) / "file"
        blocker.write_text("x")
        with mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": str(blocker / "sub")}):
            code, out = self.run_cli(["log-prompt"], json.dumps({"prompt": "hello"}))
        self.assertEqual((code, out), (0, ""))

    def test_real_process_exit_code_and_silence(self):
        env = dict(os.environ, CT_JOURNAL_DIR=self.tmp.name)
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "journal.py"), "log-prompt"],
            input="{{{ broken",
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_journal_file_is_private(self):
        self.run_cli(["log-prompt"], json.dumps({"prompt": "hello", "cwd": "/x/y"}))
        mode = (Path(self.tmp.name) / "journal.jsonl").stat().st_mode & 0o777
        if os.name == "posix":
            self.assertEqual(mode, 0o600)


class SummaryTests(JournalTestCase):
    def seed(self):
        prompts = [
            ("write unit tests for the parser", "s1"),
            ("add pytest coverage for billing", "s1"),
            ("fix the failing test in checkout", "s1"),
            ("write tests for the cart", "s2"),
            ("build a react component for the navbar", "s3"),
            ("deploy with docker and update the ci workflow", "s4"),
        ]
        for text, session in prompts:
            self.run_cli(["log-prompt"], json.dumps({"prompt": text, "cwd": "/a/shop", "session_id": session}))
        self.run_cli(
            ["log-skill"], json.dumps({"tool_input": {"skill": "frontend-design"}, "cwd": "/a/shop", "session_id": "s3"})
        )
        self.run_cli(
            ["log-skill"], json.dumps({"tool_input": {"skill": "frontend-design"}, "cwd": "/a/shop", "session_id": "s3"})
        )

    def test_summary_schema_and_content(self):
        self.seed()
        code, out = self.run_cli(["summary", "--json"])
        data = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["kind"], "journal-summary")
        self.assertEqual(data["prompts"], 6)
        self.assertEqual(data["skill_uses"], 2)
        self.assertEqual(data["top_skills"], [{"skill": "frontend-design", "uses": 2}])
        self.assertEqual(data["projects"], [{"name": "shop", "prompts": 6}])
        types = {t["category"]: t["prompts"] for t in data["task_types"]}
        self.assertEqual(types["testing"], 4)
        for key in ("period", "task_types", "top_skills", "top_keywords", "gaps", "suggestions", "generated_at"):
            self.assertIn(key, data)

    def test_gap_is_testing_because_no_skill_covered_those_sessions(self):
        self.seed()
        data = json.loads(self.run_cli(["summary"])[1])
        gaps = {g["category"]: g["prompts_without_skill"] for g in data["gaps"]}
        self.assertEqual(gaps.get("testing"), 4)
        self.assertNotIn("frontend", gaps)  # that session used a skill
        self.assertTrue(any("testing" in s for s in data["suggestions"]))

    def test_own_skill_does_not_cover_a_gap(self):
        for _ in range(3):
            self.run_cli(["log-prompt"], json.dumps({"prompt": "write tests", "session_id": "z"}))
        self.run_cli(
            ["log-skill"], json.dumps({"tool_input": {"skill": "critical-thinking:critical-thinking"}, "session_id": "z"})
        )
        data = json.loads(self.run_cli(["summary"])[1])
        self.assertEqual(data["gaps"][0]["category"], "testing")

    def test_empty_journal(self):
        data = json.loads(self.run_cli(["summary"])[1])
        self.assertEqual((data["prompts"], data["skill_uses"], data["gaps"]), (0, 0, []))
        self.assertEqual(data["schema_version"], 1)

    def test_corrupt_lines_are_skipped(self):
        self.seed()
        with (Path(self.tmp.name) / "journal.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("this is not json\n\n[1,2]\n")
        data = json.loads(self.run_cli(["summary"])[1])
        self.assertEqual(data["prompts"], 6)

    def test_days_filter(self):
        old = {"v": 1, "ts": "2020-01-01T00:00:00Z", "type": "prompt", "project": "p", "text": "old task", "session": "o"}
        path = Path(self.tmp.name) / "journal.jsonl"
        path.write_text(json.dumps(old) + "\n", encoding="utf-8")
        self.run_cli(["log-prompt"], json.dumps({"prompt": "new task", "cwd": "/a/p"}))
        data = json.loads(self.run_cli(["summary", "--days", "7"])[1])
        self.assertEqual(data["prompts"], 1)


class ExportTests(JournalTestCase):
    def test_export_json_is_versioned(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL_TEXT": "on"}):
            self.run_cli(["log-prompt"], json.dumps({"prompt": "hello world", "cwd": "/a/p"}))
        data = json.loads(self.run_cli(["export", "--json"])[1])
        self.assertEqual((data["schema_version"], data["kind"], data["count"]), (1, "journal-export", 1))
        self.assertEqual(data["entries"][0]["text"], "hello world")

    def test_export_anonymized_drops_text_and_project(self):
        self.run_cli(["log-prompt"], json.dumps({"prompt": "secret plan", "cwd": "/a/my-project"}))
        raw = self.run_cli(["export", "--anonymize"])[1]
        self.assertNotIn("secret plan", raw)
        self.assertNotIn("my-project", raw)
        self.assertTrue(json.loads(raw)["anonymized"])

    def test_export_jsonl_and_file(self):
        self.run_cli(["log-prompt"], json.dumps({"prompt": "hello world", "cwd": "/a/p"}))
        code, out = self.run_cli(["export", "--format", "jsonl"])
        self.assertEqual(json.loads(out.strip())["type"], "prompt")
        target = Path(self.tmp.name) / "out.json"
        code, out = self.run_cli(["export", "--output", str(target)])
        self.assertTrue(json.loads(out)["ok"])
        self.assertEqual(json.loads(target.read_text())["count"], 1)


class RecommendationTests(JournalTestCase):
    def test_log_recommendation(self):
        payload = {
            "task": f"need a pdf tool, token {FAKE_GH}",
            "outcome": "reuse",
            "options": [
                {"name": "pdf-tools", "kind": "plugin", "url": "https://example.com/x", "risk": "low", "why": "maintained"}
            ]
            * 7,
        }
        code, out = self.run_cli(["log-recommendation"], json.dumps(payload))
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])
        (entry,) = journal.read_jsonl("recommendations.jsonl")
        self.assertEqual(entry["outcome"], "reuse")
        self.assertEqual(len(entry["options"]), 5)
        self.assertNotIn(FAKE_GH, json.dumps(entry))

    def test_disabled(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            code, out = self.run_cli(["log-recommendation"], json.dumps({"task": "x"}))
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["disabled"])
        self.assertEqual(journal.read_jsonl("recommendations.jsonl"), [])

    def test_invalid_outcome_falls_back(self):
        entry = journal.build_recommendation_entry({"task": "x", "outcome": "banana"})
        self.assertEqual(entry["outcome"], "none")

    def test_the_category_claude_chose_is_kept_only_when_it_is_a_known_one(self):
        entry = journal.build_recommendation_entry({"task": "x", "categories": ["debugging", "nonsense", "frontend"]})
        self.assertEqual(entry["categories"], ["debugging", "frontend"])
        self.assertNotIn("categories", journal.build_recommendation_entry({"task": "x"}))
        self.assertNotIn("categories", journal.build_recommendation_entry({"task": "x", "categories": "debugging"}))


if __name__ == "__main__":
    unittest.main()


class PromptTextPrivacyTests(JournalTestCase):
    SECRET_PROMPT = "write unit tests for the invoice parser, zebra-quartz-marker"

    def log(self, prompt=None):
        payload = {"prompt": prompt or self.SECRET_PROMPT, "cwd": "/a/shop", "session_id": "s1"}
        self.assertEqual(self.run_cli(["log-prompt"], json.dumps(payload)), (0, ""))

    def test_default_stores_no_text_anywhere(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CT_JOURNAL_TEXT", None)
            self.log()
        (entry,) = self.entries()
        self.assertNotIn("text", entry)
        self.assertEqual(entry["v"], 1)
        self.assertEqual(entry["categories"], ["testing"])
        self.assertEqual(entry["chars"], len(self.SECRET_PROMPT))
        raw = (Path(self.tmp.name) / "journal.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("zebra-quartz-marker", raw)
        self.assertNotIn("invoice parser", raw)

    def test_env_turns_text_on(self):
        for value in ("on", "1", "true", "YES"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {"CT_JOURNAL_TEXT": value}):
                (Path(self.tmp.name) / "journal.jsonl").unlink(missing_ok=True)
                self.log()
                (entry,) = self.entries()
                self.assertEqual(entry["text"], self.SECRET_PROMPT)
                self.assertEqual(entry["categories"], ["testing"])

    def test_config_json_turns_text_on_and_env_wins(self):
        (Path(self.tmp.name) / "config.json").write_text(json.dumps({"journal_text": True}), encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CT_JOURNAL_TEXT", None)
            self.log()
        self.assertEqual(self.entries()[0]["text"], self.SECRET_PROMPT)
        with mock.patch.dict(os.environ, {"CT_JOURNAL_TEXT": "off"}):
            self.log()
        self.assertNotIn("text", self.entries()[1])

    def test_broken_config_means_off(self):
        (Path(self.tmp.name) / "config.json").write_text("not json", encoding="utf-8")
        self.assertFalse(journal.journal_text_enabled())

    def test_journal_off_still_disables_everything(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off", "CT_JOURNAL_TEXT": "on"}):
            self.log()
        self.assertEqual(self.entries(), [])

    def test_summary_report_and_export_mix_old_and_new_entries(self):
        old = [
            {
                "v": 1,
                "ts": journal.now_iso(),
                "type": "prompt",
                "project": "p",
                "session": f"o{i}",
                "text": "fix the failing test in checkout",
            }
            for i in range(3)
        ]
        path = Path(self.tmp.name) / "journal.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in old), encoding="utf-8")
        for _ in range(2):
            self.log("deploy the app with docker and the ci workflow")
        data = json.loads(self.run_cli(["summary"])[1])
        self.assertEqual(data["prompts"], 5)
        types = {t["category"]: t["prompts"] for t in data["task_types"]}
        self.assertEqual(types.get("devops"), 2)
        self.assertTrue(types.get("testing") or types.get("debugging"))
        self.assertTrue(any(k["word"] == "checkout" for k in data["top_keywords"]))  # from the old text only
        self.assertNotIn("deploy", [k["word"] for k in data["top_keywords"]])
        report = load_script("report")
        built = report.build_report()
        self.assertEqual(built["profile"]["prompts"], 5)
        exported = json.loads(self.run_cli(["export", "--anonymize"])[1])
        self.assertEqual(exported["count"], 5)
        self.assertTrue(all("text" not in e for e in exported["entries"]))

    def test_summary_of_text_less_journal_says_no_keywords(self):
        for _ in range(3):
            self.log()
        data = json.loads(self.run_cli(["summary"])[1])
        self.assertEqual(data["top_keywords"], [])
        self.assertIn("CT_JOURNAL_TEXT", data["keywords_note"])
        self.assertEqual(data["task_types"][0]["category"], "testing")


class MoreRedactionTests(unittest.TestCase):
    """Everyday ways of writing a secret that used to pass through. Every value here is invented."""

    def assertGone(self, text, *secrets):
        cleaned = journal.redact(text)
        for secret in secrets:
            self.assertNotIn(secret, cleaned, cleaned)
        return cleaned

    def test_bearer_token_after_an_authorization_header(self):
        """Bug: "Authorization: Bearer X" became "Authorization=[REDACTED] X": the word was hidden, the token stayed."""
        self.assertGone("curl -H 'Authorization: Bearer abcDEF123456zzzz' https://api.example.invalid", "abcDEF123456zzzz")
        self.assertGone("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA")
        self.assertGone("authorization=Bearer short1", "short1")

    def test_json_keys(self):
        cleaned = self.assertGone('{"password": "Perro-123", "apiKey":"zz-99-yy", "name": "demo"}', "Perro-123", "zz-99-yy")
        self.assertIn("demo", cleaned)

    def test_spanish_words(self):
        self.assertGone("mi contraseña: Perro123!", "Perro123")
        self.assertGone("contrasena = Perro123!", "Perro123")
        self.assertGone("la clave es Secreta99 y ya", "Secreta99")
        self.assertGone("el secreto: Secreta99", "Secreta99")

    def test_password_said_in_a_sentence(self):
        self.assertGone("the password is hunter2secret, ok?", "hunter2secret")
        self.assertGone("my passphrase was correct-horse", "correct-horse")
        self.assertGone("la contraseña es Perro123", "Perro123")

    def test_command_line_flags(self):
        self.assertGone("mysql -u root --password hunter2secret db", "hunter2secret")
        self.assertGone("tool --token=abc123def tool", "abc123def")
        self.assertGone("mysql -u root -phunter2secret db", "hunter2secret")
        self.assertGone("sshpass -p hunter2secret ssh host", "hunter2secret")
        self.assertGone("curl -u admin:hunter2secret https://example.invalid", "hunter2secret")
        self.assertGone("PGPASSWORD=abc123 psql", "abc123")

    def test_url_with_a_password_and_no_user(self):
        cleaned = self.assertGone("redis://:S3cretPass@10.0.0.5:6379/0", "S3cretPass")
        self.assertIn("10.0.0.5", cleaned)

    def test_other_key_shapes(self):
        self.assertGone("AccountKey=abcdEFGHabcdEFGHabcd+/abcd==;EndpointSuffix=x", "abcdEFGHabcdEFGHabcd")
        self.assertGone("curl -H 'X-Api-Key: abc123def456' x", "abc123def456")
        self.assertGone("https://api.telegram.org/bot123456789:AAHfakeFAKEfake_fake-fakefakefakefake1/getMe", "AAHfakeFAKE")

    def test_mexican_identifiers_and_phones(self):
        cleaned = self.assertGone(
            "paciente de prueba, CURP XEXX010101HNEXXXA4, RFC XAXX010101000, tel 55 1234 5678",
            "XEXX010101HNEXXXA4",
            "XAXX010101000",
            "1234 5678",
        )
        self.assertIn("paciente de prueba", cleaned)
        self.assertGone("llámame al +52 55 1234 5678", "1234 5678")
        self.assertGone("whatsapp: 5512345678", "5512345678")
        self.assertGone("call 555-123-4567 today", "123-4567")

    def test_long_lines_take_milliseconds(self):
        """Bug: a pasted line of 20 000 characters made of dotted or dashed pieces took about two minutes, and
        this runs in a hook on every prompt."""
        import time

        size = journal.MAX_REDACT_INPUT
        shapes = (
            "a.",
            "a-",
            "+1",
            "clave",
            "eyJ-",
            "token ",
            "curl -x ",
            "mysql ",
            "tel ",
            "a://",
            "--pass ",
            "@a.",
            "5 ",
            "x:y@",
        )
        start = time.monotonic()
        for piece in shapes:
            journal.redact(piece * (size // len(piece)))
        self.assertLess(time.monotonic() - start, 5.0)

    def test_ordinary_text_is_left_alone(self):
        for text in (
            "fix the failing test in checkout",
            "updated 2026-12-15, 1,234 stars, version 3.12.1",
            "offers/20261215-101500-a1b2c3/results/results.json",
            "https://github.com/anthropics/skills/issues/1234567890",
            "the token limit of the model and the key idea of the design",
            "use a password manager and rotate each token",
            "la clave primaria de la tabla",
            "port 8080, 1024x768, 15 passed and 3 failed in 12.5s",
        ):
            self.assertEqual(journal.redact(text), text)


class MalformedInputTests(JournalTestCase):
    """Bad input gives an answer, never a traceback."""

    def write_journal(self, entries):
        path = Path(self.tmp.name) / "journal.jsonl"
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")

    def test_recommendation_with_fields_of_the_wrong_type(self):
        """Bug: `"options": 5` raised TypeError and printed a traceback."""
        for options in (5, "text", {"a": 1}, True, None, [1, "x", None]):
            entry = journal.build_recommendation_entry({"task": "x", "options": options, "categories": "testing"})
            self.assertEqual(entry["options"], [])
        entry = journal.build_recommendation_entry({"task": ["a"], "outcome": 7, "project": {"x": 1}, "options": [{"name": 3}]})
        self.assertEqual((entry["task"], entry["outcome"], entry["options"][0]["name"]), ("", "none", ""))

    def test_summary_survives_entries_of_the_wrong_shape(self):
        """Bug: a session, project or skill that was a list or a dict raised "unhashable type"."""
        self.write_journal(
            [
                {
                    "type": "prompt",
                    "ts": "2026-12-01T10:00:00Z",
                    "categories": ["testing"],
                    "session": ["a"],
                    "project": {"x": 1},
                },
                {"type": "prompt", "ts": 5, "categories": [["nested"]], "session": {"a": 1}, "project": 7},
                {"type": "skill", "ts": "2026-12-01T10:00:00Z", "skill": "helper", "session": ["a"]},
                {"type": "skill", "skill": ["not", "a", "name"]},
                {"type": ["prompt"]},
                "just a string",
                None,
                [1, 2],
            ]
        )
        code, out = self.run_cli(["summary"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual((data["prompts"], data["skill_uses"]), (2, 1))
        self.assertEqual({p["name"] for p in data["projects"]}, {"unknown"})
        report = load_script("report")
        self.assertEqual(report.build_report()["profile"]["prompts"], 2)

    def test_absurd_day_counts(self):
        """Bug: --days 99999999999 raised OverflowError; a negative number was silently "all time"."""
        self.write_journal([{"type": "prompt", "ts": "2026-12-01T10:00:00Z", "categories": ["testing"]}])
        for days in ("99999999999", "1000000"):
            code, out = self.run_cli(["summary", "--days", days])
            self.assertEqual((code, json.loads(out)["prompts"]), (0, 1))
        report = load_script("report")
        self.assertEqual(report.build_report(days=10**12)["profile"]["prompts"], 1)
        for days in ("0", "-3"):
            with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
                journal.main(["summary", "--days", days])
