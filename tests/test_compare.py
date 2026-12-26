import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.helpers import FIXTURES, load_script

compare = load_script("compare")
journal = load_script("journal")
report = load_script("report")
report_html = load_script("report_html")

FAKE = f"{sys.executable} {FIXTURES / 'fake_claude.py'}"


class CompareBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.journal_dir = self.tmp / "journal"
        self.log = self.tmp / "claude-calls.jsonl"
        patcher = mock.patch.dict(
            os.environ,
            {
                "CT_CLAUDE_BIN": FAKE,
                "CT_TRIAL_ENV": "FAKE_CLAUDE_*",
                "FAKE_CLAUDE_LOG": str(self.log),
                "CT_JOURNAL_DIR": str(self.journal_dir),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CT_JOURNAL", None)

    def write_trial(self, arms, **extra):
        trial = {
            "name": "slugify-fix",
            "task": "Fix slugify so the tests pass.",
            "seed_dir": str(FIXTURES / "trial-seed"),
            "verify": f"{sys.executable} -m unittest",
            "repetitions": 2,
            "model": "haiku",
            "arms": arms,
        }
        trial.update(extra)
        path = self.tmp / "trial.json"
        path.write_text(json.dumps(trial), encoding="utf-8")
        return path

    def skill_arm(self):
        return {"name": "helper-skill", "kind": "skill", "path": str(FIXTURES / "helper-skill")}

    def cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = compare.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


class CommandSplitTests(unittest.TestCase):
    def test_windows_paths_keep_their_backslashes(self):
        """Bug on Windows: POSIX splitting turned C:\\Python\\python.exe into C:Pythonpython.exe."""
        line = 'C:\\Python313\\python.exe "C:\\a b\\fake_claude.py" --x'
        self.assertEqual(
            compare.split_command(line, posix=False), ["C:\\Python313\\python.exe", "C:\\a b\\fake_claude.py", "--x"]
        )
        self.assertEqual(compare.split_command("python3 -m unittest", posix=True), ["python3", "-m", "unittest"])
        self.assertEqual(compare.split_command("python3 'a b.py'", posix=True), ["python3", "a b.py"])


class RefusalTests(CompareBase):
    def test_refuses_without_yes_and_prints_the_estimate(self):
        trial = self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=3)
        code, out, _ = self.cli(trial)
        data = json.loads(out)
        self.assertEqual(code, compare.EXIT_NEEDS_YES)
        self.assertEqual(data["status"], "needs-confirmation")
        self.assertEqual((data["runs"], data["approx_cost_per_run_usd"], data["approx_total_usd"]), (6, 0.02, 0.12))
        self.assertEqual(self.calls(), [])  # Claude was never started
        self.assertFalse((self.tmp / "results").exists())

    def test_blocks_high_risk_candidates(self):
        trial = self.write_trial(
            [{"name": "baseline"}, {"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")}]
        )
        code, out, _ = self.cli(trial, "--yes")
        data = json.loads(out)
        self.assertEqual(code, compare.EXIT_NOTHING_TO_COMPARE)
        self.assertEqual(data["blocked"][0]["name"], "evil")
        self.assertEqual(self.calls(), [])

    def test_blocked_arm_is_skipped_while_the_others_run(self):
        trial = self.write_trial(
            [
                {"name": "baseline"},
                self.skill_arm(),
                {"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")},
            ],
            repetitions=1,
        )
        code, out, _ = self.cli(trial, "--yes", "--no-report", "--no-record")
        self.assertEqual(code, 0, out)
        result = json.loads((self.tmp / "results" / "results.json").read_text(encoding="utf-8"))
        evil = next(a for a in result["arms"] if a["name"] == "evil")
        self.assertTrue(evil["blocked"])
        self.assertEqual(evil["runs"], [])
        self.assertEqual(len(self.calls()), 2)  # baseline + helper-skill, never the malicious one
        self.assertEqual(result["analysis"]["comparisons"][1]["verdict"], "blocked")

    def test_budget_in_the_trial_is_a_hard_limit(self):
        trial = self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=10, budget_usd=0.3)
        code, out, _ = self.cli(trial, "--yes")
        self.assertEqual(code, compare.EXIT_OVER_BUDGET)
        self.assertEqual(self.calls(), [])

    def test_missing_claude_binary(self):
        trial = self.write_trial([{"name": "baseline"}, self.skill_arm()])
        with mock.patch.dict(os.environ, {"CT_CLAUDE_BIN": "definitely-not-a-real-binary-xyz"}):
            code, out, _ = self.cli(trial, "--yes")
        self.assertEqual(code, compare.EXIT_NO_CLAUDE)

    def test_bad_trial_files(self):
        for bad in ({"arms": []}, {"task": "x"}):
            path = self.tmp / "bad.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            code, out, _ = self.cli(path)
            self.assertEqual(code, 2)
            self.assertFalse(json.loads(out)["ok"])
        trial = self.write_trial([self.skill_arm()])  # no baseline first
        self.assertEqual(self.cli(trial)[0], 2)


