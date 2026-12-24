import glob
import itertools
import os
import random
import shutil
import subprocess
import tempfile
from typing import List

from loguru import logger
from PIL import Image, ImageDraw, ImageFont

from app.models import const
from app.models.schema import (
    MaterialInfo,
    VideoAspect,
    VideoConcatMode,
    VideoParams,
    VideoTransitionMode,
)
from app.utils import utils

audio_codec = "aac"
video_codec = "libx264"
fps = 30

# The whole pipeline shells out to ffmpeg/ffprobe directly (see utils for the
# lookup logic); no Python-level video library is needed at runtime.
ffmpeg_bin = utils.ffmpeg_bin
ffprobe_bin = utils.ffprobe_bin


class SubClippedVideoClip:
    def __init__(
        self, file_path, start_time=None, end_time=None, width=None, height=None, duration=None
    ):
        self.file_path = file_path
        self.start_time = start_time
        self.end_time = end_time
        self.width = width
        self.height = height
        self.duration = duration if duration is not None else end_time - start_time

    def __str__(self):
        return (
            f"SubClippedVideoClip(file_path={self.file_path}, start_time={self.start_time}, "
            f"end_time={self.end_time}, duration={self.duration}, width={self.width}, height={self.height})"
        )


def delete_files(files: List[str] | str):
    if isinstance(files, str):
        files = [files]
    for file in files:
        try:
            os.remove(file)
        except Exception:
            pass


def concat_clips(clip_files: List[str], output_file: str):
    """Concatenate same-format MP4 clips losslessly with the ffmpeg concat demuxer.

    This is a stream copy (no re-encode), which makes merging effectively free.
    If the bitstreams disagree (rare, since we normalize every clip), retry once
    with a re-encode so one odd source cannot fail the whole task.
    """
    list_file = f"{output_file}.concat.txt"
    try:
        with open(list_file, "w", encoding="utf-8") as f:
            for clip_file in clip_files:
                # Escape single quotes for the concat demuxer file format.
                path = os.path.abspath(clip_file).replace("'", "'\\''")
                f.write(f"file '{path}'\n")
        for codec_args in (["-c", "copy"], ["-c:v", video_codec, "-preset", "veryfast", "-c:a", audio_codec]):
            result = subprocess.run(
                [
                    ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", list_file,
                    *codec_args, "-movflags", "+faststart", output_file,
                ],
                capture_output=True,
                timeout=600,
            )
            if result.returncode == 0 and os.path.isfile(output_file) and os.path.getsize(output_file) > 0:
                return output_file
            logger.warning(f"ffmpeg concat failed: {result.stderr.decode(errors='ignore')[:300]}")
        raise RuntimeError("ffmpeg concat failed after copy and re-encode attempts")
    finally:
        delete_files(list_file)


def get_bgm_file(bgm_type: str = "random", bgm_file: str = ""):
    if not bgm_type:
        return ""
    if bgm_file and os.path.exists(bgm_file):
        return bgm_file
    if bgm_type == "random":
        files = glob.glob(os.path.join(utils.song_dir(), "*.mp3"))
        if files:
            return random.choice(files)
    return ""


def _plan_segments(
    video_paths: List[str], max_clip_duration, video_concat_mode
) -> List["SubClippedVideoClip"]:
    """Cut every source into <=max_clip_duration segments (short sources kept whole)."""
    items = []
    # Defaults may arrive as raw strings (pydantic does not validate defaults),
    # so normalize enum-or-string once here.
    mode = getattr(video_concat_mode, "value", video_concat_mode)
    for video_path in video_paths:
        clip_w, clip_h, clip_duration, _ = utils.get_video_media_info(video_path)

        start_time = 0.0
        while start_time < clip_duration:
            end_time = min(start_time + max_clip_duration, clip_duration)
            items.append(
                SubClippedVideoClip(
                    file_path=video_path, start_time=start_time, end_time=end_time,
                    width=clip_w, height=clip_h,
                )
            )
            start_time = end_time
            if mode == VideoConcatMode.sequential.value:
                break

    if mode == VideoConcatMode.random.value:
        random.shuffle(items)
    return items


