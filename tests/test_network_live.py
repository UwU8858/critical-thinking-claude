"""Optional test against the real GitHub API (3 well-known public repositories).

Skipped when there is no internet, when ``CT_SKIP_NETWORK=1`` or when GitHub answers with a rate limit (unauthenticated
callers share 60 requests an hour per address). It never spends anything and writes only to a temporary folder."""

import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import load_script

rp = load_script("reputation")

REPOS = ("anthropics/claude-code", "python/cpython", "torvalds/linux")


def internet_available() -> bool:
    if os.environ.get("CT_SKIP_NETWORK", "").strip() in ("1", "true", "yes"):
        return False
    try:
        socket.create_connection(("api.github.com", 443), timeout=3).close()
        return True
    except OSError:
        return False


@unittest.skipUnless(internet_available(), "no internet (or CT_SKIP_NETWORK=1)")
class LiveReputationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-live-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        patcher = mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": str(self.tmp / "data")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CT_JOURNAL", None)

    def test_well_known_repositories_have_stars_and_a_sensible_trust(self):
        answered = 0
        for name in REPOS:
            info = rp.lookup(name)
            if info["status"] == "rate_limited":
                self.skipTest("GitHub rate limit reached")
            if info["status"] != "ok":
                continue  # a flaky network must not fail the suite; at least one answer is required below
            answered += 1
            self.assertGreater(info["stars"], 0, name)
            self.assertIsNotNone(info["pushed_at"], name)
            self.assertIn(info["owner_type"], ("Organization", "User"), name)
            self.assertIn(info["trust"], ("official", "established", "emerging"), name)
        if not answered:
            self.skipTest("GitHub could not be reached")

    def test_the_official_repository_is_official_and_the_second_lookup_uses_the_cache(self):
        first = rp.lookup("anthropics/claude-code")
        if first["status"] != "ok":
            self.skipTest(f"GitHub did not answer: {first['status']}")
        self.assertEqual(first["trust"], "official")
        self.assertGreater(first["stars"], 0)
        with mock.patch.object(rp, "default_fetch", side_effect=AssertionError("the cache was not used")):
            second = rp.lookup("anthropics/claude-code")
        self.assertTrue(second["cached"])
        self.assertEqual(second["stars"], first["stars"])


if __name__ == "__main__":
    unittest.main()
