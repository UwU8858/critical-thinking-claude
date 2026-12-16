import json
import os
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import FIXTURES, load_script
from tests.test_compare import CompareBase

compare = load_script("compare")
report_html = load_script("report_html")
safepath = load_script("safepath")

PAGE = '<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"></head><body><h1>Hello</h1></body></html>\n'


class OutputsTests(CompareBase):
    def run_full(self, arms=None, env=None, **extra):
        trial = self.write_trial(arms or [{"name": "baseline"}, self.skill_arm()], **extra)
        with mock.patch.dict(os.environ, env or {}):
            code, out, err = self.cli(trial, "--yes", "--no-record")
        self.assertEqual(code, 0, out + err)
        return self.tmp / "results", json.loads((self.tmp / "results" / "results.json").read_text(encoding="utf-8"))

    def test_each_run_stores_its_diff_files_and_test_counts(self):
        results, data = self.run_full(repetitions=2)
        arms = {a["name"]: a for a in data["arms"]}
        self.assertEqual(arms["helper-skill"]["dir"], "helper-skill")
        run = arms["helper-skill"]["runs"][1]
        outputs = run["outputs"]
        self.assertEqual(outputs["diff_path"], "runs/helper-skill/2/diff.patch")
        patch = (results / outputs["diff_path"]).read_text(encoding="utf-8")
        self.assertIn("+import re", patch)
        self.assertEqual(outputs["changed_files"], [{"path": "textutils.py", "status": "modified"}])
        self.assertEqual(outputs["tests"]["failed"], 0)
        self.assertGreaterEqual(outputs["tests"]["passed"], 1)
        self.assertFalse(outputs["diff_truncated"])
        base = arms["baseline"]["runs"][0]["outputs"]
        self.assertGreaterEqual(base["tests"]["failed"], 1)
        self.assertEqual(base["changed_files"], [])
        self.assertEqual(arms["baseline"]["runs"][0]["outputs"]["artifacts"], [])
        self.assertNotIn(str(self.tmp), json.dumps(data))
        self.assertNotIn(str(self.tmp), patch)

    def test_big_diffs_are_truncated_and_marked(self):
        big = {"big.txt": ["0123456789abcdef\n", 40_000]}  # about 680 KB of new lines
        results, data = self.run_full(env={"FAKE_CLAUDE_FILES": json.dumps(big)}, repetitions=1)
        outputs = data["arms"][0]["runs"][0]["outputs"]
        self.assertTrue(outputs["diff_truncated"])
        stored = (results / outputs["diff_path"]).read_bytes()
        self.assertLessEqual(len(stored), 200 * 1024 + 100)
        self.assertIn(b"patch truncated", stored)
        self.assertEqual(outputs["diff_bytes"], len(stored))
        self.assertLessEqual(len(data["arms"][0]["runs"][0]["diff"]), 30_100)  # the short diff keeps its own cap
        self.assertEqual([f["path"] for f in outputs["changed_files"]], ["big.txt"])
        page = (results / "report.html").read_text(encoding="utf-8")
        self.assertIn("The diff was cut when stored", page)

    def test_design_trial_copies_only_web_files_and_never_follows_links(self):
        secret = self.tmp / "secret.html"
        secret.write_text("<p>PRIVATE</p>", encoding="utf-8")
        files = {
            "index.html": PAGE,
            "style.css": "h1{color:red}",
            "logo.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>",
            "app.js": "alert(1)",
            "run.sh": "echo hi",
            "nested/page.html": "<p>x</p>",
        }
        env = {"FAKE_CLAUDE_FILES_IF_SOLVES": json.dumps(files), "FAKE_CLAUDE_SYMLINK": json.dumps({"leak.html": str(secret)})}
        results, data = self.run_full(env=env, repetitions=1, kind="design", entry="index.html")
        self.assertEqual((data["task_kind"], data["entry"]), ("design", "index.html"))
        outputs = data["arms"][1]["runs"][0]["outputs"]
        names = sorted(a["name"] for a in outputs["artifacts"])
        self.assertEqual(names, ["index.html", "logo.svg", "nested/page.html", "style.css"])
        self.assertEqual(outputs["entry"], "artifacts/helper-skill/1/index.html")
        self.assertEqual((results / outputs["entry"]).read_text(encoding="utf-8"), PAGE)
        self.assertFalse((results / "artifacts/helper-skill/1/app.js").exists())
        self.assertFalse((results / "artifacts/helper-skill/1/leak.html").exists())
        self.assertNotIn("PRIVATE", "".join(p.read_text(errors="ignore") for p in results.rglob("*") if p.is_file()))
        baseline = data["arms"][0]["runs"][0]["outputs"]
        self.assertEqual((baseline["artifacts"], baseline["entry"]), ([], None))
        page = (results / "report.html").read_text(encoding="utf-8")
        self.assertIn('<iframe class="preview" sandbox=""', page)
        self.assertNotIn("allow-scripts", page)
        self.assertIn("Content-Security-Policy", page)
        self.assertIn('src="artifacts/helper-skill/1/index.html"', page)
        self.assertIn("What each option produced", page)
        self.assertNotIn("<script", page.lower())

    def test_design_entry_must_be_a_safe_relative_page(self):
        for entry in ("../index.html", "/etc/passwd", "notes.txt", None):
            trial = self.write_trial([{"name": "baseline"}, self.skill_arm()], kind="design", entry=entry)
            self.assertEqual(self.cli(trial)[0], 2, entry)

    def test_a_planted_link_in_the_results_folder_cannot_redirect_writes(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        results = self.tmp / "results"
        results.mkdir()
        os.symlink(outside, results / "runs")
        _, data = self.run_full(repetitions=1)
        self.assertEqual(list(outside.iterdir()), [])
        run = data["arms"][1]["runs"][0]
        self.assertIsNone(run["outputs"]["diff_path"])
        self.assertIn("storage_error", run["outputs"])

    def test_arm_names_cannot_escape_the_results_folder(self):
        trial = self.write_trial(
            [{"name": "baseline"}, {"name": "../../evil", "kind": "skill", "path": str(FIXTURES / "helper-skill")}], repetitions=1
        )
        self.assertEqual(self.cli(trial, "--yes", "--no-record")[0], 0)
        data = json.loads((self.tmp / "results" / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(data["arms"][1]["dir"], "evil")
        self.assertTrue((self.tmp / "results" / "runs" / "evil" / "1" / "diff.patch").is_file())
        self.assertFalse((self.tmp.parent / "evil").exists())

    def test_the_report_ignores_malicious_paths_in_results(self):
        results, data = self.run_full(
            env={"FAKE_CLAUDE_FILES_IF_SOLVES": json.dumps({"index.html": PAGE})},
            repetitions=1,
            kind="design",
            entry="index.html",
        )
        secret = self.tmp / "secret.html"
        secret.write_text("<p>PRIVATE</p>", encoding="utf-8")
        out = data["arms"][1]["runs"][0]["outputs"]
        for bad in ("../secret.html", str(secret), "runs/../../secret.html", "..\\secret.html"):
            out["entry"] = bad
            out["diff_path"] = bad
            page = report_html.render(data, results_dir=results)
            self.assertNotIn("<iframe", page, bad)
            self.assertNotIn("PRIVATE", page, bad)
        out["entry"], out["diff_path"] = "artifacts/helper-skill/1/index.html", "runs/helper-skill/1/diff.patch"
        link = results / "artifacts" / "helper-skill" / "1" / "linked.html"
        os.symlink(secret, link)
        out["entry"] = "artifacts/helper-skill/1/linked.html"
        out["artifacts"].append({"path": out["entry"], "name": "linked.html"})
        self.assertNotIn("<iframe", report_html.render(data, results_dir=results))
        self.assertNotIn("<iframe", report_html.render(data))  # without a results folder there is nothing to show

    def test_progress_json_can_be_read_while_the_trial_runs(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=2))
        compare.vet_arms(trial)
        out_dir = self.tmp / "live"
        seen = []

        def runner(command, prompt, cwd, env, timeout):
            seen.append(json.loads((out_dir / "progress.json").read_text(encoding="utf-8")))
            return 0, json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.25}), ""

        compare.run_trial(trial, claude_cmd=["claude"], runner=runner, out_dir=out_dir)
        self.assertEqual(
            [(p["state"], p["runs_done"], p["current"]["arm"], p["current"]["rep"]) for p in seen],
            [
                ("running", 0, "baseline", 1),
                ("running", 1, "helper-skill", 1),
                ("running", 2, "baseline", 2),
                ("running", 3, "helper-skill", 2),
            ],
        )
        self.assertEqual([p["cost_usd_so_far"] for p in seen], [0.0, 0.25, 0.5, 0.75])
        final = json.loads((out_dir / "progress.json").read_text(encoding="utf-8"))
        self.assertEqual((final["state"], final["runs_done"], final["runs_total"], final["current"]), ("done", 4, 4, None))
        self.assertEqual(final["cost_usd_so_far"], 1.0)
        self.assertEqual((final["schema_version"], final["kind"]), (1, "comparison-progress"))
        self.assertEqual(len(final["runs"]), 4)
        self.assertTrue((out_dir / "results.json").is_file())
        self.assertFalse((out_dir / "progress.json.tmp").exists())

    def test_progress_says_failed_when_the_run_crashes(self):
        trial = compare.load_trial(self.write_trial([{"name": "baseline"}, self.skill_arm()], repetitions=1))
        compare.vet_arms(trial)

        def runner(*args):
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            compare.run_trial(trial, claude_cmd=["claude"], runner=runner, out_dir=self.tmp / "live")
        self.assertEqual(json.loads((self.tmp / "live" / "progress.json").read_text(encoding="utf-8"))["state"], "failed")


class SafePathTests(unittest.TestCase):
    def test_rejects_traversal_absolute_and_links(self):
        import tempfile

        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw) / "root"
            root.mkdir()
            outside = Path(raw) / "outside"
            outside.mkdir()
            os.symlink(outside, root / "link")
            for bad in ("../x", "a/../../x", "/etc/passwd", "a\\b", "", ".", "link/file", None, "C:/x", "a\x00b"):
                with self.assertRaises(safepath.UnsafePath, msg=repr(bad)):
                    safepath.resolve_inside(root, bad)
            self.assertEqual(safepath.resolve_inside(root, "a/b.txt"), (root / "a" / "b.txt").resolve())
            with self.assertRaises(safepath.UnsafePath):
                safepath.write_inside(root, "link/file.txt", b"x")
            self.assertEqual(list(outside.iterdir()), [])

    def test_slug_is_unique_and_safe(self):
        used = set()
        self.assertEqual(safepath.slug("../../evil", used), "evil")
        self.assertEqual(safepath.slug("evil", used), "evil-2")
        self.assertEqual(safepath.slug("***", used, "arm"), "arm")


if __name__ == "__main__":
    unittest.main()
