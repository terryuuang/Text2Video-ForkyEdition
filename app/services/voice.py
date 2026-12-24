import asyncio
import os
import re
import time
from datetime import datetime
from typing import Union
from xml.sax.saxutils import unescape

import edge_tts
import requests
from loguru import logger

from app.config import config
from app.utils import utils


class SubtitleTrack:
    """Timing track of spoken text segments, decoupled from any TTS library.

    Timings use the 100-nanosecond tick unit of the Edge TTS service; edge-tts
    6.x and 7.x expose different SubMaker APIs, so the pipeline standardizes
    on this class instead.
    """

    def __init__(self) -> None:
        # list of (start_ticks, end_ticks, text)
        self.items: list[tuple[int, int, str]] = []

    def add(self, start_ticks: int, end_ticks: int, text: str) -> None:
        self.items.append((start_ticks, end_ticks, text))

    def duration_seconds(self) -> float:
        return self.items[-1][1] / 10_000_000 if self.items else 0

# Bundled voice list shipped with the project (Azure / Edge TTS voices).
VOICE_LIST_FILE = os.path.join(utils.resource_dir("voices"), "azure-voices.txt")

# SiliconFlow voice catalog: (model, voice, gender)
SILICONFLOW_VOICES = [
    ("FunAudioLLM/CosyVoice2-0.5B", "alex", "Male"),
    ("FunAudioLLM/CosyVoice2-0.5B", "anna", "Female"),
    ("FunAudioLLM/CosyVoice2-0.5B", "bella", "Female"),
    ("FunAudioLLM/CosyVoice2-0.5B", "benjamin", "Male"),
    ("FunAudioLLM/CosyVoice2-0.5B", "charles", "Male"),
    ("FunAudioLLM/CosyVoice2-0.5B", "claire", "Female"),
    ("FunAudioLLM/CosyVoice2-0.5B", "david", "Male"),
    ("FunAudioLLM/CosyVoice2-0.5B", "diana", "Female"),
]

# Punctuation used to split a script into sentence-level subtitles.
_SENTENCE_SPLIT_RE = re.compile(r"[。！？，、：；.!?]")


def get_siliconflow_voices() -> list[str]:
    """SiliconFlow voices in the display format `siliconflow:<model>:<voice>-<Gender>`."""
    return [
        f"siliconflow:{model}:{voice}-{gender}"
        for model, voice, gender in SILICONFLOW_VOICES
    ]


def get_all_azure_voices(filter_locals=None) -> list[str]:
    """Return bundled Azure voices as `<name>-<Gender>` strings."""
    try:
        with open(VOICE_LIST_FILE, "r", encoding="utf-8") as fp:
            voice_str = fp.read()
    except OSError as e:
        logger.error(f"failed to read voice list {VOICE_LIST_FILE}: {e}")
        return []

    matches = re.findall(r"Name: ([\w-]+)\nGender: (\w+)", voice_str)
    if filter_locals:
        matches = [
            (name, gender) for name, gender in matches if name.startswith(filter_locals)
        ]
    return [f"{name}-{gender}" for name, gender in matches]


def parse_voice_name(name: str):
    """Strip the trailing `-Male` / `-Female` display suffix.

    e.g. `zh-CN-XiaoyiNeural-Female` -> `zh-CN-XiaoyiNeural`,
         `zh-CN-XiaoxiaoMultilingualNeural-V2-Female` -> `...-V2`.
    """
    return name.replace("-Female", "").replace("-Male", "").strip()


def is_azure_v2_voice(voice_name: str):
    """Return the voice name without the `-V2` suffix, or '' when not a V2 voice."""
    voice_name = parse_voice_name(voice_name)
    if voice_name.endswith("-V2"):
        return voice_name.replace("-V2", "").strip()
    return ""


def is_siliconflow_voice(voice_name: str):
    """Whether the voice name refers to a SiliconFlow voice."""
    return voice_name.startswith("siliconflow:")


