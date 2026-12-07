"""Telegram Bot API formatter and sender for the YouTube Trend Digest."""

from __future__ import annotations

import html
from datetime import datetime, timezone

import requests

from src.gemini_analyzer import TrendDigest

TELEGRAM_MAX_LENGTH = 4096


def format_digest_html(digest: TrendDigest, lookback_days: int) -> str:
    """Format a TrendDigest into clean, mobile-friendly Telegram HTML."""
    date_label = datetime.now(timezone.utc).strftime("%b %d, %Y")
    lines: list[str] = [
        f"<b>AI/ML YouTube Trend Digest</b> ({date_label})",
        f"<i>{html.escape(digest.digest_headline)}</i>",
        f"<i>Window: last {lookback_days} days</i>",
        "",
    ]

    for idx, idea in enumerate(digest.ideas, start=1):
        lines.append(f"<b>{idx}. Trending Idea:</b> {html.escape(idea.trending_idea)}")
        lines.append(f"<b>Description:</b> {html.escape(idea.description)}")
        lines.append(
            f"<b>Why People Find It Interesting:</b> "
            f"{html.escape(idea.what_people_find_interesting)}"
        )

        if idea.reference_videos:
            refs = []
            for ref in idea.reference_videos:
                safe_url = html.escape(ref.url, quote=True)
                safe_title = html.escape(ref.title)
                safe_channel = html.escape(ref.channel)
                refs.append(f'<a href="{safe_url}">{safe_title}</a> ({safe_channel})')
            lines.append("<b>Inspired by:</b> " + " · ".join(refs))

        lines.append("")

    return "\n".join(lines).strip()


def split_telegram_message(text: str, max_len: int = TELEGRAM_MAX_LENGTH) -> list[str]:
    """Split a long message into chunks <= max_len on paragraph/line boundaries."""
    if len(text) <= max_len:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for line in text.split("\n"):
        line_len = len(line) + (1 if current else 0)
        if current and current_len + line_len > max_len:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += line_len

    if current:
        chunks.append("\n".join(current))

    return chunks


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    html_text: str,
    timeout: int = 20,
) -> list[dict]:
    """Send an HTML-formatted message to Telegram via the free Bot API."""
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    responses: list[dict] = []

    for chunk in split_telegram_message(html_text):
        resp = requests.post(
            url,
            json={
                "chat_id": chat_id,
                "text": chunk,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram API error: {payload}")
        responses.append(payload)

    return responses
