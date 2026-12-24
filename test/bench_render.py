"""Benchmark: full post-production (combine + final render) three ways.

1. legacy   – pre-rewrite moviepy pipeline (combine_videos + generate_video)
2. two-pass – current code, combine_videos then generate_video
3. fused    – current code, render_video (ONE ffmpeg pass)

Identical inputs: 6 landscape source clips, 60s voice track, 20s BGM looped
under it, 25 Traditional-Chinese subtitle cues. Also verifies pixel fidelity
of the fused output against the two-pass output inside/outside cue windows.

Requires `moviepy` installed (the legacy baseline uses it); the runtime
package itself no longer depends on moviepy.

Usage: python test/bench_render.py
"""

import importlib.util
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

BASE_COMMIT = "e8c2844ba3515b192e43f4e563051cd05140c6e3"  # pre-rewrite HEAD
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from app.models.schema import VideoParams, VideoAspect, VideoTransitionMode
from app.services import video as new_video
from app.utils import utils

tmp = tempfile.mkdtemp(prefix="bench-render-")
legacy_file = os.path.join(tmp, "legacy_video.py")
with open(legacy_file, "w") as fp:
    subprocess.run(
        ["git", "-C", REPO, "show", f"{BASE_COMMIT}:app/services/video.py"],
        check=True, stdout=fp,
    )
spec = importlib.util.spec_from_file_location("legacy_video", legacy_file)
legacy = importlib.util.module_from_spec(spec)
# The legacy module imports app.services.utils.video_effects, which this fork
# deleted when moviepy went away; shim it so the baseline still runs.
import legacy_shim

legacy_shim.install()
spec.loader.exec_module(legacy)

FF = ["ffmpeg", "-y", "-loglevel", "error"]
DUR, CUES = 60, 25


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


srcs = []
for i in range(6):  # 6 source clips x 12s, landscape on purpose
    f = os.path.join(tmp, f"src{i}.mp4")
    run(FF + ["-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=30:duration=12",
              "-c:v", "libx264", "-preset", "veryfast", f])
    srcs.append(f)
audio = os.path.join(tmp, "a.mp3")
bgm = os.path.join(tmp, "bgm.mp3")
srt = os.path.join(tmp, "s.srt")
run(FF + ["-f", "lavfi", "-i", f"sine=frequency=440:duration={DUR}", audio])
run(FF + ["-f", "lavfi", "-i", "sine=frequency=220:duration=20", bgm])
cue_text = "這是一段用來測試渲染管線的繁體中文字幕內容，剛好接近需要換行的長度。"
with open(srt, "w", encoding="utf-8") as f:
    for i in range(CUES):
        s = i * (DUR / CUES)
        e = s + DUR / CUES - 0.4
        f.write(f"{i+1}\n00:00:{s:06.3f}".replace(".", ",")
                + f" --> 00:00:{e:06.3f}".replace(".", ",")
                + f"\n{cue_text}\n\n")

params = dict(video_subject="x", video_aspect=VideoAspect.portrait,
              bgm_type="custom", bgm_file=bgm)

# 1. Legacy baseline (pass transition=none explicitly: legacy crashes on None).
t0 = time.time()
lcomb = os.path.join(tmp, "legacy-combined.mp4")
legacy.combine_videos(lcomb, srcs, audio, VideoAspect.portrait,
                      video_transition_mode=VideoTransitionMode.none,
                      max_clip_duration=5, threads=2)
lfin = os.path.join(tmp, "legacy.mp4")
legacy.generate_video(lcomb, audio, srt, lfin, VideoParams(**params))
legacy_t = time.time() - t0

# 2. Current two-pass path.
random.seed(7)
t0 = time.time()
tcomb = os.path.join(tmp, "combined.mp4")
new_video.combine_videos(tcomb, srcs, audio, VideoAspect.portrait,
                         max_clip_duration=5, threads=2)
tfinal = os.path.join(tmp, "final.mp4")
new_video.generate_video(tcomb, audio, srt, tfinal, VideoParams(**params))
two_t = time.time() - t0

# 3. Current fused single-pass path (same shuffle order as the two-pass run).
random.seed(7)
t0 = time.time()
fused = os.path.join(tmp, "fused.mp4")
new_video.render_video(srcs, audio, srt, fused, VideoParams(**params),
                       max_clip_duration=5)
fused_t = time.time() - t0


def dur(p):
    return utils.get_media_duration(p)


def white_px(video_file, ts):
    """White subtitle pixels in the lower band of the frame at time ts."""
    frame = os.path.join(tmp, "frame.png")
    subprocess.run(FF + ["-ss", str(ts), "-i", video_file, "-frames:v", "1", frame],
                   check=True)
    from PIL import Image

    img = Image.open(frame).convert("L").crop((0, 1500, 1080, 1920))
    return sum(1 for px in img.getdata() if px > 230)


print(f"\nRESULT full pipeline: 6 sources -> 60s 1080x1920 + {CUES} cues + bgm")
print(f"legacy  two-pass (moviepy): {legacy_t:8.2f}s -> {dur(lfin):.1f}s video")
print(f"current two-pass (ffmpeg):  {two_t:8.2f}s -> {dur(tfinal):.1f}s video")
print(f"current fused (one pass):   {fused_t:8.2f}s -> {dur(fused):.1f}s video")
print(f"speedup: two-pass {legacy_t / two_t:.1f}x | fused {legacy_t / fused_t:.1f}x")
print("pixel fidelity fused vs two-pass (cue-on t=2.0 / cue-on t=50.0):")
for t in (2.0, 50.0):
    print(f"  t={t:5.1f}: two-pass={white_px(tfinal, t):6d} fused={white_px(fused, t):6d}")
shutil.rmtree(tmp, ignore_errors=True)
