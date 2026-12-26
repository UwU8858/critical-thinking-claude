import io
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.helpers import POSIX_ONLY, load_script

rp = load_script("reputation")

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def iso(days_ago):
    return (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def payload(stars=250, pushed=10, archived=False, license="MIT", owner="Organization", **extra):
    data = {
        "full_name": "acme/tool",
        "stargazers_count": stars,
        "forks_count": 7,
        "pushed_at": iso(pushed),
        "created_at": iso(900),
        "archived": archived,
        "open_issues_count": 4,
        "license": {"spdx_id": license} if license else None,
        "owner": {"login": "acme", "type": owner},
    }
    data.update(extra)
    return data


class FakeFetch:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, full_name, timeout):
        self.calls.append((full_name, timeout))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-rep-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        patcher = mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": str(self.tmp / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for var in ("CT_JOURNAL", "CT_MIN_TRUST"):
            os.environ.pop(var, None)

    def look(self, answer, ref="acme/tool", **kw):
        fetch = FakeFetch(answer)
        kw.setdefault("now", NOW)
        return rp.lookup(ref, fetch=fetch, **kw), fetch


class RefTests(unittest.TestCase):
    def test_parse_repo_ref(self):
        ok = {
            "owner/name": "owner/name",
            "https://github.com/owner/name": "owner/name",
            "https://github.com/owner/name/": "owner/name",
            "https://github.com/owner/name.git": "owner/name",
            "https://github.com/owner/name/tree/main/skills/x": "owner/name",
            "git@github.com:owner/name.git": "owner/name",
            "github.com/owner/name": "owner/name",
            "  anthropics/claude-code ": "anthropics/claude-code",
            "a-b/c.d_e": "a-b/c.d_e",
        }
        for text, want in ok.items():
            self.assertEqual(rp.parse_repo_ref(text), want, text)
        for bad in (
            "",
            "name",
            "example",
            "https://example.org/owner/name",
            "a/b/c",
            "../x",
            "a/..",
            None,
            5,
            "https://gitlab.com/owner/name",
            "-a/b",
            "a b/c",
        ):
            self.assertIsNone(rp.parse_repo_ref(bad), bad)

    def test_official_sources(self):
        self.assertTrue(rp.is_official("anthropics/claude-code"))
        self.assertTrue(rp.is_official("Anthropics/skills"))
        self.assertFalse(rp.is_official("someone/x", "some-marketplace"))
        self.assertFalse(rp.is_official("anthropics-fan/x"))
        self.assertFalse(rp.is_official(None, None))

    def test_a_marketplace_name_alone_is_not_enough(self):
        """Bug: any repository, even one that does not exist, was "official" when the caller wrote
        `claude-plugins-official` as its source."""
        with LISTED:
            self.assertFalse(rp.is_official("evil/nothing", "claude-plugins-official"))
            self.assertFalse(rp.is_official(None, "claude-plugins-official"))
            self.assertFalse(rp.is_official(None, "nothing@claude-plugins-official"))
            self.assertFalse(rp.is_official("evil/nothing", "claude-plugins-official", name="nothing"))
            self.assertFalse(rp.is_official("someone/plugin", "other-market", name="plug"))

    def test_what_the_bundled_catalog_lists_is_official(self):
        with LISTED:
            self.assertTrue(rp.is_official("Someone/Plugin", "claude-plugins-official"))  # by its repository
            self.assertTrue(rp.is_official(None, "plug@claude-plugins-official"))  # by its name
            self.assertTrue(rp.is_official("moved/elsewhere", "Claude-Plugins-Official", name="Plug"))


# The bundled catalog, replaced by one invented entry: a plugin "plug" of someone/plugin in the official marketplace.
LISTED = mock.patch.object(
    rp.catalog,
    "load",
    lambda path=None: {
        "entries": [
            {
                "id": "claude-plugins-official:plug",
                "name": "plug",
                "marketplace": "claude-plugins-official",
                "url": "https://github.com/someone/plugin",
            }
        ]
    },
)


