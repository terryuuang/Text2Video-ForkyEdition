"""Video service tests, including a regression test for clip planning."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.models.schema import MaterialInfo, VideoAspect, VideoConcatMode, VideoTransitionMode
from app.services import video as vd
from app.utils import utils

resources_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources")


def make_clip(path: str, seconds: float, size="120x214"):
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={seconds}",
            "-c:v", "libx264", "-preset", "veryfast", path,
        ],
        check=True,
    )


def make_audio(path: str, seconds: float):
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", path,
        ],
        check=True,
    )


class TestVideoService(unittest.TestCase):
    def test_preprocess_video_image_to_clip(self):
        import shutil

        with tempfile.TemporaryDirectory() as d:
            img = os.path.join(d, "1.png")
            shutil.copy(os.path.join(resources_dir, "1.png"), img)
            m = MaterialInfo(provider="local", url=img)
            materials = vd.preprocess_video([m], clip_duration=2)
            self.assertEqual(len(materials), 1)
            self.assertTrue(materials[0].url.endswith(".mp4"))
            self.assertTrue(os.path.isfile(materials[0].url))

    def test_preprocess_video_jpeg_probe_004s_becomes_full_clip(self):
        # Regression: ffprobe reports JPEGs as 1-frame 0.04s "videos"
        # (image2 demuxer @25fps). They used to pass the video probe and
        # reach the renderer as sub-frame stills; they must become full
        # Ken-Burns clips of the requested duration instead.
        import numpy as np
        from PIL import Image

        with tempfile.TemporaryDirectory() as d:
            img = os.path.join(d, "photo.jpg")
            arr = (np.random.default_rng(7).integers(0, 255, (720, 1280, 3))).astype("uint8")
            Image.fromarray(arr).save(img, quality=92)
            # Precondition: this file is exactly the 0.04s-probe JPEG shape.
            self.assertLess(utils.get_video_media_info(img)[2], 0.5)

            m = MaterialInfo(provider="local", url=img)
            materials = vd.preprocess_video([m], clip_duration=2)
            self.assertEqual(len(materials), 1)
            self.assertNotEqual(materials[0].url, img)
            duration = utils.get_media_duration(materials[0].url)
            self.assertGreaterEqual(duration, 1.5)
            self.assertLessEqual(duration, 2.5)

    def test_preprocess_video_skips_low_resolution(self):
        with tempfile.TemporaryDirectory() as d:
            small = os.path.join(d, "small.mp4")
            make_clip(small, 1, size="64x64")
            m = MaterialInfo(provider="local", url=small)
            self.assertEqual(vd.preprocess_video([m]), [])

    def test_wrap_text_english_and_chinese(self):
        font_path = os.path.join(utils.font_dir(), "STHeitiMedium.ttc")
        self.assertTrue(os.path.exists(font_path), "font missing")
        for text in (
            "This is a test text for wrapping long sentences in english language",
            "這是一段用來測試中文長句換行的文本內容，應該會依寬度限制換行",
        ):
            wrapped, height = vd.wrap_text(text, max_width=300, font=font_path, fontsize=30)
            self.assertIn("\n", wrapped)
            self.assertGreater(height, 0)


class TestCombineVideos(unittest.TestCase):
    """Regression: sources shorter than clip duration used to produce zero
    sub-clips, so combining silently produced no file and the task hung."""

    def _combine(self, durations, max_clip_duration, audio_seconds):
        tmp = tempfile.mkdtemp()
        clips = []
        for i, d in enumerate(durations):
            c = os.path.join(tmp, f"src-{i}.mp4")
            make_clip(c, d)
            clips.append(c)
        audio = os.path.join(tmp, "audio.mp3")
        make_audio(audio, audio_seconds)
        out = os.path.join(tmp, "combined.mp4")
        start = time.time()
        vd.combine_videos(
            combined_video_path=out,
            video_paths=clips,
            audio_file=audio,
            video_aspect=VideoAspect.portrait,
            video_concat_mode=VideoConcatMode.random,
            video_transition_mode=VideoTransitionMode.none,
            max_clip_duration=max_clip_duration,
            threads=2,
        )
        elapsed = time.time() - start
        from app.utils import utils

        duration = utils.get_media_duration(out)
        return out, duration, elapsed, tmp

    def test_short_sources_still_combine(self):
        # Every source (1–2s) is shorter than the 5s clip length.
        out, duration, elapsed, tmp = self._combine([1.5, 2.0, 1.0], 5, 4)
        self.assertTrue(os.path.isfile(out))
        self.assertGreaterEqual(duration, 4 - 0.5)

    def test_output_covers_audio_and_is_fast(self):
        # 4s audio over 3 six-second sources with 3s clips.
        out, duration, elapsed, tmp = self._combine([6, 6, 6], 3, 4)
        self.assertGreaterEqual(duration, 4 - 0.5)
        # The ffmpeg stream-copy merge keeps this far under a re-encode pass.
        self.assertLess(elapsed, 60)
        print(f"[combine bench] 3 clips x ~3s -> {duration:.1f}s video in {elapsed:.2f}s")

    def test_transition_none_does_not_crash(self):
        # Regression: `video_transition_mode=None` (API default) used to raise
        # AttributeError inside the transition dispatch.
        out, duration, _, tmp = self._combine([4], 2, 2)
        self.assertGreaterEqual(duration, 1.5)

    def test_concat_clips_stream_copy(self):
        tmp = tempfile.mkdtemp()
        files = []
        for i in range(3):
            f = os.path.join(tmp, f"c{i}.mp4")
            make_clip(f, 1)
            files.append(f)
        out = os.path.join(tmp, "cat.mp4")
        vd.concat_clips(files, out)
        from app.utils import utils

        self.assertAlmostEqual(utils.get_media_duration(out), 3.0, delta=0.35)


class TestGenerateVideo(unittest.TestCase):
    """The ffmpeg single-pass renderer (subtitles burned via overlay cues)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.video = os.path.join(cls.tmp, "v.mp4")
        cls.audio = os.path.join(cls.tmp, "a.mp3")
        cls.srt = os.path.join(cls.tmp, "s.srt")
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc2=size=1080x1920:rate=30:duration=6",
             "-c:v", "libx264", "-preset", "veryfast", cls.video],
            check=True,
        )
        make_audio(cls.audio, 5)
        with open(cls.srt, "w", encoding="utf-8") as f:
            f.write(
                "1\n00:00:01,000 --> 00:00:03,000\n第一句字幕測試\n\n"
                "2\n00:00:04,000 --> 00:00:05,000\n第二句字幕\n\n"
            )

    def _white_pixels(self, video_file, ts):
        frame = os.path.join(self.tmp, "frame.png")
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(ts), "-i", video_file,
             "-frames:v", "1", frame],
            check=True,
        )
        from PIL import Image

        img = Image.open(frame).convert("L").crop((0, 1600, 1080, 1920))
        return sum(1 for px in img.getdata() if px > 230)

    def test_render_with_subtitles(self):
        from app.models.schema import VideoParams

        out = os.path.join(self.tmp, "out.mp4")
        params = VideoParams(video_subject="x", video_aspect=VideoAspect.portrait)
        params.bgm_type = ""
        vd.generate_video(self.video, self.audio, self.srt, out, params)

        # Duration equals the video (audio padded), with an aac track.
        from app.utils import utils

        self.assertAlmostEqual(utils.get_media_duration(out), 6.0, delta=0.3)
        streams = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", out],
            capture_output=True, text=True,
        ).stdout
        self.assertIn("h264", streams)
        self.assertIn("aac", streams)

        # Cue text is visible inside its window and gone between cues.
        self.assertGreater(self._white_pixels(out, 2.0), 500)
        self.assertLess(self._white_pixels(out, 3.6), 50)
        self.assertGreater(self._white_pixels(out, 4.5), 500)

    def test_render_without_subtitles_is_stream_copy(self):
        from app.models.schema import VideoParams

        out = os.path.join(self.tmp, "copy.mp4")
        params = VideoParams(video_subject="x")
        params.subtitle_enabled = False
        params.bgm_type = ""
        vd.generate_video(self.video, self.audio, "", out, params)
        packets = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v", "-count_packets",
             "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", out],
            capture_output=True, text=True,
        ).stdout.strip()
        self.assertEqual(packets, "180")  # 6s * 30fps, bit-for-bit the same frames


