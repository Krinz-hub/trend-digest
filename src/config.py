"""Configuration loader for the AI YouTube Trend Pipeline."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "channels.json"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"


@dataclass(frozen=True)
class ChannelConfig:
    handle: str
    category: str
    style_note: str


@dataclass(frozen=True)
class PipelineConfig:
    youtube_api_key: str
    gemini_api_key: str
    telegram_bot_token: str
    telegram_chat_id: str
    gemini_model: str
    lookback_days: int
    max_videos_per_channel: int
    top_candidates_for_gemini: int
    exclude_shorts: bool
    ideas_count: int
    channels: list[ChannelConfig]


def load_channels_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load channel and pipeline settings from JSON."""
    with config_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_pipeline_config(
    config_path: Path = DEFAULT_CONFIG_PATH,
    require_telegram: bool = True,
    lookback_days_override: int | None = None,
) -> PipelineConfig:
    """Load and validate environment variables and channel settings."""
    raw = load_channels_config(config_path)

    youtube_api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()
    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    missing: list[str] = []
    if not youtube_api_key:
        missing.append("YOUTUBE_API_KEY")
    if not gemini_api_key:
        missing.append("GEMINI_API_KEY")
    if require_telegram:
        if not telegram_bot_token:
            missing.append("TELEGRAM_BOT_TOKEN")
        if not telegram_chat_id:
            missing.append("TELEGRAM_CHAT_ID")

    if missing:
        raise ValueError(
            f"Missing required environment variable(s): {', '.join(missing)}. "
            "Set them in GitHub Secrets or a local .env file."
        )

    env_lookback = os.getenv("LOOKBACK_DAYS", "").strip()
    if lookback_days_override is not None:
        lookback_days = lookback_days_override
    elif env_lookback:
        lookback_days = int(env_lookback)
    else:
        lookback_days = int(raw.get("lookback_days", 14))

    channels = [
        ChannelConfig(
            handle=item["handle"],
            category=item.get("category", "AI/ML"),
            style_note=item.get("style_note", ""),
        )
        for item in raw.get("channels", [])
    ]

    return PipelineConfig(
        youtube_api_key=youtube_api_key,
        gemini_api_key=gemini_api_key,
        telegram_bot_token=telegram_bot_token,
        telegram_chat_id=telegram_chat_id,
        gemini_model=os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip()
        or DEFAULT_GEMINI_MODEL,
        lookback_days=lookback_days,
        max_videos_per_channel=int(raw.get("max_videos_per_channel", 5)),
        top_candidates_for_gemini=int(raw.get("top_candidates_for_gemini", 12)),
        exclude_shorts=bool(raw.get("exclude_shorts", True)),
        ideas_count=int(raw.get("ideas_count", 3)),
        channels=channels,
    )
