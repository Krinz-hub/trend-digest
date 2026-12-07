"""Offline unit tests for the AI YouTube Trend Pipeline."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.config import ChannelConfig, load_channels_config
from src.gemini_analyzer import (
    GeminiTrendAnalyzer,
    ReferenceVideo,
    TrendDigest,
    VideoIdea,
    build_analysis_prompt,
)
from src.history import extract_video_id, load_history, save_history
from src.telegram_sender import format_digest_html, split_telegram_message
from src.youtube_fetcher import (
    VideoCandidate,
    compute_trend_metrics,
    parse_iso8601_duration,
)


class TestYouTubeHelpers(unittest.TestCase):
    def test_parse_iso8601_duration(self) -> None:
        self.assertEqual(parse_iso8601_duration("PT45S"), 45)
        self.assertEqual(parse_iso8601_duration("PT12M34S"), 754)
        self.assertEqual(parse_iso8601_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_iso8601_duration(""), 0)
        self.assertEqual(parse_iso8601_duration("INVALID"), 0)

    def test_compute_trend_metrics_rewards_outliers(self) -> None:
        _, outlier_high, _, score_high = compute_trend_metrics(
            view_count=400_000,
            like_count=25_000,
            comment_count=1_800,
            channel_subscribers=150_000,
            age_days=3.0,
        )
        _, outlier_low, _, score_low = compute_trend_metrics(
            view_count=12_000,
            like_count=400,
            comment_count=20,
            channel_subscribers=500_000,
            age_days=10.0,
        )
        self.assertGreater(outlier_high, outlier_low)
        self.assertGreater(score_high, score_low)


class TestConfig(unittest.TestCase):
    def test_channels_json_is_valid_and_includes_target_creators(self) -> None:
        raw = load_channels_config()
        handles = {c["handle"] for c in raw["channels"]}
        self.assertIn("@TinaHuang1", handles)
        self.assertIn("@commonLuke", handles)
        self.assertGreaterEqual(len(handles), 10)
        self.assertEqual(raw["ideas_count"], 3)


class TestGeminiAndTelegram(unittest.TestCase):
    def _sample_candidate(self) -> VideoCandidate:
        return VideoCandidate(
            video_id="abc123XYZ",
            title="I Built a Transformer From Scratch in Pure Python",
            url="https://www.youtube.com/watch?v=abc123XYZ",
            channel_title="commonLuke",
            channel_handle="@commonLuke",
            channel_category="Build From Scratch Storytelling",
            channel_subscribers=200_000,
            published_at=datetime.now(timezone.utc).isoformat(),
            age_days=2.0,
            duration_seconds=900,
            view_count=350_000,
            like_count=22_000,
            comment_count=1_400,
            description_snippet="Coding attention & backprop from zero without PyTorch.",
            views_per_day=175_000.0,
            outlier_ratio=1.75,
            engagement_rate=0.075,
            trend_score=181.1,
            top_comments=["Finally understood matrix shapes!", "Do diffusion next!"],
        )

    def test_prompt_contains_metrics_and_comments(self) -> None:
        prompt = build_analysis_prompt(
            [self._sample_candidate()],
            ideas_count=3,
            avoid_ideas=["Old Idea About Transformers"],
        )
        self.assertIn("I Built a Transformer From Scratch in Pure Python", prompt)
        self.assertIn("Finally understood matrix shapes!", prompt)
        self.assertIn("@TinaHuang1", prompt)
        self.assertIn("@commonLuke", prompt)
        self.assertIn("Old Idea About Transformers", prompt)

    def test_gemini_analyzer_parses_structured_output(self) -> None:
        expected = TrendDigest(
            digest_headline="From-scratch neural nets & agent builds are surging",
            ideas=[
                VideoIdea(
                    trending_idea="I Built a Tiny Reasoning LLM From Scratch (No PyTorch)",
                    description="Walk through coding a minimal transformer and training loop in NumPy with live failure moments.",
                    what_people_find_interesting="Viewers love seeing intimidating AI concepts demystified visually and raw debugging struggles.",
                    reference_videos=[
                        ReferenceVideo(
                            title="I Built a Transformer From Scratch in Pure Python",
                            channel="commonLuke",
                            url="https://www.youtube.com/watch?v=abc123XYZ",
                        )
                    ],
                )
            ],
        )
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.parsed = expected
        mock_client.models.generate_content.return_value = mock_response

        analyzer = GeminiTrendAnalyzer(api_key="fake", client=mock_client)
        result = analyzer.analyze_trends([self._sample_candidate()], ideas_count=1)
        self.assertEqual(result.digest_headline, expected.digest_headline)
        self.assertEqual(len(result.ideas), 1)

        html_msg = format_digest_html(result, lookback_days=14)
        self.assertIn("<b>1. Trending Idea:</b>", html_msg)
        self.assertIn("<b>Description:</b>", html_msg)
        self.assertIn("<b>Why People Find It Interesting:</b>", html_msg)
        self.assertIn("https://www.youtube.com/watch?v=abc123XYZ", html_msg)

    def test_gemini_analyzer_falls_back_on_503(self) -> None:
        expected = TrendDigest(
            digest_headline="Fallback worked",
            ideas=[
                VideoIdea(
                    trending_idea="Test Idea",
                    description="Test description.",
                    what_people_find_interesting="Test interest.",
                )
            ],
        )
        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.parsed = expected
        mock_client.models.generate_content.side_effect = [
            RuntimeError("503 UNAVAILABLE"),
            RuntimeError("503 UNAVAILABLE"),
            RuntimeError("503 UNAVAILABLE"),
            mock_response,
        ]

        analyzer = GeminiTrendAnalyzer(api_key="fake", model="gemini-3.8-flash", client=mock_client)
        with patch("src.gemini_analyzer.time.sleep"):
            result = analyzer.analyze_trends([self._sample_candidate()], ideas_count=1)

        self.assertEqual(result.digest_headline, "Fallback worked")
        called_models = [c.kwargs["model"] for c in mock_client.models.generate_content.call_args_list]
        self.assertEqual(
            called_models,
            ["gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"],
        )

    def test_history_deduplication_and_extract_id(self) -> None:
        self.assertEqual(
            extract_video_id("https://www.youtube.com/watch?v=abc123XYZ"),
            "abc123XYZ",
        )
        self.assertEqual(extract_video_id("https://youtu.be/xyz789"), "xyz789")
        with tempfile.TemporaryDirectory() as tmpdir:
            hist_path = Path(tmpdir) / "seen_history.json"
            self.assertEqual(load_history(hist_path), {"seen_video_ids": [], "recent_ideas": []})
            save_history(["v1", "v1", "v2"], ["Idea A", "Idea A"], hist_path)
            loaded = load_history(hist_path)
            self.assertEqual(loaded["seen_video_ids"], ["v1", "v2"])
            self.assertEqual(loaded["recent_ideas"], ["Idea A"])

    def test_split_telegram_message_respects_limit(self) -> None:
        long_text = "\n".join([f"Line {i}: " + ("x" * 100) for i in range(60)])
        chunks = split_telegram_message(long_text, max_len=1000)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk), 1000)


if __name__ == "__main__":
    unittest.main()
