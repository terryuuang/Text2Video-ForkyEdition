import json
import locale
import os
from pathlib import Path
import threading
from typing import Any
from uuid import uuid4

import urllib3
from loguru import logger

from app.models import const

urllib3.disable_warnings()


def get_response(status: int, data: Any = None, message: str = ""):
    obj = {
        "status": status,
    }
    if data:
        obj["data"] = data
    if message:
        obj["message"] = message
    return obj


def to_json(obj):
    try:
        # Define a helper function to handle different types of objects
        def serialize(o):
            # If the object is a serializable type, return it directly
            if isinstance(o, (int, float, bool, str)) or o is None:
                return o
            # If the object is binary data, convert it to a base64-encoded string
            elif isinstance(o, bytes):
                return "*** binary data ***"
            # If the object is a dictionary, recursively process each key-value pair
            elif isinstance(o, dict):
                return {k: serialize(v) for k, v in o.items()}
            # If the object is a list or tuple, recursively process each element
            elif isinstance(o, (list, tuple)):
                return [serialize(item) for item in o]
            # If the object is a custom type, attempt to return its __dict__ attribute
            elif hasattr(o, "__dict__"):
                return serialize(o.__dict__)
            # Return None for other cases (or choose to raise an exception)
            else:
                return None

        # Use the serialize function to process the input object
        serialized_obj = serialize(obj)

        # Serialize the processed object into a JSON string
        return json.dumps(serialized_obj, ensure_ascii=False, indent=4)
    except Exception:
        return None


def get_uuid(remove_hyphen: bool = False):
    u = str(uuid4())
    if remove_hyphen:
        u = u.replace("-", "")
    return u


def root_dir():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def storage_dir(sub_dir: str = "", create: bool = False):
    d = os.path.join(root_dir(), "storage")
    if sub_dir:
        d = os.path.join(d, sub_dir)
    if create and not os.path.exists(d):
        os.makedirs(d)

    return d


def resource_dir(sub_dir: str = ""):
    d = os.path.join(root_dir(), "resource")
    if sub_dir:
        d = os.path.join(d, sub_dir)
    return d


def task_dir(sub_dir: str = ""):
    d = os.path.join(storage_dir(), "tasks")
    if sub_dir:
        d = os.path.join(d, sub_dir)
    if not os.path.exists(d):
        os.makedirs(d)
    return d


def font_dir(sub_dir: str = ""):
    d = resource_dir("fonts")
    if sub_dir:
        d = os.path.join(d, sub_dir)
    if not os.path.exists(d):
        os.makedirs(d)
    return d


def song_dir(sub_dir: str = ""):
    d = resource_dir("songs")
    if sub_dir:
        d = os.path.join(d, sub_dir)
    if not os.path.exists(d):
        os.makedirs(d)
    return d


def public_dir(sub_dir: str = ""):
    d = resource_dir("public")
    if sub_dir:
        d = os.path.join(d, sub_dir)
    if not os.path.exists(d):
        os.makedirs(d)
    return d