class TrustTests(unittest.TestCase):
    def trust(self, stars, pushed_days=10, archived=False, license="MIT", official=False):
        return rp.trust_level(stars, iso(pushed_days), archived, license, official, NOW)[0]

    def test_levels(self):
        self.assertEqual(self.trust(100), "established")
        self.assertEqual(self.trust(5000), "established")
        self.assertEqual(self.trust(99), "emerging")
        self.assertEqual(self.trust(20), "emerging")
        self.assertEqual(self.trust(19), "unknown")
        self.assertEqual(self.trust(0), "unknown")
        self.assertEqual(self.trust(5000, official=True), "official")
        self.assertEqual(rp.trust_level(None, None, None, None, True, NOW)[0], "official")

    def test_boundaries_of_activity(self):
        self.assertEqual(self.trust(500, pushed_days=365), "established")
        self.assertEqual(self.trust(500, pushed_days=366), "unknown")  # idle 12 to 18 months: not offered
        self.assertEqual(self.trust(500, pushed_days=548), "unknown")
        self.assertEqual(self.trust(500, pushed_days=549), "stale")
        self.assertEqual(self.trust(30, pushed_days=400), "unknown")

    def test_archived_and_missing_license(self):
        self.assertEqual(self.trust(9000, archived=True), "stale")
        self.assertEqual(self.trust(9000, archived=True, official=False, pushed_days=1), "stale")
        self.assertEqual(self.trust(500, license=None), "emerging")
        self.assertEqual(self.trust(500, license="NOASSERTION"), "emerging")
        self.assertEqual(self.trust(50, license=None), "emerging")

    def test_no_data_is_unknown(self):
        self.assertEqual(rp.trust_level(None, None, None, None, False, NOW)[0], "unknown")
        self.assertEqual(rp.trust_level("12", iso(1), False, "MIT", False, NOW)[0], "unknown")
        self.assertEqual(rp.trust_level(500, None, False, "MIT", False, NOW)[0], "unknown")
        self.assertEqual(rp.trust_level(500, "not a date", False, "MIT", False, NOW)[0], "unknown")

    def test_ordering_and_minimum(self):
        order = ["stale", "unknown", "emerging", "established", "official"]
        self.assertEqual(list(rp.TRUST_LEVELS), order)
        self.assertTrue(rp.meets_minimum("official", "established"))
        self.assertTrue(rp.meets_minimum("emerging", "emerging"))
        self.assertFalse(rp.meets_minimum("unknown", "emerging"))
        self.assertFalse(rp.meets_minimum("stale", "unknown"))
        self.assertTrue(rp.meets_minimum("stale", "stale"))
        self.assertFalse(rp.meets_minimum("nonsense", "emerging"))
        self.assertFalse(rp.meets_minimum(None, "emerging"))

    def test_thresholds_are_the_documented_ones(self):
        self.assertEqual((rp.ESTABLISHED_MIN_STARS, rp.EMERGING_MIN_STARS, rp.ACTIVE_DAYS, rp.STALE_DAYS), (100, 20, 365, 548))
        self.assertEqual((rp.CACHE_TTL_SECONDS, rp.TIMEOUT_SECONDS), (86400, 5.0))