def _select_segments_covering_audio(
    planned: List["SubClippedVideoClip"],
    audio_duration: float,
    video_concat_mode=None,
) -> List["SubClippedVideoClip"]:
    """Take planned segments until they cover the audio, looping if necessary.

    When the material is too short, replay from the start: sequential mode
    replays the original plan order, random mode replays the already-shuffled
    selection (matching the two-pass combiner).
    """
    if not planned:
        return []
    mode = getattr(video_concat_mode, "value", video_concat_mode)
    selected = []
    total = 0.0
    for segment in planned:
        selected.append(segment)
        total += segment.duration
        if total > audio_duration:
            return selected
    source = planned if mode == VideoConcatMode.sequential.value else selected
    for segment in itertools.cycle(source):
        selected.append(segment)
        total += segment.duration
        if total >= audio_duration:
            break
    return selected


SCALE_PAD = (
    "scale={w}:{h}:force_original_aspect_ratio=decrease,"
    "pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1"
)


def _ffmpeg_vf(transition_mode, w: int, h: int, duration: float) -> str:
    """Build the ffmpeg -vf chain that normalizes one clip to `w`x`h`@`fps`.

    Includes the letterbox scale and, when requested, a fade or slide
    transition.
    """
    scale_pad = SCALE_PAD.format(w=w, h=h)
    plain = f"{scale_pad},fps={fps},format=yuv420p"
    if transition_mode is None or transition_mode == VideoTransitionMode.none:
        return plain

    # Fade length never eats more than half of the clip.
    t = min(1.0, duration / 2)
    try:
        mode = VideoTransitionMode(transition_mode)
    except ValueError:
        return plain

    if mode == VideoTransitionMode.fade_in:
        return f"{scale_pad},fade=t=in:st=0:d={t:.3f},fps={fps},format=yuv420p"
    if mode == VideoTransitionMode.fade_out:
        st = max(duration - t, 0)
        return f"{scale_pad},fade=t=out:st={st:.3f}:d={t:.3f},fps={fps},format=yuv420p"

    side = random.choice(["left", "right", "top", "bottom"])
    # Slides are done with an oversized padded canvas + an animated crop window:
    # cheaper than per-frame overlay compositing.
    delay = f"min(max(t-({duration:.3f}-{t:.3f}),0),{t:.3f})"
    if mode == VideoTransitionMode.slide_in:
        if side == "left":  # content enters from the left edge, moving right
            canvas, x, y = (2 * w, h, w, 0), f"min({w},{w}*t/{t:.3f})", "0"
        elif side == "right":
            canvas, x, y = (2 * w, h, 0, 0), f"max(0,{w}-{w}*t/{t:.3f})", "0"
        elif side == "top":
            canvas, x, y = (w, 2 * h, 0, h), "0", f"min({h},{h}*t/{t:.3f})"
        else:
            canvas, x, y = (w, 2 * h, 0, 0), "0", f"max(0,{h}-{h}*t/{t:.3f})"
    elif mode == VideoTransitionMode.slide_out:  # content exits toward the edge
        if side in ("left", "right"):
            move = f"({delay})*{w}/{t:.3f}"
            canvas = (3 * w, h, w, 0)
            x = f"{w}+{move}" if side == "left" else f"max(0,{w}-({move}))"
            y = "0"
        else:
            move = f"({delay})*{h}/{t:.3f}"
            canvas = (w, 3 * h, 0, h)
            y = f"{h}+{move}" if side == "top" else f"max(0,{h}-({move}))"
            x = "0"
    else:  # shuffle: pick any of the four effects
        mode = random.choice(
            [
                VideoTransitionMode.fade_in,
                VideoTransitionMode.fade_out,
                VideoTransitionMode.slide_in,
                VideoTransitionMode.slide_out,
            ]
        )
        return _ffmpeg_vf(mode, w, h, duration)

    cw, ch, px, py = canvas
    # Commas inside filter expressions must be escaped for the graph parser.
    x = x.replace(",", r"\,")
    y = y.replace(",", r"\,")
    return (
        f"{scale_pad},pad={cw}:{ch}:{px}:{py},"
        f"crop={w}:{h}:{x}:{y},fps={fps},format=yuv420p"
    )


