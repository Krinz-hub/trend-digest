"""Gemini API analyzer that turns trending YouTube AI/ML videos into actionable content ideas."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict
from typing import Any

from pydantic import BaseModel, Field

try:
    from google import genai
    from google.genai import types
except ImportError:  # Allows offline unit tests with mocked clients
    genai = None
    types = None

from src.youtube_fetcher import VideoCandidate

logger = logging.getLogger(__name__)

FALLBACK_GEMINI_MODELS = ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash")
RETRY_BACKOFF_SECONDS = (3, 8)


class ReferenceVideo(BaseModel):
    title: str = Field(description="Exact title of the reference YouTube video.")
    channel: str = Field(description="Channel name of the reference video.")
    url: str = Field(description="Direct YouTube URL of the reference video.")


class VideoIdea(BaseModel):
    trending_idea: str = Field(
        description=(
            "A sharp, high-CTR YouTube video concept and title angle inspired by "
            "the trending data, tailored to AI/ML, deep learning, or building ML from scratch."
        )
    )
    description: str = Field(
        description=(
            "A clear 2-3 sentence breakdown of what the video covers, the storytelling "
            "or build-from-scratch hook, and the practical value viewers walk away with."
        )
    )
    what_people_find_interesting: str = Field(
        description=(
            "Concrete explanation of why viewers are clicking, watching, and engaging "
            "with this topic—grounded in the view velocity, outlier performance, and viewer comments."
        )
    )
    reference_videos: list[ReferenceVideo] = Field(
        default_factory=list,
        description="1-2 source videos from the input data that validate this trend.",
    )


class TrendDigest(BaseModel):
    digest_headline: str = Field(
        description="Short, energetic headline summarizing this cycle's AI/ML YouTube trends."
    )
    ideas: list[VideoIdea] = Field(
        description="Top trending video ideas for the creator to film next."
    )


def build_analysis_prompt(
    candidates: list[VideoCandidate],
    ideas_count: int = 3,
    avoid_ideas: list[str] | None = None,
) -> str:
    """Build a structured prompt combining video metrics and viewer comments."""
    serialized = []
    for c in candidates:
        item = asdict(c)
        serialized.append(
            {
                "title": item["title"],
                "channel": item["channel_title"],
                "handle": item["channel_handle"],
                "category": item["channel_category"],
                "url": item["url"],
                "views": item["view_count"],
                "views_per_day": item["views_per_day"],
                "outlier_ratio_vs_subs": item["outlier_ratio"],
                "likes": item["like_count"],
                "comments_count": item["comment_count"],
                "age_days": item["age_days"],
                "description_snippet": item["description_snippet"],
                "top_viewer_comments": item["top_comments"][:6],
            }
        )

    videos_json = json.dumps(serialized, ensure_ascii=False, indent=2)

    avoid_section = ""
    if avoid_ideas:
        avoid_bullets = "\n".join(f"- {title}" for title in avoid_ideas[-20:])
        avoid_section = (
            "\n\nPreviously sent ideas (DO NOT repeat, rephrase, or pitch the same core angle):\n"
            f"{avoid_bullets}"
        )

    return f"""You are a YouTube content strategist specializing in AI, Machine Learning, Deep Learning, and "Building ML / Neural Networks From Scratch" videos.

Target creator style:
- Blends the accessible, high-value AI/ML trends and practical builds of @TinaHuang1 with the engaging, story-driven "I built X from scratch" curiosity and relatability of @commonLuke.
- Goal: High click-through rate (CTR), strong retention, and genuine technical depth that developers and AI learners love to share.

Below are the top currently trending videos fetched from curated AI/ML and coding-from-scratch YouTube channels, ranked by view velocity, outlier ratio, and engagement, along with real viewer comments:

{videos_json}

Task:
Synthesize these trending signals into exactly {ideas_count} distinct, original YouTube video ideas that the creator can make right now to capture current demand.

For each idea, provide these exact 3 core things (plus 1-2 reference videos from the data above):
1. trending_idea: A compelling, specific video idea + working title angle (not a copy of an existing video, but a fresh spin riding the same trending wave—e.g. a from-scratch build, experiment, or practical AI breakdown).
2. description: 2-3 crisp sentences describing what to build/explain in the video, the narrative hook, and the payoff for viewers.
3. what_people_find_interesting: 2-3 sentences explaining the exact psychological/technical curiosity driving views and comments in the source data (cite real viewer reactions or themes from the comments and performance metrics).

Rules:
- Ground every reference_video strictly in the URLs and titles provided above. Never invent URLs or metrics.
- Prioritize topics with high view velocity, strong outlier ratios, and enthusiastic viewer comments.
- Keep each field punchy and easy to scan on a phone in Telegram.{avoid_section}"""


class GeminiTrendAnalyzer:
    """Calls the free-tier Gemini API using the official google-genai SDK."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.8-flash",
        client: Any | None = None,
    ) -> None:
        self.model = model
        if client is not None:
            self.client = client
        else:
            if genai is None:
                raise ImportError(
                    "google-genai is required. Run: pip install -r requirements.txt"
                )
            self.client = genai.Client(api_key=api_key)

    def analyze_trends(
        self,
        candidates: list[VideoCandidate],
        ideas_count: int = 3,
        avoid_ideas: list[str] | None = None,
    ) -> TrendDigest:
        """Generate structured trending video ideas using Gemini."""
        if not candidates:
            raise ValueError("Cannot analyze trends: candidate video list is empty.")

        prompt = build_analysis_prompt(
            candidates,
            ideas_count=ideas_count,
            avoid_ideas=avoid_ideas,
        )

        config: Any
        if types is not None:
            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TrendDigest,
            )
        else:
            config = {
                "response_mime_type": "application/json",
                "response_schema": TrendDigest,
            }

        models_to_try = list(dict.fromkeys([self.model, *FALLBACK_GEMINI_MODELS]))
        response: Any = None
        last_exc: Exception | None = None

        max_attempts = len(RETRY_BACKOFF_SECONDS) + 1
        for idx, model_name in enumerate(models_to_try):
            for attempt in range(max_attempts):
                try:
                    response = self.client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=config,
                    )
                    break
                except Exception as exc:
                    last_exc = exc
                    msg = str(exc).upper()
                    is_transient = any(
                        token in msg
                        for token in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND")
                    )
                    if not is_transient:
                        raise
                    logger.warning(
                        "Gemini call failed for model %s (attempt %d/%d): %s",
                        model_name,
                        attempt + 1,
                        max_attempts,
                        exc,
                    )
                    if attempt < len(RETRY_BACKOFF_SECONDS):
                        time.sleep(RETRY_BACKOFF_SECONDS[attempt])
            if response is not None:
                if idx > 0:
                    logger.info("Succeeded with fallback Gemini model: %s", model_name)
                break

        if response is None:
            assert last_exc is not None
            raise last_exc

        parsed = getattr(response, "parsed", None)
        if isinstance(parsed, TrendDigest):
            return parsed

        text = getattr(response, "text", None)
        if not text:
            raise RuntimeError("Gemini API returned an empty response.")

        return TrendDigest.model_validate_json(text)
