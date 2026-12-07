"""Quota-efficient YouTube Data API v3 fetcher for AI/ML trend discovery.

Quota cost per run (15 channels, 5 recent videos each, top 12 comments):
  - channels.list (forHandle):      1 unit x 15 = 15 units
  - playlistItems.list (uploads):   1 unit x 15 = 15 units
  - videos.list (batched by 50):    1 unit x  2 =  2 units
  - commentThreads.list (top 12):   1 unit x 12 = 12 units
  Total: ~44 units / run (Free daily quota is 10,000 units/day).
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

try:
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
except ImportError:  # Allows offline unit tests with mocked services
    build = None

    class HttpError(Exception):  # type: ignore[no-redef]
        pass


from src.config import ChannelConfig

logger = logging.getLogger(__name__)

_ISO_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)


@dataclass
class VideoCandidate:
    video_id: str
    title: str
    url: str
    channel_title: str
    channel_handle: str
    channel_category: str
    channel_subscribers: int
    published_at: str
    age_days: float
    duration_seconds: int
    view_count: int
    like_count: int
    comment_count: int
    description_snippet: str
    views_per_day: float = 0.0
    outlier_ratio: float = 0.0
    engagement_rate: float = 0.0
    trend_score: float = 0.0
    top_comments: list[str] = field(default_factory=list)


def parse_iso8601_duration(duration: str) -> int:
    """Convert YouTube ISO-8601 duration (e.g., PT12M34S) to total seconds."""
    if not duration:
        return 0
    match = _ISO_DURATION_RE.match(duration)
    if not match:
        return 0
    days = int(match.group("days") or 0)
    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    seconds = int(match.group("seconds") or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def compute_trend_metrics(
    view_count: int,
    like_count: int,
    comment_count: int,
    channel_subscribers: int,
    age_days: float,
) -> tuple[float, float, float, float]:
    """Compute velocity, outlier ratio, engagement rate, and composite trend score."""
    effective_age = max(age_days, 0.5)
    views_per_day = view_count / effective_age
    outlier_ratio = view_count / max(channel_subscribers, 1_000)
    engagement_rate = (like_count + comment_count * 3) / max(view_count, 1)

    # Composite score rewards strong view velocity, overperforming the channel's
    # subscriber base (viral outliers), and active audience engagement.
    velocity_component = math.log10(max(views_per_day, 1.0)) * 25.0
    outlier_component = min(outlier_ratio, 5.0) * 20.0
    engagement_component = min(engagement_rate * 100.0, 15.0) * 2.0
    trend_score = round(velocity_component + outlier_component + engagement_component, 2)

    return (
        round(views_per_day, 1),
        round(outlier_ratio, 3),
        round(engagement_rate, 4),
        trend_score,
    )


class YouTubeTrendFetcher:
    """Fetches recent high-performing videos and audience comments via YouTube Data API v3."""

    def __init__(self, api_key: str, service: Any | None = None) -> None:
        if service is not None:
            self.service = service
        else:
            if build is None:
                raise ImportError(
                    "google-api-python-client is required. Run: pip install -r requirements.txt"
                )
            self.service = build("youtube", "v3", developerKey=api_key)

    def _resolve_channel(self, handle: str) -> dict[str, Any] | None:
        """Resolve a @handle to its uploads playlist ID, title, and subscriber count."""
        clean_handle = handle if handle.startswith("@") else f"@{handle}"
        try:
            response = (
                self.service.channels()
                .list(part="snippet,contentDetails,statistics", forHandle=clean_handle)
                .execute()
            )
        except HttpError as exc:
            logger.warning("Failed to resolve channel %s: %s", clean_handle, exc)
            return None

        items = response.get("items", [])
        if not items:
            logger.warning("Channel handle not found: %s", clean_handle)
            return None

        item = items[0]
        uploads_playlist = (
            item.get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads")
        )
        if not uploads_playlist:
            return None

        return {
            "channel_title": item.get("snippet", {}).get("title", clean_handle),
            "uploads_playlist_id": uploads_playlist,
            "subscribers": int(item.get("statistics", {}).get("subscriberCount", 0) or 0),
        }

    def _get_recent_video_ids(self, playlist_id: str, max_results: int) -> list[str]:
        """Fetch recent video IDs from a channel's uploads playlist."""
        try:
            response = (
                self.service.playlistItems()
                .list(part="contentDetails", playlistId=playlist_id, maxResults=max_results)
                .execute()
            )
        except HttpError as exc:
            logger.warning("Failed to fetch playlist %s: %s", playlist_id, exc)
            return []

        return [
            item["contentDetails"]["videoId"]
            for item in response.get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        ]

    def _fetch_video_details(self, video_ids: list[str]) -> list[dict[str, Any]]:
        """Batch-fetch full video metadata, duration, and stats (up to 50 IDs/call)."""
        details: list[dict[str, Any]] = []
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i : i + 50]
            try:
                response = (
                    self.service.videos()
                    .list(part="snippet,statistics,contentDetails", id=",".join(batch))
                    .execute()
                )
                details.extend(response.get("items", []))
            except HttpError as exc:
                logger.warning("Failed to fetch video batch: %s", exc)
        return details

    def _fetch_top_comments(self, video_id: str, max_comments: int = 8) -> list[str]:
        """Fetch top relevant audience comments to uncover what viewers find interesting."""
        try:
            response = (
                self.service.commentThreads()
                .list(
                    part="snippet",
                    videoId=video_id,
                    order="relevance",
                    maxResults=max_comments,
                    textFormat="plainText",
                )
                .execute()
            )
        except HttpError as exc:
            status = getattr(getattr(exc, "resp", None), "status", "error")
            logger.info("Skipping comments for %s (%s)", video_id, status)
            return []

        comments: list[str] = []
        for item in response.get("items", []):
            top_comment = (
                item.get("snippet", {})
                .get("topLevelComment", {})
                .get("snippet", {})
                .get("textDisplay", "")
                .strip()
            )
            if top_comment:
                comments.append(top_comment[:280].replace("\n", " "))
        return comments

    def fetch_trending_candidates(
        self,
        channels: list[ChannelConfig],
        lookback_days: int = 14,
        max_videos_per_channel: int = 5,
        exclude_shorts: bool = True,
        top_n: int = 12,
        now_utc: datetime | None = None,
        exclude_video_ids: set[str] | None = None,
    ) -> list[VideoCandidate]:
        """Collect, filter, score, and enrich top trending AI/ML videos."""
        now = now_utc or datetime.now(timezone.utc)
        cutoff = now - timedelta(days=lookback_days)

        video_to_channel: dict[str, tuple[ChannelConfig, dict[str, Any]]] = {}
        all_video_ids: list[str] = []

        for ch in channels:
            info = self._resolve_channel(ch.handle)
            if not info:
                continue
            video_ids = self._get_recent_video_ids(
                info["uploads_playlist_id"], max_results=max_videos_per_channel
            )
            for vid in video_ids:
                if vid not in video_to_channel:
                    video_to_channel[vid] = (ch, info)
                    all_video_ids.append(vid)

        if not all_video_ids:
            logger.warning("No recent videos found across configured channels.")
            return []

        raw_videos = self._fetch_video_details(all_video_ids)
        candidates: list[VideoCandidate] = []

        for item in raw_videos:
            vid = item.get("id", "")
            if vid not in video_to_channel:
                continue
            ch_cfg, ch_info = video_to_channel[vid]
            snippet = item.get("snippet", {})
            stats = item.get("statistics", {})
            content = item.get("contentDetails", {})

            published_str = snippet.get("publishedAt", "")
            try:
                published_dt = datetime.fromisoformat(published_str.replace("Z", "+00:00"))
            except ValueError:
                continue

            if published_dt < cutoff:
                continue

            duration_sec = parse_iso8601_duration(content.get("duration", ""))
            if exclude_shorts and 0 < duration_sec <= 65:
                continue

            view_count = int(stats.get("viewCount", 0) or 0)
            like_count = int(stats.get("likeCount", 0) or 0)
            comment_count = int(stats.get("commentCount", 0) or 0)
            age_days = max((now - published_dt).total_seconds() / 86400.0, 0.1)

            views_per_day, outlier_ratio, engagement_rate, trend_score = (
                compute_trend_metrics(
                    view_count=view_count,
                    like_count=like_count,
                    comment_count=comment_count,
                    channel_subscribers=ch_info["subscribers"],
                    age_days=age_days,
                )
            )

            description = (snippet.get("description", "") or "").strip()
            description_snippet = " ".join(description.split())[:400]

            candidates.append(
                VideoCandidate(
                    video_id=vid,
                    title=snippet.get("title", "Untitled"),
                    url=f"https://www.youtube.com/watch?v={vid}",
                    channel_title=ch_info["channel_title"],
                    channel_handle=ch_cfg.handle,
                    channel_category=ch_cfg.category,
                    channel_subscribers=ch_info["subscribers"],
                    published_at=published_str,
                    age_days=round(age_days, 1),
                    duration_seconds=duration_sec,
                    view_count=view_count,
                    like_count=like_count,
                    comment_count=comment_count,
                    description_snippet=description_snippet,
                    views_per_day=views_per_day,
                    outlier_ratio=outlier_ratio,
                    engagement_rate=engagement_rate,
                    trend_score=trend_score,
                )
            )

        candidates.sort(key=lambda c: c.trend_score, reverse=True)
        if exclude_video_ids:
            unseen = [c for c in candidates if c.video_id not in exclude_video_ids]
            if len(unseen) >= 3:
                top_candidates = unseen[:top_n]
            else:
                seen = [c for c in candidates if c.video_id in exclude_video_ids]
                top_candidates = (unseen + seen)[:top_n]
        else:
            top_candidates = candidates[:top_n]

        # Enrich only the top candidates with real viewer comments (1 quota unit each)
        for candidate in top_candidates:
            candidate.top_comments = self._fetch_top_comments(candidate.video_id)

        return top_candidates
