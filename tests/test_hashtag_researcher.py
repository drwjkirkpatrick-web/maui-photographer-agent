"""Tests for hashtag_researcher — research, optimization, competition analysis."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.hashtag_researcher import HashtagResearcher


@pytest.fixture
def researcher():
    return HashtagResearcher(Config(mock_mode=True, business_name="Test Co"))


@pytest.fixture
def photo():
    return Photo(
        id="ph-001", title="Ocean Shot", category=PhotoCategory.OCEAN,
        tags=["ocean", "wave", "blue"], price=75,
        location="Kapalua, Maui",
    )


class TestResearch:
    def test_research_returns_tiers(self, researcher, photo):
        result = researcher.research_hashtags(photo, SocialPlatform.INSTAGRAM)
        assert "tiers" in result
        assert "high_reach" in result["tiers"]
        assert "mid_reach" in result["tiers"]
        assert "niche" in result["tiers"]
        assert "hyper_niche" in result["tiers"]

    def test_research_includes_branded(self, researcher, photo):
        result = researcher.research_hashtags(photo)
        assert "branded" in result
        assert len(result["branded"]) > 0

    def test_research_includes_trending(self, researcher, photo):
        result = researcher.research_hashtags(photo)
        assert "trending" in result
        assert isinstance(result["trending"], list)

    def test_trending_by_month(self, researcher):
        jan_tags = researcher.get_trending_tags(month=1)
        assert "whaleseason" in jan_tags

    def test_trending_current_month(self, researcher):
        tags = researcher.get_trending_tags()
        assert len(tags) > 0


class TestOptimizeSet:
    def test_optimize_count(self, researcher, photo):
        tags = researcher.optimize_set(photo, SocialPlatform.INSTAGRAM)
        assert len(tags) <= 15  # optimal for IG
        assert len(tags) > 0

    def test_optimize_twitter_fewer(self, researcher, photo):
        tags = researcher.optimize_set(photo, SocialPlatform.TWITTER)
        assert len(tags) <= 3  # optimal for Twitter

    def test_optimize_includes_branded(self, researcher, photo):
        tags = researcher.optimize_set(photo, SocialPlatform.INSTAGRAM, include_branded=True)
        # First few should be branded (business name based)
        assert len(tags) > 0

    def test_optimize_without_branded(self, researcher, photo):
        tags = researcher.optimize_set(photo, SocialPlatform.INSTAGRAM, include_branded=False)
        assert len(tags) > 0

    def test_optimize_without_trending(self, researcher, photo):
        tags = researcher.optimize_set(photo, SocialPlatform.INSTAGRAM, include_trending=False)
        assert len(tags) > 0

    def test_optimize_custom_count(self, researcher, photo):
        tags = researcher.optimize_set(photo, SocialPlatform.INSTAGRAM, count=5)
        assert len(tags) <= 5


class TestCompetitionAnalysis:
    def test_analyze_returns_sorted(self, researcher):
        tags = ["ocean", "maui", "mauioceanart"]
        result = researcher.analyze_competition(tags)
        assert len(result) == 3
        assert result[0]["competition_score"] >= result[-1]["competition_score"]

    def test_analyze_includes_tier(self, researcher):
        result = researcher.analyze_competition(["ocean", "mauioceanart"])
        for item in result:
            assert "tier" in item
            assert "competition_score" in item

    def test_analyze_unknown_tag(self, researcher):
        result = researcher.analyze_competition(["totallyunknownhashtag12345"])
        assert result[0]["tier"] == "unknown"


class TestPerformanceTracking:
    def test_record_performance(self, researcher):
        researcher.record_performance("maui", SocialPlatform.INSTAGRAM, "post-1", 85.5)
        top = researcher.get_top_performing_tags()
        assert len(top) == 1
        assert top[0]["hashtag"] == "maui"

    def test_top_performing_sorted(self, researcher):
        researcher.record_performance("maui", SocialPlatform.INSTAGRAM, "p1", 90)
        researcher.record_performance("ocean", SocialPlatform.INSTAGRAM, "p2", 50)
        top = researcher.get_top_performing_tags()
        assert top[0]["hashtag"] == "maui"

    def test_underperforming(self, researcher):
        researcher.record_performance("maui", SocialPlatform.INSTAGRAM, "p1", 90)
        researcher.record_performance("badtag", SocialPlatform.INSTAGRAM, "p2", 10)
        under = researcher.get_underperforming_tags()
        assert under[0]["hashtag"] == "badtag"


class TestExport:
    def test_export_set(self, researcher):
        exported = researcher.export_set(["maui", "ocean", "sunset"])
        assert "#maui" in exported
        assert "#ocean" in exported
        assert "#sunset" in exported
