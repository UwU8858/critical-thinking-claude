import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import load_script

compare = load_script("compare")
measure = load_script("measure")
ev = load_script("eval_categorize")


class MeasureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ct-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_compare_still_exposes_the_measuring_names(self):
        for name in ("snapshot", "diff_snapshots", "parse_test_counts", "run_verification", "run_verification_full"):
            self.assertTrue(callable(getattr(compare, name)), name)
        for name in ("MAX_PATCH_BYTES", "MAX_DIFF_CHARS", "MAX_SEED_FILE_BYTES"):
            self.assertEqual(getattr(compare, name), getattr(measure, name), name)

    def test_snapshot_and_diff(self):
        (self.tmp / "a.txt").write_text("one\n", encoding="utf-8")
        before = measure.snapshot(self.tmp)
        (self.tmp / "a.txt").write_text("one\ntwo\n", encoding="utf-8")
        (self.tmp / "b.txt").write_text("new\n", encoding="utf-8")
        result = measure.diff_snapshots(before, measure.snapshot(self.tmp))
        self.assertEqual((result["files_changed"], result["lines_added"], result["lines_removed"]), (2, 2, 0))

    def test_parse_test_counts(self):
        self.assertEqual(
            measure.parse_test_counts("Ran 5 tests in 0.1s\n\nFAILED (failures=2)"), {"passed": 3, "failed": 2, "total": 5}
        )
        self.assertEqual(measure.parse_test_counts("nothing useful"), {"passed": None, "failed": None, "total": None})

    def test_run_verification_reports_exit_code(self):
        trial = {"verify_argv": [sys.executable, "-c", "print('hi'); raise SystemExit(3)"]}
        code, tail = measure.run_verification(trial, self.tmp)
        self.assertEqual((code, tail), (3, "hi"))


class LoadCategorizerTests(unittest.TestCase):
    def test_a_path_that_is_not_python_gives_a_clear_error(self):
        # spec_from_file_location returns None for an unknown extension: that used to crash with AttributeError
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "journal.txt"
            bad.write_text("x = 1\n", encoding="utf-8")
            with self.assertRaises(ImportError):
                ev.load_categorizer(str(bad))


if __name__ == "__main__":
    unittest.main()
