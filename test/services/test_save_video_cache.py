"""Cache-validation tests for material.save_video (hemres review 2026-12-26).

Invariant: a file published under the cache name vid-<md5(url)>.mp4 must
always decode as a real video. Pre-fix, a cache hit was trusted by
existence+size alone, so a download torn by a process kill poisoned that
URL's cache forever (every later task silently reused the junk file, then
failed downstream at ffprobe/concat).
"""

import os
import subprocess
import tempfile
import types
import unittest
from unittest.mock import patch

from app.services import material


def _make_video() -> str:
    f = tempfile.mktemp(suffix=".mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
         "-f", "lavfi", "-i", "color=c=black:s=640x640:d=1",
         "-shortest", f],
        check=True,
    )
    return f


class TestSaveVideoCache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.url = "https://example.com/clip.mp4"
        self.path = os.path.join(
            self.dir, f"vid-{material.utils.md5(self.url)}.mp4"
        )

    def test_poisoned_cache_entry_is_replaced_by_redownload(self):
        with open(self.path, "wb") as f:
            f.write(b"<!DOCTYPE html>403 Forbidden")  # torn/garbage, size>0
        good = _make_video()
        with open(good, "rb") as f:
            good_bytes = f.read()
        os.remove(good)
        resp = types.SimpleNamespace(content=good_bytes)
        with patch("app.services.material.requests.get", return_value=resp) as get:
            out = material.save_video(self.url, save_dir=self.dir)
        self.assertEqual(out, self.path)
        self.assertEqual(get.call_count, 1)
        self.assertTrue(material._is_decodable_video(self.path))
        self.assertFalse(os.path.exists(self.path + ".part"))

    def test_valid_cache_entry_is_reused_without_network(self):
        good = _make_video()
        os.replace(good, self.path)
        with patch(
            "app.services.material.requests.get",
            side_effect=AssertionError("network must not be hit"),
        ):
            out = material.save_video(self.url, save_dir=self.dir)
        self.assertEqual(out, self.path)

    def test_failed_download_leaves_no_cache_entry(self):
        with patch(
            "app.services.material.requests.get", side_effect=OSError("boom")
        ):
            out = material.save_video(self.url, save_dir=self.dir)
        self.assertEqual(out, "")
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(self.path + ".part"))

    def test_junk_download_returns_empty_and_cleans_up(self):
        resp = types.SimpleNamespace(content=b"not a video at all")
        with patch("app.services.material.requests.get", return_value=resp):
            out = material.save_video(self.url, save_dir=self.dir)
        self.assertEqual(out, "")
        self.assertFalse(os.path.exists(self.path))
        self.assertFalse(os.path.exists(self.path + ".part"))


if __name__ == "__main__":
    unittest.main()
