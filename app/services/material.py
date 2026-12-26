import os
import random
from concurrent.futures import ThreadPoolExecutor
from typing import List
from urllib.parse import urlencode

import requests
from loguru import logger
from app.config import config
from app.models.schema import MaterialInfo, VideoAspect, VideoConcatMode
from app.utils import utils

UA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36"
}

_key_rotation = 0


def get_api_key(cfg_key: str):
    """Return one API key from the configured list, rotating across calls.

    Never log the returned value: it is a live credential.
    """
    api_keys = config.app.get(cfg_key)
    if not api_keys:
        # Only name the missing key; do not dump the whole config, which
        # would leak every other API key into the logs.
        raise ValueError(
            f"\n\n##### {cfg_key} is not set #####\n\nPlease set it in the config.toml file: {config.config_file}\n"
        )

    if isinstance(api_keys, str):
        return api_keys

    global _key_rotation
    _key_rotation += 1
    return api_keys[_key_rotation % len(api_keys)]


def search_videos_pexels(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> List[MaterialInfo]:
    aspect = VideoAspect(video_aspect)
    video_width, video_height = aspect.to_resolution()
    api_key = get_api_key("pexels_api_keys")
    headers = {"Authorization": api_key, **UA_HEADERS}
    params = {"query": search_term, "per_page": 20, "orientation": aspect.name}
    query_url = f"https://api.pexels.com/videos/search?{urlencode(params)}"
    logger.info(f"searching videos: {query_url}")

    try:
        r = requests.get(query_url, headers=headers, proxies=config.proxy, timeout=(30, 60))
        response = r.json()
        if "videos" not in response:
            logger.error(f"search videos failed: {response}")
            return []

        video_items = []
        for v in response["videos"]:
            # Keep only videos long enough and exactly at the target resolution.
            if v["duration"] < minimum_duration:
                continue
            for video in v["video_files"]:
                if int(video["width"]) == video_width and int(video["height"]) == video_height:
                    video_items.append(
                        MaterialInfo(provider="pexels", url=video["link"], duration=v["duration"])
                    )
                    break
        return video_items
    except Exception as e:
        logger.error(f"search videos failed: {str(e)}")
    return []


def search_videos_pixabay(
    search_term: str,
    minimum_duration: int,
    video_aspect: VideoAspect = VideoAspect.portrait,
) -> List[MaterialInfo]:
    aspect = VideoAspect(video_aspect)
    video_width, _ = aspect.to_resolution()
    api_key = get_api_key("pixabay_api_keys")
    params = {
        "q": search_term,
        "video_type": "all",  # Accepted values: "all", "film", "animation"
        "per_page": 50,
    }
    # The API key travels in a header-like query param; keep it out of logs.
    query_url = f"https://pixabay.com/api/videos/?{urlencode(params)}"
    logger.info(f"searching videos: {query_url}")

    try:
        r = requests.get(
            query_url, params={"key": api_key}, proxies=config.proxy, timeout=(30, 60)
        )
        response = r.json()
        if "hits" not in response:
            logger.error(f"search videos failed: {response}")
            return []

        video_items = []
        for v in response["hits"]:
            if v["duration"] < minimum_duration:
                continue
            for quality in v["videos"].values():
                if int(quality["width"]) >= video_width:
                    video_items.append(
                        MaterialInfo(provider="pixabay", url=quality["url"], duration=v["duration"])
                    )
                    break
        return video_items
    except Exception as e:
        logger.error(f"search videos failed: {str(e)}")
    return []


def _is_decodable_video(path: str) -> bool:
    """True when ffprobe reports a real video stream with frames."""
    try:
        duration, fps = utils.get_video_media_info(path)[2:4]
        return duration > 0 and fps > 0
    except Exception:
        return False


def save_video(video_url: str, save_dir: str = "") -> str:
    if not save_dir:
        save_dir = utils.storage_dir("cache_videos")
    os.makedirs(save_dir, exist_ok=True)

    url_without_query = video_url.split("?")[0]
    video_path = f"{save_dir}/vid-{utils.md5(url_without_query)}.mp4"

    # Reuse cached downloads — but only files that actually decode. A cache
    # entry truncated by a killed process used to be trusted by size alone,
    # so one torn download poisoned that URL's cache forever and fed garbage
    # to the downstream ffprobe/concat stages.
    if os.path.exists(video_path) and os.path.getsize(video_path) > 0:
        if _is_decodable_video(video_path):
            logger.info(f"video already exists: {video_path}")
            return video_path
        logger.warning(f"cached file is not a valid video, re-downloading: {video_path}")
        try:
            os.remove(video_path)
        except Exception:
            pass

    # Download to a .part file and publish with an atomic rename only after
    # the probe passes, so a new torn write can never leave a size>0 junk
    # entry under the final cache name.
    part_path = f"{video_path}.part"
    try:
        with open(part_path, "wb") as f:
            f.write(
                requests.get(
                    video_url, headers=UA_HEADERS, proxies=config.proxy, timeout=(60, 240)
                ).content
            )
        # Only accept files that actually decode as video.
        if _is_decodable_video(part_path):
            os.replace(part_path, video_path)
            return video_path
        logger.warning(f"downloaded file is not a valid video: {video_path}")
    except Exception as e:
        logger.warning(f"invalid video file: {video_path} => {str(e)}")

    try:
        os.remove(part_path)
    except Exception:
        pass
    return ""


def download_videos(
    task_id: str,
    search_terms: List[str],
    source: str = "pexels",
    video_aspect: VideoAspect = VideoAspect.portrait,
    video_contact_mode: VideoConcatMode = VideoConcatMode.random,
    audio_duration: float = 0.0,
    max_clip_duration: int = 5,
) -> List[str]:
    search_videos = search_videos_pixabay if source == "pixabay" else search_videos_pexels

    # Search every term concurrently: pure network I/O, the single biggest
    # wall-clock cost of material gathering.
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = pool.map(
            lambda term: search_videos(
                search_term=term,
                minimum_duration=max_clip_duration,
                video_aspect=video_aspect,
            ),
            search_terms,
        )

    valid_video_items = []
    valid_video_urls = set()
    found_duration = 0.0
    for video_items in results:
        for item in video_items:
            if item.url not in valid_video_urls:
                valid_video_urls.add(item.url)
                valid_video_items.append(item)
                found_duration += item.duration

    logger.info(
        f"found total videos: {len(valid_video_items)}, required duration: {audio_duration} seconds, "
        f"found duration: {found_duration} seconds"
    )

    material_directory = config.app.get("material_directory", "").strip()
    if material_directory == "task":
        material_directory = utils.task_dir(task_id)
    elif material_directory and not os.path.isdir(material_directory):
        material_directory = ""

    if video_contact_mode.value == VideoConcatMode.random.value:
        random.shuffle(valid_video_items)

    # Stop once the downloaded material covers the audio duration; download
    # up to 4 files at a time to cut wall time.
    needed = []
    total_duration = 0.0
    for item in valid_video_items:
        needed.append(item)
        total_duration += min(max_clip_duration, item.duration)
        if total_duration > audio_duration:
            break

    video_paths = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        saved = pool.map(
            lambda item: save_video(video_url=item.url, save_dir=material_directory),
            needed,
        )
    for path in saved:
        if path:
            logger.info(f"video saved: {path}")
            video_paths.append(path)

    logger.success(f"downloaded {len(video_paths)} videos")
    return video_paths