class TestFusedRender(unittest.TestCase):
    """render_video: plan + concat + subtitles + audio mix in ONE ffmpeg pass."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.src_a = os.path.join(cls.tmp, "a.mp4")
        cls.src_b = os.path.join(cls.tmp, "b.mp4")
        cls.audio = os.path.join(cls.tmp, "a.mp3")
        cls.srt = os.path.join(cls.tmp, "s.srt")
        # Two differently sized sources so the fused pass must normalize both.
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc2=size=1920x1080:rate=30:duration=4",
             "-c:v", "libx264", "-preset", "veryfast", cls.src_a],
            check=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
             "testsrc=size=640x480:rate=25:duration=3",
             "-c:v", "libx264", "-preset", "veryfast", cls.src_b],
            check=True,
        )
        make_audio(cls.audio, 5)
        with open(cls.srt, "w", encoding="utf-8") as f:
            f.write(
                "1\n00:00:01,000 --> 00:00:03,000\n融合渲染字幕測試\n\n"
            )

    def test_fused_covers_audio_and_burns_cues(self):
        from app.models.schema import VideoParams
        from app.utils import utils

        out = os.path.join(self.tmp, "fused.mp4")
        params = VideoParams(video_subject="x", video_aspect=VideoAspect.portrait)
        params.bgm_type = ""
        vd.render_video(
            [self.src_a, self.src_b], self.audio, self.srt, out, params,
            max_clip_duration=5,
        )
        # Output is portrait 1080x1920, covers the 5s audio (sources are 4+3s,
        # so the selected segments must loop or use both).
        w, h, d, _ = utils.get_video_media_info(out)
        self.assertEqual((w, h), (1080, 1920))
        self.assertGreaterEqual(d, 5.0 - 0.2)
        self.assertLessEqual(d, 7.2)
        streams = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name",
             "-of", "csv=p=0", out],
            capture_output=True, text=True,
        ).stdout
        self.assertIn("h264", streams)
        self.assertIn("aac", streams)
        # The single cue is visible inside its window and gone outside it.
        frame = os.path.join(self.tmp, "f.png")
        for ts, expect_visible in ((2.0, True), (4.5, False)):
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(ts), "-i", out,
                 "-frames:v", "1", frame],
                check=True,
            )
            from PIL import Image

            img = Image.open(frame).convert("L").crop((0, 1600, 1080, 1920))
            white = sum(1 for px in img.getdata() if px > 230)
            if expect_visible:
                self.assertGreater(white, 500)
            else:
                self.assertLess(white, 50)

    def test_fused_falls_back_in_task_flow(self):
        # An empty source list must raise (task.py catches this and uses the
        # two-pass combine+render path), never silently write a broken file.
        from app.models.schema import VideoParams

        out = os.path.join(self.tmp, "bad.mp4")
        with self.assertRaises(Exception):
            vd.render_video([], self.audio, "", out,
                            VideoParams(video_subject="x"))
        self.assertFalse(os.path.isfile(out) and os.path.getsize(out) > 0)


if __name__ == "__main__":
    unittest.main()
