"""Benchmark: pre-rewrite generate_video (moviepy compositing) vs the
single-pass ffmpeg renderer. Identical inputs: 60s 1080x1920 video,
25 Traditional-Chinese subtitle cues, 20s BGM looped under a 60s voice track.

Usage: python test/bench_render.py
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time

BASE_COMMIT = "e8c2844ba3515b192e43f4e563051cd05140c6e3"  # pre-rewrite HEAD
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from app.models.schema import VideoParams, VideoAspect
from app.services import video as new_video

tmp = tempfile.mkdtemp(prefix="bench-render-")
legacy_file = os.path.join(tmp, "legacy_video.py")
with open(legacy_file, "w") as fp:
    subprocess.run(
        ["git", "-C", REPO, "show", f"{BASE_COMMIT}:app/services/video.py"],
        check=True, stdout=fp,
    )
spec = importlib.util.spec_from_file_location("legacy_video", legacy_file)
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)

FF = ["ffmpeg", "-y", "-loglevel", "error"]
DUR, CUES = 60, 25


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


video = os.path.join(tmp, "v.mp4")
audio = os.path.join(tmp, "a.mp3")
bgm = os.path.join(tmp, "bgm.mp3")
srt = os.path.join(tmp, "s.srt")
run(FF + ["-f", "lavfi", "-i", f"testsrc2=size=1080x1920:rate=30:duration={DUR}",
          "-c:v", "libx264", "-preset", "veryfast", video])
run(FF + ["-f", "lavfi", "-i", f"sine=frequency=440:duration={DUR}", audio])
run(FF + ["-f", "lavfi", "-i", "sine=frequency=220:duration=20", bgm])

cue_text = "這是一段用來測試渲染管線的繁體中文字幕內容，剛好接近需要換行的長度。"
with open(srt, "w", encoding="utf-8") as f:
    for i in range(CUES):
        s = i * (DUR / CUES)
        e = s + DUR / CUES - 0.4
        f.write(f"{i+1}\n00:{int(s//60):02d}:{s%60:06.3f}".replace(".", ",")
                + f" --> 00:{int(e//60):02d}:{e%60:06.3f}".replace(".", ",")
                + f"\n{cue_text}\n\n")

params = dict(video_subject="x", video_aspect=VideoAspect.portrait,
              bgm_type="custom", bgm_file=bgm)

t0 = time.time()
legacy.generate_video(video, audio, srt, os.path.join(tmp, "legacy.mp4"),
                      VideoParams(**params))
legacy_t = time.time() - t0

t0 = time.time()
new_video.generate_video(video, audio, srt, os.path.join(tmp, "new.mp4"),
                         VideoParams(**params))
new_t = time.time() - t0

from moviepy import VideoFileClip


def dur(p):
    c = VideoFileClip(p)
    d = c.duration
    c.close()
    return d


print(f"\nRESULT render 60s@1080x1920 + {CUES} cues + bgm")
print(f"legacy (moviepy): {legacy_t:8.2f}s -> {dur(os.path.join(tmp,'legacy.mp4')):.1f}s video")
print(f"new    (ffmpeg):  {new_t:8.2f}s -> {dur(os.path.join(tmp,'new.mp4')):.1f}s video")
print(f"speedup: {legacy_t / new_t:.1f}x")
shutil.rmtree(tmp, ignore_errors=True)
