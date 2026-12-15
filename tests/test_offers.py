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

offer = load_script("offer")
journal = load_script("journal")
compare = load_script("compare")
report = load_script("report")

FAKE = f"{sys.executable} {FIXTURES / 'fake_claude.py'}"


class OfferBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-offer-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.data = self.tmp / "data"
        self.log = self.tmp / "claude-calls.jsonl"
        patcher = mock.patch.dict(os.environ, {"CT_CLAUDE_BIN": FAKE, "FAKE_CLAUDE_LOG": str(self.log),
                                               "CT_JOURNAL_DIR": str(self.data)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CT_JOURNAL", None)

    def payload(self, **extra):
        data = {"task": "Fix slugify so the tests pass.", "verify": f"{sys.executable} -m unittest",
                "seed_dir": str(FIXTURES / "trial-seed"),
                "candidates": [{"name": "helper-skill", "kind": "skill", "path": str(FIXTURES / "helper-skill"),
                                "source": "example", "url": "https://example.org/helper-skill"}]}
        data.update(extra)
        return data

    def run_cli(self, argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(err):
            code = offer.main(argv)
        text = out.getvalue()
        return code, (json.loads(text) if text.strip().startswith("{") else text), err.getvalue()

    def create(self, **extra):
        code, data, _ = self.run_cli(["create"], json.dumps(self.payload(**extra)))
        self.assertEqual(code, 0, data)
        return data

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


class CreateTests(OfferBase):
    def test_creates_a_ready_to_run_trial_and_a_pending_offer(self):
        data = self.create()
        entry = data["offer"]
        self.assertEqual((entry["type"], entry["status"], entry["repetitions"], entry["model"]), ("offer", "pending", 3, "haiku"))
        self.assertTrue(journal.valid_offer_id(entry["id"]))
        self.assertEqual(entry["estimate"], {"runs": 6, "approx_cost_per_run_usd": 0.02, "approx_total_usd": 0.12})
        self.assertEqual([(c["name"], c["source"], c["url"], c["risk"]) for c in entry["candidates"]],
                         [("helper-skill", "example", "https://example.org/helper-skill", "none")])
        self.assertEqual(entry["trial_path"], f"offers/{entry['id']}/trial.json")
        self.assertIn("Found helper-skill for this. Want to see the difference? It costs about $0.12", data["message"])
        trial = json.loads((self.data / entry["trial_path"]).read_text(encoding="utf-8"))
        self.assertEqual([a["name"] for a in trial["arms"]], ["baseline", "helper-skill"])
        self.assertEqual(trial["offer_id"], entry["id"])
        compare.load_trial(self.data / entry["trial_path"])  # it is valid as written
        self.assertEqual(self.calls(), [])  # creating an offer never starts Claude
        lines = (self.data / "offers.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(lines[0])["type"], "offer")
        self.assertNotIn(str(self.tmp), json.dumps(entry))

    def test_high_risk_candidates_never_enter_an_offer(self):
        code, data, _ = self.run_cli(["create"], json.dumps(self.payload(candidates=[
            {"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")}])))
        self.assertEqual(code, 4)
        self.assertEqual(data["excluded"][0]["name"], "evil")
        self.assertFalse((self.data / "offers.jsonl").exists())
        self.assertEqual(list((self.data / "offers").glob("*")), [])
        mixed = self.create(candidates=[{"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")},
                                        {"name": "helper-skill", "kind": "skill", "path": str(FIXTURES / "helper-skill")}])
        self.assertEqual([c["name"] for c in mixed["offer"]["candidates"]], ["helper-skill"])
        self.assertEqual(mixed["offer"]["excluded"][0]["risk"], "high")
        trial_text = (self.data / mixed["offer"]["trial_path"]).read_text(encoding="utf-8")
        self.assertNotIn("evil", trial_text)

    def test_seed_files_and_bad_input(self):
        data = self.create(seed_dir=None, seed_files={"textutils.py": "x = 1\n", "test_a.py": "import unittest\n"})
        seed = self.data / "offers" / data["offer"]["id"] / "seed"
        self.assertTrue((seed / "textutils.py").is_file())
        code, data, _ = self.run_cli(["create"], json.dumps(self.payload(seed_dir=None, seed_files={"../escape.py": "x"})))
        self.assertEqual(code, 2)
        self.assertFalse((self.data / "offers" / "escape.py").exists())
        self.assertEqual(self.run_cli(["create"], "not json")[0], 2)
        self.assertEqual(self.run_cli(["create"], json.dumps(self.payload(verify="")))[0], 2)

    def test_journal_off_stores_nothing(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            code, data, _ = self.run_cli(["create"], json.dumps(self.payload()))
        self.assertEqual(code, 1)
        self.assertFalse(self.data.exists())


class RootPermissionTests(OfferBase):
    def mode(self, path):
        return path.stat().st_mode & 0o777

    def test_new_root_is_private_even_with_a_loose_umask(self):
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        self.create()
        self.assertEqual(self.mode(self.data), 0o700)
        self.assertEqual(self.mode(self.data / "offers"), 0o700)

    def test_new_root_is_private_when_the_journal_writes_first(self):
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        nested = self.tmp / "a" / "root"
        with mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": str(nested)}):
            journal.append_jsonl("x.jsonl", {"a": 1})
        self.assertEqual(self.mode(nested), 0o700)

    def test_existing_loose_root_is_kept_and_warned_once(self):
        self.data.mkdir()
        self.data.chmod(0o755)
        journal._WARNED.clear()
        err = io.StringIO()
        with redirect_stderr(err):
            journal.append_jsonl("x.jsonl", {"a": 1})
            journal.append_jsonl("x.jsonl", {"a": 2})
        self.assertEqual(self.mode(self.data), 0o755)
        self.assertEqual(err.getvalue().count("readable by other users"), 1)


class LifecycleTests(OfferBase):
    def test_run_passes_the_budget_per_run(self):
        entry = self.create()["offer"]
        code, data, _ = self.run_cli(["run", entry["id"], "--yes", "--budget-per-run", "0.4"])
        self.assertEqual(code, 0, data)
        calls = self.calls()
        self.assertTrue(calls)
        for call in calls:
            args = call["args"]
            self.assertEqual(args[args.index("--max-budget-usd") + 1], "0.4")

    def test_dismiss(self):
        entry = self.create()["offer"]
        code, data, _ = self.run_cli(["dismiss", entry["id"]])
        self.assertEqual((code, data["offer"]["status"]), (0, "dismissed"))
        self.assertEqual(journal.get_offer(entry["id"])["status"], "dismissed")
        self.assertEqual(len(journal.read_offers()), 1)  # one offer, two lines in the log
        self.assertEqual(len((self.data / "offers.jsonl").read_text(encoding="utf-8").splitlines()), 2)
        code, data, _ = self.run_cli(["run", entry["id"], "--yes"])  # a dismissed offer cannot run
        self.assertEqual(code, 2)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.run_cli(["dismiss", entry["id"]])[0], 2)

    def test_run_without_yes_only_prints_the_estimate(self):
        entry = self.create()["offer"]
        code, data, _ = self.run_cli(["run", entry["id"]])
        self.assertEqual(code, compare.EXIT_NEEDS_YES)
        self.assertEqual(data["status"], "needs-confirmation")
        self.assertEqual(self.calls(), [])
        self.assertEqual(journal.get_offer(entry["id"])["status"], "pending")

    def test_run_with_yes_updates_the_offer_and_stores_results(self):
        entry = self.create()["offer"]
        code, data, _ = self.run_cli(["run", entry["id"], "--yes"])
        self.assertEqual(code, 0, data)
        self.assertEqual(len(self.calls()), 6)
        done = journal.get_offer(entry["id"])
        self.assertEqual(done["status"], "done")
        self.assertEqual(done["results_path"], f"offers/{entry['id']}/results/results.json")
        self.assertEqual(done["progress_path"], f"offers/{entry['id']}/results/progress.json")
        self.assertEqual(done["measured_cost_usd"], 0.48)
        results = json.loads((self.data / done["results_path"]).read_text(encoding="utf-8"))
        self.assertEqual(results["offer_id"], entry["id"])
        progress = json.loads((self.data / done["progress_path"]).read_text(encoding="utf-8"))
        self.assertEqual((progress["state"], progress["runs_done"], progress["runs_total"]), ("done", 6, 6))
        self.assertEqual(self.run_cli(["run", entry["id"], "--yes"])[0], 2)  # already done

    def test_a_crash_marks_the_offer_failed(self):
        entry = self.create()["offer"]
        with mock.patch.object(offer.compare, "run_trial", side_effect=RuntimeError("boom")), self.assertRaises(RuntimeError):
            self.run_cli(["run", entry["id"], "--yes"])
        failed = journal.get_offer(entry["id"])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("boom", failed["error"])
        self.assertEqual(self.run_cli(["dismiss", entry["id"]])[1]["offer"]["status"], "dismissed")  # failed can be dismissed

    def test_ids_cannot_traverse(self):
        for bad in ("../../etc", "x", "20260101-000000-zzzzzz"):
            self.assertEqual(self.run_cli(["show", bad])[0], 2)

    def test_report_lists_offers_newest_first(self):
        first = self.create()["offer"]
        second = self.create()["offer"]
        self.run_cli(["dismiss", first["id"]])
        out = io.StringIO()
        with redirect_stdout(out):
            report.main(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(data["offers"]["total"], 2)
        self.assertEqual(data["offers"]["pending"], 1)
        ids = [o["id"] for o in data["offers"]["latest"]]
        self.assertEqual(set(ids), {first["id"], second["id"]})
        self.assertEqual({o["id"]: o["status"] for o in data["offers"]["latest"]}[first["id"]], "dismissed")
        out = io.StringIO()
        with redirect_stdout(out):
            report.main(["--json", "--limit", "1"])
        self.assertEqual(len(json.loads(out.getvalue())["offers"]["latest"]), 1)

    def test_comparison_entries_point_to_their_results(self):
        entry = self.create()["offer"]
        self.run_cli(["run", entry["id"], "--yes"])
        out = io.StringIO()
        with redirect_stdout(out):
            report.main(["--json"])
        comparison = json.loads(out.getvalue())["comparisons"]["latest"][0]
        self.assertEqual(comparison["results_path"], f"offers/{entry['id']}/results/results.json")
        self.assertEqual(comparison["offer_id"], entry["id"])
        self.assertTrue((self.data / comparison["results_path"]).is_file())


if __name__ == "__main__":
    unittest.main()
