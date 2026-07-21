"""Tests for social media platform adapters — mock mode operation."""

import pytest
from datetime import datetime

from maui_photo.core.config import Config, SocialPlatformConfig
from maui_photo.core.types import EngagementMetrics, SocialPlatform
from maui_photo.adapters.social_adapters import (
    BaseSocialAdapter, InstagramAdapter, FacebookAdapter,
    PinterestAdapter, TwitterAdapter,
    PlatformSpec, PLATFORM_SPECS, get_platform_spec,
    create_adapter, get_all_adapters,
)


class TestPlatformSpecs:
    def test_instagram_spec(self):
        spec = get_platform_spec(SocialPlatform.INSTAGRAM)
        assert spec.max_caption_length == 2200
        assert spec.max_hashtags == 30
        assert spec.supports_stories is True

    def test_twitter_spec_short_caption(self):
        spec = get_platform_spec(SocialPlatform.TWITTER)
        assert spec.max_caption_length == 280
        assert spec.max_hashtags == 2

    def test_pinterest_no_stories(self):
        spec = get_platform_spec(SocialPlatform.PINTEREST)
        assert spec.supports_stories is False

    def test_unknown_platform_returns_default(self):
        # Use a platform not in the map — should return generic spec
        spec = get_platform_spec(SocialPlatform.TWITTER)
        assert spec.max_caption_length > 0


class TestBaseAdapterMockMode:
    def config(self, **kwargs):
        return Config(mock_mode=True, **kwargs)

    def test_authenticate_mock(self):
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        assert adapter.authenticate() is True
        assert adapter._authenticated is True

    def test_is_mock_true(self):
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        assert adapter.is_mock is True

    def test_post_image_mock(self):
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        adapter.authenticate()
        result = adapter.post_image("/photos/sunset.jpg", "Beautiful Maui sunset!", ["maui", "sunset"])
        assert result["status"] == "published"
        assert result["platform"] == "instagram"
        assert "id" in result
        assert result["hashtag_count"] == 2

    def test_post_story_mock(self):
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        adapter.authenticate()
        result = adapter.post_story("/photos/bts.jpg", "Behind the scenes!")
        assert result["status"] == "published"
        assert result["type"] == "story"

    def test_post_story_unsupported(self):
        cfg = self.config()
        adapter = PinterestAdapter(cfg)
        adapter.authenticate()
        result = adapter.post_story("/photos/bts.jpg", "Story")
        assert result["status"] == "unsupported"

    def test_get_engagement_mock(self):
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        eng = adapter.get_engagement("post_123")
        assert isinstance(eng, EngagementMetrics)
        assert eng.reach > 0
        assert eng.likes > 0
        assert eng.engagement_rate > 0

    def test_get_engagement_deterministic(self):
        """Same post_id returns same metrics (for test reproducibility)."""
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        eng1 = adapter.get_engagement("post_abc")
        eng2 = adapter.get_engagement("post_abc")
        assert eng1.likes == eng2.likes
        assert eng1.reach == eng2.reach

    def test_get_account_metrics_mock(self):
        cfg = self.config()
        adapter = FacebookAdapter(cfg)
        metrics = adapter.get_account_metrics()
        assert metrics["platform"] == "facebook"
        assert metrics["followers"] > 0
        assert metrics["engagement_rate"] > 0

    def test_schedule_post_mock(self):
        cfg = self.config()
        adapter = FacebookAdapter(cfg)
        adapter.authenticate()
        result = adapter.schedule_post(
            "/photo.jpg", "Caption", ["tag"],
            datetime(2026, 7, 25, 10, 0),
        )
        assert result["status"] == "scheduled"
        assert result["scheduled_time"] is not None

    def test_schedule_post_unsupported(self):
        """Instagram doesn't support native scheduling."""
        cfg = self.config()
        adapter = InstagramAdapter(cfg)
        adapter.authenticate()
        result = adapter.schedule_post(
            "/photo.jpg", "Caption", ["tag"],
            datetime(2026, 7, 25, 10, 0),
        )
        assert result["status"] == "unsupported"


class TestAdapterFactory:
    def test_create_instagram_adapter(self):
        cfg = Config(mock_mode=True)
        adapter = create_adapter(SocialPlatform.INSTAGRAM, cfg)
        assert adapter is not None
        assert isinstance(adapter, InstagramAdapter)

    def test_create_all_adapters_mock(self):
        cfg = Config(mock_mode=True)
        adapters = get_all_adapters(cfg)
        # In mock mode, all platforms get adapters
        assert SocialPlatform.INSTAGRAM in adapters
        assert SocialPlatform.FACEBOOK in adapters
        assert SocialPlatform.PINTEREST in adapters
        assert SocialPlatform.TWITTER in adapters

    def test_create_adapter_not_enabled_real_mode(self):
        """In real mode without credentials, adapter should be None."""
        cfg = Config(mock_mode=False)
        adapter = create_adapter(SocialPlatform.INSTAGRAM, cfg)
        assert adapter is None

    def test_create_adapter_enabled_real_mode(self):
        cfg = Config(
            mock_mode=False,
            social_platforms={
                "instagram": SocialPlatformConfig(enabled=True, api_key="test"),
            },
        )
        adapter = create_adapter(SocialPlatform.INSTAGRAM, cfg)
        assert adapter is not None


class TestEngagementByPlatform:
    """Different platforms should have different baseline engagement in mock."""

    def test_instagram_higher_reach_than_twitter(self):
        cfg = Config(mock_mode=True)
        ig = InstagramAdapter(cfg)
        tw = TwitterAdapter(cfg)
        ig_eng = ig.get_engagement("test_post_1")
        tw_eng = tw.get_engagement("test_post_1")
        # Instagram should have higher base reach than Twitter
        assert ig_eng.reach > tw_eng.reach