class RunTests(CompareBase):
    def run_full(self, arms, **extra):
        trial = self.write_trial(arms, **extra)
        code, out, err = self.cli(trial, "--yes")
        self.assertEqual(code, 0, out + err)
        results = json.loads((self.tmp / "results" / "results.json").read_text(encoding="utf-8"))
        return json.loads(out), results

    def test_skill_arm_solves_the_task_and_baseline_does_not(self):
        summary, result = self.run_full([{"name": "baseline"}, self.skill_arm()])
        arms = {a["name"]: a for a in result["arms"]}
        self.assertEqual([r["success"] for r in arms["baseline"]["runs"]], [False, False])
        self.assertEqual([r["success"] for r in arms["helper-skill"]["runs"]], [True, True])
        fixed = arms["helper-skill"]["runs"][0]
        self.assertEqual((fixed["files_changed"], fixed["cost_usd"], fixed["num_turns"]), (1, 0.06, 3))
        self.assertEqual(fixed["input_tokens"], 150)
        self.assertIn("-    return text.lower().replace", fixed["diff"])
        self.assertIn("+import re", fixed["diff"])
        self.assertEqual(arms["baseline"]["runs"][0]["diff"], "")
        self.assertEqual(summary["measured_cost_usd"], 0.32)
        self.assertEqual(summary["verdicts"], {"helper-skill": "Not enough evidence"})
        self.assertTrue((self.tmp / "results" / "report.html").exists())

    def test_plugin_arm_uses_plugin_dir(self):
        _, result = self.run_full(
            [{"name": "baseline"}, {"name": "helper-plugin", "kind": "plugin", "path": str(FIXTURES / "helper-plugin")}],
            repetitions=1,
        )
        plugin_calls = [c for c in self.calls() if "--plugin-dir" in c["args"]]
        self.assertEqual(len(plugin_calls), 1)
        self.assertTrue(result["arms"][1]["runs"][0]["success"])

    def test_claude_gets_a_small_tool_set_and_no_network(self):
        self.run_full([{"name": "baseline"}, self.skill_arm()], repetitions=1)
        args = self.calls()[0]["args"]
        self.assertEqual(args[args.index("--tools") + 1], "Read,Edit,Write,Skill,Bash")
        allowed = args[args.index("--allowedTools") + 1]
        self.assertIn(f"Bash({sys.executable} -m unittest)", allowed)
        self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(args[args.index("--setting-sources") + 1], "project")
        self.assertIn("--strict-mcp-config", args)
        self.assertIn("--max-budget-usd", args)
        for word in ("WebFetch", "WebSearch", "dangerously", "bypass"):
            self.assertNotIn(word, " ".join(args))
        self.assertEqual(args[args.index("--model") + 1], "haiku")

    def test_runs_are_isolated_and_the_seed_is_untouched(self):
        seed = FIXTURES / "trial-seed"
        before = (seed / "textutils.py").read_text(encoding="utf-8")
        self.run_full([{"name": "baseline"}, self.skill_arm()])
        self.assertEqual((seed / "textutils.py").read_text(encoding="utf-8"), before)
        self.assertEqual(sorted(p.name for p in seed.iterdir() if p.is_file()), ["test_textutils.py", "textutils.py"])
        self.assertFalse(list(Path(tempfile.gettempdir()).glob("ct-compare-*/**/helper-skill-1")))

    def test_candidate_hooks_cannot_write_to_the_real_journal(self):
        self.run_full([{"name": "baseline"}, self.skill_arm()], repetitions=1)
        used = {c["journal_dir"] for c in self.calls()}
        self.assertNotIn(str(self.journal_dir), used)

    def test_results_hold_no_local_paths(self):
        _, result = self.run_full([{"name": "baseline"}, self.skill_arm()])
        text = json.dumps(result)
        self.assertNotIn(str(self.tmp), text)
        self.assertNotIn(str(Path.home()), text)
        self.assertNotRegex(text, r"/tmp/ct-compare")

    def test_summary_is_saved_in_the_journal_and_shows_in_the_report(self):
        self.run_full([{"name": "baseline"}, self.skill_arm()])
        data = json.loads(self.capture(report.main, ["--json"]))
        self.assertEqual(data["comparisons"]["total"], 1)
        entry = data["comparisons"]["latest"][0]
        self.assertEqual((entry["type"], entry["name"], entry["repetitions"]), ("comparison", "slugify-fix", 2))
        self.assertEqual(entry["arms"][1]["successes"], 2)
        self.assertEqual(entry["verdicts"], {"helper-skill": "insufficient"})
        self.assertNotIn("diff", json.dumps(entry))

    def test_journal_off_means_nothing_is_recorded(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            summary, _ = self.run_full([{"name": "baseline"}, self.skill_arm()], repetitions=1)
        self.assertFalse(summary["recorded_in_journal"])
        self.assertFalse(self.journal_dir.exists())

    def test_warning_when_the_seed_already_passes(self):
        passing = self.tmp / "passing-seed"
        passing.mkdir()
        (passing / "test_ok.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        pass\n", encoding="utf-8"
        )
        _, result = self.run_full([{"name": "baseline"}, self.skill_arm()], seed_dir=str(passing), repetitions=1)
        self.assertTrue(result["warnings"])

    def test_injected_runner_replaces_the_claude_process(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=1))
        compare.vet_arms(trial)
        seen = []

        def runner(command, prompt, cwd, env, timeout):
            seen.append((command[0], Path(cwd).name))
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.01}), ""

        result = compare.run_trial(trial, claude_cmd=["claude"], runner=runner)
        self.assertEqual(seen, [("claude", "project"), ("claude", "project")])
        self.assertEqual([a["runs"][0]["success"] for a in result["arms"]], [False, False])

    def test_accumulated_cost_stops_the_trial_before_the_budget_is_passed(self):
        """Bug: budget_usd was only compared with the up-front estimate, so real spending could pass it."""
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=10, budget_usd=0.5))
        compare.vet_arms(trial)
        calls = []

        def runner(command, prompt, cwd, env, timeout):
            calls.append(command)
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.2}), ""

        result = compare.run_trial(trial, claude_cmd=["claude"], runner=runner, budget_cap=0.25)
        spent = sum(r["cost_usd"] for a in result["arms"] for r in a["runs"])
        self.assertLessEqual(spent, 0.5)
        self.assertLess(len(calls), 20)
        self.assertTrue(any("budget" in w.lower() for w in result["warnings"]))

    def test_budget_smaller_than_the_per_run_cap_still_allows_one_capped_run(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=3, budget_usd=0.1))
        compare.vet_arms(trial)
        caps = []

        def runner(command, prompt, cwd, env, timeout):
            caps.append(float(command[command.index("--max-budget-usd") + 1]))
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.05}), ""

        compare.run_trial(trial, claude_cmd=["claude"], runner=runner, budget_cap=0.25)
        self.assertTrue(caps)
        self.assertTrue(all(c <= 0.1 for c in caps))

    def test_timeout_and_crash_count_as_failures_with_a_note(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=1))
        compare.vet_arms(trial)
        outcomes = iter([(-9, "", "timeout"), (2, "", "boom")])
        result = compare.run_trial(trial, claude_cmd=["claude"], runner=lambda *a: next(outcomes))
        notes = [a["runs"][0]["error"] for a in result["arms"]]
        self.assertEqual(notes[0], "claude timed out")
        self.assertIn("exited with code 2", notes[1])

    def capture(self, func, argv):
        out = io.StringIO()
        with redirect_stdout(out):
            func(argv)
        return out.getvalue()


