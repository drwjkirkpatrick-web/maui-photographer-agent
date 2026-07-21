"""Tests for social media manager — posting, cross-posting, formatting, tracking."""

import pytest
from datetime import datetime, date

from maui_photo.core.config import Config
from maui_photo.core.types import (
    Photo, PhotoCategory, LicenseType, SocialPlatform, SocialPost,
    EngagementMetrics,
)
from maui_photo.modules.social_media import SocialMediaManager


@pytest.fixture
def mgr():
    return SocialMediaManager(Config(mock_mode=True, business_name="Test Co", website_url="https://test.com"))

@pytest.fixture
def sample_photo():
    return Photo(
        id="ph-001", title="Test Sunset",
        category=PhotoCategory.SUNSET, file_path="/photos/sunset.jpg",
        tags=["sunset", "maui"], price=45.0,
        date_taken=date(2026, 7, 15), location="Kapalua, Maui",
    )

@pytest.fixture
def long_caption():
    return "A" * 500  # 500 chars — exceeds Twitter's 280 limit


class TestPostToPlatform:
    def test_post_to_instagram(self, mgr, sample_photo):
        post = mgr.post_to_platform(
            SocialPlatform.INSTAGRAM, sample_photo,
            "Beautiful Maui sunset!", ["#maui", "#sunset"],
        )
        assert post.platform == SocialPlatform.INSTAGRAM
        assert post.photo_id == "ph-001"
        assert post.url  # non-empty
        assert post.is_posted  # has posted_time

    def test_post_saved_to_db(self, mgr, sample_photo):
        post = mgr.post_to_platform(
            SocialPlatform.FACEBOOK, sample_photo,
            "Caption here", ["#test"],
        )
        retrieved = mgr.get_post(post.id)
        assert retrieved is not None
        assert retrieved.platform == SocialPlatform.FACEBOOK
        assert retrieved.caption == "Caption here"

    def test_post_to_unavailable_platform_raises(self, sample_photo):
        """In real mode without credentials, no adapters are available."""
        mgr = SocialMediaManager(Config(mock_mode=False))
        # No adapters in non-mock mode without credentials
        with pytest.raises(ValueError):
            mgr.post_to_platform(SocialPlatform.INSTAGRAM, sample_photo, "cap", [])


class TestCrossPost:
    def test_cross_post_all_platforms(self, mgr, sample_photo):
        posts = mgr.cross_post(
            sample_photo, "Maui sunset!", ["#maui", "#sunset", "#goldenhour"],
        )
        # In mock mode, all 4 platforms have adapters
        assert len(posts) == 4
        platforms = [p.platform for p in posts]
        assert SocialPlatform.INSTAGRAM in platforms
        assert SocialPlatform.FACEBOOK in platforms
        assert SocialPlatform.PINTEREST in platforms
        assert SocialPlatform.TWITTER in platforms

    def test_cross_post_specific_platforms(self, mgr, sample_photo):
        posts = mgr.cross_post(
            sample_photo, "Caption", ["#tag"],
            platforms=[SocialPlatform.INSTAGRAM, SocialPlatform.PINTEREST],
        )
        assert len(posts) == 2

    def test_cross_post_formats_caption(self, mgr, sample_photo, long_caption):
        """Twitter caption should be truncated to 280 chars."""
        posts = mgr.cross_post(
            sample_photo, long_caption, ["#tag"],
            platforms=[SocialPlatform.TWITTER, SocialPlatform.INSTAGRAM],
        )
        twitter_post = next(p for p in posts if p.platform == SocialPlatform.TWITTER)
        assert len(twitter_post.caption) <= 280

    def test_cross_post_formats_hashtags(self, mgr, sample_photo):
        """Twitter should get fewer hashtags than Instagram."""
        many_tags = [f"#tag{i}" for i in range(20)]
        posts = mgr.cross_post(
            sample_photo, "Caption", many_tags,
            platforms=[SocialPlatform.TWITTER, SocialPlatform.INSTAGRAM],
        )
        twitter_post = next(p for p in posts if p.platform == SocialPlatform.TWITTER)
        ig_post = next(p for p in posts if p.platform == SocialPlatform.INSTAGRAM)
        assert len(twitter_post.hashtags) <= 2
        assert len(ig_post.hashtags) <= 10


class TestFormatting:
    def test_format_caption_truncation(self, mgr, long_caption):
        formatted = mgr.format_caption_for_platform(long_caption, SocialPlatform.TWITTER)
        assert len(formatted) <= 280
        assert formatted.endswith("...")

    def test_format_caption_no_truncation_needed(self, mgr):
        formatted = mgr.format_caption_for_platform("Short caption", SocialPlatform.INSTAGRAM)
        assert formatted == "Short caption"

    def test_format_hashtags_twitter_limit(self, mgr):
        tags = [f"#tag{i}" for i in range(10)]
        formatted = mgr.format_hashtags_for_platform(tags, SocialPlatform.TWITTER)
        assert len(formatted) <= 2

    def test_format_hashtags_instagram_optimal(self, mgr):
        tags = [f"#tag{i}" for i in range(20)]
        formatted = mgr.format_hashtags_for_platform(tags, SocialPlatform.INSTAGRAM)
        assert len(formatted) <= 10


class TestEngagementTracking:
    def test_pull_all_engagement(self, mgr, sample_photo):
        # Post first so we have posts in the DB
        mgr.post_to_platform(SocialPlatform.INSTAGRAM, sample_photo, "cap", ["#tag"])
        engagement = mgr.pull_all_engagement(days=7)
        assert len(engagement) > 0
        # Should have EngagementMetrics objects
        for metrics in engagement.values():
            assert isinstance(metrics, EngagementMetrics)
            assert metrics.reach > 0

    def test_get_cross_platform_metrics(self, mgr):
        metrics = mgr.get_cross_platform_metrics()
        assert "instagram" in metrics
        assert "facebook" in metrics
        assert metrics["instagram"]["followers"] > 0


class TestPlatformSelection:
    def test_best_platform_for_ocean(self, mgr):
        photo = Photo(id="p1", category=PhotoCategory.OCEAN)
        assert mgr.best_platform_for_photo(photo) == SocialPlatform.INSTAGRAM

    def test_best_platform_for_beach(self, mgr):
        photo = Photo(id="p1", category=PhotoCategory.BEACH)
        assert mgr.best_platform_for_photo(photo) == SocialPlatform.PINTEREST

    def test_best_platform_for_landscape(self, mgr):
        photo = Photo(id="p1", category=PhotoCategory.LANDSCAPE)
        assert mgr.best_platform_for_photo(photo) == SocialPlatform.FACEBOOK


class TestListPosts:
    def test_list_all_posts(self, mgr, sample_photo):
        mgr.post_to_platform(SocialPlatform.INSTAGRAM, sample_photo, "cap1", ["#t"])
        mgr.post_to_platform(SocialPlatform.FACEBOOK, sample_photo, "cap2", ["#t"])
        posts = mgr.list_posts()
        assert len(posts) == 2

    def test_list_posts_filtered_by_platform(self, mgr, sample_photo):
        mgr.post_to_platform(SocialPlatform.INSTAGRAM, sample_photo, "cap1", ["#t"])
        mgr.post_to_platform(SocialPlatform.FACEBOOK, sample_photo, "cap2", ["#t"])
        ig_posts = mgr.list_posts(platform=SocialPlatform.INSTAGRAM)
        assert len(ig_posts) == 1
        assert ig_posts[0].platform == SocialPlatform.INSTAGRAM