class LookupTests(Base):
    def test_ok_answer_has_every_field(self):
        info, fetch = self.look(payload(stars=1234, license="Apache-2.0", owner="User", archived=False))
        self.assertEqual(
            (info["status"], info["stars"], info["forks"], info["archived"], info["license"]),
            ("ok", 1234, 7, False, "Apache-2.0"),
        )
        self.assertEqual((info["owner_type"], info["open_issues"], info["trust"]), ("User", 4, "established"))
        self.assertEqual(info["pushed_at"], iso(10))
        self.assertEqual(info["created_at"], iso(900))
        self.assertFalse(info["cached"])
        self.assertEqual(fetch.calls, [("acme/tool", 5.0)])  # 5 second limit

    def test_organization_versus_user(self):
        self.assertEqual(self.look(payload(owner="Organization"))[0]["owner_type"], "Organization")
        self.assertEqual(self.look(payload(owner="User"), ref="u/x", use_cache=False)[0]["owner_type"], "User")
        self.assertIsNone(self.look(payload(owner="Bot"), ref="b/x", use_cache=False)[0]["owner_type"])

    def test_archived_repository_is_stale(self):
        info, _ = self.look(payload(stars=9000, archived=True))
        self.assertEqual((info["archived"], info["trust"]), (True, "stale"))
        self.assertIn("archived", info["trust_reason"])

    def test_no_license(self):
        info, _ = self.look(payload(stars=500, license=None))
        self.assertIsNone(info["license"])
        self.assertEqual(info["trust"], "emerging")
        info, _ = self.look(payload(stars=500, license="NOASSERTION"), ref="a/b")
        self.assertIsNone(info["license"])

    def test_old_push_is_stale(self):
        info, _ = self.look(payload(stars=800, pushed=600))
        self.assertEqual(info["trust"], "stale")

    def test_official_by_owner_and_by_marketplace(self):
        info, _ = self.look(payload(stars=3), ref="https://github.com/anthropics/claude-code")
        self.assertEqual((info["trust"], info["official"]), ("official", True))
        with LISTED:
            info, _ = self.look(payload(stars=3), ref="someone/plugin", source="claude-plugins-official")
            self.assertEqual(info["trust"], "official")
            info, _ = self.look(payload(stars=3), ref="evil/nothing", source="claude-plugins-official", use_cache=False)
            self.assertEqual((info["trust"], info["official"]), ("unknown", False))

    def test_official_marketplace_survives_a_network_failure(self):
        with LISTED:
            info, _ = self.look(urllib.error.URLError("offline"), ref="someone/plugin", source="claude-plugins-official")
            self.assertEqual((info["status"], info["trust"]), ("unreachable", "official"))
            info, _ = self.look(rp.FetchError("not_found", "x"), ref="evil/nothing", source="claude-plugins-official")
            self.assertEqual(info["trust"], "unknown")

    def test_no_internet_is_unknown_not_a_crash(self):
        for error in (
            urllib.error.URLError("offline"),
            OSError("no route"),
            TimeoutError("slow"),
            rp.FetchError("unreachable", "x"),
        ):
            info, _ = self.look(error, use_cache=False)
            self.assertEqual(info["trust"], "unknown", error)
            self.assertIsNone(info["stars"])
            self.assertEqual(info["status"], "unreachable")

    def test_broken_answers_are_unknown(self):
        for answer in ("not a dict", [1, 2], {}, {"stargazers_count": "many"}, {"stargazers_count": None}, None, 42):
            info, _ = self.look(answer, use_cache=False)
            self.assertEqual((info["status"], info["trust"]), ("bad_response", "unknown"), answer)
        info, _ = self.look(ValueError("bad json"), use_cache=False)
        self.assertEqual(info["trust"], "unknown")

    def test_rate_limit_and_not_found(self):
        info, _ = self.look(rp.FetchError("rate_limited", "HTTP 403"), use_cache=False)
        self.assertEqual((info["status"], info["trust"]), ("rate_limited", "unknown"))
        self.assertIn("rate_limited", info["trust_reason"])
        info, _ = self.look(rp.FetchError("not_found", "x"), use_cache=False)
        self.assertEqual((info["status"], info["trust"]), ("not_found", "unknown"))

    def test_no_repository_reference(self):
        for ref in (None, "", "example", "https://example.org/x"):
            info, fetch = self.look({}, ref=ref)
            self.assertEqual((info["status"], info["trust"], fetch.calls), ("no_repo", "unknown", []))

    def test_failures_are_never_cached(self):
        self.look(rp.FetchError("rate_limited", "429"))
        self.assertFalse(rp.cache_dir().exists() and any(rp.cache_dir().iterdir()))


class HttpTests(unittest.TestCase):
    def http_error(self, code):
        error = urllib.error.HTTPError("https://api.github.com/x", code, "msg", {}, io.BytesIO(b""))
        self.addCleanup(error.close)  # an unclosed HTTPError raises a ResourceWarning
        return error

    def test_status_codes_map_to_statuses(self):
        for code, status in ((403, "rate_limited"), (429, "rate_limited"), (404, "not_found"), (500, "unreachable")):
            with mock.patch.object(rp.urllib.request, "urlopen", side_effect=self.http_error(code)):
                with self.assertRaises(rp.FetchError) as ctx:
                    rp.fetch_with_http("a/b", 5.0)
            self.assertEqual(ctx.exception.status, status, code)

    def test_network_and_json_errors(self):
        with mock.patch.object(rp.urllib.request, "urlopen", side_effect=urllib.error.URLError("down")):
            with self.assertRaises(rp.FetchError) as ctx:
                rp.fetch_with_http("a/b", 5.0)
        self.assertEqual(ctx.exception.status, "unreachable")
        fake = mock.MagicMock()
        fake.__enter__.return_value.read.return_value = b"<html>"
        with mock.patch.object(rp.urllib.request, "urlopen", return_value=fake):
            with self.assertRaises(rp.FetchError) as ctx:
                rp.fetch_with_http("a/b", 5.0)
        self.assertEqual(ctx.exception.status, "bad_response")

    def test_request_has_a_timeout_and_no_token(self):
        fake = mock.MagicMock()
        fake.__enter__.return_value.read.return_value = json.dumps(payload()).encode()
        with (
            mock.patch.dict(os.environ, {"GITHUB_TOKEN": "secret-token"}),
            mock.patch.object(rp.urllib.request, "urlopen", return_value=fake) as urlopen,
        ):
            self.assertEqual(rp.fetch_with_http("a/b", 5.0)["stargazers_count"], 250)
        request = urlopen.call_args.args[0]
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 5.0)
        self.assertFalse(request.has_header("Authorization"))
        self.assertTrue(request.full_url.endswith("/repos/a/b"))


