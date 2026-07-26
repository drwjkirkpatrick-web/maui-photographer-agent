"""Tests for social_analytics — comparison, trends, gaps, recommendations."""

import pytest
from datetime import datetime, date, timedelta

from maui_photo.core.config import Config
from maui_photo.core.types import (
    Photo, PhotoCategory, SocialPlatform, SocialPost, EngagementMetrics,
)
from maui_photo.modules.social_analytics import SocialAnalytics
from maui_photo.modules.social_media import SocialMediaManager


@pytest.fixture
def analytics():
    return SocialAnalytics(Config(mock_mode=True))


@pytest.fixture
def social_with_posts():
    """Create a social media manager with some test posts."""
    mgr = SocialMediaManager(Config(mock_mode=True, business_name="Test Co"))
    photo = Photo(
        id="ph-001", title="Ocean", category=PhotoCategory.OCEAN,
        tags=["ocean", "wave"], price=75, location="Kapalua",
    )
    # Create some posts
    mgr.post_to_platform(SocialPlatform.INSTAGRAM, photo, "Ocean caption #ocean", ["ocean", "maui"])
    mgr.post_to_platform(SocialPlatform.FACEBOOK, photo, "Ocean on FB", ["ocean"])
    return mgr


class TestComparePlatforms:
    def test_compare_without_data(self, analytics):
        result = analytics.compare_platforms(days=30)
        assert "platforms" in result
        # Without social manager, all platforms have 0 posts
        for pstats in result["platforms"].values():
            assert pstats["post_count"] == 0

    def test_compare_with_data(self, analytics, social_with_posts):
        analytics.set_social_manager(social_with_posts)
        result = analytics.compare_platforms(days=30)
        assert result["platforms"]["instagram"]["post_count"] >= 1
        assert result["platforms"]["facebook"]["post_count"] >= 1

    def test_comparison_summary(self, analytics):
        result = analytics.compare_platforms()
        assert "comparison_summary" in result
        assert isinstance(result["comparison_summary"], str)


class TestContentPillars:
    def test_analyze_pillars(self, analytics, social_with_posts):
        analytics.set_social_manager(social_with_posts)
        result = analytics.analyze_content_pillars(days=30)
        assert "pillars" in result
        assert "pillar_count" in result

    def test_infer_pillar(self, analytics):
        post = SocialPost(
            id="p1", platform=SocialPlatform.INSTAGRAM,
            caption="Great ocean shot", hashtags=["ocean", "wave"],
        )
        assert analytics._infer_pillar(post) == "ocean"

    def test_infer_pillar_sunset(self, analytics):
        post = SocialPost(
            id="p2", platform=SocialPlatform.INSTAGRAM,
            caption="Sunset tonight", hashtags=["sunset", "golden"],
        )
        assert analytics._infer_pillar(post) == "sunset"


class TestEngagementTrend:
    def test_trend_no_data(self, analytics):
        result = analytics.engagement_trend(days=30)
        assert result["trend"] == "stable"
        assert result["current_avg"] == 0

    def test_trend_with_data(self, analytics, social_with_posts):
        analytics.set_social_manager(social_with_posts)
        result = analytics.engagement_trend(days=30)
        assert "trend" in result
        assert "data_points" in result


class TestContentGapAnalysis:
    def test_gap_analysis(self, analytics):
        result = analytics.content_gap_analysis(days=30)
        assert "ideal_mix" in result
        assert "actual_mix" in result
        assert "gaps" in result
        assert "overrepresented" in result

    def test_ideal_mix_has_categories(self, analytics):
        result = analytics.content_gap_analysis()
        assert "ocean" in result["ideal_mix"]
        assert "sunset" in result["ideal_mix"]


class TestRecommendations:
    def test_generate_recommendations(self, analytics):
        recs = analytics.generate_recommendations(days=30)
        assert isinstance(recs, list)
        for r in recs:
            assert "type" in r
            assert "priority" in r
            assert "title" in r
            assert "detail" in r

    def test_recommendations_with_data(self, analytics, social_with_posts):
        analytics.set_social_manager(social_with_posts)
        recs = analytics.generate_recommendations(days=30)
        assert len(recs) > 0


class TestSnapshots:
    def test_record_snapshot(self, analytics):
        result = analytics.record_snapshot()
        assert "snapshot_date" in result
        assert "platforms" in result

    def test_snapshot_history(self, analytics):
        analytics.record_snapshot()
        history = analytics.get_snapshot_history()
        assert len(history) > 0