def _encode_clip_ffmpeg(
    src: str,
    start: float,
    end: float,
    width: int,
    height: int,
    out_file: str,
    transition_mode,
    threads: int,
) -> bool:
    """Trim + normalize + transition-encode one sub-clip entirely in ffmpeg.

    This replaces a moviepy render pass; ffmpeg decodes/scales/encodes in one
    process without piping raw frames through Python, which is roughly an
    order of magnitude faster per clip.
    """
    duration = max(end - start, 0.1)
    vf = _ffmpeg_vf(transition_mode, width, height, duration)
    cmd = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-t", f"{duration:.3f}", "-i", src,
        "-an", "-vf", vf, "-r", str(fps),
        "-c:v", video_codec, "-preset", "veryfast", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-threads", str(max(1, threads)), out_file,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=600)
        return result.returncode == 0 and os.path.isfile(out_file) and os.path.getsize(out_file) > 0
    except Exception as e:
        logger.warning(f"ffmpeg clip encode failed: {e}")
        return False


def combine_videos(
    combined_video_path: str,
    video_paths: List[str],
    audio_file: str,
    video_aspect: VideoAspect = VideoAspect.portrait,
    video_concat_mode: VideoConcatMode = VideoConcatMode.random,
    video_transition_mode: VideoTransitionMode = None,
    max_clip_duration: int = 5,
    threads: int = 2,
) -> str:
    audio_duration = utils.get_media_duration(audio_file)
    logger.info(f"audio duration: {audio_duration} seconds")
    logger.info(f"maximum clip duration: {max_clip_duration} seconds")
    output_dir = os.path.dirname(combined_video_path)

    aspect = VideoAspect(video_aspect)
    video_width, video_height = aspect.to_resolution()

    # 1. Plan sub-clips. Every segment longer than one frame is kept, so even
    #    source videos shorter than max_clip_duration contribute material.
    subclipped_items = _plan_segments(video_paths, max_clip_duration, video_concat_mode)
    logger.debug(f"total subclipped items: {len(subclipped_items)}")

    # 2. Normalize each planned sub-clip to the target format and write it out.
    #    ffmpeg does trim + scale + pad + transition in one process per clip.
    processed_clips = []
    video_duration = 0.0
    for i, subclipped_item in enumerate(subclipped_items):
        if video_duration > audio_duration:
            break

        clip_file = f"{output_dir}/temp-clip-{i + 1}.mp4"
        duration = subclipped_item.end_time - subclipped_item.start_time
        ok = _encode_clip_ffmpeg(
            src=subclipped_item.file_path,
            start=subclipped_item.start_time,
            end=subclipped_item.end_time,
            width=video_width,
            height=video_height,
            out_file=clip_file,
            transition_mode=video_transition_mode,
            threads=threads,
        )
        if not ok:
            # One broken source must not sink the video: drop that segment.
            delete_files(clip_file)
            logger.error(f"failed to process clip: {subclipped_item.file_path}")
            continue

        processed_clips.append(SubClippedVideoClip(file_path=clip_file, duration=duration))
        video_duration += duration

    # 3. Loop the clips until they cover the audio duration.
    if processed_clips and video_duration < audio_duration:
        logger.warning(
            f"video duration ({video_duration:.2f}s) is shorter than audio duration "
            f"({audio_duration:.2f}s), looping clips to match audio length."
        )
        base_clips = processed_clips.copy()
        for clip in itertools.cycle(base_clips):
            if video_duration >= audio_duration:
                break
            processed_clips.append(clip)
            video_duration += clip.duration
        logger.info(
            f"video duration: {video_duration:.2f}s, audio duration: {audio_duration:.2f}s, "
            f"looped {len(processed_clips) - len(base_clips)} clips"
        )

    if not processed_clips:
        raise RuntimeError("no valid video clips available to combine")

    # 4. Merge: lossless stream-copy concat (see concat_clips).
    clip_files = [clip.file_path for clip in processed_clips]
    if len(processed_clips) == 1:
        shutil.copy(clip_files[0], combined_video_path)
    else:
        concat_clips(clip_files, combined_video_path)

    delete_files(clip_files)
    logger.info("video combining completed")
    return combined_video_path