class GhTests(unittest.TestCase):
    def done(self, code, out="", err=""):
        return mock.Mock(returncode=code, stdout=out, stderr=err)

    def test_gh_is_used_first_and_http_is_the_fallback(self):
        with (
            mock.patch.object(rp.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(rp.subprocess, "run", return_value=self.done(0, json.dumps(payload(stars=77)))) as run,
            mock.patch.object(rp, "fetch_with_http") as http,
        ):
            self.assertEqual(rp.default_fetch("a/b", 5.0)["stargazers_count"], 77)
        http.assert_not_called()
        self.assertEqual(run.call_args.args[0][1:], ["api", "repos/a/b"])
        self.assertEqual(run.call_args.kwargs["timeout"], 5.0)
        with (
            mock.patch.object(rp.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(rp.subprocess, "run", return_value=self.done(1, "", "gh auth login")),
            mock.patch.object(rp, "fetch_with_http", return_value=payload(stars=5)) as http,
        ):
            self.assertEqual(rp.default_fetch("a/b", 5.0)["stargazers_count"], 5)
        http.assert_called_once()

    def test_without_gh_or_when_gh_hangs_the_public_api_is_used(self):
        with (
            mock.patch.object(rp.shutil, "which", return_value=None),
            mock.patch.object(rp, "fetch_with_http", return_value=payload(stars=9)) as http,
        ):
            self.assertEqual(rp.default_fetch("a/b", 5.0)["stargazers_count"], 9)
        http.assert_called_once()
        with (
            mock.patch.object(rp.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(rp.subprocess, "run", side_effect=rp.subprocess.TimeoutExpired("gh", 5)),
            mock.patch.object(rp, "fetch_with_http", return_value=payload(stars=9)),
        ):
            self.assertEqual(rp.default_fetch("a/b", 5.0)["stargazers_count"], 9)

    def test_not_found_from_gh_is_final(self):
        with (
            mock.patch.object(rp.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(rp.subprocess, "run", return_value=self.done(1, "", "gh: Not Found (HTTP 404)")),
            mock.patch.object(rp, "fetch_with_http") as http,
        ):
            with self.assertRaises(rp.FetchError) as ctx:
                rp.default_fetch("a/b", 5.0)
        self.assertEqual(ctx.exception.status, "not_found")
        http.assert_not_called()

    def test_gh_garbage_output_is_a_bad_response(self):
        with (
            mock.patch.object(rp.shutil, "which", return_value="/usr/bin/gh"),
            mock.patch.object(rp.subprocess, "run", return_value=self.done(0, "<<<")),
        ):
            with self.assertRaises(rp.FetchError) as ctx:
                rp.fetch_with_gh("a/b", 5.0)
        self.assertEqual(ctx.exception.status, "bad_response")


class CacheTests(Base):
    def cache_files(self):
        return sorted(rp.cache_dir().glob("repo-*.json")) if rp.cache_dir().exists() else []

    def test_fresh_cache_is_used_without_calling_the_network(self):
        self.look(payload(stars=300))
        self.assertEqual(len(self.cache_files()), 1)
        info, fetch = self.look(RuntimeError("must not be called"), now=NOW + timedelta(hours=23, minutes=59))
        self.assertEqual((info["stars"], info["cached"], info["status"], info["trust"]), (300, True, "ok", "established"))
        self.assertEqual(fetch.calls, [])

    def test_expired_cache_asks_again(self):
        self.look(payload(stars=300))
        info, fetch = self.look(payload(stars=450), now=NOW + timedelta(hours=24, seconds=1))
        self.assertEqual((info["stars"], info["cached"]), (450, False))
        self.assertEqual(len(fetch.calls), 1)
        info, fetch = self.look(RuntimeError("no"), now=NOW + timedelta(hours=24, seconds=2))  # the new answer is cached
        self.assertEqual((info["stars"], info["cached"]), (450, True))

    def test_expired_cache_and_no_internet_is_unknown(self):
        self.look(payload(stars=300))
        info, _ = self.look(urllib.error.URLError("offline"), now=NOW + timedelta(days=3))
        self.assertEqual((info["trust"], info["status"]), ("unknown", "unreachable"))

    def test_no_network_gives_a_readable_message(self):
        info, _ = self.look(urllib.error.URLError("Name or service not known"))
        self.assertEqual(info["status"], "unreachable")
        self.assertTrue(info["message"].startswith("No network: could not reach GitHub"))
        self.assertNotIn("Traceback", info["message"])

    def test_http_fetch_without_network_keeps_the_reason(self):
        with mock.patch.object(rp.urllib.request, "urlopen", side_effect=urllib.error.URLError("Name or service not known")):
            with self.assertRaises(rp.FetchError) as ctx:
                rp.fetch_with_http("a/b", 5.0)
        self.assertIn("Name or service not known", ctx.exception.detail)
        self.assertIn("No network", rp.status_message(ctx.exception.status, ctx.exception.detail))

    def test_ok_lookup_has_no_message(self):
        info, _ = self.look(payload(stars=300))
        self.assertIsNone(info["message"])

    def test_trust_is_recomputed_from_the_cached_facts(self):
        self.look(payload(stars=300, pushed=10))
        info, _ = self.look(RuntimeError("no"), now=NOW + timedelta(hours=1))
        self.assertEqual(info["trust"], "established")

    def test_refresh_ignores_the_cache_but_updates_it(self):
        self.look(payload(stars=300))
        info, fetch = self.look(payload(stars=301), refresh=True)
        self.assertEqual((info["stars"], len(fetch.calls)), (301, 1))
        info, _ = self.look(RuntimeError("no"))
        self.assertEqual(info["stars"], 301)

    def test_use_cache_false_neither_reads_nor_writes(self):
        _, fetch = self.look(payload(stars=300), use_cache=False)
        self.assertEqual(self.cache_files(), [])
        _, fetch = self.look(payload(stars=300), use_cache=False)
        self.assertEqual(len(fetch.calls), 1)

    def test_broken_cache_files_are_ignored(self):
        self.look(payload(stars=300))
        path = self.cache_files()[0]
        for text in (
            "{not json",
            "[]",
            json.dumps({"fetched_at": "x", "info": {}}),
            json.dumps({"info": {}}),
            json.dumps({"fetched_at": iso(0), "info": "text"}),
        ):
            path.write_text(text, encoding="utf-8")
            info, fetch = self.look(payload(stars=222), now=NOW)
            self.assertEqual((info["stars"], len(fetch.calls)), (222, 1), text)

    def test_cache_dated_in_the_future_is_not_trusted(self):
        self.look(payload(stars=300))
        info, fetch = self.look(payload(stars=301), now=NOW - timedelta(days=2))
        self.assertEqual(len(fetch.calls), 1)

    @POSIX_ONLY
    def test_cache_lives_in_the_journal_folder_with_private_permissions(self):
        self.look(payload())
        self.assertEqual(rp.cache_dir(), self.tmp / "data" / "cache")
        self.assertEqual(self.cache_files()[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.tmp / "data").stat().st_mode & 0o777, 0o700)
        self.assertNotIn("secret", self.cache_files()[0].read_text())

    def test_journal_off_means_no_cache_files(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            self.look(payload())
        self.assertFalse((self.tmp / "data").exists())

    def test_different_repos_have_different_cache_files(self):
        self.look(payload(stars=1), ref="a/b")
        self.look(payload(stars=2), ref="a/c")
        self.assertEqual(len(self.cache_files()), 2)
        self.assertEqual(self.look(RuntimeError("no"), ref="a/b")[0]["stars"], 1)


class SettingsTests(Base):
    def test_default_is_emerging(self):
        self.assertEqual(rp.min_trust_setting(), "emerging")

    def test_file_then_environment(self):
        rp.set_min_trust("established")
        self.assertEqual(rp.min_trust_setting(), "established")
        if os.name == "posix":
            self.assertEqual((self.tmp / "data" / "config.json").stat().st_mode & 0o777, 0o600)
        with mock.patch.dict(os.environ, {"CT_MIN_TRUST": "unknown"}):
            self.assertEqual(rp.min_trust_setting(), "unknown")
        with mock.patch.dict(os.environ, {"CT_MIN_TRUST": "bogus"}):
            self.assertEqual(rp.min_trust_setting(), "established")

    def test_bad_values_fall_back(self):
        (self.tmp / "data").mkdir(mode=0o700)
        for text in ('{"min_trust": "nope"}', "garbage", "[]", '{"min_trust": 5}'):
            (self.tmp / "data" / "config.json").write_text(text, encoding="utf-8")
            self.assertEqual(rp.min_trust_setting(), "emerging", text)
        with self.assertRaises(ValueError):
            rp.set_min_trust("nope")

    def test_setting_keeps_other_keys(self):
        (self.tmp / "data").mkdir(mode=0o700)
        (self.tmp / "data" / "config.json").write_text('{"other": 1}', encoding="utf-8")
        rp.set_min_trust("emerging")
        self.assertEqual(json.loads((self.tmp / "data" / "config.json").read_text()), {"other": 1, "min_trust": "emerging"})


class FormatTests(unittest.TestCase):
    def test_stars(self):
        cases = {
            0: "0",
            950: "950",
            1000: "1k",
            1234: "1.2k",
            9999: "10k",
            12000: "12k",
            159384: "159k",
            1_500_000: "1.5M",
            None: "?",
            "x": "?",
        }
        for stars, text in cases.items():
            self.assertEqual(rp.format_stars(stars), text, stars)

    def test_age(self):
        cases = {
            0: "today",
            1: "1 day ago",
            5: "5 days ago",
            14: "2 weeks ago",
            45: "6 weeks ago",
            90: "3 months ago",
            400: "13 months ago",
            800: "2 years ago",
        }
        for days, text in cases.items():
            self.assertEqual(rp.format_age(iso(days), NOW), text, days)
        self.assertEqual(rp.format_age(None, NOW), "?")
        self.assertEqual(rp.format_age("junk", NOW), "?")

    def test_summary_line(self):
        info = {"stars": 1234, "pushed_at": iso(14), "license": "MIT"}
        self.assertEqual(rp.summary_line(info, NOW), "★ 1.2k, updated 2 weeks ago, MIT")
        self.assertEqual(rp.summary_line({**info, "license": None}, NOW), "★ 1.2k, updated 2 weeks ago, no license")
        self.assertEqual(rp.summary_line({"stars": None}, NOW), "no reputation data")
        self.assertEqual(rp.summary_line({"stars": None, "installed": True}, NOW), "installed on this machine")


class CliTests(Base):
    def run_cli(self, argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = rp.main(argv)
        return code, json.loads(out.getvalue())

    def test_prints_one_result_per_repo_and_never_fails_offline(self):
        with mock.patch.object(rp, "default_fetch", side_effect=urllib.error.URLError("offline")):
            code, data = self.run_cli(["acme/tool", "https://github.com/acme/other", "not-a-repo"])
        self.assertEqual(code, 0)
        self.assertEqual([r["trust"] for r in data["results"]], ["unknown"] * 3)
        self.assertEqual([r["status"] for r in data["results"]], ["unreachable", "unreachable", "no_repo"])
        self.assertEqual(data["min_trust"], "emerging")

    def test_summary_and_source_flag(self):
        class FixedDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW

        with (
            mock.patch.object(rp, "datetime", FixedDatetime),
            mock.patch.object(rp, "default_fetch", return_value=payload(stars=2500)),
            LISTED,
        ):
            code, data = self.run_cli(["someone/plugin", "--source", "claude-plugins-official"])
        self.assertEqual(data["results"][0]["trust"], "official")
        self.assertTrue(data["results"][0]["summary"].startswith("★ 2.5k, updated 10 days ago"))

    def test_set_min_trust(self):
        code, data = self.run_cli(["--set-min-trust", "established"])
        self.assertEqual((code, data["min_trust"]), (0, "established"))
        self.assertEqual(rp.min_trust_setting(), "established")


if __name__ == "__main__":
    unittest.main()
