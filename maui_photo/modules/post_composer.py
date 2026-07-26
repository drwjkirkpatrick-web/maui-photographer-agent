"""Multi-platform post composer for the Maui Photographer Agent.

WHY: Composing a social media post involves more than just a caption + photo.
Modern social posts include carousels (multi-photo), alt text for accessibility,
location tags, mentions, and platform-specific formatting. This module composes
complete post packages that can be sent to the social media manager for posting
or scheduled for later.

POST TYPES:
    - single: One photo + caption + hashtags
    - carousel: Multiple photos in a swipeable carousel (Instagram/Facebook)
    - story: Story format with stickers/text overlays
    - reel: Short video with music (from live_photo_converter output)

COMPOSER FEATURES:
    - Alt text generation for accessibility (auto from title/tags)
    - Location tag suggestions
    - Mention suggestions (collaborators, brands)
    - First-comment hashtags (Instagram best practice)
    - Cross-platform adaptation (same content, platform-optimized)
    - Draft saving and review queue

DESIGN:
    PostComposer is pure-Python with SQLite for draft management.
    It integrates with CaptionStudio, HashtagResearcher, and CropAdvisor
    when connected, but works standalone with sensible defaults.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, SocialPlatform, SocialPost

if TYPE_CHECKING:
    from maui_photo.modules.caption_studio import CaptionStudio
    from maui_photo.modules.hashtag_researcher import HashtagResearcher
    from maui_photo.modules.crop_advisor import CropAdvisor

logger = logging.getLogger(__name__)


class PostComposer:
    """Composes multi-platform social media post packages.

    SQLite tables: post_drafts, post_packages
    """

    def __init__(self, config: Config):
        self.config = config
        self._caption_studio: Optional["CaptionStudio"] = None
        self._hashtag_researcher: Optional["HashtagResearcher"] = None
        self._crop_advisor: Optional["CropAdvisor"] = None

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/post_composer.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS post_drafts (
                id TEXT PRIMARY KEY,
                photo_ids TEXT,       -- JSON array
                platform TEXT,
                post_type TEXT,
                caption TEXT,
                hashtags TEXT,        -- JSON array
                alt_text TEXT,
                location_tag TEXT,
                mentions TEXT,        -- JSON array
                first_comment TEXT,
                status TEXT DEFAULT 'draft',  -- draft, approved, posted, rejected
                created_at TEXT,
                updated_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_pd_status ON post_drafts(status);
            CREATE INDEX IF NOT EXISTS idx_pd_platform ON post_drafts(platform);

            CREATE TABLE IF NOT EXISTS post_packages (
                id TEXT PRIMARY KEY,
                draft_id TEXT,
                platforms TEXT,      -- JSON array
                packages_json TEXT,  -- per-platform post data
                created_at TEXT
            );
        """)
        self._conn.commit()

    def set_caption_studio(self, studio: "CaptionStudio") -> None:
        self._caption_studio = studio

    def set_hashtag_researcher(self, researcher: "HashtagResearcher") -> None:
        self._hashtag_researcher = researcher

    def set_crop_advisor(self, advisor: "CropAdvisor") -> None:
        self._crop_advisor = advisor

    # ──────────────────── Post Composition ────────────────────────

    def compose_post(
        self,
        photos: list[Photo],
        platform: SocialPlatform,
        caption: str = "",
        hashtags: list[str] | None = None,
        post_type: str = "single",
        tone: str = "inspirational",
        cta_type: str = "engage",
        location_tag: str = "",
        mentions: list[str] | None = None,
    ) -> dict:
        """Compose a complete social media post package.

        Args:
            photos: One or more photos (1 for single, 2-10 for carousel).
            platform: Target platform.
            caption: Custom caption. If empty, auto-generated via CaptionStudio.
            hashtags: Custom hashtags. If None, auto-researched.
            post_type: single, carousel, story, or reel.
            tone: Caption tone if auto-generating.
            cta_type: CTA type if auto-generating caption.
            location_tag: Location to tag in the post.
            mentions: User handles to mention.

        Returns:
            Post package dict with all elements ready for posting.
        """
        if not photos:
            raise ValueError("At least one photo is required")

        primary_photo = photos[0]

        # Auto-generate caption if not provided
        if not caption and self._caption_studio:
            caption = self._caption_studio.generate_caption(
                primary_photo, tone, platform, cta_type,
            )
        elif not caption:
            caption = f"Maui moments from {primary_photo.location or 'paradise'}."

        # Auto-research hashtags if not provided
        if hashtags is None:
            if self._hashtag_researcher:
                hashtags = self._hashtag_researcher.optimize_set(
                    primary_photo, platform,
                )
            else:
                hashtags = ["maui", "hawaii", "photography"]

        # Generate alt text for accessibility
        alt_text = self._generate_alt_text(primary_photo)

        # Auto-location tag
        if not location_tag and primary_photo.location:
            location_tag = primary_photo.location

        # First comment strategy (Instagram best practice)
        first_comment = ""
        if platform == SocialPlatform.INSTAGRAM and post_type == "feed":
            first_comment = " ".join(f"#{h.lstrip('#')}" for h in hashtags)
            # Keep caption clean — remove hashtags from caption for Instagram
            caption_clean = caption
        else:
            caption_clean = caption

        # Crop recommendations if advisor is connected
        crop_recs = []
        if self._crop_advisor and post_type in ("single", "carousel"):
            for photo in photos:
                rec = self._crop_advisor.recommend_crop(photo, platform)
                if "error" not in rec:
                    crop_recs.append(rec)

        package = {
            "draft_id": f"draft-{primary_photo.id}-{int(datetime.now().timestamp())}",
            "photos": [p.id for p in photos],
            "primary_photo": primary_photo.id,
            "platform": platform.value,
            "post_type": post_type,
            "caption": caption_clean,
            "hashtags": hashtags,
            "alt_text": alt_text,
            "location_tag": location_tag,
            "mentions": mentions or [],
            "first_comment": first_comment,
            "photo_count": len(photos),
            "crop_recommendations": crop_recs,
            "composed_at": datetime.now().isoformat(),
        }

        # Validate
        package["validation"] = self._validate_post(package)

        return package

    def compose_cross_platform(
        self,
        photos: list[Photo],
        platforms: list[SocialPlatform] | None = None,
        post_type: str = "single",
        tone: str = "inspirational",
        cta_type: str = "engage",
    ) -> dict:
        """Compose posts for multiple platforms from the same photos.

        Each platform gets its own optimized caption, hashtags, and crop.
        """
        if platforms is None:
            platforms = list(SocialPlatform)

        packages = {}
        for platform in platforms:
            pkg = self.compose_post(
                photos, platform,
                post_type=post_type,
                tone=tone,
                cta_type=cta_type,
            )
            packages[platform.value] = pkg

        return {
            "photo_count": len(photos),
            "platform_count": len(platforms),
            "packages": packages,
            "composed_at": datetime.now().isoformat(),
        }

    def compose_carousel(
        self,
        photos: list[Photo],
        platform: SocialPlatform = SocialPlatform.INSTAGRAM,
        tone: str = "storytelling",
        cta_type: str = "engage",
    ) -> dict:
        """Compose a multi-photo carousel post.

        WHY: Carousels get 3x more engagement than single posts on Instagram.
        This method creates a narrative flow across multiple photos.
        """
        if len(photos) < 2:
            raise ValueError("Carousel requires at least 2 photos")
        if len(photos) > 10:
            raise ValueError("Carousel supports max 10 photos")

        # Generate a narrative caption
        captions = []
        if self._caption_studio:
            for i, photo in enumerate(photos):
                if i == 0:
                    cap = self._caption_studio.generate_caption(photo, tone, platform, cta_type)
                else:
                    # Subsequent slides get shorter captions
                    cap = self._caption_studio.generate_caption(photo, "minimal", platform, "none")
                captions.append(cap)
        else:
            captions = [f"Slide {i+1}: {p.title}" for i, p in enumerate(photos)]

        # Main caption (first slide) + slide captions
        main_caption = captions[0]
        if len(captions) > 1:
            slide_text = " | ".join(captions[1:])
            main_caption = f"{main_caption}\n\nSwipe to see more →\n\n{slide_text}"

        # Hashtags for the set (based on first photo)
        if self._hashtag_researcher:
            hashtags = self._hashtag_researcher.optimize_set(photos[0], platform)
        else:
            hashtags = ["maui", "hawaii", "carousel"]

        # Alt text for each slide
        alt_texts = [self._generate_alt_text(p) for p in photos]

        return {
            "draft_id": f"carousel-{photos[0].id}-{int(datetime.now().timestamp())}",
            "post_type": "carousel",
            "platform": platform.value,
            "photo_count": len(photos),
            "photos": [p.id for p in photos],
            "main_caption": main_caption,
            "slide_captions": captions,
            "hashtags": hashtags,
            "alt_texts": alt_texts,
            "first_comment": " ".join(f"#{h.lstrip('#')}" for h in hashtags) if platform == SocialPlatform.INSTAGRAM else "",
            "composed_at": datetime.now().isoformat(),
        }

    # ──────────────────── Alt Text Generation ─────────────────────

    def _generate_alt_text(self, photo: Photo) -> str:
        """Generate accessibility alt text for a photo.

        WHY: Alt text is required for accessibility (screen readers) and
        also helps Instagram\'s algorithm understand image content.
        Format: [Subject/Category] photo at [location], [notable elements].
        """
        parts = [photo.category.value.replace("_", " ").title()]

        if photo.location:
            parts.append(f"at {photo.location}")

        if photo.tags:
            # Use up to 3 tags as descriptive elements
            tag_str = ", ".join(photo.tags[:3])
            parts.append(f"featuring {tag_str}")

        alt = " ".join(parts)
        if len(alt) > 125:
            alt = alt[:122] + "..."

        return alt

    # ──────────────────── Validation ──────────────────────────────

    def _validate_post(self, package: dict) -> dict:
        """Validate a post package against platform requirements."""
        issues = []
        platform = package.get("platform", "")
        caption = package.get("caption", "")
        hashtags = package.get("hashtags", [])

        # Caption length limits
        max_lengths = {
            "instagram": 2200, "facebook": 5000,
            "pinterest": 500, "twitter": 280,
        }
        max_len = max_lengths.get(platform, 2200)
        if len(caption) > max_len:
            issues.append(f"Caption exceeds {platform} limit ({len(caption)}/{max_len})")

        # Hashtag count limits
        max_tags = {
            "instagram": 30, "facebook": 10,
            "pinterest": 20, "twitter": 5,
        }
        max_t = max_tags.get(platform, 30)
        if len(hashtags) > max_t:
            issues.append(f"Too many hashtags for {platform} ({len(hashtags)}/{max_t})")

        # Carousel limit
        if package.get("post_type") == "carousel":
            pc = package.get("photo_count", 0)
            if pc > 10:
                issues.append("Carousels support max 10 photos")
            elif pc < 2:
                issues.append("Carousels need at least 2 photos")

        return {
            "valid": len(issues) == 0,
            "issues": issues,
        }

    # ──────────────────── Draft Management ────────────────────────

    def save_draft(self, package: dict) -> str:
        """Save a post package as a draft for later review."""
        draft_id = package.get("draft_id", f"draft-{int(datetime.now().timestamp())}")
        now = datetime.now().isoformat()

        self._conn.execute(
            """INSERT OR REPLACE INTO post_drafts
               (id, photo_ids, platform, post_type, caption, hashtags, alt_text,
                location_tag, mentions, first_comment, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)""",
            (
                draft_id,
                json.dumps(package.get("photos", [])),
                package.get("platform", ""),
                package.get("post_type", "single"),
                package.get("caption", package.get("main_caption", "")),
                json.dumps(package.get("hashtags", [])),
                package.get("alt_text", ""),
                package.get("location_tag", ""),
                json.dumps(package.get("mentions", [])),
                package.get("first_comment", ""),
                now, now,
            ),
        )
        self._conn.commit()
        return draft_id

    def get_draft(self, draft_id: str) -> dict | None:
        """Get a draft by ID."""
        row = self._conn.execute(
            "SELECT * FROM post_drafts WHERE id = ?", (draft_id,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["photo_ids"] = json.loads(d.get("photo_ids", "[]"))
        d["hashtags"] = json.loads(d.get("hashtags", "[]"))
        d["mentions"] = json.loads(d.get("mentions", "[]"))
        return d

    def list_drafts(self, status: str = "draft") -> list[dict]:
        """List drafts by status."""
        rows = self._conn.execute(
            "SELECT * FROM post_drafts WHERE status = ? ORDER BY created_at DESC",
            (status,),
        ).fetchall()
        results = []
        for row in rows:
            d = dict(row)
            d["photo_ids"] = json.loads(d.get("photo_ids", "[]"))
            d["hashtags"] = json.loads(d.get("hashtags", "[]"))
            results.append(d)
        return results

    def approve_draft(self, draft_id: str) -> bool:
        """Mark a draft as approved."""
        return self._update_draft_status(draft_id, "approved")

    def reject_draft(self, draft_id: str) -> bool:
        """Mark a draft as rejected."""
        return self._update_draft_status(draft_id, "rejected")

    def _update_draft_status(self, draft_id: str, status: str) -> bool:
        cursor = self._conn.execute(
            "UPDATE post_drafts SET status = ?, updated_at = ? WHERE id = ?",
            (status, datetime.now().isoformat(), draft_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def close(self) -> None:
        self._conn.close()
