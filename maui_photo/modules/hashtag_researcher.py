"""Hashtag research and optimization for the Maui Photographer Agent.

WHY: Hashtags are still one of the most effective organic discovery tools
on Instagram and Pinterest. But using the same hashtags every post leads
to diminishing returns — the algorithm penalizes repetitive content. This
module researches trending hashtags, analyzes competition levels, and
builds optimized hashtag sets that mix high-reach, mid-reach, and niche
tags for maximum discoverability.

MIX STRATEGY:
    The optimal hashtag mix follows a pyramid:
    - 20% high-reach (1M+ posts) — broad visibility, high competition
    - 30% mid-reach (100K-1M posts) — moderate visibility, moderate competition
    - 30% niche (10K-100K posts) — targeted audience, lower competition
    - 20% hyper-niche (<10K posts) — very targeted, easy to rank

TRENDING DETECTION:
    In mock mode, trending hashtags are generated from a built-in seasonal
    calendar. When connected to live social data (via attribution), the
    module can identify which hashtags correlate with high-engagement posts.

DESIGN:
    HashtagResearcher is pure-Python with SQLite for hashtag performance
    tracking. No external API calls required.
"""

from __future__ import annotations

import json
import logging
import random
import sqlite3
from datetime import datetime, date
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform

if TYPE_CHECKING:
    from maui_photo.modules.attribution import AttributionTracker
    from maui_photo.modules.social_media import SocialMediaManager

logger = logging.getLogger(__name__)


# ──────────────────── Hashtag Banks by Reach Tier ───────────────────────

HASHTAG_TIERS: dict[str, dict[PhotoCategory, list[str]]] = {
    "high_reach": {
        PhotoCategory.OCEAN: ["ocean", "oceanphotography", "beach", "hawaii", "travel"],
        PhotoCategory.SUNSET: ["sunset", "sunsetphotography", "goldenhour", "hawaii", "travel"],
        PhotoCategory.BEACH: ["beach", "beachphotography", "hawaii", "travel", "ocean"],
        PhotoCategory.LANDSCAPE: ["landscape", "nature", "hawaii", "mountains", "travel"],
        PhotoCategory.WILDLIFE: ["wildlife", "nature", "hawaii", "turtles", "ocean"],
        PhotoCategory.PORTRAIT: ["portrait", "portraitphotography", "hawaii", "photography", "model"],
        PhotoCategory.OTHER: ["photography", "hawaii", "travel", "nature", "art"],
    },
    "mid_reach": {
        PhotoCategory.OCEAN: ["maui", "mauiocean", "oceanart", "wavephotography", "hawaiiocean"],
        PhotoCategory.SUNSET: ["maui", "mauisunset", "hawaiisunset", "sunsetlovers", "goldenhourphotography"],
        PhotoCategory.BEACH: ["maui", "mauibeach", "hawaiibeach", "beachlife", "mauilife"],
        PhotoCategory.LANDSCAPE: ["maui", "mauilandscape", "hawaiilandscape", "islandlife", "mauilife"],
        PhotoCategory.WILDLIFE: ["maui", "hawaiiwildlife", "seaturtle", "honu", "reeflife"],
        PhotoCategory.PORTRAIT: ["maui", "mauiportrait", "hawaiiphotography", "portraiture", "goldenhourportrait"],
        PhotoCategory.OTHER: ["maui", "mauiphotography", "hawaiiphotography", "islandlife", "mauilife"],
    },
    "niche": {
        PhotoCategory.OCEAN: ["mauioceanphotography", "pacificocean", "oceanwaves", "bluesea", "oceanlover"],
        PhotoCategory.SUNSET: ["mauisunsetphotography", "alohasunset", "dusk", "sunset_pics", "skyporn"],
        PhotoCategory.BEACH: ["mauibeaches", "hawaiianbeach", "sandalways", "beachbum", "paradiseisland"],
        PhotoCategory.LANDSCAPE: ["mauiviews", "haleakala", "westmaui", "valleyofislands", "mauimountains"],
        PhotoCategory.WILDLIFE: ["hawaiiangreenturtle", "honuworld", "turtlereef", "marinelife", "oceanwildlife"],
        PhotoCategory.PORTRAIT: ["mauiportraitphotographer", "hawaiiportrait", "islandportrait", "mauiphotoshoot", "paradiseportrait"],
        PhotoCategory.OTHER: ["mauiartist", "hawaiianart", "islandphotography", "mauiphotographer", "alohaspirit"],
    },
    "hyper_niche": {
        PhotoCategory.OCEAN: ["mauioceanart", "northshorewaves", "pacificblues", "oceanwaveart", "mauisurfphotography"],
        PhotoCategory.SUNSET: ["mauigoldenhour", "kapaluasunset", "waileasunset", "sunsetmaui", "mauisky"],
        PhotoCategory.BEACH: ["kaanapalibeach", "waileabeach", "bigbeachmaui", "mauibeachlife", "hawaiianparadise"],
        PhotoCategory.LANDSCAPE: ["haleakalasunrise", "ihaopointlookout", "mauivolcano", "mauivalley", "roadtohana"],
        PhotoCategory.WILDLIFE: ["honumaui", "mauireef", "turtlebeachmaui", "hawaiiangreenseaturtle", "malamahonu"],
        PhotoCategory.PORTRAIT: ["mauiportraitartist", "mauifamilyphotos", "hawaiigoldenhour", "mauicouples", "mauilifestyle"],
        PhotoCategory.OTHER: ["mauifineart", "hawaiianphotography", "mauiwallart", "islandfineart", "mauiprints"],
    },
}


