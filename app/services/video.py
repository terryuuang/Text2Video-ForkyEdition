import glob
import itertools
import os
import random
import shutil
import subprocess
from typing import List

from loguru import logger
from moviepy import (
    AudioFileClip,
    ColorClip,
    CompositeAudioClip,
    CompositeVideoClip,
    ImageClip,
    TextClip,
    VideoFileClip,
    afx,
)
from moviepy.video.tools.subtitles import SubtitlesClip
from PIL import ImageFont

from app.models import const
from app.models.schema import (
    MaterialInfo,
    VideoAspect,
    VideoConcatMode,
    VideoParams,
    VideoTransitionMode,
)
from app.services.utils import video_effects
from app.utils import utils

audio_codec = "aac"
video_codec = "libx264"
fps = 30


def ffmpeg_bin() -> str:
    """Locate the ffmpeg executable (config override, PATH, then imageio's bundled one)."""
    p = os.environ.get("IMAGEIO_FFMPEG_EXE") or shutil.which("ffmpeg")
    if p:
        return p
    try:
        from imageio_ffmpeg import get_ffmpeg_exe

        return get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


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


def concat_clips(clip_files: List[str], output_file: str, fallback_merge=None):
    """Concatenate same-format MP4 clips losslessly with the ffmpeg concat demuxer.

    This is a stream copy (no re-encode), which makes merging effectively free.
    `fallback_merge` is called when ffmpeg is unavailable or fails.
    """
    list_file = f"{output_file}.concat.txt"
    try:
        with open(list_file, "w", encoding="utf-8") as f:
            for clip_file in clip_files:
                # Escape single quotes for the concat demuxer file format.
                path = os.path.abspath(clip_file).replace("'", "'\\''")
                f.write(f"file '{path}'\n")
        result = subprocess.run(
            [
                ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", list_file,
                "-c", "copy", "-movflags", "+faststart", output_file,
            ],
            capture_output=True,
            timeout=600,
        )
        if result.returncode == 0 and os.path.isfile(output_file) and os.path.getsize(output_file) > 0:
            return output_file
        logger.warning(f"ffmpeg concat failed, falling back to re-merge: {result.stderr.decode(errors='ignore')[:300]}")
    except Exception as e:
        logger.warning(f"ffmpeg concat error, falling back to re-merge: {e}")
    finally:
        delete_files(list_file)

    if fallback_merge:
        return fallback_merge()
    return output_file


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


def _fit_clip(clip, video_width: int, video_height: int):
    """Scale a clip to the target frame, letterboxing with black bars when the ratios differ."""
    clip_w, clip_h = clip.size
    if clip_w == video_width and clip_h == video_height:
        return clip

    clip_ratio = clip_w / clip_h
    video_ratio = video_width / video_height
    if clip_ratio == video_ratio:
        return clip.resized(new_size=(video_width, video_height))

    scale_factor = video_width / clip_w if clip_ratio > video_ratio else video_height / clip_h
    new_width = int(clip_w * scale_factor)
    new_height = int(clip_h * scale_factor)

    background = ColorClip(size=(video_width, video_height), color=(0, 0, 0)).with_duration(clip.duration)
    clip_resized = clip.resized(new_size=(new_width, new_height)).with_position("center")
    return CompositeVideoClip([background, clip_resized])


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