def tts(
    text: str,
    voice_name: str,
    voice_rate: float,
    voice_file: str,
    voice_volume: float = 1.0,
) -> Union[SubtitleTrack, None]:
    """Synthesize `text` with the provider implied by `voice_name`."""
    if is_azure_v2_voice(voice_name):
        return azure_tts_v2(text, voice_name, voice_file)
    elif is_siliconflow_voice(voice_name):
        # Expected format: siliconflow:<model>:<voice>-<Gender>
        parts = voice_name.split(":")
        if len(parts) >= 3:
            model = parts[1]
            # Strip gender suffix: "alex-Male" -> "alex"; API expects "<model>:<voice>".
            voice = parts[2].split("-")[0]
            return siliconflow_tts(
                text=text,
                model=model,
                voice=f"{model}:{voice}",
                voice_rate=voice_rate,
                voice_file=voice_file,
                voice_volume=voice_volume,
            )
        logger.error(f"invalid siliconflow voice name format: {voice_name}")
        return None
    return azure_tts_v1(text, voice_name, voice_rate, voice_file)


def convert_rate_to_percent(rate: float) -> str:
    """Convert a speed multiplier to the edge-tts percentage format, e.g. 1.2 -> '+20%'."""
    percent = round((rate - 1.0) * 100)
    if percent > 0:
        return f"+{percent}%"
    if percent < 0:
        return f"{percent}%"
    return "+0%"


def azure_tts_v1(
    text: str, voice_name: str, voice_rate: float, voice_file: str
) -> Union[SubtitleTrack, None]:
    """Free Edge TTS synthesis (no API key) with word-boundary subtitles."""
    voice_name = parse_voice_name(voice_name)
    text = text.strip()
    rate_str = convert_rate_to_percent(voice_rate)
    for i in range(3):
        try:
            logger.info(f"start, voice name: {voice_name}, try: {i + 1}")

            async def _do() -> SubtitleTrack:
                track = SubtitleTrack()
                # boundary="WordBoundary" is required on edge-tts >= 7: the
                # default changed to SentenceBoundary, which yields no word
                # cues and used to fail every synthesis here.
                communicate = edge_tts.Communicate(
                    text, voice_name, rate=rate_str, boundary="WordBoundary"
                )
                with open(voice_file, "wb") as file:
                    async for chunk in communicate.stream():
                        if chunk["type"] == "audio":
                            file.write(chunk["data"])
                        elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                            start = int(chunk["offset"])
                            track.add(start, start + int(chunk["duration"]), chunk["text"])
                return track

            track = asyncio.run(_do())
            if not track.items:
                logger.warning("failed, no word boundaries returned")
                continue

            logger.info(f"completed, output file: {voice_file}")
            return track
        except Exception as e:
            logger.error(f"failed, error: {str(e)}")
    return None


def siliconflow_tts(
    text: str,
    model: str,
    voice: str,
    voice_rate: float,
    voice_file: str,
    voice_volume: float = 1.0,
) -> Union[SubtitleTrack, None]:
    """SiliconFlow API speech synthesis.

    Args:
        text: text to synthesize.
        model: model name, e.g. "FunAudioLLM/CosyVoice2-0.5B".
        voice: voice parameter, e.g. "FunAudioLLM/CosyVoice2-0.5B:alex".
        voice_rate: speech speed, range [0.25, 4.0].
        voice_file: output audio path.
        voice_volume: volume multiplier; 1.0 maps to gain 0 in SiliconFlow's [-10, 10] dB range.
    """
    try:
        api_key = config.app.get("siliconflow_api_key", "")
        if not api_key:
            logger.error("SiliconFlow API key not found")
            return None

        # Map voice_volume to SiliconFlow gain and clamp to [-10, 10].
        gain = max(-10, min(10, (voice_volume - 1.0) * 10))
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        data = {
            "model": model,
            "input": text,
            "voice": voice,
            "speed": voice_rate,
            "volume_gain_db": gain,
            "response_format": "mp3",
        }

        logger.info(f"generating speech using SiliconFlow: {model}")
        for i in range(3):
            try:
                response = requests.post(
                    "https://api.siliconflow.cn/v1/audio/speech",
                    headers=headers,
                    json=data,
                    timeout=60,
                )
                if response.status_code == 200:
                    with open(voice_file, "wb") as f:
                        f.write(response.content)
                    return _make_track_from_audio(voice_file, text)
                logger.error(f"SiliconFlow API error: {response.status_code}, {response.text[:200]}")
            except requests.RequestException as e:
                logger.error(f"SiliconFlow request failed: {e}")
            if i < 2:
                time.sleep(1)
        return None
    except Exception as e:
        logger.error(f"SiliconFlow TTS error: {e}")
        return None


