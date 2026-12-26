import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.helpers import FIXTURES, POSIX_ONLY, load_script

offer = load_script("offer")
journal = load_script("journal")
compare = load_script("compare")
report = load_script("report")
reputation = offer.reputation


def rep_info(
    stars=1234, days=14, archived=False, license="MIT", owner_type="Organization", status="ok", repo="o/n", official=False
):
    """A fixed answer for ``reputation.lookup``: no network is ever used by these tests."""
    pushed = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    info = {
        "repo": repo,
        "status": status,
        "detail": "",
        "stars": stars,
        "forks": 3,
        "pushed_at": pushed,
        "created_at": "2024-01-01T00:00:00Z",
        "archived": archived,
        "license": license,
        "owner_type": owner_type,
        "open_issues": 2,
        "cached": False,
    }
    if stars is None:
        info.update(stars=None, pushed_at=None, license=None, owner_type=None)
    trust, reason = reputation.trust_level(info["stars"], info["pushed_at"], archived, info["license"], official=official)
    info.update(trust=trust, trust_reason=reason, official=official)
    return info


FAKE = f"{sys.executable} {FIXTURES / 'fake_claude.py'}"


class OfferBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-offer-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.data = self.tmp / "data"
        self.log = self.tmp / "claude-calls.jsonl"
        patcher = mock.patch.dict(
            os.environ,
            {
                "CT_CLAUDE_BIN": FAKE,
                "CT_TRIAL_ENV": "FAKE_CLAUDE_*",
                "FAKE_CLAUDE_LOG": str(self.log),
                "CT_JOURNAL_DIR": str(self.data),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CT_JOURNAL", None)
        os.environ.pop("CT_MIN_TRUST", None)
        self.lookups = []  # (ref, source) of every reputation lookup
        self.rep_answers = {}  # ref -> info; anything else is an established repository

        def fake_lookup(ref, source=None, **_):
            self.lookups.append((ref, source))
            return dict(self.rep_answers.get(ref) or rep_info())

        lookup_patch = mock.patch.object(reputation, "lookup", fake_lookup)
        lookup_patch.start()
        self.addCleanup(lookup_patch.stop)

    def payload(self, **extra):
        data = {
            "task": "Fix slugify so the tests pass.",
            "verify": f"{sys.executable} -m unittest",
            "seed_dir": str(FIXTURES / "trial-seed"),
            "candidates": [
                {
                    "name": "helper-skill",
                    "kind": "skill",
                    "path": str(FIXTURES / "helper-skill"),
                    "source": "example",
                    "url": "https://example.org/helper-skill",
                }
            ],
        }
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
        self.assertEqual(
            [(c["name"], c["source"], c["url"], c["risk"]) for c in entry["candidates"]],
            [("helper-skill", "example", "https://example.org/helper-skill", "none")],
        )
        self.assertEqual(entry["trial_path"], f"offers/{entry['id']}/trial.json")
        self.assertIn(
            "Found helper-skill (★ 1.2k, updated 2 weeks ago, MIT) for this. Want to see the difference? It costs about $0.12",
            data["message"],
        )
        trial = json.loads((self.data / entry["trial_path"]).read_text(encoding="utf-8"))
        self.assertEqual([a["name"] for a in trial["arms"]], ["baseline", "helper-skill"])
        self.assertEqual(trial["offer_id"], entry["id"])
        compare.load_trial(self.data / entry["trial_path"])  # it is valid as written
        self.assertEqual(self.calls(), [])  # creating an offer never starts Claude
        lines = (self.data / "offers.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(lines[0])["type"], "offer")
        self.assertNotIn(str(self.tmp), json.dumps(entry))

    def test_high_risk_candidates_never_enter_an_offer(self):
        code, data, _ = self.run_cli(
            ["create"],
            json.dumps(self.payload(candidates=[{"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")}])),
        )
        self.assertEqual(code, 4)
        self.assertEqual(data["excluded"][0]["name"], "evil")
        self.assertFalse((self.data / "offers.jsonl").exists())
        self.assertEqual(list((self.data / "offers").glob("*")), [])
        mixed = self.create(
            candidates=[
                {"name": "evil", "kind": "skill", "path": str(FIXTURES / "malicious-skill")},
                {"name": "helper-skill", "kind": "skill", "path": str(FIXTURES / "helper-skill")},
            ]
        )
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

    def test_secrets_stay_out_of_the_offer(self):
        """Bug: the offer kept the instruction as typed (a pasted token included) and a copy of every file of the
        seed folder, a real .env included."""
        inert = "inert-test-value-0123456789"
        seed = self.tmp / "project"
        seed.mkdir()
        (seed / "app.py").write_text("x = 1\n", encoding="utf-8")
        (seed / ".env").write_text("API_KEY=" + inert + "\n", encoding="utf-8")
        (seed / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
        (seed / "server.key").write_text(inert, encoding="utf-8")
        data = self.create(seed_dir=str(seed), prompt="Fix app.py.\nUse the api_key=" + inert + " to call the service.")
        folder = self.data / "offers" / data["offer"]["id"]
        self.assertEqual(sorted(p.name for p in (folder / "seed").iterdir()), [".env.example", "app.py"])
        self.assertEqual(sorted(data["offer"]["seed_left_out"]), [".env", "server.key"])
        trial = json.loads((folder / "trial.json").read_text(encoding="utf-8"))
        self.assertIn("Fix app.py.\nUse the api_key=[REDACTED]", trial["task"])
        for path in self.data.rglob("*"):
            if path.is_file():
                self.assertNotIn(inert, path.read_text(encoding="utf-8", errors="replace"), path.name)

    def test_secret_looking_seed_files_are_left_out(self):
        files = {"app.py": "x = 1\n", ".env": "A=1\n", "config/.npmrc": "t\n", ".ssh/known": "k\n", ".env.example": "A=\n"}
        data = self.create(seed_dir=None, seed_files=files)
        seed = self.data / "offers" / data["offer"]["id"] / "seed"
        self.assertEqual(
            sorted(p.relative_to(seed).as_posix() for p in seed.rglob("*") if p.is_file()), [".env.example", "app.py"]
        )
        self.assertEqual(sorted(data["offer"]["seed_left_out"]), [".env", ".ssh/known", "config/.npmrc"])

    def test_journal_off_stores_nothing(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            code, data, _ = self.run_cli(["create"], json.dumps(self.payload()))
        self.assertEqual(code, 1)
        self.assertFalse(self.data.exists())


@POSIX_ONLY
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
        trial_file = (
            self.data / "offers" / entry["id"] / "trial.json"
        )  # the simulated claude costs far more than a real haiku run
        trial = json.loads(trial_file.read_text(encoding="utf-8"))
        trial["budget_usd"] = 2.0
        trial_file.write_text(json.dumps(trial), encoding="utf-8")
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


class TrustTests(OfferBase):
    """Since 0.4.0: candidates carry their reputation and unknown or stale ones are not offered."""

    def cand(self, name, url=None, **extra):
        item = {
            "name": name,
            "kind": "skill",
            "path": str(FIXTURES / "helper-skill"),
            "source": "example",
            "url": url or f"https://github.com/someone/{name}",
        }
        item.update(extra)
        return item

    def test_candidates_carry_their_reputation(self):
        self.rep_answers["https://github.com/someone/good"] = rep_info(
            stars=1234, license="Apache-2.0", owner_type="User", repo="someone/good"
        )
        entry = self.create(candidates=[self.cand("good")])["offer"]
        c = entry["candidates"][0]
        self.assertEqual((c["stars"], c["license"], c["owner_type"], c["trust"]), (1234, "Apache-2.0", "User", "established"))
        self.assertTrue(c["pushed_at"].endswith("Z"))
        self.assertEqual(entry["min_trust"], "emerging")
        self.assertEqual(self.lookups[0][0], "https://github.com/someone/good")

    def test_unknown_and_stale_are_excluded_with_a_reason(self):
        self.rep_answers["https://github.com/someone/tiny"] = rep_info(stars=3)
        self.rep_answers["https://github.com/someone/old"] = rep_info(stars=900, days=700)
        self.rep_answers["https://github.com/someone/archived"] = rep_info(stars=900, archived=True)
        self.rep_answers["https://github.com/someone/mid"] = rep_info(stars=40)
        entry = self.create(candidates=[self.cand("tiny"), self.cand("archived"), self.cand("mid")])["offer"]
        self.assertEqual([c["name"] for c in entry["candidates"]], ["mid"])
        entry2 = self.create(candidates=[self.cand("old"), self.cand("mid")])["offer"]
        self.assertEqual([e["trust"] for e in entry2["excluded"]], ["stale"])
        reasons = {e["name"]: (e["trust"], e["reason"]) for e in entry["excluded"]}
        self.assertEqual({k: v[0] for k, v in reasons.items()}, {"tiny": "unknown", "archived": "stale"})
        self.assertIn("minimum to offer is emerging", reasons["tiny"][1])
        self.assertEqual(entry["excluded"][0]["stars"], 3)

    def test_candidates_dropped_before_the_scan_do_not_look_scanned_and_clean(self):
        """Bug: they were stored with risk "none" and kind "", which reads as 'scanned, nothing found'."""
        self.rep_answers["https://github.com/someone/tiny"] = rep_info(stars=3)
        self.rep_answers["https://github.com/someone/mid"] = rep_info(stars=40)
        entry = self.create(candidates=[self.cand("tiny"), self.cand("mid")])["offer"]
        skipped = entry["excluded"][0]
        self.assertIsNone(skipped["risk"])
        self.assertIsNone(skipped["score"])
        self.assertIsNone(skipped["kind"])
        self.assertFalse(skipped["scanned"])
        self.assertTrue(entry["candidates"][0]["scanned"])
        self.assertEqual(entry["candidates"][0]["risk"], "none")

    def test_an_official_candidate_flagged_high_gets_a_false_positive_warning(self):
        self.rep_answers["anthropics/skills"] = rep_info(
            stars=None, status="unreachable", official=True, repo="anthropics/skills"
        )
        code, data, _ = self.run_cli(
            ["create"],
            json.dumps(
                self.payload(
                    candidates=[
                        self.cand(
                            "evil", url="https://example.org/x", repo="anthropics/skills", path=str(FIXTURES / "malicious-skill")
                        )
                    ]
                )
            ),
        )
        self.assertEqual(code, 4)
        self.assertIn("probably a false positive", data["excluded"][0]["reason"])

    def test_everything_below_the_minimum_means_no_offer(self):
        self.rep_answers["https://github.com/someone/tiny"] = rep_info(stars=3)
        code, data, _ = self.run_cli(["create"], json.dumps(self.payload(candidates=[self.cand("tiny")])))
        self.assertEqual(code, 4)
        self.assertEqual(data["excluded"][0]["trust"], "unknown")
        self.assertFalse((self.data / "offers.jsonl").exists())

    def test_no_internet_means_unknown_and_not_offered(self):
        self.rep_answers["https://github.com/someone/x"] = rep_info(stars=None, status="unreachable")
        code, data, _ = self.run_cli(["create"], json.dumps(self.payload(candidates=[self.cand("x")])))
        self.assertEqual(code, 4)
        self.assertEqual(data["excluded"][0]["trust"], "unknown")
        self.assertIsNone(data["excluded"][0]["stars"])

    def test_official_candidates_get_in_without_stars(self):
        self.rep_answers["anthropics/skills"] = rep_info(
            stars=None, status="unreachable", official=True, repo="anthropics/skills"
        )
        entry = self.create(candidates=[self.cand("pdf", url="https://example.org/x", repo="anthropics/skills")])["offer"]
        self.assertEqual(entry["candidates"][0]["trust"], "official")
        self.assertEqual(entry["excluded"], [])

    def test_the_marketplace_name_is_passed_so_it_can_mark_official(self):
        self.create(candidates=[self.cand("plug", marketplace="claude-plugins-official")])
        self.assertEqual(self.lookups[0][1], "claude-plugins-official")

    def test_installed_candidates_stay_allowed_even_if_unknown(self):
        self.rep_answers["https://github.com/someone/mine"] = rep_info(stars=1)
        entry = self.create(candidates=[self.cand("mine", installed=True)])["offer"]
        self.assertEqual(entry["candidates"][0]["trust"], "unknown")
        self.assertTrue(entry["candidates"][0]["installed"])
        self.assertEqual(entry["excluded"], [])

    def test_min_trust_flag_changes_the_bar(self):
        self.rep_answers["https://github.com/someone/mid"] = rep_info(stars=40)
        self.rep_answers["https://github.com/someone/tiny"] = rep_info(stars=3)
        code, data, _ = self.run_cli(
            ["create", "--min-trust", "established"], json.dumps(self.payload(candidates=[self.cand("mid")]))
        )
        self.assertEqual(code, 4)
        code, data, _ = self.run_cli(
            ["create", "--min-trust", "unknown"], json.dumps(self.payload(candidates=[self.cand("tiny"), self.cand("mid")]))
        )
        self.assertEqual(code, 0)
        self.assertEqual(data["offer"]["min_trust"], "unknown")
        self.assertEqual([c["name"] for c in data["offer"]["candidates"]], ["tiny", "mid"])

    def test_min_trust_setting_in_the_journal_and_the_environment(self):
        self.rep_answers["https://github.com/someone/mid"] = rep_info(stars=40)
        self.data.mkdir(parents=True, exist_ok=True)
        (self.data / "config.json").write_text('{"min_trust": "established"}', encoding="utf-8")
        code, data, _ = self.run_cli(["create"], json.dumps(self.payload(candidates=[self.cand("mid")])))
        self.assertEqual(code, 4)
        with mock.patch.dict(os.environ, {"CT_MIN_TRUST": "emerging"}):  # the environment wins over the file
            code, data, _ = self.run_cli(["create"], json.dumps(self.payload(candidates=[self.cand("mid")])))
        self.assertEqual(code, 0)

    def test_message_shows_stars_age_and_license_of_each_candidate(self):
        self.rep_answers["https://github.com/someone/a"] = rep_info(stars=1234, days=14, license="MIT")
        self.rep_answers["https://github.com/someone/b"] = rep_info(stars=57, days=100, license=None)
        data = self.create(candidates=[self.cand("a"), self.cand("b")])
        self.assertIn(
            "Found a (★ 1.2k, updated 2 weeks ago, MIT), b (★ 57, updated 3 months ago, no license) for this.", data["message"]
        )

    def test_old_offers_without_reputation_still_work(self):
        entry = {
            "v": 1,
            "ts": "2026-12-01T00:00:00Z",
            "type": "offer",
            "id": "20261201-000000-abcdef",
            "status": "pending",
            "created_at": "2026-12-01T00:00:00Z",
            "updated_at": "2026-12-01T00:00:00Z",
            "project": "p",
            "task": "t",
            "task_kind": "code",
            "model": "haiku",
            "repetitions": 3,
            "candidates": [{"name": "old", "kind": "skill", "source": "s", "url": "u", "risk": "none", "score": 0}],
            "excluded": [],
            "estimate": {"runs": 6, "approx_cost_per_run_usd": 0.02, "approx_total_usd": 0.12},
            "trial_path": "offers/20261201-000000-abcdef/trial.json",
            "results_path": None,
            "progress_path": None,
            "report_path": None,
            "measured_cost_usd": None,
            "error": None,
        }
        journal.append_jsonl(journal.OFFERS_FILE, entry)
        self.assertEqual(offer.offer_message(entry), "Found old for this. Want to see the difference? It costs about $0.12")
        code, data, _ = self.run_cli(["show", entry["id"]])
        self.assertEqual((code, data["offer"]["candidates"][0]["name"]), (0, "old"))
        code, data, _ = self.run_cli(["dismiss", entry["id"]])
        self.assertEqual((code, data["offer"]["status"]), (0, "dismissed"))
        latest = report.build_report()["offers"]["latest"][0]
        self.assertEqual(latest["candidates"][0]["trust"], None)
        self.assertEqual(latest["candidates"][0]["stars"], None)
        self.assertIsNone(latest["min_trust"])

    def test_report_json_carries_the_new_fields_and_the_policy(self):
        self.rep_answers["https://github.com/someone/good"] = rep_info(stars=500)
        self.create(candidates=[self.cand("good")])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(report.main(["--json"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["schema_version"], 1)
        cand = data["offers"]["latest"][0]["candidates"][0]
        self.assertEqual(
            (cand["stars"], cand["trust"], cand["license"], cand["owner_type"]), (500, "established", "MIT", "Organization")
        )
        self.assertIn("pushed_at", cand)
        self.assertEqual(data["trust_policy"]["min_trust"], "emerging")
        self.assertEqual(data["trust_policy"]["thresholds"]["established_min_stars"], 100)

    def test_recommendation_log_accepts_reputation_and_old_entries(self):
        entry = journal.build_recommendation_entry(
            {
                "task": "t",
                "outcome": "reuse",
                "options": [
                    {
                        "name": "a",
                        "kind": "plugin",
                        "stars": 120,
                        "trust": "established",
                        "license": "MIT",
                        "pushed_at": "2026-12-01T00:00:00Z",
                    },
                    {"name": "b", "kind": "plugin"},
                ],
            }
        )
        self.assertEqual((entry["v"], entry["options"][0]["stars"], entry["options"][0]["trust"]), (1, 120, "established"))
        self.assertNotIn("stars", entry["options"][1])


if __name__ == "__main__":
    unittest.main()
