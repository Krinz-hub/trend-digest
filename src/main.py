"""Main entrypoint for the AI YouTube Trend -> Gemini -> Telegram pipeline."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from src.config import DEFAULT_CONFIG_PATH, load_pipeline_config
from src.gemini_analyzer import GeminiTrendAnalyzer
from src.telegram_sender import format_digest_html, send_telegram_message
from src.youtube_fetcher import YouTubeTrendFetcher

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pipeline")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch trending AI/ML YouTube ideas, analyze with Gemini, and send to Telegram."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help="Path to channels.json config file.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Override lookback window in days (default: from config/channels.json).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run YouTube + Gemini and print the Telegram message without sending it.",
    )
    return parser.parse_args(argv)


def run_pipeline(
    config_path: Path = DEFAULT_CONFIG_PATH,
    lookback_days_override: int | None = None,
    dry_run: bool = False,
) -> str:
    """Execute the full trend discovery and delivery pipeline."""
    cfg = load_pipeline_config(
        config_path=config_path,
        require_telegram=not dry_run,
        lookback_days_override=lookback_days_override,
    )

    logger.info(
        "Fetching trending videos across %d channels (lookback=%d days)...",
        len(cfg.channels),
        cfg.lookback_days,
    )
    fetcher = YouTubeTrendFetcher(api_key=cfg.youtube_api_key)
    candidates = fetcher.fetch_trending_candidates(
        channels=cfg.channels,
        lookback_days=cfg.lookback_days,
        max_videos_per_channel=cfg.max_videos_per_channel,
        exclude_shorts=cfg.exclude_shorts,
        top_n=cfg.top_candidates_for_gemini,
    )

    if not candidates:
        raise RuntimeError(
            f"No videos found in the last {cfg.lookback_days} days. "
            "Try increasing --days or checking channel handles in config/channels.json."
        )

    logger.info(
        "Selected %d top trending videos. Top video: '%s' (%d views, score=%.1f)",
        len(candidates),
        candidates[0].title,
        candidates[0].view_count,
        candidates[0].trend_score,
    )

    logger.info("Analyzing trends with Gemini (%s)...", cfg.gemini_model)
    analyzer = GeminiTrendAnalyzer(api_key=cfg.gemini_api_key, model=cfg.gemini_model)
    digest = analyzer.analyze_trends(candidates=candidates, ideas_count=cfg.ideas_count)

    message_html = format_digest_html(digest, lookback_days=cfg.lookback_days)

    if dry_run:
        logger.info("Dry-run enabled; skipping Telegram delivery.")
        print("\n" + "=" * 60)
        print(message_html)
        print("=" * 60 + "\n")
    else:
        logger.info("Sending digest to Telegram...")
        send_telegram_message(
            bot_token=cfg.telegram_bot_token,
            chat_id=cfg.telegram_chat_id,
            html_text=message_html,
        )
        logger.info("Digest delivered to Telegram successfully.")

    return message_html


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        run_pipeline(
            config_path=args.config,
            lookback_days_override=args.days,
            dry_run=args.dry_run,
        )
        return 0
    except Exception as exc:
        logger.exception("Pipeline failed: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