def _make_track_from_audio(audio_file: str, text: str) -> SubtitleTrack:
    """Build a track whose segment timings are proportional to sentence character counts."""
    track = SubtitleTrack()
    try:
        duration_seconds = utils.get_media_duration(audio_file)
    except Exception as e:
        logger.warning(f"failed to read audio duration, using 10s fallback: {e}")
        duration_seconds = 10.0

    duration_ticks = int(duration_seconds * 10_000_000)
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(text) if s.strip()]
    total_chars = sum(len(s) for s in sentences)
    if total_chars == 0:
        track.add(0, duration_ticks, text)
        return track

    current = 0
    for sentence in sentences:
        span = int(duration_ticks * len(sentence) / total_chars)
        track.add(current, current + span, sentence)
        current += span
    return track


def azure_tts_v2(text: str, voice_name: str, voice_file: str) -> Union[SubtitleTrack, None]:
    """Paid Azure Speech SDK synthesis for `-V2` multilingual voices."""
    voice_name = is_azure_v2_voice(voice_name)
    if not voice_name:
        logger.error(f"invalid voice name: {voice_name}")
        raise ValueError(f"invalid voice name: {voice_name}")
    text = text.strip()

    def _to_milliseconds(value) -> int:
        """Normalize Speech SDK offset/duration values (timedelta, int ms or str) to ms."""
        if isinstance(value, int):
            return value
        if hasattr(value, "total_seconds"):
            return int(value.total_seconds() * 1000)
        try:
            time_obj = datetime.strptime(str(value), "%H:%M:%S.%f")
            return (
                time_obj.hour * 3600000
                + time_obj.minute * 60000
                + time_obj.second * 1000
                + time_obj.microsecond // 1000
            )
        except ValueError:
            return 0

    for i in range(3):
        try:
            logger.info(f"start, voice name: {voice_name}, try: {i + 1}")

            import azure.cognitiveservices.speech as speechsdk

            track = SubtitleTrack()

            def speech_synthesizer_word_boundary_cb(evt):
                offset_ms = _to_milliseconds(evt.audio_offset)
                duration_ms = _to_milliseconds(evt.duration)
                track.add(offset_ms * 10_000, (offset_ms + duration_ms) * 10_000, evt.text)

            speech_key = config.azure.get("speech_key", "")
            service_region = config.azure.get("speech_region", "")
            if not speech_key or not service_region:
                logger.error("azure speech key or region is not set")
                return None

            audio_config = speechsdk.audio.AudioOutputConfig(
                filename=voice_file, use_default_speaker=True
            )
            speech_config = speechsdk.SpeechConfig(
                subscription=speech_key, region=service_region
            )
            speech_config.speech_synthesis_voice_name = voice_name
            speech_config.set_property(
                property_id=speechsdk.PropertyId.SpeechServiceResponse_RequestWordBoundary,
                value="true",
            )
            speech_config.set_speech_synthesis_output_format(
                speechsdk.SpeechSynthesisOutputFormat.Audio48Khz192KBitRateMonoMp3
            )
            speech_synthesizer = speechsdk.SpeechSynthesizer(
                audio_config=audio_config, speech_config=speech_config
            )
            speech_synthesizer.synthesis_word_boundary.connect(
                speech_synthesizer_word_boundary_cb
            )

            result = speech_synthesizer.speak_text_async(text).get()
            if result.reason == speechsdk.ResultReason.SynthesizingAudioCompleted:
                logger.success(f"azure v2 speech synthesis completed: {voice_file}")
                return track
            if result.reason == speechsdk.ResultReason.Canceled:
                details = result.cancellation_details
                logger.error(f"azure v2 speech synthesis canceled: {details.reason}")
                if details.reason == speechsdk.CancellationReason.Error:
                    logger.error(f"azure v2 speech synthesis error: {details.error_details}")
        except Exception as e:
            logger.error(f"failed, error: {str(e)}")
    return None


