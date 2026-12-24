"""Command-line video generation, without opening the WebUI.

Examples:
    python cli.py --video-subject "人工智能如何改變日常生活"
    python cli.py --video-subject "money" --aspect 16:9 --count 2 --stop-at script
    python cli.py --video-script-file script.txt --source pixabay
"""

import argparse
import json
import sys
from uuid import uuid4

from app.config import config  # noqa: F401  (initializes logging)
from app.models.schema import MaterialInfo, VideoAspect, VideoParams
from app.services import task as tm


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--video-subject", default="", help="topic the LLM writes the script about")
    p.add_argument("--video-script", default="", help="skip the LLM and use this narration script")
    p.add_argument("--video-script-file", default="", help="read the narration script from a file")
    p.add_argument("--terms", default="", help="comma-separated English search terms (skip the LLM)")
    p.add_argument("--language", default="", help="script language, e.g. zh-TW / en-US (auto detect when empty)")
    p.add_argument("--paragraph-number", type=int, default=1)
    p.add_argument("--aspect", choices=["9:16", "16:9", "1:1"], default="9:16")
    p.add_argument("--concat-mode", choices=["random", "sequential"], default="random")
    p.add_argument("--clip-duration", type=int, default=5)
    p.add_argument("--count", type=int, default=1, help="number of videos to generate")
    p.add_argument("--source", choices=["pexels", "pixabay", "local"], default="pexels")
    p.add_argument("--material", action="append", default=[], help="local material file (repeatable), implies --source local")
    p.add_argument("--voice", default="zh-TW-HsiaoChenNeural-Female")
    p.add_argument("--voice-rate", type=float, default=1.0)
    p.add_argument("--voice-volume", type=float, default=1.0)
    p.add_argument("--bgm", choices=["none", "random"], default="random")
    p.add_argument("--bgm-volume", type=float, default=0.2)
    p.add_argument("--no-subtitle", action="store_true")
    p.add_argument("--font-size", type=int, default=60)
    p.add_argument("--threads", type=int, default=2)
    p.add_argument(
        "--stop-at",
        choices=["script", "terms", "audio", "subtitle", "materials", "video"],
        default="video",
        help="stop the pipeline after this stage",
    )
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    script = args.video_script
    if args.video_script_file:
        with open(args.video_script_file, "r", encoding="utf-8") as f:
            script = f.read().strip()

    materials = [MaterialInfo(provider="local", url=u) for u in args.material] or None
    source = "local" if args.material else args.source

    params = VideoParams(
        video_subject=args.video_subject,
        video_script=script,
        video_terms=args.terms or None,
        video_aspect=VideoAspect(args.aspect),
        video_concat_mode=args.concat_mode,
        video_clip_duration=args.clip_duration,
        video_count=args.count,
        video_source=source,
        video_materials=materials,
        video_language=args.language,
        voice_name=args.voice,
        voice_rate=args.voice_rate,
        voice_volume=args.voice_volume,
        bgm_type="" if args.bgm == "none" else args.bgm,
        bgm_volume=args.bgm_volume,
        subtitle_enabled=not args.no_subtitle,
        font_size=args.font_size,
        n_threads=args.threads,
        paragraph_number=args.paragraph_number,
    )

    result = tm.start(task_id=str(uuid4()), params=params, stop_at=args.stop_at)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result else 1


if __name__ == "__main__":
    sys.exit(main())
