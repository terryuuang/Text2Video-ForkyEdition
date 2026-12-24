"""Voice service tests. Only the network-free ones run by default;
network tests skip cleanly when Edge TTS or keys are unavailable."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.services import voice as vs
from app.utils import utils


class TestVoiceCatalog(unittest.TestCase):
    def test_azure_voices_loaded_from_resource(self):
        voices = vs.get_all_azure_voices()
        self.assertGreater(len(voices), 100)
        self.assertTrue(all("-" in v for v in voices))
        self.assertTrue(any(v == "zh-TW-HsiaoChenNeural-Female" for v in voices))

    def test_filter_locals(self):
        tw = vs.get_all_azure_voices(filter_locals="zh-TW")
        self.assertTrue(tw and all(v.startswith("zh-TW") for v in tw))

    def test_v2_split(self):
        all_voices = vs.get_all_azure_voices()
        v2 = [v for v in all_voices if "V2" in v]
        self.assertTrue(v2)
        for v in v2:
            self.assertTrue(vs.is_azure_v2_voice(v))
        for v in all_voices:
            if "V2" not in v:
                self.assertEqual(vs.is_azure_v2_voice(v), "")

    def test_siliconflow_catalog(self):
        voices = vs.get_siliconflow_voices()
        self.assertTrue(voices and all(v.startswith("siliconflow:") for v in voices))


class TestVoiceRouting(unittest.TestCase):
    def test_parse_and_is_checks(self):
        self.assertEqual(vs.parse_voice_name("zh-CN-XiaoyiNeural-Female"), "zh-CN-XiaoyiNeural")
        self.assertTrue(vs.is_siliconflow_voice("siliconflow:m:v-Male"))
        self.assertFalse(vs.is_siliconflow_voice("zh-CN-XiaoyiNeural-Female"))
        self.assertEqual(vs.is_azure_v2_voice("en-US-AvaMultilingualNeural-V2-Female"), "en-US-AvaMultilingualNeural")

    def test_siliconflow_without_api_key_returns_none(self):
        # Must not raise (regression: NameError from unimported `time`).
        from app.config import config

        saved = config.app.get("siliconflow_api_key", "")
        config.app["siliconflow_api_key"] = ""
        try:
            result = vs.tts("你好", "siliconflow:m:v-Male", 1.0, "/tmp/nonexistent.mp3")
            self.assertIsNone(result)
        finally:
            config.app["siliconflow_api_key"] = saved

    def test_siliconflow_malformed_name_returns_none(self):
        self.assertIsNone(vs.tts("hi", "siliconflow:onlyone", 1.0, "/tmp/nonexistent.mp3"))


class TestSubtitleBuilding(unittest.TestCase):
    def test_create_subtitle_from_fake_track(self):
        text = "第一句話。第二句話。第三句話。"
        lines = utils.split_string_by_punctuations(text)
        self.assertEqual(len(lines), 3)

        track = vs.SubtitleTrack()
        # One word-boundary event per character, 100ms apart (1e6 = 100ns ticks).
        for i, ch in enumerate(text):
            if ch in "。":
                continue
            track.add(i * 1_000_000, (i + 1) * 1_000_000, ch)

        out = os.path.join(utils.storage_dir("temp", create=True), "test-sub.srt")
        vs.create_subtitle(track, text, out)
        self.assertTrue(os.path.exists(out))
        with open(out, encoding="utf-8") as f:
            content = f.read()
        self.assertIn("第一句話", content)
        self.assertIn("00:00:00,000 --> ", content)
        os.remove(out)


class TestEdgeTtsApiCompat(unittest.TestCase):
    """Regression: edge-tts 7.x changed its default boundary to
    SentenceBoundary; word-level cues must be requested explicitly, or every
    synthesis 'succeeds' with zero subtitles and the task fails."""

    def _run(self, chunk_types):
        import tempfile

        recorded = {}

        class FakeCommunicate:
            def __init__(self, text, voice, rate=None, boundary=None, **kw):
                recorded["boundary"] = boundary

            async def stream(self):
                yield {"type": "audio", "data": b"\x00" * 64}
                for i, t in enumerate(chunk_types):
                    yield {"type": t, "offset": i * 5_000_000,
                           "duration": 4_000_000, "text": f"w{i}"}

        orig = vs.edge_tts.Communicate
        vs.edge_tts.Communicate = FakeCommunicate
        try:
            out = tempfile.mktemp(suffix=".mp3")
            track = vs.azure_tts_v1("測試", "zh-TW-X-Female", 1.0, out)
        finally:
            vs.edge_tts.Communicate = orig
        return track, recorded, out

    def test_requests_word_boundary_explicitly(self):
        track, recorded, out = self._run(["WordBoundary", "WordBoundary"])
        self.assertEqual(recorded["boundary"], "WordBoundary")
        self.assertIsNotNone(track)
        self.assertEqual(len(track.items), 2)
        os.remove(out)

    def test_sentence_boundary_chunks_still_produce_a_track(self):
        track, _, out = self._run(["SentenceBoundary"])
        self.assertIsNotNone(track)
        self.assertEqual(len(track.items), 1)
        os.remove(out)


@unittest.skipUnless(
    os.environ.get("MPT_TEST_NETWORK") == "1", "set MPT_TEST_NETWORK=1 to hit Edge TTS"
)
class TestEdgeTtsNetwork(unittest.TestCase):
    def test_azure_tts_v1(self):
        import asyncio

        text = "這是一段測試語音合成的範例文字。"
        voice_file = os.path.join(utils.storage_dir("temp", create=True), "tts-v1.mp3")
        sub_maker = vs.azure_tts_v1(text, "zh-TW-HsiaoChenNeural", 1.0, voice_file)
        self.assertIsNotNone(sub_maker)
        self.assertGreater(vs.get_audio_duration(sub_maker), 0)


if __name__ == "__main__":
    unittest.main()