# ──────────────────── Platform Hashtag Limits ────────────────────────────

PLATFORM_HASHTAG_LIMITS: dict[SocialPlatform, int] = {
    SocialPlatform.INSTAGRAM: 30,
    SocialPlatform.FACEBOOK: 10,
    SocialPlatform.PINTEREST: 20,
    SocialPlatform.TWITTER: 5,
}

# Optimal hashtags (not the max — engagement drops with too many)
OPTIMAL_HASHTAG_COUNT: dict[SocialPlatform, int] = {
    SocialPlatform.INSTAGRAM: 15,
    SocialPlatform.FACEBOOK: 5,
    SocialPlatform.PINTEREST: 10,
    SocialPlatform.TWITTER: 3,
}


# ──────────────────── Seasonal Trending Tags ─────────────────────────────

SEASONAL_TRENDING: dict[int, list[str]] = {
    1: ["hawaiiwinter", "whaleseason", "mauiwhales"],       # January — whale season
    2: ["whalewatching", "hawaiivalentines", "mauilove"],   # February
    3: ["springinmaui", "mauispring", "hawaiispring"],      # March
    4: ["mauiflower", "jacaranda", "springblooms"],         # April
    5: ["mauimay", "leiday", "hawaiilei"],                  # May — Lei Day
    6: ["mauisummer", "summerhawaii", "mauisun"],           # June
    7: ["mauifireworks", "independencedaymaui", "summermaui"],  # July
    8: ["mauiobon", "summerwaves", "latecomer"],            # August
    9: ["mauifall", "hawaiifall", "quietside"],             # September
    10: ["halloweenhawaii", "spookymaui", "octobermaui"],   # October
    11: ["thankfulformaui", "mauithanksgiving", "novembermaui"],  # November
    12: ["mauiholidays", "christmasmaui", "mauinewyear"],   # December
}


