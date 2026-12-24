"""Property-based tests for bugs fixed in this fork.

Each test states the invariant a fix must establish, so a regression that
reintroduces the original bug also fails the corresponding property.
Run with:  python -m unittest discover -s test -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from hypothesis import given, settings, strategies as st

from app.models.schema import VideoConcatMode
from app.services import material, video, voice
from app.utils import utils

REPO = str(Path(__file__).parent.parent.parent)


# BUGFIX voice.siliconflow_tts: `time` was used but never imported, so the
# first non-200 response raised NameError instead of retrying and failing cleanly.
class TestSiliconFlowRetry(unittest.TestCase):
    @patch("app.services.voice.time.sleep")
    @patch("app.services.voice.requests.post")
    def test_non200_never_raises_and_returns_none(self, mock_post, mock_sleep):
        mock_post.return_value.status_code = 429
        mock_post.return_value.text = "rate limited"
        with patch.dict(material.config.app, {"siliconflow_api_key": "k"}):
            result = voice.siliconflow_tts(
                text="hello",
                model="m",
                voice="m:v",
                voice_rate=1.0,
                voice_file=tempfile.mktemp(suffix=".mp3"),
            )
        self.assertIsNone(result)
        self.assertEqual(mock_post.call_count, 3)  # retried the documented 3 times


# BUGFIX voice.siliconflow_tts imported `moviepy.editor`, which no longer
# exists in moviepy 2.x, so audio duration silently always fell back to 10s.
class TestSubmakerFromAudio(unittest.TestCase):
    def _make_audio(self, seconds: float) -> str:
        import subprocess

        f = tempfile.mktemp(suffix=".mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", f],
            check=True,
        )
        return f

    def test_offsets_match_real_duration(self):
        audio = self._make_audio(4)
        text = "從前從前，有一個快樂的村子。村裡有一位老人。他喜歡種樹。"
        track = voice._make_track_from_audio(audio, text)
        duration_s = voice.get_audio_duration(track)
        os.remove(audio)
        # The old bug always reported exactly 10.0s regardless of the file.
        self.assertLess(abs(duration_s - 4.0), 0.6)
        # Offsets must be non-overlapping and monotonic.
        starts = [it[0] for it in track.items]
        self.assertEqual(starts, sorted(starts))
        for prev, nxt in zip(track.items, track.items[1:]):
            self.assertLessEqual(prev[1], nxt[0] + 1)


class TestConvertRate(unittest.TestCase):
    @given(rate=st.floats(min_value=0.25, max_value=4.0, allow_nan=False))
    def test_format_and_value(self, rate):
        s = voice.convert_rate_to_percent(rate)
        self.assertRegex(s, r"^[+-]\d+%$")
        # The percentage must be exactly the speed delta, signed.
        self.assertEqual(int(s[:-1]), round((rate - 1.0) * 100))


class TestSplitByPunctuation(unittest.TestCase):
    @given(text=st.text(max_size=200))
    def test_no_empty_and_char_conservation(self, text):
        parts = utils.split_string_by_punctuations(text)
        self.assertTrue(all(p for p in parts))
        joined = "".join(parts)
        punctuations = const_punctuations()
        for i, ch in enumerate(joined):
            if ch in punctuations:
                # The only punctuation allowed to survive is a decimal dot,
                # and only with digits on both sides ("2.5%" stays one line).
                self.assertEqual(ch, ".")
                self.assertTrue(0 < i < len(joined) - 1)
                self.assertTrue(joined[i - 1].isdigit() and joined[i + 1].isdigit())

    def test_decimal_point_is_not_a_splitter(self):
        # "2.5%" must survive as one line: the dot between digits is not a period.
        parts = utils.split_string_by_punctuations("手續費為2.5%，上限10,000元。")
        self.assertIn("手續費為2.5%", parts)


def const_punctuations():
    from app.models import const

    return const.PUNCTUATIONS


class TestVoiceNameParsing(unittest.TestCase):
    @given(name=st.from_regex(r"[a-z]{2}-[A-Za-z]{2}-\w{3,10}Neural(-V2)?", fullmatch=True))
    def test_parse_roundtrip(self, name):
        for suffix in ("-Female", "-Male", ""):
            parsed = voice.parse_voice_name(name + suffix)
            self.assertEqual(parsed, name)
        v2 = voice.is_azure_v2_voice(name + "-Female")
        self.assertEqual(v2, name[:-3] if name.endswith("-V2") else "")


class TestAspectResolution(unittest.TestCase):
    @given(aspect=st.sampled_from(["9:16", "16:9", "1:1"]))
    def test_ratio_matches_label(self, aspect):
        from app.models.schema import VideoAspect

        w, h = VideoAspect(aspect).to_resolution()
        num, den = aspect.split(":")
        self.assertAlmostEqual((w / h), int(num) / int(den), places=6)
        self.assertGreaterEqual(min(w, h), 1080)


# BUGFIX combine_videos dropped every source segment shorter than
# max_clip_duration (and the tail of every longer video), so short local
# clips produced zero segments and the task never finished.
class TestWrapText(unittest.TestCase):
    FONT = os.path.join(utils.font_dir(), "STHeitiMedium.ttc")

    @given(
        text=st.text(
            alphabet=st.characters(whitelist_categories=("L", "N", "Zs")),
            min_size=1,
            max_size=120,
        )
    )
    @settings(max_examples=25, deadline=None)
    def test_wrapped_lines_fit_width(self, text):
        text = text.strip()
        if not text:
            return
        from PIL import ImageFont

        font = ImageFont.truetype(self.FONT, 30)
        wrapped, height = video.wrap_text(text, max_width=240, font=self.FONT, fontsize=30)
        self.assertGreater(height, 0)
        # Content preserved: same letters/digits as the input.
        self.assertEqual(
            [c for c in wrapped if not c.isspace()], [c for c in text if not c.isspace()]
        )
        widest = max(
            font.getbbox(line)[2] - font.getbbox(line)[0]
            for line in wrapped.split("\n")
            if line.strip()
        )
        # Every line fits, unless it is a single unsplittable unit (one word
        # or one glyph), which is the best any wrapper can do.
        if widest > 240:
            offenders = [
                line
                for line in wrapped.split("\n")
                if font.getbbox(line)[2] - font.getbbox(line)[0] > 240
            ]
            for line in offenders:
                self.assertTrue(
                    " " not in line.strip() or len(line.strip()) == 1,
                    f"oversized splittable line: {line!r}",
                )


class TestTaskFailureState(unittest.TestCase):
    """BUGFIX: any exception must mark the task FAILED, not leave it PROCESSING."""

    def test_failure_marks_failed(self):
        from app.services import state as sm
        from app.services import task as tm
        from app.models.schema import VideoParams

        task_id = "prop-fail-1"
        params = VideoParams(
            video_subject="x",
            video_script="腳本。",  # skip LLM
            video_source="local",
            voice_name="siliconflow:none:none",  # no API key -> tts returns None -> fail fast
        )
        result = tm.start(task_id=task_id, params=params)
        self.assertIsNone(result)
        self.assertEqual(sm.state.get_task(task_id)["state"], -1)  # TASK_STATE_FAILED

    def test_exception_marks_failed(self):
        from app.services import state as sm
        from app.services import task as tm
        from app.models.schema import VideoParams

        task_id = "prop-fail-2"
        params = VideoParams(video_subject="x", video_script="腳本。", video_source="local")
        with patch.object(tm, "generate_audio", side_effect=RuntimeError("boom")):
            result = tm.start(task_id=task_id, params=params)
        self.assertIsNone(result)
        self.assertEqual(sm.state.get_task(task_id)["state"], -1)


# BUGFIX /1/api/v1/stream/ and /download/ accepted `../` and served any file
# on disk (including config.toml with API keys).
class TestPathTraversal(unittest.TestCase):
    @staticmethod
    def _client():
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse

        from app.controllers.v1.video import router
        from app.models.exception import HttpException

        app = FastAPI()
        app.include_router(router)

        async def _handler(request: Request, e: HttpException):
            return JSONResponse(
                status_code=e.status_code,
                content=utils.get_response(e.status_code, e.data, e.message),
            )

        app.add_exception_handler(HttpException, _handler)
        from fastapi.testclient import TestClient

        return TestClient(app)

    def test_traversal_is_rejected(self):
        client = self._client()
        for evil in [
            "../config.toml",
            "..%2F..%2Fetc%2Fpasswd",
            "x/../../config.toml",
            "./../../../etc/hostname",
        ]:
            resp = client.get(f"/api/v1/stream/{evil}")
            self.assertIn(resp.status_code, (404, 422), f"{evil} -> {resp.status_code}")

    def test_legit_file_still_served(self):
        from app.utils import utils

        task_dir = utils.task_dir("prop-legal")
        f = os.path.join(task_dir, "ok.mp4")
        with open(f, "wb") as fp:
            fp.write(b"0123456789")
        client = self._client()
        resp = client.get("/api/v1/stream/prop-legal/ok.mp4")
        # Range-aware streaming responses legitimately answer 206.
        self.assertIn(resp.status_code, (200, 206))
        self.assertIn(b"0123456789", resp.content)


# BUGFIX material.get_api_key dumped the entire app config (all API keys)
# into the exception text when one key was missing.
class TestNoKeyLeak(unittest.TestCase):
    def test_missing_key_error_hides_other_keys(self):
        from app.config import config

        secrets = {
            "pixabay_api_keys": [],
            "pexels_api_keys": [],
            "openai_api_key": "sk-SUPERSECRET",
            "gemini_api_key": "GEM-SUPERSECRET",
        }
        with patch.dict(config.app, secrets, clear=False):
            with self.assertRaises(ValueError) as ctx:
                material.get_api_key("pixabay_api_keys")
        msg = str(ctx.exception)
        self.assertIn("pixabay_api_keys", msg)
        self.assertNotIn("SUPERSECRET", msg)

    def test_rotation_stays_in_range(self):
        from app.config import config

        keys = ["a", "b", "c"]
        with patch.dict(config.app, {"pexels_api_keys": keys}, clear=False):
            picks = {material.get_api_key("pexels_api_keys") for _ in range(10)}
        self.assertTrue(set(picks) <= set(keys))
        self.assertGreater(len(picks), 1)


class TestSrtFormat(unittest.TestCase):
    @given(
        seconds=st.floats(min_value=0, max_value=86399, allow_nan=False),
    )
    def test_hmsm_format(self, seconds):
        s = utils.time_convert_seconds_to_hmsm(seconds)
        h, m, rest = s.split(":")
        sec, ms = rest.split(",")
        self.assertTrue(0 <= int(h) <= 23)
        self.assertTrue(0 <= int(m) < 60)
        self.assertTrue(0 <= int(sec) < 60)
        self.assertTrue(0 <= int(ms) < 1000)


# BUGFIX combine/render crashed with "'str' object has no attribute 'value'"
# whenever the concat mode arrived as the raw-string default (pydantic does not
# validate defaults). Both planners now accept enum members OR raw values.
class TestConcatModeNormalization(unittest.TestCase):
    MODES = st.sampled_from(
        ["random", "sequential", "random", VideoConcatMode.random, VideoConcatMode.sequential]
    )

    def _planned(self, mode):
        return video._plan_segments(
            [os.path.join(REPO, "test/resources/1.png.mp4"),
             os.path.join(REPO, "test/resources/2.png.mp4")], 5, mode
        )

    @given(mode=MODES)
    # The planner ffprobes each source; wall-clock is CPU-load dependent,
    # so hypothesis's 200ms default deadline is not meaningful here.
    @settings(max_examples=25, deadline=None)
    def test_plan_segments_accepts_enum_and_string(self, mode):
        # The bug raised AttributeError before touching any file; asserting a
        # list back (possibly empty for these fixtures) proves no crash path.
        self.assertIsInstance(self._planned(mode), list)

    @given(
        mode=MODES,
        audio=st.floats(min_value=0.1, max_value=30, allow_nan=False),
    )
    def test_selection_covers_audio_or_is_all_material(self, mode, audio):
        planned = [
            video.SubClippedVideoClip(file_path=f"x{i}", start_time=0, end_time=1)
            for i in range(3)
        ]  # 3s of material total
        selected = video._select_segments_covering_audio(planned, audio, mode)
        total = sum(s.duration for s in selected)
        if total < 30:  # material can cover the audio
            self.assertGreaterEqual(total, audio)
        self.assertLessEqual(total, audio + 1.0 + 1e-9)  # never overshoots a segment


if __name__ == "__main__":
    unittest.main()
