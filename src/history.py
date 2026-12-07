"""Persistent history for deduplicating videos and ideas across runs."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.config import PROJECT_ROOT

DEFAULT_HISTORY_PATH = PROJECT_ROOT / "seen_history.json"
MAX_SEEN_VIDEOS = 200
MAX_RECENT_IDEAS = 30


def load_history(history_path: Path = DEFAULT_HISTORY_PATH) -> dict[str, list[str]]:
    """Load seen video IDs and recent idea titles from JSON."""
    if not history_path.exists():
        return {"seen_video_ids": [], "recent_ideas": []}
    try:
        with history_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {"seen_video_ids": [], "recent_ideas": []}

    return {
        "seen_video_ids": [str(v) for v in data.get("seen_video_ids", []) if v],
        "recent_ideas": [str(i) for i in data.get("recent_ideas", []) if i],
    }


def save_history(
    seen_video_ids: list[str],
    recent_ideas: list[str],
    history_path: Path = DEFAULT_HISTORY_PATH,
) -> None:
    """Persist deduplicated, bounded history to JSON."""
    deduped_videos = list(dict.fromkeys(seen_video_ids))[-MAX_SEEN_VIDEOS:]
    deduped_ideas = list(dict.fromkeys(recent_ideas))[-MAX_RECENT_IDEAS:]
    payload = {
        "seen_video_ids": deduped_videos,
        "recent_ideas": deduped_ideas,
    }
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def extract_video_id(url: str) -> str:
    """Extract a YouTube video ID from a watch or youtu.be URL."""
    parsed = urlparse(url)
    if parsed.hostname in {"youtu.be", "www.youtu.be"}:
        return parsed.path.lstrip("/").split("/")[0]
    qs = parse_qs(parsed.query)
    if "v" in qs and qs["v"]:
        return qs["v"][0]
    return ""
