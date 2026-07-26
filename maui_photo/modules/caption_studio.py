"""Caption studio for the Maui Photographer Agent.

WHY: Great captions drive engagement and sales. A single photo can have
very different captions depending on the platform, the audience, and the
photographer's goal (sell prints vs. build audience vs. tell a story).
This module generates multiple caption variants with different tones and
hooks, suggests calls-to-action (CTAs), and supports A/B testing.

TONES:
    - inspirational: evocative, poetic, emotional connection
    - informative: educational, shares behind-the-scenes knowledge
    - promotional: direct sales pitch with CTA to buy prints
    - storytelling: narrative-driven, behind-the-scenes
    - community: conversation-starting, asks questions
    - minimal: short, punchy, lets the photo speak

A/B TESTING:
    The studio can generate 2+ variants for the same photo+platform,
    track which variant was used on which platform, and (when connected
    to attribution data) report which tone drives more engagement.

DESIGN:
    CaptionStudio is pure-Python with SQLite for variant tracking.
    Templates are parameterized by category, tone, and platform.
"""

from __future__ import annotations

import json
import logging
import random
import sqlite3
from datetime import datetime
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform, SocialPost

if TYPE_CHECKING:
    from maui_photo.modules.attribution import AttributionTracker

logger = logging.getLogger(__name__)


# ──────────────────── Caption Tone Templates ────────────────────────────