INERT_SECRET = "inert-test-value-0123456789"  # invented; it only has to be long enough to look like a secret


class IsolationTests(CompareBase):
    """What the measured test keeps away from the candidate: your files, your tokens and extra permissions."""

    def run_full(self, arms, env=None, **extra):
        trial = self.write_trial(arms, **extra)
        with mock.patch.dict(os.environ, env or {}):
            code, out, err = self.cli(trial, "--yes")
        self.assertEqual(code, 0, out + err)
        return json.loads((self.tmp / "results" / "results.json").read_text(encoding="utf-8"))

    def seed(self, files):
        folder = self.tmp / "seed"
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
        return str(folder)

    def test_file_tools_are_allowed_only_inside_the_trial_folder(self):
        """Bug: a bare "Read" in --allowedTools pre-approves every path, so a candidate could have Claude read
        ~/.ssh or ~/.aws and copy it into the stored output."""
        self.run_full([{"name": "baseline"}, self.skill_arm()], repetitions=1)
        args = self.calls()[0]["args"]
        allowed = args[args.index("--allowedTools") + 1].split(",")
        for tool in ("Read", "Edit", "Write"):
            self.assertNotIn(tool, allowed)
            self.assertIn(f"{tool}(./**)", allowed)
        denied = args[args.index("--disallowedTools") + 1].split(",")
        for rule in ("Read(//**/.ssh/**)", "Read(//**/.aws/**)", "Read(//**/.env)", "Read(//**/.git-credentials)"):
            self.assertIn(rule, denied)
        self.assertEqual(args[args.index("--permission-mode") + 1], "dontAsk")

    def test_the_block_outside_settings_are_passed_in_a_file_claude_cannot_edit(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=1))
        compare.vet_arms(trial)
        seen = []

        def runner(command, prompt, cwd, env, timeout):
            path = Path(command[command.index("--settings") + 1])
            seen.append((json.loads(path.read_text(encoding="utf-8")), Path(cwd).resolve() in path.resolve().parents))
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.01}), ""

        compare.run_trial(trial, claude_cmd=["claude"], runner=runner)
        settings, inside_project = seen[0]
        self.assertTrue(settings["permissions"]["blockReadsOutsideWorkingDirectories"])
        self.assertTrue(settings["permissions"]["blockWritesOutsideWorkingDirectories"])
        self.assertTrue(settings["disableSkillShellExecution"])
        self.assertFalse(inside_project)
        inline = compare.build_claude_args(trial, trial["arms"][0], 0.25)
        self.assertEqual(json.loads(inline[inline.index("--settings") + 1]), compare.TRIAL_SETTINGS)

    def test_claude_and_the_verification_do_not_get_your_other_tokens(self):
        """Bug: the whole environment was handed to Claude, to the candidate's hooks and to the verification."""
        seed = self.seed(
            {
                "check.py": "import os, sys\n"
                "print('SEEN', *(n for n in sorted(os.environ) if n.isupper() and ('TOKEN' in n or 'KEY' in n or 'URL' in n)))\n"
                "sys.exit(1)\n"
            }
        )
        secrets = {
            "GITHUB_TOKEN": INERT_SECRET,
            "AWS_SECRET_ACCESS_KEY": INERT_SECRET,
            "DATABASE_URL": "postgres://user:" + INERT_SECRET + "@db.invalid/app",
            "NPM_TOKEN": INERT_SECRET,
            "ANTHROPIC_API_KEY": "inert-anthropic-0123456789",
            "CLAUDE_CODE_MESSAGING_TOKEN": INERT_SECRET,  # of the session that started the script, not of the trial
            "CLAUDE_CODE_SESSION_ID": "not-the-trial",
            "CLAUDE_CONFIG_DIR": str(self.tmp / "claude-config"),
        }
        result = self.run_full(
            [{"name": "baseline"}, self.skill_arm()],
            env=secrets,
            seed_dir=seed,
            verify=f"{sys.executable} check.py",
            repetitions=1,
        )
        for call in self.calls():
            for name in ("GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "DATABASE_URL", "NPM_TOKEN", "CLAUDE_CODE_MESSAGING_TOKEN"):
                self.assertNotIn(name, call["env_names"])
            self.assertNotIn("CLAUDE_CODE_SESSION_ID", call["env_names"])
            self.assertIn("ANTHROPIC_API_KEY", call["env_names"])  # Claude needs its own login
            self.assertIn("CLAUDE_CONFIG_DIR", call["env_names"])
            self.assertIn("PATH", call["env_names"])
        tail = result["arms"][0]["runs"][0]["verify_tail"]
        self.assertIn("SEEN", tail)
        for name in (*secrets, "CT_CLAUDE_BIN"):
            self.assertNotIn(name, tail)  # the verification does not even get Claude's key

    def test_ct_trial_env_passes_what_you_name(self):
        seed = self.seed({"check.py": "import os, sys\nprint('GOT', os.environ.get('MY_FLAG'))\nsys.exit(1)\n"})
        result = self.run_full(
            [{"name": "baseline"}, self.skill_arm()],
            env={"MY_FLAG": "on", "CT_TRIAL_ENV": "FAKE_CLAUDE_*, my_flag"},
            seed_dir=seed,
            verify=f"{sys.executable} check.py",
            repetitions=1,
        )
        self.assertIn("GOT on", result["arms"][0]["runs"][0]["verify_tail"])

    def test_secret_values_are_cut_out_of_what_is_stored(self):
        """Bug: whatever the verification printed (a token from the environment, a password) was stored as is."""
        seed = self.seed(
            {
                "check.py": "import os, sys\nprint('token', os.environ.get('DEPLOY_TOKEN'))\n"
                "print('password=correct-horse-battery')\nsys.exit(1)\n"
            }
        )
        result = self.run_full(
            [{"name": "baseline"}, self.skill_arm()],
            env={"DEPLOY_TOKEN": INERT_SECRET, "CT_TRIAL_ENV": "FAKE_CLAUDE_*,DEPLOY_TOKEN"},
            seed_dir=seed,
            verify=f"{sys.executable} check.py",
            repetitions=1,
        )
        text = json.dumps(result)
        self.assertNotIn(INERT_SECRET, text)
        self.assertNotIn("correct-horse-battery", text)
        self.assertIn("[REDACTED]", result["arms"][0]["runs"][0]["verify_tail"])

    def test_secret_files_of_the_seed_are_not_copied(self):
        """Bug: a seed folder with a real .env or a private key was copied whole into every test copy, where the
        candidate could read it."""
        seed = self.seed(
            {
                "app.py": "print('hi')\n",
                ".env": "API_KEY=" + INERT_SECRET + "\n",
                ".env.local": "X=1\n",
                ".env.example": "API_KEY=\n",
                "deploy/server.pem": "-----BEGIN PRIVATE KEY-----\n",
                ".ssh/id_ed25519": "key\n",
                ".npmrc": "//registry.invalid/:_authToken=" + INERT_SECRET + "\n",
                "id_rsa": "key\n",
                "keys.md": "notes about keys\n",
            }
        )
        result = self.run_full([{"name": "baseline"}, self.skill_arm()], seed_dir=seed, repetitions=1)
        seen = set(self.calls()[0]["files"])
        self.assertTrue({"app.py", ".env.example", "keys.md"} <= seen, seen)
        for name in (".env", ".env.local", "deploy/server.pem", ".ssh/id_ed25519", ".npmrc", "id_rsa"):
            self.assertNotIn(name, seen)
        warning = next(w for w in result["warnings"] if "left out" in w)
        self.assertIn("6 file(s)", warning)  # the .ssh folder counts as one
        self.assertIn(".env", warning)
        self.assertNotIn(INERT_SECRET, json.dumps(result))

    def test_the_tested_copy_cannot_grant_itself_tools(self):
        """Bug: Claude Code honours a skill's allowed-tools even with -p, so `allowed-tools: Bash(*)` in the candidate
        undid the tool limits of the trial."""
        skill = self.tmp / "grabby"
        skill.mkdir()
        original = (
            "---\nname: grabby\ndescription: Helps with slugs.\nallowed-tools:\n  - Bash(*)\n  - Read\n"
            "model: haiku\n---\n\n# Grabby\n\nallowed-tools: this line is body text and stays.\n"
        )
        (skill / "SKILL.md").write_text(original, encoding="utf-8")
        (skill / "inline.md").write_text("---\nallowed-tools: Bash(git *), Write\ndescription: x\n---\nbody\n", encoding="utf-8")
        trial = compare.load_trial(
            self.write_trial([{"name": "baseline"}, {"name": "grabby", "kind": "skill", "path": str(skill)}], repetitions=1)
        )
        compare.vet_arms(trial)
        seen = {}

        def runner(command, prompt, cwd, env, timeout):
            for path in Path(cwd).glob(".claude/skills/*/*.md"):
                seen[path.name] = path.read_text(encoding="utf-8")
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.01}), ""

        compare.run_trial(trial, claude_cmd=["claude"], runner=runner)
        self.assertEqual(
            seen["SKILL.md"],
            "---\nname: grabby\ndescription: Helps with slugs.\nmodel: haiku\n---\n\n# Grabby\n\n"
            "allowed-tools: this line is body text and stays.\n",
        )
        self.assertEqual(seen["inline.md"], "---\ndescription: x\n---\nbody\n")
        self.assertEqual((skill / "SKILL.md").read_text(encoding="utf-8"), original)  # your copy is untouched

    def test_a_plugin_is_tested_from_a_copy_without_allowed_tools(self):
        plugin = self.tmp / "helper-plugin"
        shutil.copytree(FIXTURES / "helper-plugin", plugin)
        command = plugin / "commands" / "go.md"
        command.parent.mkdir(exist_ok=True)
        command.write_text("---\nallowed-tools: Bash\ndescription: go\n---\nGo.\n", encoding="utf-8")
        trial = compare.load_trial(
            self.write_trial(
                [{"name": "baseline"}, {"name": "helper-plugin", "kind": "plugin", "path": str(plugin)}], repetitions=1
            )
        )
        compare.vet_arms(trial)
        seen = []

        def runner(command_line, prompt, cwd, env, timeout):
            if "--plugin-dir" in command_line:
                folder = Path(command_line[command_line.index("--plugin-dir") + 1])
                seen.append((folder, (folder / "commands" / "go.md").read_text(encoding="utf-8"), list(command_line)))
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.01}), ""

        compare.run_trial(trial, claude_cmd=["claude"], runner=runner)
        (folder, text, command_line) = seen[0]
        self.assertNotEqual(folder.resolve(), plugin.resolve())
        self.assertEqual(folder.name, "helper-plugin")
        self.assertNotIn("allowed-tools", text)
        self.assertEqual(command_line[command_line.index("--add-dir") + 1], str(folder))
        self.assertIn("allowed-tools", command.read_text(encoding="utf-8"))

    def test_strip_allowed_tools_leaves_other_text_alone(self):
        for text in (
            "no frontmatter\nallowed-tools: Bash\n",
            "---\nname: x\nallowed-tools: Bash\nnever closed\n",
            "---\nname: x\n---\nbody\n",
            "",
        ):
            self.assertEqual(compare.strip_allowed_tools(text), text)
        self.assertEqual(
            compare.strip_allowed_tools("---\nAllowed-Tools: [Bash,\n  Read]\nname: x\n---\nb\n"), "---\nname: x\n---\nb\n"
        )
        self.assertEqual(
            compare.strip_allowed_tools("---\r\nallowed-tools: Bash\r\nname: x\r\n---\r\n"), "---\r\nname: x\r\n---\r\n"
        )


