"""Benchmark: pre-rewrite combine_videos vs the rewritten pipeline.

The old implementation is extracted from the pinned base commit with
`git show`, so this keeps working after the rewrite is committed.

Usage:
    python test/bench_combine.py                 # small case (~1 min)
    BENCH_SOURCES=12 BENCH_SRC_SEC=20 BENCH_AUDIO_SEC=60 \
        python test/bench_combine.py             # realistic case (~10 min)

Both runs receive identical synthetic sources: sequential concat mode,
no transitions (the legacy code crashes on transition=None, one of the
fixed bugs), 1080x1920 portrait target.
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

from app.models.schema import VideoAspect, VideoConcatMode, VideoTransitionMode
from app.services import video as new_video

tmp = tempfile.mkdtemp(prefix="bench-")
LEGACY_FILE = os.environ.get("BENCH_LEGACY_FILE", "")
if not LEGACY_FILE or not os.path.exists(LEGACY_FILE):
    LEGACY_FILE = os.path.join(tmp, "legacy_video.py")
    with open(LEGACY_FILE, "w") as fp:
        subprocess.run(
            ["git", "-C", REPO, "show", f"{BASE_COMMIT}:app/services/video.py"],
            check=True,
            stdout=fp,
        )
spec = importlib.util.spec_from_file_location("legacy_video", LEGACY_FILE)
legacy = importlib.util.module_from_spec(spec)
import legacy_shim

legacy_shim.install()
spec.loader.exec_module(legacy)

SOURCES = int(os.environ.get("BENCH_SOURCES", "4"))
SRC_SEC = int(os.environ.get("BENCH_SRC_SEC", "8"))
AUDIO_SEC = int(os.environ.get("BENCH_AUDIO_SEC", "12"))
CLIP_SEC = int(os.environ.get("BENCH_CLIP_SEC", "5"))


def make(path, sec, size="540x960"):
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
         f"testsrc2=size={size}:rate=30:duration={sec}",
         "-c:v", "libx264", "-preset", "veryfast", path],
        check=True,
    )


sources = []
for i in range(SOURCES):
    f = os.path.join(tmp, f"src{i}.mp4")
    make(f, SRC_SEC)
    sources.append(f)
audio = os.path.join(tmp, "a.mp3")
subprocess.run(
    ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
     f"sine=frequency=440:duration={AUDIO_SEC}", audio],
    check=True,
)

common = dict(
    video_paths=list(sources), audio_file=audio,
    video_aspect=VideoAspect.portrait,
    video_concat_mode=VideoConcatMode.sequential,
    max_clip_duration=CLIP_SEC, threads=2,
)

t0 = time.time()
legacy_out = legacy.combine_videos(
    combined_video_path=os.path.join(tmp, "legacy.mp4"),
    video_transition_mode=VideoTransitionMode.none,
    **common,
)
legacy_t = time.time() - t0

t0 = time.time()
new_out = new_video.combine_videos(
    combined_video_path=os.path.join(tmp, "new.mp4"),
    video_transition_mode=None,  # legacy crashes on exactly this input
    **common,
)
new_t = time.time() - t0

from moviepy import VideoFileClip


def dur(p):
    c = VideoFileClip(p)
    d = c.duration
    c.close()
    return d


print(f"\nRESULT sources={SOURCES}x{SRC_SEC}s audio={AUDIO_SEC}s clip={CLIP_SEC}s")
print(f"legacy: {legacy_t:8.2f}s -> {dur(legacy_out):.1f}s video")
print(f"new:    {new_t:8.2f}s -> {dur(new_out):.1f}s video")
print(f"speedup: {legacy_t / new_t:.1f}x")
shutil.rmtree(tmp, ignore_errors=True)
