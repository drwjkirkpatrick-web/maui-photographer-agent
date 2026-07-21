"""Photo curation engine for the Maui Photographer Agent.

WHY: A Maui photographer shoots hundreds of photos per session. The curation
engine helps pick the BEST photos to post, generates platform-appropriate
captions and hashtags, and batches the work so the photographer can curate
a folder of photos into a ready-to-post queue in minutes.

SCORING:
    Photos are scored on a 0-100 scale based on:
    - Category popularity (ocean/sunset/beach score higher — they sell)
    - Seasonality (sunset photos score higher in summer when days are longer)
    - Historical performance (if attribution data is available, photos similar
      to past high-performers score higher)
    - Tags richness (more descriptive tags = better discoverability)
    - Location appeal (famous Maui locations score higher)

MAUI-SPECIFIC CAPTIONS:
    Caption templates include Maui-specific phrases for ocean, sunset, and
    beach photos — the hero content categories. The templates are evocative
    and use location names that resonate with visitors and locals alike.

LEARNING LOOP:
    When an AttributionTracker is connected via set_attribution_tracker(),
    the curation engine uses historical post performance to adjust scoring.
    Photos in categories that have historically driven purchases get a boost.
"""

from __future__ import annotations

import logging
import random
from datetime import datetime, date
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform

if TYPE_CHECKING:
    from maui_photo.modules.attribution import AttributionTracker
    from maui_photo.modules.inventory import InventoryManager

logger = logging.getLogger(__name__)


# ──────────────────── Maui-Specific Caption Templates ────────────────────

CAPTION_TEMPLATES: dict[PhotoCategory, list[str]] = {
    PhotoCategory.OCEAN: [
        "The Pacific never stops talking. Today she was singing in turquoise. 🌊 {location}",
        "Salt air, warm water, and that Maui blue you can't find anywhere else. {location}",
        "When the ocean shows off, you just hold your camera and smile. {location} 🌊",
        "Every wave tells a different story. This one said 'aloha.' {location}",
        "That moment when the water turns glass-green and time just... stops. {location} 🌊",
    ],
    PhotoCategory.SUNSET: [
        "Maui doesn't do subtle sunsets. {location} said goodnight in gold and fire. 🌅",
        "Another evening, another sky on fire. This is why we live here. {location} 🌅",
        "The sun dipped, the sky blushed, and for one breath everything was perfect. {location}",
        "Golden hour at {location}. No filter needed when God does the editing. 🌅",
        "Some days the sunset is so good you forget to breathe. {location} 🌅",
    ],
    PhotoCategory.BEACH: [
        "Toes in the sand, camera in hand. This is the office. {location} 🏖️",
        "Maui beaches: where every grain of sand has a story. {location} 🏖️",
        "White sand, warm trade winds, and not a care in the world. {location}",
        "This is why they call it paradise. {location} 🏖️",
        "Found this stretch of sand and lost track of time. {location}",
    ],
    PhotoCategory.LANDSCAPE: [
        "Maui from above the clouds. This island never stops surprising me. {location} ⛰️",
        "Valleys carved by time and rain. {location} in its raw green glory.",
        "From sea to summit, Maui packs a planet into one island. {location}",
    ],
    PhotoCategory.WILDLIFE: [
        "Maui's residents don't pay rent. They just show up and steal the show. {location} 🐢",
        "Shared a moment with this local at {location}. No words needed.",
    ],
    PhotoCategory.PORTRAIT: [
        "Maui light makes everyone look like they belong on a magazine cover. {location}",
        "Golden hour, golden company. {location} ✨",
    ],
    PhotoCategory.OTHER: [
        "Another day in paradise. {location}",
        "Maui moments worth keeping. {location}",
    ],
}

# ──────────────────── Hashtag Banks ──────────────────────────────────────

HASHTAG_BANKS: dict[PhotoCategory, list[str]] = {
    PhotoCategory.OCEAN: [
        "maui", "mauiocean", "pacificocean", "oceanphotography",
        "wavephotography", "oceanlover", "bluewater", "oceanart",
        "mauilife", "hawaiiocean", "surfphotography", "oceanwaves",
    ],
    PhotoCategory.SUNSET: [
        "maui", "mauisunset", "sunsetphotography", "goldenhour",
        "sunsetlovers", "mauisunsetphotography", "hawaiisunset",
        "sunset_pics", "goldenhourphotography", "dusk", "sunsetlovers",
        "alohasunset", "mauilife",
    ],
    PhotoCategory.BEACH: [
        "maui", "mauibeach", "beachphotography", "hawaiibeaches",
        "beachlover", "paradise", "mauibeaches", "sandandsun",
        "beachlife", "hawaiilife", "mauilife", "oceanbeach",
    ],
    PhotoCategory.LANDSCAPE: [
        "maui", "mauilandscape", "landscapephotography", "haleakala",
        "mauilife", "hawaiilandscape", "naturephotography", "scenic",
    ],
    PhotoCategory.WILDLIFE: [
        "maui", "hawaiiwildlife", "wildlifephotography", "sealife",
        "mauiwildlife", "turtles", "hawaiiwildlife",
    ],
    PhotoCategory.PORTRAIT: [
        "maui", "mauiportrait", "portraitphotography", "hawaiiphotography",
        "goldenhourportrait", "mauilife",
    ],
    PhotoCategory.OTHER: [
        "maui", "mauilife", "hawaii", "aloha", "mauiphotography",
    ],
}