class HashtagResearcher:
    """Researches, analyzes, and optimizes hashtag sets for social media posts.

    SQLite table: hashtag_performance (tracks hashtag engagement over time)
    """

    TIER_RATIOS = {
        "high_reach": 0.20,
        "mid_reach": 0.30,
        "niche": 0.30,
        "hyper_niche": 0.20,
    }

    def __init__(self, config: Config):
        self.config = config
        self._attribution: Optional["AttributionTracker"] = None
        self._social: Optional["SocialMediaManager"] = None

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/hashtags.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS hashtag_performance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                hashtag TEXT NOT NULL,
                platform TEXT,
                post_id TEXT,
                engagement_score REAL DEFAULT 0,
                recorded_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_hp_tag ON hashtag_performance(hashtag);
            CREATE INDEX IF NOT EXISTS idx_hp_platform ON hashtag_performance(platform);
        """)
        self._conn.commit()

    def set_attribution_tracker(self, tracker: "AttributionTracker") -> None:
        self._attribution = tracker

    def set_social_manager(self, mgr: "SocialMediaManager") -> None:
        self._social = mgr

    # ──────────────────── Research ────────────────────────────────

    def research_hashtags(
        self,
        photo: Photo,
        platform: SocialPlatform = SocialPlatform.INSTAGRAM,
    ) -> dict:
        """Research hashtags for a photo and return categorized suggestions.

        Returns a dict with tiers, trending, branded, and an optimized set.
        """
        category = photo.category
        trending = self.get_trending_tags()
        branded = self._get_branded_tags()

        # Gather tags from each tier
        tiers = {}
        for tier_name, tags in HASHTAG_TIERS.items():
            tier_tags = tags.get(category, tags[PhotoCategory.OTHER])
            tiers[tier_name] = [t for t in tier_tags if t not in branded]

        # Add trending if relevant
        relevant_trending = [t for t in trending if self._is_relevant(t, photo)]
        tiers["trending"] = relevant_trending

        return {
            "photo_id": photo.id,
            "category": category.value,
            "platform": platform.value,
            "tiers": tiers,
            "branded": branded,
            "trending": trending,
        }

    def get_trending_tags(self, month: int | None = None) -> list[str]:
        """Get seasonal trending hashtags for the current or specified month."""
        if month is None:
            month = date.today().month
        return SEASONAL_TRENDING.get(month, [])

    def _get_branded_tags(self) -> list[str]:
        """Get photographer-specific branded hashtags from config."""
        name = self.config.business_name.lower().replace(" ", "").replace(".", "")
        return [f"#{name}", f"#{name}photography", f"#{name}prints"]

    def _is_relevant(self, tag: str, photo: Photo) -> bool:
        """Check if a trending tag is relevant to the photo category."""
        tag_lower = tag.lower()
        category_keywords = {
            PhotoCategory.OCEAN: ["ocean", "wave", "beach", "water", "sea", "whale"],
            PhotoCategory.SUNSET: ["sunset", "golden", "sky", "sun", "dusk"],
            PhotoCategory.BEACH: ["beach", "sand", "shore", "coast", "paradise"],
            PhotoCategory.LANDSCAPE: ["mountain", "valley", "view", "hike", "volcano"],
            PhotoCategory.WILDLIFE: ["turtle", "wildlife", "reef", "ocean", "honu"],
            PhotoCategory.PORTRAIT: ["portrait", "model", "people", "photo"],
            PhotoCategory.OTHER: [],
        }
        keywords = category_keywords.get(photo.category, [])
        return any(kw in tag_lower for kw in keywords)

    # ──────────────────── Optimization ────────────────────────────

    def optimize_set(
        self,
        photo: Photo,
        platform: SocialPlatform = SocialPlatform.INSTAGRAM,
        count: int | None = None,
        include_branded: bool = True,
        include_trending: bool = True,
    ) -> list[str]:
        """Build an optimized hashtag set using the pyramid mix strategy.

        Args:
            photo: The photo to generate hashtags for.
            platform: Target platform (affects count and limits).
            count: Override the optimal count for the platform.
            include_branded: Include photographer branded hashtags.
            include_trending: Include seasonal trending hashtags.

        Returns:
            List of hashtag strings (without # prefix).
        """
        target_count = count or OPTIMAL_HASHTAG_COUNT.get(platform, 10)

        # Reserve slots for branded and trending
        branded = self._get_branded_tags() if include_branded else []
        trending = [t for t in self.get_trending_tags() if self._is_relevant(t, photo)] if include_trending else []

        # Strip # prefix for internal processing
        branded_clean = [t.lstrip("#") for t in branded]
        trending_clean = list(trending)

        remaining = target_count - len(branded_clean) - len(trending_clean)
        if remaining <= 0:
            # Not enough room — just return branded + trending up to limit
            result = (branded_clean + trending_clean)[:target_count]
            return result

        # Distribute remaining across tiers using ratios
        category = photo.category
        selected: list[str] = []

        for tier_name, ratio in self.TIER_RATIOS.items():
            tier_tags = HASHTAG_TIERS[tier_name].get(category, HASHTAG_TIERS[tier_name][PhotoCategory.OTHER])
            tier_count = max(1, round(remaining * ratio))

            # Pick tags not already selected
            available = [t for t in tier_tags if t not in selected and t not in branded_clean and t not in trending_clean]
            pick = available[:tier_count]
            selected.extend(pick)

        # Fill any shortfall from the largest tier
        while len(selected) < remaining:
            all_tier_tags = HASHTAG_TIERS["mid_reach"].get(category, HASHTAG_TIERS["mid_reach"][PhotoCategory.OTHER])
            for t in all_tier_tags:
                if t not in selected and t not in branded_clean and t not in trending_clean:
                    selected.append(t)
                    break
            else:
                break

        # Combine: branded + trending + tier-selected
        result = branded_clean + trending_clean + selected
        # Trim to target
        return result[:target_count]

    def analyze_competition(self, hashtags: list[str]) -> list[dict]:
        """Analyze competition level of hashtags.

        Returns a list of dicts with hashtag, tier, and competition_score.
        """
        # Build a reverse lookup
        tag_tier: dict[str, str] = {}
        for tier_name, categories in HASHTAG_TIERS.items():
            for cat_tags in categories.values():
                for tag in cat_tags:
                    tag_tier[tag] = tier_name

        competition_scores = {
            "high_reach": 90,
            "mid_reach": 60,
            "niche": 30,
            "hyper_niche": 10,
        }

        results = []
        for tag in hashtags:
            clean = tag.lstrip("#")
            tier = tag_tier.get(clean, "unknown")
            score = competition_scores.get(tier, 50)
            results.append({
                "hashtag": clean,
                "tier": tier,
                "competition_score": score,
            })

        return sorted(results, key=lambda x: x["competition_score"], reverse=True)

    # ──────────────────── Performance Tracking ────────────────────

    def record_performance(
        self,
        hashtag: str,
        platform: SocialPlatform,
        post_id: str = "",
        engagement_score: float = 0.0,
    ) -> None:
        """Record hashtag performance from a post."""
        clean = hashtag.lstrip("#")
        self._conn.execute(
            """INSERT INTO hashtag_performance (hashtag, platform, post_id, engagement_score, recorded_at)
               VALUES (?, ?, ?, ?, ?)""",
            (clean, platform.value, post_id, engagement_score, datetime.now().isoformat()),
        )
        self._conn.commit()

    def get_top_performing_tags(self, limit: int = 20) -> list[dict]:
        """Get hashtags with the highest average engagement."""
        rows = self._conn.execute(
            """SELECT hashtag, COUNT(*) as uses, AVG(engagement_score) as avg_eng
               FROM hashtag_performance
               WHERE engagement_score > 0
               GROUP BY hashtag
               ORDER BY avg_eng DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_underperforming_tags(self, limit: int = 10) -> list[dict]:
        """Get hashtags with the lowest average engagement."""
        rows = self._conn.execute(
            """SELECT hashtag, COUNT(*) as uses, AVG(engagement_score) as avg_eng
               FROM hashtag_performance
               WHERE engagement_score > 0
               GROUP BY hashtag
               ORDER BY avg_eng ASC
               LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def export_set(self, hashtags: list[str]) -> str:
        """Export hashtags as a space-separated string for copying."""
        return " ".join(f"#{h.lstrip('#')}" for h in hashtags)

    def close(self) -> None:
        self._conn.close()