def _apply_transition(clip, transition_mode, max_clip_duration: int):
    """Apply a fade/slide transition to a clip; `None`/`none` leaves it untouched."""
    if transition_mode is None or transition_mode == VideoTransitionMode.none:
        return clip

    shuffle_side = random.choice(["left", "right", "top", "bottom"])
    # Each entry returns the clip with the transition effect already applied.
    # Fade duration is capped so short clips still keep visible body.
    t = min(1, max_clip_duration / 2)
    effects = {
        VideoTransitionMode.fade_in: lambda: video_effects.fadein_transition(clip, t),
        VideoTransitionMode.fade_out: lambda: video_effects.fadeout_transition(clip, t),
        VideoTransitionMode.slide_in: lambda: video_effects.slidein_transition(clip, t, shuffle_side),
        VideoTransitionMode.slide_out: lambda: video_effects.slideout_transition(clip, t, shuffle_side),
    }
    if transition_mode == VideoTransitionMode.shuffle:
        return random.choice(list(effects.values()))()
    apply = effects.get(VideoTransitionMode(transition_mode))
    return apply() if apply else clip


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
    audio_clip = AudioFileClip(audio_file)
    audio_duration = audio_clip.duration
    audio_clip.close()
    logger.info(f"audio duration: {audio_duration} seconds")
    logger.info(f"maximum clip duration: {max_clip_duration} seconds")
    output_dir = os.path.dirname(combined_video_path)

    aspect = VideoAspect(video_aspect)
    video_width, video_height = aspect.to_resolution()

    # 1. Plan sub-clips. Every segment longer than one frame is kept, so even
    #    source videos shorter than max_clip_duration contribute material.
    subclipped_items = []
    for video_path in video_paths:
        clip = VideoFileClip(video_path)
        clip_duration = clip.duration
        clip_w, clip_h = clip.size
        clip.close()

        start_time = 0.0
        while start_time < clip_duration:
            end_time = min(start_time + max_clip_duration, clip_duration)
            subclipped_items.append(
                SubClippedVideoClip(
                    file_path=video_path, start_time=start_time, end_time=end_time, width=clip_w, height=clip_h
                )
            )
            start_time = end_time
            if video_concat_mode.value == VideoConcatMode.sequential.value:
                break

    if video_concat_mode.value == VideoConcatMode.random.value:
        random.shuffle(subclipped_items)
    logger.debug(f"total subclipped items: {len(subclipped_items)}")

    # 2. Normalize each planned sub-clip to the target format and write it out.
    #    ffmpeg does trim + scale + pad + transition in one process; moviepy is
    #    only a fallback (e.g. ffmpeg binary missing).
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
            try:
                clip = VideoFileClip(subclipped_item.file_path).subclipped(
                    subclipped_item.start_time, subclipped_item.end_time
                )
                clip = _fit_clip(clip, video_width, video_height)
                clip = _apply_transition(clip, video_transition_mode, max_clip_duration)
                clip.write_videofile(
                    clip_file,
                    logger=None,
                    fps=fps,
                    codec=video_codec,
                    audio=False,
                    preset="veryfast",
                    threads=threads,
                )
                duration = clip.duration
                clip.close()
            except Exception as e:
                delete_files(clip_file)
                logger.error(f"failed to process clip: {str(e)}")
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

    # 4. Merge. Stream-copy concat when ffmpeg is available, otherwise one
    #    moviepy pass; both are single linear passes over the clips.
    clip_files = [clip.file_path for clip in processed_clips]

    def fallback_merge():
        from moviepy import concatenate_videoclips

        clips = [VideoFileClip(f) for f in clip_files]
        try:
            merged = concatenate_videoclips(clips)
            merged.write_videofile(
                combined_video_path,
                threads=threads,
                logger=None,
                audio=False,
                codec=video_codec,
                fps=fps,
                temp_audiofile_path=output_dir,
            )
            merged.close()
        finally:
            for c in clips:
                c.close()
        return combined_video_path

    if len(processed_clips) == 1:
        shutil.copy(clip_files[0], combined_video_path)
    else:
        concat_clips(clip_files, combined_video_path, fallback_merge=fallback_merge)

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

    # https://github.com/terryuuang/Text2Video-ForkyEdition/issues/217
    # Windows: moviepy temp audio must live next to the output file.
    output_dir = os.path.dirname(output_file)

    font_path = ""
    if params.subtitle_enabled:
        if not params.font_name:
            params.font_name = "STHeitiMedium.ttc"
        font_path = os.path.join(utils.font_dir(), params.font_name)
        if os.name == "nt":
            font_path = font_path.replace("\\", "/")
        logger.info(f"  5. font: {font_path}")

    def create_text_clip(subtitle_item):
        params.font_size = int(params.font_size)
        params.stroke_width = int(params.stroke_width)
        phrase = subtitle_item[1]
        max_width = video_width * 0.9
        wrapped_txt, _ = wrap_text(
            phrase, max_width=max_width, font=font_path, fontsize=params.font_size
        )
        _clip = TextClip(
            text=wrapped_txt,
            font=font_path,
            font_size=params.font_size,
            color=params.text_fore_color,
            bg_color=params.text_background_color,
            stroke_color=params.stroke_color,
            stroke_width=params.stroke_width,
        )
        duration = subtitle_item[0][1] - subtitle_item[0][0]
        _clip = _clip.with_start(subtitle_item[0][0])
        _clip = _clip.with_end(subtitle_item[0][1])
        _clip = _clip.with_duration(duration)
        if params.subtitle_position == "bottom":
            _clip = _clip.with_position(("center", video_height * 0.95 - _clip.h))
        elif params.subtitle_position == "top":
            _clip = _clip.with_position(("center", video_height * 0.05))
        elif params.subtitle_position == "custom":
            # Keep the subtitle fully inside the frame with a small margin.
            margin = 10
            max_y = video_height - _clip.h - margin
            min_y = margin
            custom_y = (video_height - _clip.h) * (params.custom_position / 100)
            custom_y = max(min_y, min(custom_y, max_y))
            _clip = _clip.with_position(("center", custom_y))
        else:  # center
            _clip = _clip.with_position(("center", "center"))
        return _clip

    video_clip = VideoFileClip(video_path).without_audio()
    audio_clip = AudioFileClip(audio_path).with_effects(
        [afx.MultiplyVolume(params.voice_volume)]
    )

    if subtitle_path and os.path.exists(subtitle_path):
        sub = SubtitlesClip(
            subtitles=subtitle_path,
            encoding="utf-8",
            make_textclip=lambda text: TextClip(
                text=text, font=font_path, font_size=params.font_size
            ),
        )
        text_clips = [create_text_clip(subtitle_item=item) for item in sub.subtitles]
        video_clip = CompositeVideoClip([video_clip, *text_clips])

    bgm_file = get_bgm_file(bgm_type=params.bgm_type, bgm_file=params.bgm_file)
    if bgm_file:
        try:
            bgm_clip = AudioFileClip(bgm_file).with_effects(
                [
                    afx.MultiplyVolume(params.bgm_volume),
                    afx.AudioFadeOut(3),
                    afx.AudioLoop(duration=video_clip.duration),
                ]
            )
            audio_clip = CompositeAudioClip([audio_clip, bgm_clip])
        except Exception as e:
            logger.error(f"failed to add bgm: {str(e)}")

    video_clip = video_clip.with_audio(audio_clip)
    video_clip.write_videofile(
        output_file,
        audio_codec=audio_codec,
        temp_audiofile_path=output_dir,
        threads=params.n_threads or 2,
        logger=None,
        fps=fps,
        # Speed over file size: renders are the bottleneck of the pipeline.
        preset="veryfast",
    )
    video_clip.close()
    del video_clip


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
            clip = VideoFileClip(material.url)
            is_video = True
        except Exception:
            try:
                clip = ImageClip(material.url)
                is_video = False
            except Exception:
                logger.warning(f"unreadable material skipped: {material.url}")
                continue

        try:
            width, height = clip.size
            if width < 480 or height < 480:
                logger.warning(
                    f"low resolution material skipped: {width}x{height}, minimum 480x480 required"
                )
                continue

            if is_video or ext not in const.FILE_TYPE_IMAGES:
                usable.append(material)
                continue

            logger.info(f"processing image: {material.url}")
            # Slow Ken-Burns style zoom from 100% to ~112% over the clip.
            image_clip = (
                ImageClip(material.url)
                .with_duration(clip_duration)
                .with_position("center")
            )
            zoom_clip = image_clip.resized(
                lambda t: 1 + (clip_duration * 0.03) * (t / clip_duration)
            )
            final_clip = CompositeVideoClip([zoom_clip])
            video_file = f"{material.url}.mp4"
            final_clip.write_videofile(video_file, fps=30, logger=None)
            final_clip.close()
            material.url = video_file
            logger.success(f"image processed: {video_file}")
            usable.append(material)
        finally:
            clip.close()
    return usable