def run_in_background(func, *args, **kwargs):
    def run():
        try:
            func(*args, **kwargs)
        except Exception as e:
            logger.error(f"run_in_background error: {e}")

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def time_convert_seconds_to_hmsm(seconds) -> str:
    hours = int(seconds // 3600)
    seconds = seconds % 3600
    minutes = int(seconds // 60)
    milliseconds = int(seconds * 1000) % 1000
    seconds = int(seconds % 60)
    return "{:02d}:{:02d}:{:02d},{:03d}".format(hours, minutes, seconds, milliseconds)


def text_to_srt(idx: int, msg: str, start_time: float, end_time: float) -> str:
    start_time = time_convert_seconds_to_hmsm(start_time)
    end_time = time_convert_seconds_to_hmsm(end_time)
    srt = """%d
%s --> %s
%s
        """ % (
        idx,
        start_time,
        end_time,
        msg,
    )
    return srt


def str_contains_punctuation(word):
    for p in const.PUNCTUATIONS:
        if p in word:
            return True
    return False


def split_string_by_punctuations(s):
    result = []
    txt = ""

    previous_char = ""
    next_char = ""
    for i in range(len(s)):
        char = s[i]
        if char == "\n":
            result.append(txt.strip())
            txt = ""
            continue

        if i > 0:
            previous_char = s[i - 1]
        if i < len(s) - 1:
            next_char = s[i + 1]

        if char == "." and previous_char.isdigit() and next_char.isdigit():
            # # In the case of "withdraw 10,000, charged at 2.5% fee", the dot in "2.5" should not be treated as a line break marker
            txt += char
            continue

        if char not in const.PUNCTUATIONS:
            txt += char
        else:
            result.append(txt.strip())
            txt = ""
    result.append(txt.strip())
    # filter empty string
    result = list(filter(None, result))
    return result


def md5(text):
    import hashlib

    return hashlib.md5(text.encode("utf-8")).hexdigest()


def get_system_locale():
    try:
        loc = locale.getdefaultlocale()
        # zh_CN, zh_TW return zh
        # en_US, en_GB return en
        language_code = loc[0].split("_")[0]
        return language_code
    except Exception:
        return "en"


def load_locales(i18n_dir):
    _locales = {}
    for root, dirs, files in os.walk(i18n_dir):
        for file in files:
            if file.endswith(".json"):
                lang = file.split(".")[0]
                with open(os.path.join(root, file), "r", encoding="utf-8") as f:
                    _locales[lang] = json.loads(f.read())
    return _locales


def parse_extension(filename):
    return Path(filename).suffix.lower().lstrip('.')


def ffmpeg_bin() -> str:
    """Locate the ffmpeg executable (config override, PATH, then imageio's bundled one)."""
    import shutil

    p = os.environ.get("IMAGEIO_FFMPEG_EXE") or shutil.which("ffmpeg")
    if p:
        return p
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def ffprobe_bin() -> str:
    """Locate ffprobe: same directory as the chosen ffmpeg, else PATH."""
    import shutil

    ff = ffmpeg_bin()
    candidate = os.path.join(os.path.dirname(ff), "ffprobe")
    if os.path.isfile(candidate):
        return candidate
    return shutil.which("ffprobe") or "ffprobe"


def ffprobe_json(path: str, *args: str) -> str:
    """Run ffprobe with the given -show_* args and return its stdout."""
    import subprocess

    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", *args, path],
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout


def _ffmpeg_stderr_info(path: str) -> str:
    """Container/stream metadata via `ffmpeg -i` (works without ffprobe)."""
    import subprocess

    return subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-i", path],
        capture_output=True,
        text=True,
    ).stderr


def _parse_ffmpeg_duration(text: str):
    """Extract `Duration: HH:MM:SS.ms` as seconds, or None."""
    import re

    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not m:
        return None
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def get_media_duration(path: str) -> float:
    """Media duration in seconds (ffprobe; falls back to `ffmpeg -i` parsing)."""
    try:
        return float(ffprobe_json(path, "-show_entries", "format=duration", "-of", "csv=p=0").strip())
    except Exception:
        duration = _parse_ffmpeg_duration(_ffmpeg_stderr_info(path))
        if duration is None:
            raise ValueError(f"cannot read media duration: {path}")
        return duration


def get_video_media_info(path: str):
    """Return (width, height, duration, fps) of the first video stream, or raise.

    Images raise too (no duration), which callers use to tell video from image.
    """
    try:
        raw = ffprobe_json(
            path,
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,avg_frame_rate:format=duration",
            "-of", "csv=p=0",
        )
        parts = [line for line in raw.replace("\n", ",").split(",") if line != ""]
        width, height, rate, duration = int(parts[0]), int(parts[1]), parts[2], float(parts[3])
        num, _, den = rate.partition("/")
        fps = float(num) / float(den or 1)
        return width, height, duration, fps
    except Exception:
        # No usable ffprobe output: parse `ffmpeg -i` instead. Images (no
        # Duration line) raise here, which is exactly what callers expect.
        info = _ffmpeg_stderr_info(path)
        duration = _parse_ffmpeg_duration(info)
        import re

        res = re.search(r"Stream #\d+[:.]\d+.*?: Video: .*?, (\d+)x(\d+)", info)
        if duration is None or not res:
            raise ValueError(f"not a readable video stream: {path}")
        fps_match = re.search(r"([\d.]+) fps", info)
        return int(res.group(1)), int(res.group(2)), duration, float(fps_match.group(1)) if fps_match else 0.0