CAPTION_TONES: dict[str, dict[PhotoCategory, list[str]]] = {
    "inspirational": {
        PhotoCategory.OCEAN: [
            "The ocean doesn\'t need permission to be beautiful. Neither do you. {location} 🌊",
            "Some days the Pacific puts on a show that stops you mid-sentence. {location} 🌊",
            "There\'s a language the ocean speaks — fluency comes from hours spent watching. {location}",
        ],
        PhotoCategory.SUNSET: [
            "The sky saved its best colors for tonight. {location} 🌅",
            "Golden hour is not a time. It\'s a feeling. {location} ✨",
            "When the day ends like this, gratitude is the only response. {location} 🌅",
        ],
        PhotoCategory.BEACH: [
            "Paradise isn\'t a place. It\'s a moment when your toes hit warm sand. {location} 🏖️",
            "The best things in life are free. Like this view. {location}",
        ],
        PhotoCategory.LANDSCAPE: [
            "Maui from above — where clouds become roads and valleys become stories. {location} ⛰️",
            "Standing here, scale reorganizes itself. You become small. The world becomes generous. {location}",
        ],
        PhotoCategory.WILDLIFE: [
            "We share this island. Moments like this remind us who was here first. {location} 🐢",
        ],
        PhotoCategory.PORTRAIT: [
            "Maui light does something to people. It reveals the version of you that the world deserves. {location} ✨",
        ],
        PhotoCategory.OTHER: [
            "Sometimes the camera finds something your eyes missed. {location}",
        ],
    },
    "informative": {
        PhotoCategory.OCEAN: [
            "Shot at f/8, 1/1000s to freeze the wave motion. The turquoise comes from sand reflected through shallow water. {location} 🌊",
            "Trade winds at 15 knots today — you can see the texture on the water surface. {location}",
        ],
        PhotoCategory.SUNSET: [
            "Golden hour started 18 minutes before sunset. The warm tones come from light passing through more atmosphere. {location} 🌅",
            "Shot at f/11 for starburst effect on the sun. ND filter to balance sky and foreground. {location}",
        ],
        PhotoCategory.BEACH: [
            "The sand here is coral-derived — that\'s why it stays cool even at midday. {location} 🏖️",
        ],
        PhotoCategory.LANDSCAPE: [
            "From sea level to 10,000ft in 20 miles — Maui has more climate zones than any other island. {location} ⛰️",
        ],
        PhotoCategory.WILDLIFE: [
            "Honu (Hawaiian green sea turtle) resting on the reef. They surface every 5-8 minutes. {location} 🐢",
        ],
        PhotoCategory.PORTRAIT: [
            "Golden hour portrait — natural reflector from the sand fills shadows naturally. {location} ✨",
        ],
        PhotoCategory.OTHER: [
            "Behind the scenes: sometimes the best shot is the one you almost didn\'t take. {location}",
        ],
    },
    "promotional": {
        PhotoCategory.OCEAN: [
            "This shot is available as a fine art print — link in bio. {location} 🌊 Which size would look best in your space?",
            "Bring Maui home. This ocean print starts at $45. DM for custom sizes. {location} 🌊",
        ],
        PhotoCategory.SUNSET: [
            "Imagine this on your wall. Fine art prints available — link in bio. {location} 🌅",
            "Sunset prints from $45. Limited edition large formats available. {location} 🌅",
        ],
        PhotoCategory.BEACH: [
            "Your daily reminder that paradise exists. Prints available — link in bio. {location} 🏖️",
        ],
        PhotoCategory.LANDSCAPE: [
            "Maui landscapes for your home or office. Prints from $45. {location} ⛰️",
        ],
        PhotoCategory.WILDLIFE: [
            "Bring a piece of Hawaiian wildlife home. Fine art prints available. {location} 🐢",
        ],
        PhotoCategory.PORTRAIT: [
            "Book your Maui portrait session — golden hour slots filling fast. DM for rates. {location} ✨",
        ],
        PhotoCategory.OTHER: [
            "Prints available — link in bio. {location}",
        ],
    },
    "storytelling": {
        PhotoCategory.OCEAN: [
            "I hiked 20 minutes down to this spot, not sure if the swell would cooperate. It did. {location} 🌊",
            "Third morning in a row at this beach. Today the ocean finally delivered. {location}",
        ],
        PhotoCategory.SUNSET: [
            "I almost packed up at 5:30. The sky was grey. Then at 6:15, this happened. {location} 🌅",
            "There\'s a 10-minute window where everything changes. I waited two hours for it. {location}",
        ],
        PhotoCategory.BEACH: [
            "Found this stretch of sand by accident. Stayed three hours. No regrets. {location} 🏖️",
        ],
        PhotoCategory.LANDSCAPE: [
            "Woke up at 3am. Drove an hour. Hiked in the dark. Watched the valley fill with light. {location} ⛰️",
        ],
        PhotoCategory.WILDLIFE: [
            "She swam right up to me, looked me in the eye, and then went back to napping. {location} 🐢",
        ],
        PhotoCategory.PORTRAIT: [
            "We picked this spot because of the light. We stayed because of the laughter. {location} ✨",
        ],
        PhotoCategory.OTHER: [
            "Not every shot makes the portfolio. But this one almost did. {location}",
        ],
    },
    "community": {
        PhotoCategory.OCEAN: [
            "What\'s your favorite Maui beach? Drop it below. 👇 {location} 🌊",
            "Ocean lovers — do you prefer calm days or when the swell is pumping? {location} 🌊",
        ],
        PhotoCategory.SUNSET: [
            "Rate this sunset 1-10. I\'m calling it a 9.5. {location} 🌅",
            "Where\'s your favorite sunset spot on Maui? {location}",
        ],
        PhotoCategory.BEACH: [
            "Tag someone you\'d take to this beach. {location} 🏖️",
        ],
        PhotoCategory.LANDSCAPE: [
            "Haleakala or West Maui Mountains — which view? {location} ⛰️",
        ],
        PhotoCategory.WILDLIFE: [
            "Have you ever swum with honu? Share your story below. {location} 🐢",
        ],
        PhotoCategory.PORTRAIT: [
            "What\'s your go-to golden hour pose? {location} ✨",
        ],
        PhotoCategory.OTHER: [
            "What catches your eye in this photo? {location}",
        ],
    },
    "minimal": {
        PhotoCategory.OCEAN: ["Maui blue. {location} 🌊", "Saltwater therapy. {location}"],
        PhotoCategory.SUNSET: ["Golden hour. {location} 🌅", "Sky on fire. {location}"],
        PhotoCategory.BEACH: ["Paradise. {location} 🏖️", "Sand and salt. {location}"],
        PhotoCategory.LANDSCAPE: ["Above the clouds. {location} ⛰️", "Valley views. {location}"],
        PhotoCategory.WILDLIFE: ["Island resident. {location} 🐢", "Aloha, honu. {location}"],
        PhotoCategory.PORTRAIT: ["Golden light. {location} ✨", "Maui magic. {location}"],
        PhotoCategory.OTHER: ["Maui. {location}"],
    },
}


# ──────────────────── CTA Templates ──────────────────────────────────────