def wrap_text(text, max_width, font="Arial", fontsize=60):
    """Word-wrap `text` to `max_width` pixels, falling back to per-character wrapping (CJK)."""
    font = ImageFont.truetype(font, fontsize)

    def get_text_size(inner_text):
        inner_text = inner_text.strip()
        left, top, right, bottom = font.getbbox(inner_text)
        return right - left, bottom - top

    width, height = get_text_size(text)
    if width <= max_width:
        return text, height

    def greedy_wrap(units):
        lines = []
        current = ""
        for unit in units:
            candidate = current + unit
            w, _ = get_text_size(candidate)
            if w <= max_width or not current.strip():
                current = candidate
            else:
                lines.append(current)
                current = unit
        if current.strip():
            lines.append(current)
        return [line.strip() for line in lines]

    # Prefer word wrapping (space-delimited languages). If a single word is
    # still too wide (e.g. CJK text without spaces), wrap by character.
    lines = greedy_wrap(f"{word} " for word in text.split(" "))
    widest = max(get_text_size(line)[0] for line in lines)
    if widest <= max_width:
        result = "\n".join(lines).strip()
        return result, len(lines) * height

    lines = greedy_wrap(list(text))
    result = "\n".join(lines).strip()
    return result, len(lines) * height


def _srt_timestamp_to_seconds(ts: str) -> float:
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def _render_subtitle_image(
    phrase: str,
    font_path: str,
    font_size: int,
    fore_color: str,
    bg_color: str,
    stroke_color: str,
    stroke_width: int,
    max_width: int,
) -> Image.Image:
    """Render one subtitle cue as an RGBA image (transparent, or solid bg)."""
    wrapped, _ = wrap_text(phrase, max_width=max_width, font=font_path, fontsize=font_size)
    font = ImageFont.truetype(font_path, font_size)
    lines = wrapped.split("\n")
    asc, desc = font.getmetrics()
    line_h = asc + desc
    widths = [font.getbbox(line)[2] for line in lines]
    size = (max(widths) + 2 * stroke_width, line_h * len(lines) + 2 * stroke_width)
    img = Image.new("RGBA", size, bg_color if isinstance(bg_color, str) and bg_color else (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        x = (size[0] - widths[i]) // 2
        draw.text(
            (x, stroke_width + i * line_h),
            line,
            font=font,
            fill=fore_color,
            stroke_width=stroke_width,
            stroke_fill=stroke_color,
        )
    return img


def _subtitle_y(params: VideoParams, video_height: int, text_height: int) -> float:
    """Vertical placement of a subtitle cue (same formula as the pre-rewrite renderer)."""
    if params.subtitle_position == "top":
        return video_height * 0.05
    if params.subtitle_position == "custom":
        margin = 10
        custom_y = (video_height - text_height) * (params.custom_position / 100)
        return max(margin, min(custom_y, video_height - text_height - margin))
    if params.subtitle_position == "center":
        return (video_height - text_height) / 2
    return video_height * 0.95 - text_height  # bottom (default)


def _parse_subtitle_cues(subtitle_path: str) -> List[tuple]:
    """Read an SRT into (start_s, end_s, text) tuples."""
    if not subtitle_path or not os.path.exists(subtitle_path):
        return []
    from app.services import subtitle as subtitle_service

    cues = []
    for _, times, text in subtitle_service.file_to_subtitles(subtitle_path):
        if not text.strip():
            continue
        start, end = (_srt_timestamp_to_seconds(t.strip()) for t in times.split("-->"))
        cues.append((start, end, text.strip()))
    return cues


def _cue_overlay_chain(
    cues: List[tuple],
    png_dir: str,
    params: VideoParams,
    video_width: int,
    video_height: int,
    font_path: str,
    base_label: str,
    first_input_index: int,
):
    """Render cue PNGs and build the ffmpeg overlay filters gating them.

    Returns (input_args, filter_args, out_label). Each cue image is a single
    frame: overlay repeats the last frame (eof_action=repeat) and `enable`
    gates the visible window, so the timing set is exactly the cue windows.
    """
    inputs, filters = [], []
    label = base_label
    for i, (start, end, text) in enumerate(cues):
        img = _render_subtitle_image(
            text,
            font_path,
            int(params.font_size),
            params.text_fore_color,
            params.text_background_color,
            params.stroke_color,
            int(params.stroke_width),
            int(video_width * 0.9),
        )
        png_file = os.path.join(png_dir, f"cue-{i}.png")
        img.save(png_file)
        inputs += ["-i", png_file]
        y = _subtitle_y(params, video_height, img.height)
        out = f"sub{i}"
        filters.append(
            f"[{label}][{first_input_index + i}:v]"
            f"overlay=x=(W-w)/2:y={y:.0f}:"
            f"enable='between(t,{start:.3f},{end:.3f})'[{out}]"
        )
        label = out
    return inputs, filters, label


def _audio_chain(
    params: VideoParams, duration: float, audio_index: int, bgm_index=None
) -> List[str]:
    """ffmpeg filters mixing voice (and optional looped BGM) into `[aout]`.

    All streams are bounded (finite BGM, `apad=whole_dur`) so the encode can
    never deadlock buffering an infinite pad (see INVARIANTS I13).
    """
    filters = [f"[{audio_index}:a]volume={params.voice_volume}[a_voice]"]
    if bgm_index is not None:
        fade_start = max(duration - 3, 0)
        filters.append(
            f"[{bgm_index}:a]volume={params.bgm_volume},"
            f"afade=t=out:st={fade_start:.3f}:d=3[a_bgm]"
        )
        filters.append(
            "[a_voice][a_bgm]amix=inputs=2:duration=longest:"
            f"dropout_transition=0:normalize=0,apad=whole_dur={duration:.3f}[aout]"
        )
    else:
        filters.append(f"[a_voice]apad=whole_dur={duration:.3f}[aout]")
    return filters


def _probe_duration(path: str) -> float:
    """Media duration in seconds via ffprobe (works for audio and video)."""
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def _generate_video_ffmpeg(
    video_path: str,
    audio_path: str,
    subtitle_path: str,
    output_file: str,
    params: VideoParams,
    video_width: int,
    video_height: int,
    font_path: str,
):
    """Final render in a single ffmpeg pass.

    Subtitle cues are pre-rendered to PNGs with Pillow (exact font/stroke
    control, no libass font resolution) and burned in with `overlay` +
    `enable='between(t,..)'`; voice and BGM are mixed with `volume`/`amix`.
    One encode of the whole timeline, with no frames piped through Python.
    """
    cues = _parse_subtitle_cues(subtitle_path) if params.subtitle_enabled else []
    duration = _probe_duration(video_path)
    bgm_file = get_bgm_file(bgm_type=params.bgm_type, bgm_file=params.bgm_file)

    with tempfile.TemporaryDirectory() as tmp_dir:
        inputs = ["-i", video_path, "-i", audio_path]
        bgm_index = None
        if bgm_file:
            # Loop the BGM but stop at the video length: every stream stays
            # finite, so the encode cannot deadlock buffering an infinite pad.
            bgm_index = 2
            inputs += ["-stream_loop", "-1", "-t", f"{duration:.3f}", "-i", bgm_file]
        image_index = 3 if bgm_file else 2

        cue_inputs, cue_filters, video_label = _cue_overlay_chain(
            cues, tmp_dir, params, video_width, video_height,
            font_path, "0:v", image_index,
        )
        inputs += cue_inputs
        filters = cue_filters + _audio_chain(params, duration, 1, bgm_index)

        cmd = [ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", *inputs]
        cmd += ["-filter_complex", ";".join(filters)]
        if cues:
            cmd += ["-map", f"[{video_label}]", "-c:v", video_codec, "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", "-r", str(fps)]
        else:
            # No subtitles to burn: keep the combined video bit-for-bit.
            cmd += ["-map", "0:v", "-c:v", "copy"]
        cmd += [
            "-map", "[aout]",
            "-c:a", audio_codec, "-movflags", "+faststart",
            "-threads", str(params.n_threads or 2), output_file,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=3600)
        if result.returncode != 0 or not os.path.isfile(output_file) or os.path.getsize(output_file) == 0:
            raise RuntimeError(result.stderr.decode(errors="ignore")[:500])


def render_video(
    video_paths: List[str],
    audio_file: str,
    subtitle_path: str,
    output_file: str,
    params: VideoParams,
    video_concat_mode: VideoConcatMode = None,
    video_transition_mode=None,
    max_clip_duration: int = 5,
):
    """Whole post-production in ONE ffmpeg pass: plan -> per-segment scale /
    pad / transition -> concat filter -> subtitle overlays -> audio mix ->
    a single encode.

    Compared to combine_videos() followed by generate_video() this removes an
    entire intermediate encode, the temp-clip files, and a full decode+encode
    of the merged video. Raises on any failure; callers fall back to the
    two-pass path.
    """
    video_width, video_height = VideoAspect(params.video_aspect).to_resolution()
    concat_mode = video_concat_mode or params.video_concat_mode or VideoConcatMode.random
    if video_transition_mode is None:
        video_transition_mode = params.video_transition_mode
    audio_duration = _probe_duration(audio_file)
    planned = _plan_segments(video_paths, max_clip_duration, concat_mode)
    segments = _select_segments_covering_audio(planned, audio_duration, concat_mode)
    if not segments:
        raise RuntimeError("no usable video segments to render")
    total_duration = sum(s.duration for s in segments)

    cues = _parse_subtitle_cues(subtitle_path) if params.subtitle_enabled else []
    bgm_file = get_bgm_file(bgm_type=params.bgm_type, bgm_file=params.bgm_file)
    logger.info(
        f"fused render: {len(segments)} segments -> {total_duration:.1f}s, "
        f"{len(cues)} subtitle cues, bgm={bool(bgm_file)}"
    )

    font_path = ""
    if cues:
        font_path = os.path.join(utils.font_dir(), params.font_name or "STHeitiMedium.ttc")

    with tempfile.TemporaryDirectory() as tmp_dir:
        inputs = []
        for seg in segments:
            # Input-level -ss/-t: frame-accurate with re-encode, cheap to seek.
            inputs += ["-ss", f"{seg.start_time:.3f}", "-t", f"{seg.duration:.3f}",
                       "-i", seg.file_path]
        n = len(segments)
        audio_index, bgm_index = n, None
        inputs += ["-i", audio_file]
        if bgm_file:
            bgm_index = n + 1
            inputs += ["-stream_loop", "-1", "-t", f"{total_duration:.3f}", "-i", bgm_file]

        filters = [
            f"[{i}:v]{_ffmpeg_vf(video_transition_mode, video_width, video_height, seg.duration)}[s{i}]"
            for i, seg in enumerate(segments)
        ]
        filters.append(
            "".join(f"[s{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[catv]"
        )
        cue_inputs, cue_filters, video_label = _cue_overlay_chain(
            cues, tmp_dir, params, video_width, video_height,
            font_path, "catv", n + (2 if bgm_file else 1),
        )
        inputs += cue_inputs
        filters += cue_filters + _audio_chain(params, total_duration, audio_index, bgm_index)

        cmd = [ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", *inputs]
        cmd += [
            "-filter_complex", ";".join(filters),
            "-map", f"[{video_label}]", "-map", "[aout]",
            "-c:v", video_codec, "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-r", str(fps),
            "-c:a", audio_codec, "-movflags", "+faststart",
            "-threads", str(params.n_threads or 2), output_file,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=3600)
        if result.returncode != 0 or not os.path.isfile(output_file) or os.path.getsize(output_file) == 0:
            delete_files(output_file)
            raise RuntimeError(result.stderr.decode(errors="ignore")[:500])


def generate_video(
    video_path: str,
    audio_path: str,
    subtitle_path: str,
    output_file: str,
    params: VideoParams,
):
    aspect = VideoAspect(params.video_aspect)
    video_width, video_height = aspect.to_resolution()

    logger.info(f"generating video: {video_width} x {video_height}")
    logger.info(f"  1. video: {video_path}")
    logger.info(f"  2. audio: {audio_path}")
    logger.info(f"  3. subtitle: {subtitle_path}")
    logger.info(f"  4. output: {output_file}")

    font_path = ""
    if params.subtitle_enabled:
        if not params.font_name:
            params.font_name = "STHeitiMedium.ttc"
        font_path = os.path.join(utils.font_dir(), params.font_name)
        logger.info(f"  5. font: {font_path}")

    _generate_video_ffmpeg(
        video_path, audio_path, subtitle_path, output_file, params,
        video_width, video_height, font_path,
    )


def preprocess_video(materials: List[MaterialInfo], clip_duration=4):
    """Validate local materials; turn images into short zooming clips.

    Returns the materials that can actually be used; unusable entries are dropped.
    """
    usable = []
    for material in materials:
        if not material.url:
            continue

        ext = utils.parse_extension(material.url)
        try:
            width, height, duration, _ = utils.get_video_media_info(material.url)
            # ffprobe reports JPEGs through the image2 demuxer as a 1-frame
            # 0.04s "video" (25 fps), so a real probe success is not proof of
            # video; anything under half a second is a still for our purposes.
            is_video = duration > 0.5
        except Exception:
            try:
                with Image.open(material.url) as im:
                    width, height = im.size
                is_video = False
            except Exception:
                logger.warning(f"unreadable material skipped: {material.url}")
                continue

        if width < 480 or height < 480:
            logger.warning(
                f"low resolution material skipped: {width}x{height}, minimum 480x480 required"
            )
            continue

        if is_video or ext not in const.FILE_TYPE_IMAGES:
            usable.append(material)
            continue

        logger.info(f"processing image: {material.url}")
        # Ken-Burns style zoom from 100% to ~112% over the clip: 0.03/s at
        # `fps` frames/s = 0.001 per output frame, centered on the image.
        video_file = f"{material.url}.mp4"
        if max(width, height) > 2560:
            # The final canvas is 1080p; capping the zoompan working size
            # keeps 4K+ photos fast (zoompan cost scales with pixel count)
            # while preserving plenty of headroom for the zoom.
            ratio = 2560 / max(width, height)
            width, height = int(width * ratio), int(height * ratio)
        w, h = width - width % 2, height - height % 2  # yuv420p needs even dims
        result = subprocess.run(
            [
                ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
                "-i", material.url,
                "-vf",
                f"scale={w}:{h},zoompan=z='1+0.001*on':"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={int(clip_duration * fps)}:s={w}x{h}:fps={fps},format=yuv420p",
                "-c:v", video_codec, "-preset", "veryfast",
                "-t", str(clip_duration), video_file,
            ],
            capture_output=True,
            timeout=600,
        )
        if result.returncode != 0 or not os.path.isfile(video_file):
            delete_files(video_file)
            logger.warning(f"image conversion failed: {result.stderr.decode(errors='ignore')[:200]}")
            continue
        material.url = video_file
        logger.success(f"image processed: {video_file}")
        usable.append(material)
    return usable