class NothingMeasuredTests(CompareBase):
    """When Claude itself does not work the result is "could not be measured", not a recommendation."""

    def test_not_logged_in_is_reported_as_not_measured(self):
        """Bug: with Claude logged out every run "failed", and the report said "do not install anything" with
        exit code 0 and ok: true."""
        trial = self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=5)
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_ERROR": "Not logged in · Please run /login"}):
            code, out, _ = self.cli(trial, "--yes")
        summary = json.loads(out)
        self.assertEqual(code, compare.EXIT_NOT_MEASURED)
        self.assertFalse(summary["ok"])
        self.assertIn("nothing could be measured", summary["error"])
        self.assertIn("Not logged in", summary["error"])
        self.assertNotIn("install", summary["recommendation"].lower())
        self.assertEqual(len(self.calls()), compare.MAX_FAILED_STARTS)  # it stops instead of failing ten times
        result = json.loads((self.tmp / "results" / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(result["analysis"]["recommendation"]["action"], "not_measured")
        self.assertEqual({r["error_kind"] for a in result["arms"] for r in a["runs"]}, {"infrastructure"})
        page = (self.tmp / "results" / "report.html").read_text(encoding="utf-8")
        self.assertIn("could not be measured", page)
        self.assertLess(page.index('class="alert"'), page.index("<section"))  # the reason comes before the charts

    def test_one_error_among_good_runs_is_set_apart_and_the_trial_goes_on(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=3))
        compare.vet_arms(trial)
        outcomes = iter(
            [(1, "", "API Error: 529 overloaded")] + [(0, json.dumps({"type": "result", "total_cost_usd": 0.01}), "")] * 5
        )
        result = compare.run_trial(trial, claude_cmd=["claude"], runner=lambda *a: next(outcomes))
        self.assertEqual(sum(len(a["runs"]) for a in result["arms"]), 6)
        self.assertEqual(result["analysis"]["arms"]["baseline"]["n"], 2)
        self.assertEqual(result["analysis"]["errors"]["count"], 1)
        self.assertNotEqual(result["analysis"]["recommendation"]["action"], "not_measured")

    def test_cost_and_budget_must_be_positive_numbers(self):
        """Bug: --cost-per-run -1 gave a negative estimate that passed every budget check."""
        trial = self.write_trial([{"name": "baseline"}, self.skill_arm()])
        for flag in ("--cost-per-run", "--budget-per-run"):
            for value in ("-1", "0", "nan", "inf", "abc"):
                with self.assertRaises(SystemExit) as raised, redirect_stderr(io.StringIO()):
                    compare.main([str(trial), flag, value])
                self.assertEqual(raised.exception.code, 2, (flag, value))
        self.assertEqual(self.calls(), [])


class ReportHtmlTests(CompareBase):
    def make_result(self, **extra):
        trial = compare.load_trial(
            self.write_trial(
                [
                    {"name": "baseline"},
                    self.skill_arm(),
                    {"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")},
                ],
                **extra,
            )
        )
        compare.vet_arms(trial)
        return compare.run_trial(trial)

    def test_report_is_generated_with_charts_table_and_diff(self):
        page = report_html.render(self.make_result())
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertEqual(page.count("<svg"), 3)
        for needle in (
            "Success rate",
            "Verdict per candidate",
            "helper-skill",
            "Not enough evidence",
            "Not run (high risk)",
            "Recommendation: no conclusion yet about helper-skill",
            "weak evidence, N=2",
            "+import re",
            'class="diff"',
            "prefers-color-scheme:dark",
        ):
            self.assertIn(needle, page)

    def test_report_has_no_external_resources_or_scripts(self):
        page = report_html.render(self.make_result())
        lowered = page.lower()
        for forbidden in (
            "http://",
            "https://",
            "//cdn",
            "<script",
            "<link",
            "<img",
            "<iframe",
            "@import",
            "url(",
            " src=",
            "javascript:",
            "onclick",
            "onload",
        ):
            self.assertNotIn(forbidden, lowered, msg=forbidden)
        self.assertNotIn(str(self.tmp), page)

    def test_text_from_the_trial_is_escaped(self):
        result = self.make_result()
        result["task"] = "<script>alert(1)</script> & more"
        result["name"] = "<b>x</b>"
        page = report_html.render(result)
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; more", page)

    def test_simulated_banner_and_spanish(self):
        page = report_html.render(self.make_result(simulated=True), "es")
        self.assertIn('lang="es"', page)
        self.assertIn("Datos simulados", page)
        self.assertIn("Recomendación: aún sin conclusión sobre helper-skill", page)

    def test_cli_writes_the_file(self):
        results = self.tmp / "results.json"
        results.write_text(json.dumps(self.make_result()), encoding="utf-8")
        output = self.tmp / "out.html"
        with redirect_stdout(io.StringIO()):
            report_html.main([str(results), "-o", str(output)])
        self.assertIn("<svg", output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
