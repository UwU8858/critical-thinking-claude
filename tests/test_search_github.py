import io
import json
import os
import sys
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
        "full_name": name, "html_url": f"https://github.com/{name}", "description": f"{name} description",
        "stargazers_count": stars, "forks_count": 1, "open_issues_count": 0,
        "created_at": iso(created_days_ago), "pushed_at": iso(pushed_days_ago),
        "owner": {"login": name.split("/")[0], "type": "User"}, "license": {"spdx_id": "MIT"},
        "topics": ["claude-skills"], "archived": False, "fork": False,
    }
    data.update(extra)
    return data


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
        fetch = self.make_fetch([
            [shared, repo("old/pdf-tool", 900, 1500, 800)],
            [shared, repo("new/pdf-rising", 700, 25, 1)],
        ])
        out = sg.search("pdf", topics=["claude-skills", "agent-skills"], limit=2, fetch=fetch, now=NOW,
                        include_text_query=False)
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
        error = urllib.error.HTTPError("u", 403, "rate limit exceeded", {}, None)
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
        with mock.patch.object(sg, "http_get_json", fetch), mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t0k"}), \
                redirect_stdout(out):
            code = sg.main(["pdf", "--topic", "claude-skills", "--no-text-query"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(data["authenticated"])
        self.assertEqual(seen["Authorization"], "Bearer t0k")
        self.assertEqual(data["results"][0]["full_name"], "a/b")

    def test_help(self):
        with self.assertRaises(SystemExit) as ctx, redirect_stdout(io.StringIO()):
            sg.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
