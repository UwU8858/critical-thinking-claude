import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests.helpers import FIXTURES, load_script

journal = load_script("journal")
report = load_script("report")
scan = load_script("scan_skill")


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"CT_JOURNAL_DIR": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("CT_JOURNAL", None)

    def cli(self, module, argv, stdin=""):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out):
            module.main(argv)
        return out.getvalue()

    def test_empty_report_has_stable_shape(self):
        data = json.loads(self.cli(report, ["--json"]))
        self.assertEqual((data["schema_version"], data["kind"]), (1, "critical-thinking-report"))
        self.assertEqual(data["recommendations"], {"total": 0, "latest": []})
        self.assertEqual(data["scans"], {"total": 0, "latest": []})
        self.assertEqual(data["profile"]["schema_version"], 1)
        self.assertTrue(data["journal_enabled"])

    def test_report_merges_profile_recommendations_and_scans(self):
        self.cli(journal, ["log-prompt"], json.dumps({"prompt": "write tests for billing", "cwd": "/a/shop"}))
        for index in range(3):
            self.cli(journal, ["log-recommendation"], json.dumps(
                {"task": f"task {index}", "outcome": "reuse", "options": [{"name": f"opt-{index}"}]}))
        self.cli(scan, [str(FIXTURES / "malicious-skill"), "--record"])
        self.cli(scan, [str(FIXTURES / "clean-skill"), "--record"])

        data = json.loads(self.cli(report, ["--limit", "2"]))
        self.assertEqual(data["profile"]["prompts"], 1)
        self.assertEqual(data["recommendations"]["total"], 3)
        self.assertEqual([r["task"] for r in data["recommendations"]["latest"]], ["task 2", "task 1"])
        self.assertEqual([s["target"] for s in data["scans"]["latest"]], ["clean-skill", "malicious-skill"])
        self.assertEqual(data["scans"]["latest"][1]["risk"], "high")

    def test_off_switch_is_reported(self):
        with mock.patch.dict(os.environ, {"CT_JOURNAL": "off"}):
            data = json.loads(self.cli(report, []))
        self.assertFalse(data["journal_enabled"])


if __name__ == "__main__":
    unittest.main()