CTA_TEMPLATES: dict[str, list[str]] = {
    "sell": [
        "Prints available — link in bio.",
        "Shop this print at the link in bio.",
        "DM for print inquiries.",
        "Limited edition prints available now.",
    ],
    "engage": [
        "Double tap if you love Maui! ❤️",
        "Tag a friend who needs to see this.",
        "Save this for your Maui trip!",
        "Comment your favorite Maui memory below.",
    ],
    "follow": [
        "Follow for daily Maui photography.",
        "New posts daily — follow along!",
        "Join the journey — follow for more.",
    ],
    "none": [""],
}


class CaptionStudio:
    """Generates, manages, and tests caption variants for social posts.

    SQLite table: caption_variants (tracks A/B test results)
    """

    MAX_CAPTION_LENGTH: dict[SocialPlatform, int] = {
        SocialPlatform.INSTAGRAM: 2200,
        SocialPlatform.FACEBOOK: 5000,
        SocialPlatform.PINTEREST: 500,
        SocialPlatform.TWITTER: 280,
    }

    def __init__(self, config: Config):
        self.config = config
        self._attribution: Optional["AttributionTracker"] = None

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/captions.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS caption_variants (
                id TEXT PRIMARY KEY,
                photo_id TEXT,
                platform TEXT,
                tone TEXT,
                caption TEXT,
                cta_type TEXT,
                post_id TEXT,
                engagement_score REAL,
                created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_cv_photo ON caption_variants(photo_id);
            CREATE INDEX IF NOT EXISTS idx_cv_tone ON caption_variants(tone);
        """)
        self._conn.commit()

    def set_attribution_tracker(self, tracker: "AttributionTracker") -> None:
        self._attribution = tracker

    # ──────────────────── Caption Generation ──────────────────────

    def generate_caption(
        self,
        photo: Photo,
        tone: str = "inspirational",
        platform: SocialPlatform | None = None,
        cta_type: str = "none",
    ) -> str:
        """Generate a single caption for a photo.

        Args:
            photo: The photo to caption.
            tone: One of inspirational, informative, promotional, storytelling, community, minimal.
            platform: Target platform for length optimization.
            cta_type: CTA category — sell, engage, follow, none.

        Returns:
            A caption string with location and CTA filled in.
        """
        tone_templates = CAPTION_TONES.get(tone, CAPTION_TONES["inspirational"])
        category_templates = tone_templates.get(photo.category, tone_templates[PhotoCategory.OTHER])

        template = random.choice(category_templates)
        location = photo.location or "Maui"
        caption = template.replace("{location}", location)

        # Add CTA
        if cta_type and cta_type != "none":
            ctas = CTA_TEMPLATES.get(cta_type, CTA_TEMPLATES["none"])
            cta = random.choice(ctas)
            if cta:
                caption = f"{caption}\\n\\n{cta}"

        # Truncate for platform
        if platform:
            max_len = self.MAX_CAPTION_LENGTH.get(platform, 2200)
            if len(caption) > max_len:
                caption = caption[:max_len - 3] + "..."

        return caption

    def generate_variants(
        self,
        photo: Photo,
        platform: SocialPlatform | None = None,
        tones: list[str] | None = None,
        cta_type: str = "engage",
        count: int = 3,
    ) -> list[dict]:
        """Generate multiple caption variants for A/B testing.

        Returns a list of dicts with tone, caption, cta_type, and estimated_hook_strength.
        """
        if tones is None:
            tones = ["inspirational", "storytelling", "community"]

        # Ensure we get variety — one per tone
        variants = []
        used_captions: set[str] = set()

        for tone in tones[:count]:
            caption = self.generate_caption(photo, tone, platform, cta_type)
            # Avoid exact duplicates
            attempts = 0
            while caption in used_captions and attempts < 3:
                caption = self.generate_caption(photo, tone, platform, cta_type)
                attempts += 1
            used_captions.add(caption)

            hook_strength = self._estimate_hook_strength(caption, tone)
            variants.append({
                "tone": tone,
                "caption": caption,
                "cta_type": cta_type,
                "hook_strength": hook_strength,
                "length": len(caption),
                "platform": platform.value if platform else "any",
            })

        return variants

    def _estimate_hook_strength(self, caption: str, tone: str) -> float:
        """Estimate the hook strength of a caption (0-100).

        WHY: Hook strength is the likelihood that the first line stops
        the scroll. Questions, numbers, and emotional openers score higher.
        """
        score = 50.0

        # Question marks boost engagement (community tone)
        if "?" in caption:
            score += 10

        # Numbers catch the eye
        if any(c.isdigit() for c in caption[:50]):
            score += 8

        # Emotional words
        emotional_words = ["love", "paradise", "grateful", "magic", "breathtaking",
                           "stop", "never", "always", "best", "first"]
        first_50 = caption[:50].lower()
        for word in emotional_words:
            if word in first_50:
                score += 5
                break

        # Short first line = better hook (stops the scroll)
        first_line = caption.split("\\n")[0]
        if len(first_line) <= 80:
            score += 8
        elif len(first_line) <= 120:
            score += 4

        # Tone-specific adjustments
        tone_boosts = {
            "community": 5,  # questions drive engagement
            "storytelling": 4,
            "minimal": 3,
            "promotional": -2,  # can feel salesy
            "informative": 2,
            "inspirational": 3,
        }
        score += tone_boosts.get(tone, 0)

        return max(0.0, min(100.0, score))

    # ──────────────────── A/B Test Tracking ───────────────────────

    def record_variant(
        self,
        photo_id: str,
        platform: SocialPlatform,
        tone: str,
        caption: str,
        cta_type: str = "none",
        post_id: str = "",
        engagement_score: float = 0.0,
    ) -> str:
        """Record a caption variant for A/B testing."""
        variant_id = f"cap-{photo_id}-{tone}-{int(datetime.now().timestamp())}"
        self._conn.execute(
            """INSERT INTO caption_variants
               (id, photo_id, platform, tone, caption, cta_type, post_id, engagement_score, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                variant_id, photo_id, platform.value, tone, caption,
                cta_type, post_id, engagement_score, datetime.now().isoformat(),
            ),
        )
        self._conn.commit()
        return variant_id

    def get_variant_performance(self) -> list[dict]:
        """Get A/B test performance by tone."""
        rows = self._conn.execute(
            """SELECT tone, COUNT(*) as count, AVG(engagement_score) as avg_engagement
               FROM caption_variants
               WHERE engagement_score > 0
               GROUP BY tone
               ORDER BY avg_engagement DESC""",
        ).fetchall()
        return [dict(r) for r in rows]

    def best_tone_for_platform(self, platform: SocialPlatform) -> str | None:
        """Return the historically best-performing tone for a platform."""
        rows = self._conn.execute(
            """SELECT tone, AVG(engagement_score) as avg_eng
               FROM caption_variants
               WHERE platform = ? AND engagement_score > 0
               GROUP BY tone
               ORDER BY avg_eng DESC
               LIMIT 1""",
            (platform.value,),
        ).fetchall()
        if rows:
            return rows[0]["tone"]
        return None

    # ──────────────────── Hook & CTA Generation ───────────────────

    def generate_hooks(self, photo: Photo, count: int = 3) -> list[str]:
        """Generate scroll-stopping hook lines for a photo."""
        hooks_by_category: dict[PhotoCategory, list[str]] = {
            PhotoCategory.OCEAN: [
                "Stop scrolling. Just look at this water.",
                "I couldn\'t believe the color when I got to the beach.",
                "The Pacific was showing off today.",
            ],
            PhotoCategory.SUNSET: [
                "Wait for it...",
                "The sky did THIS tonight.",
                "I almost went home before this happened.",
            ],
            PhotoCategory.BEACH: [
                "This is your sign to book the flight.",
                "Paradise exists and I have proof.",
                "Scroll-stopping? More like scroll-stopped.",
            ],
            PhotoCategory.LANDSCAPE: [
                "From above the clouds, everything looks different.",
                "Maui packs a planet into one island.",
                "This view is worth the 3am alarm.",
            ],
            PhotoCategory.WILDLIFE: [
                "She looked right at me.",
                "Maui\'s locals don\'t pay rent.",
                "A moment with a honu.",
            ],
            PhotoCategory.PORTRAIT: [
                "Maui light hits different.",
                "Golden hour, golden company.",
                "This is what paradise looks like.",
            ],
            PhotoCategory.OTHER: [
                "Sometimes the camera sees what you missed.",
                "A moment worth keeping.",
            ],
        }
        category_hooks = hooks_by_category.get(photo.category, hooks_by_category[PhotoCategory.OTHER])
        return random.sample(category_hooks, min(count, len(category_hooks)))

    def suggest_cta(self, photo: Photo, platform: SocialPlatform, goal: str = "engage") -> str:
        """Suggest the best CTA for a photo+platform+goal combination."""
        ctas = CTA_TEMPLATES.get(goal, CTA_TEMPLATES["engage"])
        return random.choice(ctas)

    def close(self) -> None:
        self._conn.close()