# Branded hashtags (shared across all categories)
BRANDED_HASHTAGS = ["mauiphotoco", "mauiphotographer", "printsforsale"]

# Famous Maui locations that boost score
FAMOUS_LOCATIONS = [
    "kapalua", "kaanapali", "wailea", "haleakala", "road to hana",
    "molokini", "hookipa", "big beach", "napili", "lahaina",
    "kaihalulu", "wai'anapanapa", "hana", "paia", "makawao",
]

# Category popularity weights (ocean/sunset/beach are Maui's hero content)
CATEGORY_POPULARITY: dict[PhotoCategory, float] = {
    PhotoCategory.OCEAN: 1.0,
    PhotoCategory.SUNSET: 0.95,
    PhotoCategory.BEACH: 0.90,
    PhotoCategory.LANDSCAPE: 0.70,
    PhotoCategory.WILDLIFE: 0.65,
    PhotoCategory.PORTRAIT: 0.60,
    PhotoCategory.OTHER: 0.40,
}


class CurationEngine:
    """Helps the photographer curate, caption, and queue photos for posting.

    The engine scores photos, suggests captions and hashtags, and batches
    the curation workflow. When connected to an AttributionTracker, it
    learns from past performance to improve future scoring.
    """

    def __init__(self, config: Config):
        self.config = config
        self._attribution: "AttributionTracker | None" = None
        self._inventory: "InventoryManager | None" = None

    def set_attribution_tracker(self, tracker: "AttributionTracker") -> None:
        """Connect an AttributionTracker for learning from past performance."""
        self._attribution = tracker

    def set_inventory_manager(self, inventory: "InventoryManager") -> None:
        """Connect an InventoryManager for checking photo availability."""
        self._inventory = inventory

    # ──────────────────── Photo Scoring ─────────────────────────────

    def score_photo(self, photo: Photo) -> float:
        """Score a photo on a 0-100 scale for posting suitability.

        Factors:
          - Category popularity (0-40 points)
          - Location appeal (0-20 points)
          - Tag richness (0-15 points)
          - Seasonality (0-10 points)
          - Historical performance (0-15 points, requires attribution)
        """
        score = 0.0

        # Category popularity (40 points max)
        popularity = CATEGORY_POPULARITY.get(photo.category, 0.4)
        score += popularity * 40

        # Location appeal (20 points max) — famous Maui locations boost
        if photo.location:
            loc_lower = photo.location.lower()
            for famous in FAMOUS_LOCATIONS:
                if famous in loc_lower:
                    score += 20
                    break
            else:
                # Generic location still worth some points
                if "maui" in loc_lower:
                    score += 10
                elif photo.location:
                    score += 5

        # Tag richness (15 points max) — more descriptive tags = better SEO
        tag_count = len(photo.tags)
        score += min(tag_count * 3, 15)

        # Seasonality (10 points max) — sunsets score higher in summer
        if photo.date_taken:
            month = photo.date_taken.month
            if photo.category == PhotoCategory.SUNSET and month in (5, 6, 7, 8):
                score += 10  # Summer = longer golden hours
            elif photo.category == PhotoCategory.OCEAN and month in (11, 12, 1, 2):
                score += 8   # Winter = bigger surf
            else:
                score += 5   # Year-round appeal

        # Historical performance (15 points max) — learn from attribution data
        if self._attribution is not None:
            historical = self._category_performance_score(photo.category)
            score += historical * 15

        return min(score, 100.0)

    def _category_performance_score(self, category: PhotoCategory) -> float:
        """Get historical performance for a category from attribution data.

        Returns a 0-1 score. 0 = no data or poor performance, 1 = top performer.
        """
        if self._attribution is None:
            return 0.0
        try:
            roi = self._attribution.category_roi()
            if not roi:
                return 0.0
            # Get this category's ROI relative to the max
            cat_key = category.value
            cat_revenue = roi.get(cat_key, 0)
            max_revenue = max(roi.values()) if roi else 0
            if max_revenue == 0:
                return 0.0
            return min(cat_revenue / max_revenue, 1.0)
        except Exception as e:
            logger.warning("Could not get category performance: %s", e)
            return 0.0

    # ──────────────────── Selection ─────────────────────────────────

    def select_for_posting(
        self,
        photos: list[Photo],
        n: int = 1,
        platform: SocialPlatform | None = None,
        time_slot: datetime | None = None,
    ) -> list[Photo]:
        """Select the N best photos for posting.

        Args:
            photos: Pool of candidate photos
            n: Number of photos to select
            platform: Target platform (affects scoring slightly)
            time_slot: When the post will go live (affects seasonality)

        Returns:
            List of top N photos sorted by score (highest first)
        """
        scored = [(self.score_photo(p), p) for p in photos]
        scored.sort(key=lambda x: x[0], reverse=True)
        return [p for _, p in scored[:n]]

    # ──────────────────── Caption Generation ────────────────────────

    def suggest_caption(
        self,
        photo: Photo,
        platform: SocialPlatform | None = None,
    ) -> str:
        """Generate a caption for a photo using Maui-specific templates.

        The caption includes:
        - An evocative opening from the template bank
        - The photographer's business name (for branding)
        - A call-to-action (for website sales)
        - Location interpolation
        """
        templates = CAPTION_TEMPLATES.get(photo.category, CAPTION_TEMPLATES[PhotoCategory.OTHER])

        # Pick template (deterministic for testing — use hash of photo id)
        if photo.id:
            template = templates[hash(photo.id) % len(templates)]
        else:
            template = templates[0]

        # Fill in location
        location = photo.location or "Maui"
        caption = template.replace("{location}", location)

        # Add business name
        business = self.config.business_name
        if business:
            caption += f"\n\n📸 by {business}"

        # Add CTA for feed posts (not stories)
        if platform != SocialPlatform.TWITTER:  # Twitter is too short for CTA
            caption += f"\nPrints available → {self.config.website_url or 'link in bio'}"

        return caption

    # ──────────────────── Hashtag Generation ────────────────────────

    def suggest_hashtags(
        self,
        photo: Photo,
        platform: SocialPlatform = SocialPlatform.INSTAGRAM,
        count: int | None = None,
    ) -> list[str]:
        """Suggest hashtags for a photo on a specific platform.

        Mix strategy:
        - Branded hashtags (2-3): business name, photographer identity
        - Location hashtags (2-3): Maui, specific location
        - Category hashtags (5-8): ocean/sunset/beach specific
        - Photo tags (variable): from the photo's own tags
        """
        from maui_photo.adapters.social_adapters import get_platform_spec

        spec = get_platform_spec(platform)
        max_count = count or spec.optimal_hashtag_count

        hashtags: list[str] = []

        # Branded (2)
        hashtags.extend(BRANDED_HASHTAGS[:2])

        # Location-based (2-3)
        if "maui" not in hashtags:
            hashtags.append("maui")
        if photo.location:
            # Extract location name and add as hashtag
            loc_clean = photo.location.split(",")[0].strip().lower().replace(" ", "").replace("'", "").replace("ʻ", "")
            if loc_clean and loc_clean not in hashtags:
                hashtags.append(loc_clean)

        # Category-based
        cat_tags = HASHTAG_BANKS.get(photo.category, [])
        for tag in cat_tags:
            if len(hashtags) >= max_count:
                break
            if tag not in hashtags:
                hashtags.append(tag)

        # Photo's own tags (convert to hashtag format)
        for tag in photo.tags:
            if len(hashtags) >= max_count:
                break
            tag_clean = tag.lower().replace(" ", "").replace("'", "")
            if tag_clean and tag_clean not in hashtags:
                hashtags.append(tag_clean)

        # Format with # prefix
        return [f"#{h}" for h in hashtags[:max_count]]

    # ──────────────────── Batch Curation ────────────────────────────

    def batch_curate(
        self,
        photos: list[Photo],
        platform: SocialPlatform = SocialPlatform.INSTAGRAM,
    ) -> list[dict]:
        """Curate a batch of photos into ready-to-post entries.

        For each photo, generates:
        - Score (0-100)
        - Caption (platform-appropriate)
        - Hashtags (platform-optimized count)
        - Recommended post type (feed/story/reel)

        Returns list of dicts sorted by score (highest first).
        """
        results = []
        for photo in photos:
            score = self.score_photo(photo)
            caption = self.suggest_caption(photo, platform)
            hashtags = self.suggest_hashtags(photo, platform)

            # Recommend post type based on score
            if score >= 65:
                post_type = "feed"   # High scorers go to the main feed
            elif score >= 45:
                post_type = "story"  # Medium scorers go to stories
            else:
                post_type = "archive"  # Low scorers don't get posted

            results.append({
                "photo_id": photo.id,
                "title": photo.title,
                "category": photo.category.value,
                "score": round(score, 1),
                "caption": caption,
                "hashtags": hashtags,
                "post_type": post_type,
                "platform": platform.value,
            })

        # Sort by score descending
        results.sort(key=lambda x: x["score"], reverse=True)
        return results

    def curate_collection(
        self,
        photos: list[Photo],
        theme: str = "",
        max_count: int = 20,
    ) -> list[Photo]:
        """Select photos for a themed gallery collection.

        Picks the highest-scoring photos that match the theme (if specified).
        """
        if theme:
            # Filter by theme — match against category or tags
            theme_lower = theme.lower()
            filtered = [
                p for p in photos
                if p.category.value in theme_lower
                or any(theme_lower in t.lower() for t in p.tags)
                or theme_lower in p.location.lower()
            ]
            if filtered:
                photos = filtered

        return self.select_for_posting(photos, n=max_count)