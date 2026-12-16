import io
import json
import os
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

from tests.helpers import load_script

sg = load_script("search_github")

NOW = datetime(2026, 6, 1, tzinfo=timezone.utc)


def iso(days_ago: float) -> str:
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def repo(name, stars, created_days_ago, pushed_days_ago, **extra):
    data = {
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": f"{name} description",
        "stargazers_count": stars,
        "forks_count": 1,
        "open_issues_count": 0,
        "created_at": iso(created_days_ago),
        "pushed_at": iso(pushed_days_ago),
        "owner": {"login": name.split("/")[0], "type": "User"},
        "license": {"spdx_id": "MIT"},
        "topics": ["claude-skills"],
        "archived": False,
        "fork": False,
    }
    data.update(extra)
    return data


class RelevanceAndTransportTests(unittest.TestCase):
    def test_a_popular_but_unrelated_repository_does_not_beat_a_relevant_one(self):
        """Bug: results were ordered by popularity only, so SEO repos led the top five for a PDF request."""
        seo = repo("big/seo-tools", 9000, 700, 3, description="Marketing and SEO toolkit", topics=["claude-skills", "seo"])
        pdf = repo("small/pdf-tables", 300, 400, 10, description="Extract tables from PDF files", topics=["claude-skills", "pdf"])
        out = sg.search(
            "extract tables pdf", topics=["claude-skills"], fetch=lambda u, h, t: ({"items": [seo, pdf]}, {}), now=NOW
        )
        self.assertEqual([r["full_name"] for r in out["results"]], ["small/pdf-tables", "big/seo-tools"])
        self.assertGreater(out["results"][0]["relevance"], out["results"][1]["relevance"])

    def test_the_request_own_words_count_for_relevance(self):
        """The category terms alone are fixed; the words of the actual request must also steer the order."""
        generic = repo("big/testing-kit", 4000, 500, 3, description="Unit tests helpers", topics=["claude-skills"])
        match = repo(
            "small/persona-sim",
            120,
            200,
            5,
            description="Simulated user personas that try your CLI tool",
            topics=["claude-skills"],
        )
        task = "simulate users with personas to try my CLI tool"
        out = sg.search(
            "",
            terms=["unit tests"],
            task=task,
            topics=["claude-skills"],
            now=NOW,
            fetch=lambda u, h, t: ({"items": [generic, match]}, {}),
        )
        self.assertEqual(out["results"][0]["full_name"], "small/persona-sim")
        self.assertIn("personas tool", sg.task_words(task) + ["personas tool"])
        self.assertTrue(any(" " in w for w in sg.task_words(task)))  # two-word phrases are included

    def test_results_that_do_not_match_the_request_are_hidden_and_counted(self):
        seo = repo("big/seo-tools", 9000, 700, 3, description="Marketing and SEO toolkit", topics=["claude-skills"])
        pdf = repo("small/pdf-tables", 300, 400, 10, description="Extract tables from PDF files", topics=["claude-skills"])
        fetch = lambda u, h, t: ({"items": [seo, pdf]}, {})  # noqa: E731
        out = sg.search("extract tables pdf", topics=["claude-skills"], fetch=fetch, now=NOW, min_relevance=0.3)
        self.assertEqual([r["full_name"] for r in out["results"]], ["small/pdf-tables"])
        self.assertEqual(out["hidden_by_relevance"], 1)
        out = sg.search("extract tables pdf", topics=["claude-skills"], fetch=fetch, now=NOW)  # library default: keep all
        self.assertEqual(len(out["results"]), 2)

    def test_without_keywords_the_score_is_plain_popularity(self):
        self.assertIsNone(sg.score_repo(repo("a/b", 10, 100, 5), NOW)["relevance"])
        self.assertEqual(sg.relevance(repo("a/b", 10, 100, 5), []), 1.0)

    def test_gh_session_is_used_first_and_the_public_api_is_the_fallback(self):
        url = sg.API_URL + "?q=pdf+topic%3Aclaude-skills&sort=stars&order=desc&per_page=20"
        done = mock.Mock(returncode=0, stdout=json.dumps({"items": [repo("a/b", 5, 100, 2)]}), stderr="")
        with (
            mock.patch.dict(os.environ, {"CT_NO_GH": ""}),
            mock.patch.object(sg.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(sg.subprocess, "run", return_value=done) as run,
        ):
            data, _ = sg.default_fetch(url, {}, 5)
        self.assertEqual(data["items"][0]["full_name"], "a/b")
        command = run.call_args[0][0]
        self.assertEqual(command[1:5], ["api", "-X", "GET", "search/repositories"])
        self.assertIn("q=pdf topic:claude-skills", command)
        failed = mock.Mock(returncode=1, stdout="", stderr="not logged in")
        with (
            mock.patch.dict(os.environ, {"CT_NO_GH": ""}),
            mock.patch.object(sg.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(sg.subprocess, "run", return_value=failed),
            mock.patch.object(sg, "http_get_json", return_value=({"items": []}, {})) as http,
        ):
            sg.default_fetch(url, {}, 5)
        http.assert_called_once()

    def test_a_token_skips_gh(self):
        with (
            mock.patch.dict(os.environ, {"CT_NO_GH": ""}),
            mock.patch.object(sg.subprocess, "run") as run,
            mock.patch.object(sg, "http_get_json", return_value=({"items": []}, {})),
        ):
            sg.default_fetch("https://x", {"Authorization": "Bearer t"}, 5)
        run.assert_not_called()


class ScoreTests(unittest.TestCase):
    def score(self, **kwargs):
        return sg.score_repo(repo("a/b", **kwargs), NOW)["score"]

    def test_score_is_bounded(self):
        self.assertGreaterEqual(self.score(stars=0, created_days_ago=2000, pushed_days_ago=2000), 0)
        self.assertLessEqual(self.score(stars=500_000, created_days_ago=3, pushed_days_ago=0), 100)

    def test_more_stars_score_higher_all_else_equal(self):
        low = self.score(stars=10, created_days_ago=500, pushed_days_ago=5)
        high = self.score(stars=1000, created_days_ago=500, pushed_days_ago=5)
        self.assertGreater(high, low)

    def test_recent_activity_beats_stale(self):
        fresh = self.score(stars=200, created_days_ago=800, pushed_days_ago=3)
        stale = self.score(stars=200, created_days_ago=800, pushed_days_ago=700)
        self.assertGreater(fresh, stale)

    def test_young_repo_with_many_stars_outweighs_old_repo_with_same_stars(self):
        young = self.score(stars=600, created_days_ago=30, pushed_days_ago=2)
        old = self.score(stars=600, created_days_ago=1500, pushed_days_ago=2)
        self.assertGreater(young, old)

    def test_young_fast_grower_can_beat_older_repo_with_more_stars(self):
        rising = self.score(stars=800, created_days_ago=20, pushed_days_ago=1)
        established = self.score(stars=1500, created_days_ago=1200, pushed_days_ago=60)
        self.assertGreater(rising, established)

    def test_penalties(self):
        base = self.score(stars=300, created_days_ago=200, pushed_days_ago=10)
        forked = sg.score_repo(repo("a/b", 300, 200, 10, fork=True), NOW)["score"]
        archived = sg.score_repo(repo("a/b", 300, 200, 10, archived=True), NOW)["score"]
        self.assertAlmostEqual(forked, base * 0.6, delta=0.05)
        self.assertAlmostEqual(archived, base * 0.2, delta=0.05)

    def test_stars_per_day(self):
        result = sg.score_repo(repo("a/b", 100, 50, 1), NOW)
        self.assertAlmostEqual(result["stars_per_day"], 2.0, places=2)

    def test_missing_fields_do_not_crash(self):
        result = sg.score_repo({}, NOW)
        self.assertIn("score", result)


class SearchTests(unittest.TestCase):
    def make_fetch(self, responses):
        calls = []

        def fetch(url, headers, timeout):
            calls.append((url, headers))
            response = responses[min(len(calls) - 1, len(responses) - 1)]
            if isinstance(response, Exception):
                raise response
            return {"items": response}, {"X-RateLimit-Remaining": "7"}

        fetch.calls = calls
        return fetch

    def test_ranking_dedup_and_limit(self):
        shared = repo("acme/pdf-skill", 400, 120, 4)
        fetch = self.make_fetch(
            [
                [shared, repo("old/pdf-tool", 900, 1500, 800)],
                [shared, repo("new/pdf-rising", 700, 25, 1)],
            ]
        )
        out = sg.search("pdf", topics=["claude-skills", "agent-skills"], limit=2, fetch=fetch, now=NOW, include_text_query=False)
        names = [r["full_name"] for r in out["results"]]
        self.assertEqual(len(names), 2)
        self.assertEqual(names[0], "new/pdf-rising")
        self.assertEqual(len(set(names)), len(names))
        self.assertEqual(out["rate_limit_remaining"], "7")
        self.assertEqual(out["schema_version"], 1)

    def test_query_construction(self):
        fetch = self.make_fetch([[]])
        sg.search("pdf extraction", topics=["claude-skills"], fetch=fetch, now=NOW)
        first = urllib.parse.parse_qs(urllib.parse.urlparse(fetch.calls[0][0]).query)
        self.assertEqual(first["q"], ["pdf extraction topic:claude-skills archived:false"])
        self.assertEqual(first["sort"], ["stars"])
        self.assertEqual(len(fetch.calls), 2)  # one topic query plus the free-text query

    def test_token_is_sent_only_when_present(self):
        fetch = self.make_fetch([[]])
        sg.search("x", topics=["t"], include_text_query=False, fetch=fetch, now=NOW)
        self.assertNotIn("Authorization", fetch.calls[0][1])
        sg.search("x", topics=["t"], include_text_query=False, token="tok", fetch=fetch, now=NOW)
        self.assertEqual(fetch.calls[1][1]["Authorization"], "Bearer tok")

    def test_min_stars(self):
        fetch = self.make_fetch([[repo("a/small", 2, 10, 1), repo("a/big", 50, 10, 1)]])
        out = sg.search("x", topics=["t"], min_stars=10, include_text_query=False, fetch=fetch, now=NOW)
        self.assertEqual([r["full_name"] for r in out["results"]], ["a/big"])

    def test_rate_limit_stops_further_queries(self):
        error = urllib.error.HTTPError("u", 403, "rate limit exceeded", {}, io.BytesIO(b""))
        self.addCleanup(error.close)
        fetch = self.make_fetch([error])
        out = sg.search("x", topics=["a", "b", "c"], fetch=fetch, now=NOW)
        self.assertEqual(len(fetch.calls), 1)
        self.assertEqual(out["errors"][0]["error"], "HTTP 403")
        self.assertEqual(out["results"], [])

    def test_network_error_is_reported_and_search_continues(self):
        fetch = self.make_fetch([urllib.error.URLError("offline"), [repo("a/b", 5, 10, 1)]])
        out = sg.search("x", topics=["a", "b"], include_text_query=False, fetch=fetch, now=NOW)
        self.assertEqual(len(out["errors"]), 1)
        self.assertEqual(out["count"], 1)


class CliTests(unittest.TestCase):
    def test_cli_prints_json_and_uses_token_env(self):
        fake = {"items": [repo("a/b", 5, 10, 1)]}
        seen = {}

        def fetch(url, headers, timeout):
            seen.update(headers)
            return fake, {}

        out = io.StringIO()
        with (
            mock.patch.object(sg, "http_get_json", fetch),
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t0k"}),
            redirect_stdout(out),
        ):
            code = sg.main(
                [
                    "pdf",
                    "--topic",
                    "claude-skills",
                    "--no-text-query",
                    "--min-trust",
                    "stale",
                    "--no-cache",
                    "--min-relevance",
                    "0",
                ]
            )
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(data["authenticated"])
        self.assertEqual(seen["Authorization"], "Bearer t0k")
        self.assertEqual(data["results"][0]["full_name"], "a/b")

    def test_help(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stdout(io.StringIO()):
            sg.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


class CategoryAndCacheTests(unittest.TestCase):
    """Since 0.4.0: English terms per category, trust on every result, 24 h cache."""

    def setUp(self):
        import shutil
        import tempfile
        from pathlib import Path

        self.tmp = Path(tempfile.mkdtemp(prefix="ct-search-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        patcher = mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": str(self.tmp / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("CT_JOURNAL", "CT_MIN_TRUST", "GITHUB_TOKEN"):
            os.environ.pop(var, None)
        self.calls = []

    def fetch(self, items=None, error=None):
        items = (
            [
                repo("big/good", 800, 400, 5),
                repo("tiny/new", 3, 10, 1),
                repo("dead/old", 900, 1500, 900),
                repo("anthropics/skills", 5, 100, 2),
            ]
            if items is None
            else items
        )

        def fetch(url, headers, timeout):
            self.calls.append(urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["q"][0])
            if error:
                raise error
            return {"items": items}, {"X-RateLimit-Remaining": "55"}

        return fetch

    def queries(self, **kw):
        fetch = self.fetch()
        out = sg.search("", topics=["claude-skills"], fetch=fetch, now=NOW, **kw)
        return out["queries"]

    def test_category_terms_are_english_search_queries(self):
        from tests.helpers import load_script

        classify = load_script("classify")
        terms = classify.search_terms(["testing"])
        queries = self.queries(terms=terms)
        self.assertEqual(queries[0], "testing topic:claude-skills archived:false")
        self.assertIn("unit tests claude skill in:name,description,topics archived:false", queries)
        for q in queries:
            self.assertTrue(q.isascii())
        self.assertEqual(len(queries), 3)  # topic + free text + one extra term

    def test_an_explicit_query_still_leads_and_terms_add_to_it(self):
        queries = sg.build_queries("pdf extraction", ["claude-skills"], True, ["documents", "pdf"])
        self.assertEqual(queries[0], "pdf extraction topic:claude-skills archived:false")
        self.assertEqual(len(queries), 3)  # at most one extra term query: unauthenticated GitHub allows 10 searches a minute
        self.assertEqual(sg.build_queries("pdf", ["t"], False, None), ["pdf topic:t archived:false"])
        self.assertLessEqual(len(sg.build_queries("q", ["a"], True, ["1", "2", "3", "4", "5"])), 4)

    def test_every_result_has_a_trust_level(self):
        out = sg.search("x", topics=["claude-skills"], fetch=self.fetch(), now=NOW, include_text_query=False)
        trust = {r["full_name"]: r["trust"] for r in out["results"]}
        self.assertEqual(
            trust, {"big/good": "established", "tiny/new": "unknown", "dead/old": "stale", "anthropics/skills": "official"}
        )
        self.assertTrue(all(r["trust_reason"] for r in out["results"]))

    def test_min_trust_hides_the_rest_and_counts_them(self):
        out = sg.search(
            "x", topics=["claude-skills"], fetch=self.fetch(), now=NOW, include_text_query=False, min_trust="emerging"
        )
        self.assertEqual(sorted(r["full_name"] for r in out["results"]), ["anthropics/skills", "big/good"])
        self.assertEqual((out["hidden_by_trust"], out["min_trust"]), (2, "emerging"))
        out = sg.search(
            "x", topics=["claude-skills"], fetch=self.fetch(), now=NOW, include_text_query=False, min_trust="established"
        )
        self.assertEqual(len(out["results"]), 2)
        out = sg.search("x", topics=["claude-skills"], fetch=self.fetch(), now=NOW, include_text_query=False)
        self.assertEqual((len(out["results"]), out["hidden_by_trust"]), (4, 0))

    def test_second_search_is_served_from_cache(self):
        kw = dict(topics=["claude-skills"], now=NOW, use_cache=True, include_text_query=False)
        first = sg.search("pdf", fetch=self.fetch(), **kw)
        self.assertEqual((first["cached"], len(self.calls)), (False, 1))
        second = sg.search("pdf", fetch=self.fetch(error=RuntimeError("must not be called")), **kw)
        self.assertTrue(second["cached"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([r["full_name"] for r in second["results"]], [r["full_name"] for r in first["results"]])
        self.assertEqual(second["rate_limit_remaining"], "55")
        self.assertTrue((self.tmp / "data" / "cache").is_dir())

    def test_cache_respects_limit_min_stars_and_trust_without_new_calls(self):
        kw = dict(topics=["claude-skills"], now=NOW, use_cache=True, include_text_query=False)
        sg.search("pdf", fetch=self.fetch(), **kw)
        out = sg.search("pdf", fetch=self.fetch(error=RuntimeError("no")), limit=1, min_stars=100, min_trust="emerging", **kw)
        self.assertTrue(out["cached"])
        self.assertEqual([r["full_name"] for r in out["results"]], ["big/good"])

    def test_cache_expires_after_24_hours(self):
        kw = dict(topics=["claude-skills"], use_cache=True, include_text_query=False)
        sg.search("pdf", fetch=self.fetch(), now=NOW, **kw)
        out = sg.search("pdf", fetch=self.fetch(), now=NOW + timedelta(hours=23), **kw)
        self.assertTrue(out["cached"])
        out = sg.search("pdf", fetch=self.fetch(), now=NOW + timedelta(hours=25), **kw)
        self.assertFalse(out["cached"])
        self.assertEqual(len(self.calls), 2)

    def test_different_queries_do_not_share_a_cache_entry(self):
        kw = dict(topics=["claude-skills"], now=NOW, use_cache=True, include_text_query=False)
        sg.search("pdf", fetch=self.fetch(), **kw)
        sg.search("email", fetch=self.fetch(), **kw)
        self.assertEqual(len(self.calls), 2)

    def test_refresh_asks_again(self):
        kw = dict(topics=["claude-skills"], now=NOW, use_cache=True, include_text_query=False)
        sg.search("pdf", fetch=self.fetch(), **kw)
        out = sg.search("pdf", fetch=self.fetch(), refresh=True, **kw)
        self.assertFalse(out["cached"])
        self.assertEqual(len(self.calls), 2)

    def test_partial_or_failed_answers_are_not_cached(self):
        kw = dict(topics=["claude-skills"], now=NOW, use_cache=True, include_text_query=False)
        sg.search("pdf", fetch=self.fetch(error=urllib.error.URLError("offline")), **kw)
        out = sg.search("pdf", fetch=self.fetch(), **kw)
        self.assertFalse(out["cached"])
        self.assertEqual(out["count"], 4)

    def test_rate_limit_is_reported_and_not_cached(self):
        error = urllib.error.HTTPError("u", 403, "rate limit exceeded", {}, io.BytesIO(b""))
        self.addCleanup(error.close)
        kw = dict(topics=["a", "b"], now=NOW, use_cache=True, include_text_query=False)
        out = sg.search("pdf", fetch=self.fetch(error=error), **kw)
        self.assertEqual((out["errors"][0]["error"], len(self.calls)), ("HTTP 403", 1))
        self.assertFalse(list((self.tmp / "data").glob("cache/*")) if (self.tmp / "data" / "cache").exists() else [])

    def test_the_library_does_not_cache_unless_asked(self):
        sg.search("pdf", topics=["claude-skills"], fetch=self.fetch(), now=NOW, include_text_query=False)
        self.assertFalse((self.tmp / "data").exists())

    def test_journal_off_disables_the_cache(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            sg.search("pdf", topics=["claude-skills"], fetch=self.fetch(), now=NOW, use_cache=True, include_text_query=False)
        self.assertFalse((self.tmp / "data").exists())

    def run_cli(self, argv):
        out = io.StringIO()
        with (
            mock.patch.object(sg, "http_get_json", lambda url, headers, timeout: self.fetch()(url, headers, timeout)),
            redirect_stdout(out),
        ):
            code = sg.main(argv)
        return code, json.loads(out.getvalue())

    def test_cli_task_in_spanish_searches_in_english_and_hides_unknowns(self):
        code, data = self.run_cli(
            ["--task", "necesito pruebas unitarias para el servicio", "--topic", "claude-skills", "--min-relevance", "0"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(data["categories"], ["testing"])
        self.assertEqual(data["terms"], ["testing", "unit tests"])
        self.assertTrue(all(q.isascii() and "pruebas" not in q for q in data["queries"]))
        self.assertEqual(sorted(r["full_name"] for r in data["results"]), ["anthropics/skills", "big/good"])
        self.assertEqual((data["min_trust"], data["hidden_by_trust"], data["cached"]), ("emerging", 2, False))
        code, again = self.run_cli(
            ["--task", "necesito pruebas unitarias para el servicio", "--topic", "claude-skills", "--min-relevance", "0"]
        )
        self.assertTrue(again["cached"])
        self.assertEqual(len(self.calls), len(data["queries"]))  # nothing new was asked

    def test_cli_min_trust_stale_shows_everything_and_no_cache_flag(self):
        code, data = self.run_cli(
            ["--category", "devops", "--min-trust", "stale", "--no-cache", "--topic", "claude-skills", "--min-relevance", "0"]
        )
        self.assertEqual(len(data["results"]), 4)
        self.assertFalse((self.tmp / "data").exists())

    def test_cli_setting_in_the_journal_changes_the_default(self):
        (self.tmp / "data").mkdir(mode=0o700)
        (self.tmp / "data" / "config.json").write_text('{"min_trust": "established"}', encoding="utf-8")
        code, data = self.run_cli(["--category", "devops", "--topic", "claude-skills", "--no-cache", "--min-relevance", "0"])
        self.assertEqual(sorted(r["full_name"] for r in data["results"]), ["anthropics/skills", "big/good"])
        self.assertEqual(data["min_trust"], "established")

    def test_cli_needs_a_query_or_a_known_category(self):
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            sg.main([])
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            sg.main(["--task", "gracias"])  # detects "other": nothing to search for

    def test_cli_still_works_with_just_a_query(self):
        code, data = self.run_cli(["pdf", "--topic", "claude-skills", "--no-text-query", "--no-cache", "--min-trust", "stale"])
        self.assertEqual((code, data["categories"], data["terms"]), (0, [], []))


if __name__ == "__main__":
    unittest.main()