def _format_text(text: str) -> str:
    """Strip bracket characters that break subtitle text matching."""
    for ch in "[](){}":
        text = text.replace(ch, " ")
    return text.strip()


def _ticks_to_timestamp(ticks: float) -> str:
    """Format 100-nanosecond ticks as an SRT timestamp, e.g. 1234567890 -> 00:02:03,456."""
    total_ms = int(ticks) // 10_000
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}"


def create_subtitle(track: SubtitleTrack, text: str, subtitle_file: str):
    """Rebuild an SRT file from TTS word timings.

    1. Split the original script into lines on punctuation.
    2. Accumulate spoken words until they match a script line.
    3. Write the aligned lines out as a new subtitle file.
    """
    text = _format_text(text)

    def formatter(idx: int, start_time: float, end_time: float, sub_text: str) -> str:
        return (
            f"{idx}\n{_ticks_to_timestamp(start_time)} --> "
            f"{_ticks_to_timestamp(end_time)}\n{sub_text}\n"
        )

    start_time = -1.0
    sub_items = []
    sub_index = 0

    script_lines = utils.split_string_by_punctuations(text)

    def match_line(_sub_line: str, _sub_index: int):
        if len(script_lines) <= _sub_index:
            return ""

        _line = script_lines[_sub_index]
        if _sub_line == _line:
            return _line.strip()

        _sub_line_ = re.sub(r"[^\w\s]", "", _sub_line)
        _line_ = re.sub(r"[^\w\s]", "", _line)
        if _sub_line_ == _line_:
            return _line_.strip()

        _sub_line_ = re.sub(r"\W+", "", _sub_line)
        _line_ = re.sub(r"\W+", "", _line)
        if _sub_line_ == _line_:
            return _line.strip()

        return ""

    sub_line = ""
    try:
        for _start_time, end_time, sub in track.items:
            if start_time < 0:
                start_time = _start_time

            sub = unescape(sub)
            sub_line += sub
            sub_text = match_line(sub_line, sub_index)
            if sub_text:
                sub_index += 1
                line = formatter(
                    idx=sub_index,
                    start_time=start_time,
                    end_time=end_time,
                    sub_text=sub_text,
                )
                sub_items.append(line)
                start_time = -1.0
                sub_line = ""

        if len(sub_items) == len(script_lines):
            with open(subtitle_file, "w", encoding="utf-8") as file:
                file.write("\n".join(sub_items) + "\n")
            try:
                from app.services import subtitle as subtitle_service

                def _srt_ts(ts):
                    # Parse "HH:MM:SS,mmm" for the log line only.
                    h, m, rest = ts.strip().split(":")
                    s, ms = rest.split(",")
                    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

                sbs = subtitle_service.file_to_subtitles(subtitle_file)
                # Each entry: (id, "start --> end", text); confirm the last cue
                # actually reaches the expected end time.
                duration = max(
                    _srt_ts(line.split("-->")[1])
                    for _, line, _ in sbs
                    if "-->" in line
                )
                logger.info(
                    f"completed, subtitle file created: {subtitle_file}, duration: {duration}"
                )
            except Exception as e:
                logger.error(f"failed, error: {str(e)}")
                os.remove(subtitle_file)
        else:
            logger.warning(
                f"failed, sub_items len: {len(sub_items)}, script_lines len: {len(script_lines)}"
            )
    except Exception as e:
        logger.error(f"failed, error: {str(e)}")


def get_audio_duration(track: SubtitleTrack) -> float:
    """Return the audio duration in seconds, derived from the last word offset."""
    return track.duration_seconds() if track else 0
