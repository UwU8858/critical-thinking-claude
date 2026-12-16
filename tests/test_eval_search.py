import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.helpers import load_script

ev = load_script("eval_search")


class PrecisionTests(unittest.TestCase):
    def test_precision_counts_acceptable_results_among_the_first_five(self):
        labels = {"a": 2, "b": 0, "c": 1, "d": 0, "e": 0, "f": 2}
        value, hits, unlabeled = ev.precision(["a", "b", "c", "d", "e", "f"], labels)
        self.assertEqual((value, hits, unlabeled), (0.4, 2, []))

    def test_showing_fewer_does_not_help_when_more_good_results_exist(self):
        labels = {"a": 2, "b": 1, "c": 1}
        self.assertAlmostEqual(ev.precision(["a"], labels)[0], 1 / 3)
        self.assertEqual(ev.precision(["a", "b", "c"], labels)[0], 1.0)

    def test_showing_nothing_is_right_only_when_nothing_good_is_known(self):
        self.assertEqual(ev.precision([], {"a": 0})[0], 1.0)
        self.assertEqual(ev.precision([], {"a": 1})[0], 0.0)

    def test_unlabeled_results_count_as_misses_and_are_reported(self):
        value, _, unlabeled = ev.precision(["x", "a"], {"a": 2})
        self.assertEqual((value, unlabeled), (0.5, ["x"]))


class ReplayTests(unittest.TestCase):
    def test_the_query_is_the_key_and_unknown_queries_answer_nothing(self):
        repo = {"full_name": "o/pdf-skill", "description": "PDF"}
        responses = {"queries": {"pdf skill": ["o/pdf-skill"]}, "repos": {"o/pdf-skill": repo}}
        fetch = ev.Replay(responses)
        self.assertEqual(
            fetch("https://api.github.com/search/repositories" + "?q=pdf+skill&per_page=20", {}, 5)[0]["items"], [repo]
        )
        self.assertEqual(fetch("https://api.github.com/search/repositories" + "?q=other", {}, 5)[0]["items"], [])
        self.assertEqual(fetch.missing, ["other"])
        self.assertEqual(ev.response_key("https://x/?q=a&sort=stars"), "stars|a")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-evalsearch-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        prompts = [
            {"id": 1, "text": "extract tables from pdf files", "split": "dev", "queries": ["pdf tables"], "tech": ["pdf"]},
            {"id": 2, "text": "extract tables from pdf files please", "split": "holdout", "queries": [], "tech": []},
        ]
        (self.tmp / "prompts.jsonl").write_text("\n".join(json.dumps(p) for p in prompts) + "\n", "utf-8")
        repo = {
            "full_name": "o/pdf-tables",
            "description": "Extract tables from PDF files, a Claude skill",
            "stargazers_count": 500,
            "license": {"spdx_id": "MIT"},
            "owner": {"login": "o", "type": "Organization"},
            "created_at": "2026-01-01T00:00:00Z",
            "pushed_at": "2026-12-01T00:00:00Z",
        }
        queries = {
            "pdf tables skill in:name,description,topics archived:false": ["o/pdf-tables"],
            "pdf tables claude in:name,description,topics archived:false": ["o/pdf-tables"],
        }
        responses = {"now": "2026-12-16T00:00:00+00:00", "queries": queries, "repos": {"o/pdf-tables": repo}}
        (self.tmp / "responses.json").write_text(json.dumps(responses), "utf-8")
        (self.tmp / "labels.json").write_text(json.dumps({"1": {"o/pdf-tables": 2}, "2": {"o/pdf-tables": 2}}), "utf-8")

    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = ev.main(["--data", str(self.tmp), "--no-catalog", *args])
        return code, out.getvalue()

    def test_claude_mode_finds_the_labeled_skill_offline(self):
        code, out = self.run_cli("--split", "dev", "--mode", "claude", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["summary"]["dev/claude"]["p_at_5"], 1.0)

    def test_min_fails_below_the_threshold(self):
        code, _ = self.run_cli("--split", "dev", "--mode", "claude", "--min", "1.01")
        self.assertEqual(code, 1)

    def test_details_are_refused_for_the_holdout_split(self):
        with self.assertRaises(SystemExit):
            self.run_cli("--split", "holdout", "--details")

    def test_shipped_data_is_complete(self):
        prompts, responses, labels = ev.load_data()
        self.assertGreaterEqual(len(prompts), 40)
        self.assertEqual({p["split"] for p in prompts}, {"dev", "holdout"})
        self.assertEqual(sum(p.get("origin") == "evaluator" for p in prompts), 15)
        for prompt in prompts:
            self.assertIn(str(prompt["id"]), labels)
        self.assertTrue(responses["queries"])


if __name__ == "__main__":
    unittest.main()
