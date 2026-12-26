"""Range-header contract tests for the stream endpoint (hemres review 2026-12-26).

Pre-fix the handler did `int(part)` over every piece of `value.split("-")`,
so a legal multi-range header ("bytes=0-1023,2048-3071") raised ValueError
and the public endpoint answered 500; "bytes=abc" and other garbage did the
same (the `split("bytes=")` itself IndexError'd when the header did not
start with the marker). Contract now: only well-formed single ranges get a
partial window; everything else serves the whole file.
"""

import unittest

from app.controllers.v1.video import parse_range_header

SIZE = 4096


class TestParseRangeHeader(unittest.TestCase):
    def test_plain_range(self):
        self.assertEqual(parse_range_header("bytes=0-1023", SIZE), (0, 1023))

    def test_open_ended(self):
        self.assertEqual(parse_range_header("bytes=1024-", SIZE), (1024, 4095))

    def test_suffix_range(self):
        self.assertEqual(parse_range_header("bytes=-500", SIZE), (3596, 4095))

    def test_suffix_larger_than_file_clamps(self):
        self.assertEqual(parse_range_header("bytes=-99999", SIZE), (0, 4095))

    def test_multi_range_falls_back_to_full_file(self):
        # Pre-fix: ValueError -> HTTP 500.
        self.assertIsNone(parse_range_header("bytes=0-1023,2048-3071", SIZE))

    def test_garbage_falls_back_to_full_file(self):
        for value in ["bytes=abc", "0-10", "bytes=", "bytes=5-3", "bytes=-0"]:
            self.assertIsNone(parse_range_header(value, SIZE), value)

    def test_unsatisfiable_start_falls_back(self):
        self.assertIsNone(parse_range_header("bytes=9999-", SIZE))

    def test_end_clamped_to_file(self):
        self.assertEqual(parse_range_header("bytes=4000-99999", SIZE), (4000, 4095))

    def test_no_header(self):
        self.assertIsNone(parse_range_header(None, SIZE))


if __name__ == "__main__":
    unittest.main()
