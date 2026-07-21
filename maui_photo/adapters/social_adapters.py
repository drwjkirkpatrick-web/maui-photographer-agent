"""Social media platform adapters for the Maui Photographer Agent.

WHY: Each social platform has a different API, different post format, different
character limits, and different hashtag conventions. The adapter pattern lets
the SocialMediaManager treat all platforms uniformly — it just calls
`adapter.post_image()` regardless of whether it's Instagram or Pinterest.

DESIGN:
    BaseSocialAdapter  — defines the interface, handles mock_mode
    InstagramAdapter   — photo-first, high engagement, hashtag-heavy
    FacebookAdapter    — broader reach, longer captions OK
    PinterestAdapter   — visual discovery, drives website traffic
    TwitterAdapter     — short captions, fast cadence

MOCK MODE:
    When config.mock_mode is True, every method logs what it WOULD do and
    returns simulated success responses. No real API calls are made. This
    enables full testing and development without platform credentials.

NOTE: Real API integration requires platform-specific OAuth tokens stored in
config/config.yaml (gitignored). The mock responses are designed to mimic
real API response shapes so downstream code works identically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from maui_photo.core.config import Config, SocialPlatformConfig
from maui_photo.core.types import (
    EngagementMetrics, SocialPlatform, SocialPost,
)

logger = logging.getLogger(__name__)


# ─────────────────────── Platform Specifications ─────────────────────────

@dataclass
class PlatformSpec:
    """Static specifications per platform — limits and conventions.

    NOTE: These are the well-known platform limits as of 2026. They may
    change; update here in one place when they do.
    """
    max_caption_length: int = 2200
    max_hashtags: int = 30
    max_image_size_mb: int = 10
    supports_stories: bool = True
    supports_scheduling: bool = True
    optimal_hashtag_count: int = 10
    hashtag_format: str = "#tag"   # all platforms use # prefix


# Per-platform specs — used by SocialMediaManager for caption formatting
PLATFORM_SPECS: dict[SocialPlatform, PlatformSpec] = {
    SocialPlatform.INSTAGRAM: PlatformSpec(
        max_caption_length=2200,
        max_hashtags=30,
        optimal_hashtag_count=10,
        supports_stories=True,
        supports_scheduling=False,  # IG API doesn't support native scheduling
    ),
    SocialPlatform.FACEBOOK: PlatformSpec(
        max_caption_length=63206,
        max_hashtags=50,
        optimal_hashtag_count=5,
        supports_stories=True,
        supports_scheduling=True,
    ),
    SocialPlatform.PINTEREST: PlatformSpec(
        max_caption_length=500,
        max_hashtags=20,
        optimal_hashtag_count=5,
        supports_stories=False,
        supports_scheduling=True,
    ),
    SocialPlatform.TWITTER: PlatformSpec(
        max_caption_length=280,
        max_hashtags=2,   # Twitter etiquette: keep hashtags minimal
        optimal_hashtag_count=2,
        supports_stories=True,
        supports_scheduling=True,
    ),
}


def get_platform_spec(platform: SocialPlatform) -> PlatformSpec:
    """Get the specification for a platform. Falls back to a generic spec."""
    return PLATFORM_SPECS.get(platform, PlatformSpec())


# ─────────────────────── Base Adapter ────────────────────────────────────

class BaseSocialAdapter:
    """Abstract base class for social media platform adapters.

    Every adapter must implement:
        - authenticate()
        - post_image(photo_path, caption, hashtags) -> dict
        - post_story(photo_path, caption) -> dict
        - get_engagement(post_id) -> EngagementMetrics
        - get_account_metrics() -> dict
        - schedule_post(photo_path, caption, hashtags, scheduled_time) -> dict

    In mock_mode, all methods return simulated responses and log their actions.
    """

    platform: SocialPlatform = SocialPlatform.INSTAGRAM  # overridden by subclass

    def __init__(self, config: Config, platform_config: SocialPlatformConfig | None = None):
        self.config = config
        self.platform_config = platform_config or SocialPlatformConfig()
        self._authenticated = False

    @property
    def is_mock(self) -> bool:
        return self.config.mock_mode or not self.platform_config.enabled

    @property
    def platform_name(self) -> str:
        return self.platform.value

    def authenticate(self) -> bool:
        """Authenticate with the platform. Returns True on success.

        In mock_mode, always returns True without making any API calls.
        """
        if self.is_mock:
            logger.info("[MOCK] %s: authenticate() — simulated success",
                        self.platform_name)
            self._authenticated = True
            return True

        # Real authentication would use platform-specific OAuth flow
        if not self.platform_config.api_key and not self.platform_config.access_token:
            logger.error("%s: no credentials configured", self.platform_name)
            return False

        # NOTE: Real implementation would exchange tokens here.
        # For now, we mark as authenticated if credentials exist.
        logger.info("%s: authenticate() — credentials present, marking authenticated",
                    self.platform_name)
        self._authenticated = True
        return True

    def post_image(
        self,
        photo_path: str,
        caption: str,
        hashtags: list[str] | None = None,
        post_type: str = "feed",
    ) -> dict:
        """Post a photo with caption and hashtags. Returns API response dict.

        Response shape (mock and real):
            {"id": "post_123", "platform": "instagram", "url": "...",
             "status": "published", "posted_at": "2026-07-20T10:00:00"}
        """
        if not self._authenticated:
            self.authenticate()

        hashtags = hashtags or []

        if self.is_mock:
            mock_id = f"mock_{self.platform_name}_{int(datetime.now().timestamp())}"
            response = {
                "id": mock_id,
                "platform": self.platform_name,
                "url": f"https://mock.{self.platform_name}.com/p/{mock_id}",
                "status": "published",
                "posted_at": datetime.now().isoformat(),
                "caption": caption[:100],  # truncated for log
                "hashtag_count": len(hashtags),
                "post_type": post_type,
            }
            logger.info("[MOCK] %s: post_image() — photo=%s, hashtags=%d, type=%s",
                        self.platform_name, photo_path, len(hashtags), post_type)
            return response

        # Real implementation would call the platform API here
        raise NotImplementedError(
            f"Real API posting not implemented for {self.platform_name}. "
            "Set mock_mode=true in config or implement the API call."
        )

    def post_story(self, photo_path: str, caption: str = "") -> dict:
        """Post a story (disappears after 24h on most platforms)."""
        if not self._authenticated:
            self.authenticate()

        spec = get_platform_spec(self.platform)
        if not spec.supports_stories:
            logger.warning("%s: stories not supported on this platform",
                           self.platform_name)
            return {"status": "unsupported", "platform": self.platform_name}

        if self.is_mock:
            mock_id = f"mock_story_{self.platform_name}_{int(datetime.now().timestamp())}"
            logger.info("[MOCK] %s: post_story() — photo=%s", self.platform_name, photo_path)
            return {
                "id": mock_id,
                "platform": self.platform_name,
                "status": "published",
                "posted_at": datetime.now().isoformat(),
                "type": "story",
            }

        raise NotImplementedError(
            f"Real story posting not implemented for {self.platform_name}."
        )

    def get_engagement(self, post_id: str) -> EngagementMetrics:
        """Fetch current engagement metrics for a post.

        In mock_mode, returns simulated metrics with some randomness to
        mimic real engagement patterns.
        """
        if self.is_mock:
            # NOTE: Simulated engagement — different platforms have different
            # baseline engagement rates. Instagram typically higher.
            base_reach = {
                SocialPlatform.INSTAGRAM: 5000,
                SocialPlatform.FACEBOOK: 3000,
                SocialPlatform.PINTEREST: 2000,
                SocialPlatform.TWITTER: 1500,
            }.get(self.platform, 2000)

            # Deterministic mock based on post_id hash so tests are reproducible
            seed = hash(post_id) % 100
            reach = base_reach + seed * 50
            return EngagementMetrics(
                likes=reach // 20 + seed,
                comments=reach // 100 + seed // 5,
                shares=reach // 50,
                saves=reach // 30,
                reach=reach,
                clicks=reach // 15,
                conversions=seed // 10,
            )

        raise NotImplementedError(
            f"Real engagement API not implemented for {self.platform_name}."
        )

    def get_account_metrics(self) -> dict:
        """Fetch account-level metrics (followers, reach, profile visits).

        Returns dict with: followers, total_reach, profile_visits, engagement_rate
        """
        if self.is_mock:
            base_followers = {
                SocialPlatform.INSTAGRAM: 12000,
                SocialPlatform.FACEBOOK: 8000,
                SocialPlatform.PINTEREST: 5000,
                SocialPlatform.TWITTER: 3000,
            }.get(self.platform, 5000)

            return {
                "platform": self.platform_name,
                "followers": base_followers,
                "total_reach": base_followers * 100,
                "profile_visits": base_followers // 10,
                "engagement_rate": 0.045,  # 4.5% — typical for photography
            }

        raise NotImplementedError(
            f"Real account metrics not implemented for {self.platform_name}."
        )

    def schedule_post(
        self,
        photo_path: str,
        caption: str,
        hashtags: list[str] | None,
        scheduled_time: datetime,
    ) -> dict:
        """Schedule a post for future publication (where natively supported)."""
        if not self._authenticated:
            self.authenticate()

        spec = get_platform_spec(self.platform)
        if not spec.supports_scheduling:
            logger.warning("%s: native scheduling not supported — use external scheduler",
                           self.platform_name)
            return {
                "status": "unsupported",
                "platform": self.platform_name,
                "message": "Native scheduling not available; use viral_scheduler",
            }

        if self.is_mock:
            mock_id = f"mock_scheduled_{self.platform_name}_{int(datetime.now().timestamp())}"
            logger.info("[MOCK] %s: schedule_post() for %s",
                        self.platform_name, scheduled_time.isoformat())
            return {
                "id": mock_id,
                "platform": self.platform_name,
                "status": "scheduled",
                "scheduled_time": scheduled_time.isoformat(),
            }

        raise NotImplementedError(
            f"Real scheduling not implemented for {self.platform_name}."
        )


# ─────────────────────── Concrete Adapters ───────────────────────────────

class InstagramAdapter(BaseSocialAdapter):
    """Instagram adapter — photo-first platform, highest engagement for photography.

    NOTE: Instagram is the #1 platform for Maui photographers. Ocean/sunset/beach
    photos perform best here. The Instagram Graph API requires a Facebook Business
    account linked to an Instagram Business/Creator account.
    """
    platform = SocialPlatform.INSTAGRAM


class FacebookAdapter(BaseSocialAdapter):
    """Facebook adapter — broader demographic reach, good for older buyers.

    NOTE: Facebook's audience skews older than Instagram, which can be an
    advantage for selling higher-priced prints (more disposable income).
    """
    platform = SocialPlatform.FACEBOOK


class PinterestAdapter(BaseSocialAdapter):
    """Pinterest adapter — visual discovery engine, drives website traffic.

    NOTE: Pinterest is a search engine, not a social feed. Pins have long
    lifespans (months vs. hours on IG/FB). Excellent for driving traffic
    to the photographer's website for print sales.
    """
    platform = SocialPlatform.PINTEREST


class TwitterAdapter(BaseSocialAdapter):
    """Twitter/X adapter — short-form, fast cadence, good for behind-the-scenes.

    NOTE: Twitter has low engagement for photography compared to IG/Pinterest
    but is useful for behind-the-scenes content, gear talk, and networking
    with other photographers.
    """
    platform = SocialPlatform.TWITTER


# ─────────────────────── Adapter Factory ─────────────────────────────────

# Map platform enum to adapter class
_ADAPTER_MAP: dict[SocialPlatform, type[BaseSocialAdapter]] = {
    SocialPlatform.INSTAGRAM: InstagramAdapter,
    SocialPlatform.FACEBOOK: FacebookAdapter,
    SocialPlatform.PINTEREST: PinterestAdapter,
    SocialPlatform.TWITTER: TwitterAdapter,
}


def create_adapter(platform: SocialPlatform, config: Config) -> BaseSocialAdapter | None:
    """Factory: create an adapter for the given platform.

    Returns None if the platform is not recognized or not configured.
    In mock_mode, adapters work even without credentials (for testing).
    """
    adapter_class = _ADAPTER_MAP.get(platform)
    if adapter_class is None:
        logger.warning("No adapter registered for platform: %s", platform)
        return None

    # Get platform-specific config from the Config object
    platform_config = config.get_platform_config(platform.value)

    # In mock_mode, create adapter even if not configured (for testing)
    if config.mock_mode:
        return adapter_class(config, platform_config or SocialPlatformConfig())

    # In real mode, require the platform to be configured + enabled
    if not config.is_platform_enabled(platform.value):
        logger.info("Platform %s not enabled, skipping adapter creation", platform.value)
        return None

    return adapter_class(config, platform_config)


def get_all_adapters(config: Config) -> dict[SocialPlatform, BaseSocialAdapter]:
    """Get adapters for all enabled platforms (or all platforms in mock_mode).

    Returns a dict mapping platform enum to adapter instance.
    """
    adapters: dict[SocialPlatform, BaseSocialAdapter] = {}

    for platform in _ADAPTER_MAP:
        adapter = create_adapter(platform, config)
        if adapter is not None:
            adapters[platform] = adapter

    return adapters