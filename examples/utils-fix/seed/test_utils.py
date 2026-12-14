import unittest

from utils import chunked, dedupe, humanize_bytes, parse_duration


class ChunkedTests(unittest.TestCase):
    def test_keeps_the_last_partial_chunk(self):
        self.assertEqual(chunked([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]])

    def test_exact_multiple_and_empty(self):
        self.assertEqual(chunked([1, 2, 3, 4], 2), [[1, 2], [3, 4]])
        self.assertEqual(chunked([], 3), [])

    def test_size_must_be_positive(self):
        with self.assertRaises(ValueError):
            chunked([1], 0)


class HumanizeBytesTests(unittest.TestCase):
    def test_binary_units_without_trailing_zero(self):
        self.assertEqual(humanize_bytes(12), "12 B")
        self.assertEqual(humanize_bytes(1024), "1 KB")
        self.assertEqual(humanize_bytes(1536), "1.5 KB")
        self.assertEqual(humanize_bytes(5 * 1024 ** 2), "5 MB")


class ParseDurationTests(unittest.TestCase):
    def test_single_and_combined_units(self):
        self.assertEqual(parse_duration("90s"), 90)
        self.assertEqual(parse_duration("2m"), 120)
        self.assertEqual(parse_duration("1h30m"), 5400)
        self.assertEqual(parse_duration("1h1m1s"), 3661)

    def test_invalid_values_raise(self):
        for bad in ("", "abc", "10", "5x", "1h 30m"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    parse_duration(bad)


class DedupeTests(unittest.TestCase):
    def test_keeps_first_occurrence_and_order(self):
        self.assertEqual(dedupe([3, 1, 3, 2, 1]), [3, 1, 2])

    def test_key_function(self):
        self.assertEqual(dedupe(["a", "A", "b", "B"], key=str.lower), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
