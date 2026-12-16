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
            os.environ, {"CT_CLAUDE_BIN": FAKE, "FAKE_CLAUDE_LOG": str(self.log), "CT_JOURNAL_DIR": str(self.journal_dir)}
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
