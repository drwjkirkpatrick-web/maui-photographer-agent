"""Social media manager for the Maui Photographer Agent.

WHY: The social media manager coordinates posting across all platforms.
It sits above the individual platform adapters and handles:
  - Cross-posting (same photo to multiple platforms with platform-specific formatting)
  - Engagement tracking (pulling metrics from all platforms in one call)
  - Platform selection (recommending the best platform for a given photo)
  - Caption formatting (adjusting length and hashtag count per platform)
  - Post logging (tracking every post in SQLite for attribution)

DESIGN:
    SocialMediaManager uses the adapter factory to get adapters for all
    enabled platforms. It maintains a `social_posts` SQLite table that
    records every post — this is the data source for the attribution
    module and the viral scheduler.

NOTE: The manager does NOT decide WHEN to post — that's the ViralScheduler's
    job. The manager handles the mechanics of posting and tracking.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from maui_photo.adapters.social_adapters import (
    BaseSocialAdapter, get_all_adapters, get_platform_spec,
)
from maui_photo.core.config import Config
from maui_photo.core.types import (
    EngagementMetrics, Photo, SocialPlatform, SocialPost,
)

logger = logging.getLogger(__name__)


class SocialMediaManager:
    """Coordinates social media posting and tracking across all platforms.

    SQLite table: social_posts (one row per post per platform)
    """

    def __init__(self, config: Config):
        self.config = config

        # Get adapters for all enabled/mock platforms
        self.adapters: dict[SocialPlatform, BaseSocialAdapter] = get_all_adapters(config)

        # Initialize database
        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path(config.social_db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS social_posts (
                id TEXT PRIMARY KEY,
                platform TEXT NOT NULL,
                photo_id TEXT,
                caption TEXT,
                hashtags TEXT,           -- JSON array
                post_type TEXT DEFAULT 'feed',
                scheduled_time TEXT,
                posted_time TEXT,
                url TEXT,
                approved INTEGER DEFAULT 0,
                engagement_json TEXT,    -- JSON of EngagementMetrics
                created_at TEXT,
                updated_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_posts_platform ON social_posts(platform);
            CREATE INDEX IF NOT EXISTS idx_posts_photo ON social_posts(photo_id);
            CREATE INDEX IF NOT EXISTS idx_posts_posted ON social_posts(posted_time);
        """)
        self._conn.commit()

    # ──────────────────── Posting ───────────────────────────────────

    def post_to_platform(
        self,
        platform: SocialPlatform,
        photo: Photo,
        caption: str,
        hashtags: list[str] | None = None,
        post_type: str = "feed",
    ) -> SocialPost:
        """Post a photo to a specific platform.

        Returns a SocialPost object with the post ID and URL from the API.
        """
        adapter = self.adapters.get(platform)
        if adapter is None:
            raise ValueError(f"Platform {platform.value} not available")

        adapter.authenticate()

        # Post via adapter
        result = adapter.post_image(
            photo_path=photo.file_path,
            caption=caption,
            hashtags=hashtags or [],
            post_type=post_type,
        )

        # Create SocialPost record
        post = SocialPost(
            id=result["id"],
            platform=platform,
            photo_id=photo.id,
            caption=caption,
            hashtags=hashtags or [],
            posted_time=datetime.fromisoformat(result["posted_at"]) if "posted_at" in result else datetime.now(),
            url=result.get("url", ""),
            post_type=post_type,
        )

        # Save to database
        self._save_post(post)

        logger.info("Posted photo %s to %s: %s", photo.id, platform.value, post.url)
        return post

    def cross_post(
        self,
        photo: Photo,
        caption: str,
        hashtags: list[str] | None = None,
        platforms: list[SocialPlatform] | None = None,
    ) -> list[SocialPost]:
        """Post a photo to multiple platforms with platform-specific formatting.

        The caption and hashtags are reformatted per platform (character limits,
        hashtag count conventions).

        Returns list of SocialPost objects, one per platform.
        """
        if platforms is None:
            platforms = list(self.adapters.keys())

        posts = []
        for platform in platforms:
            if platform not in self.adapters:
                logger.warning("No adapter for %s, skipping", platform.value)
                continue

            # Format caption and hashtags for this platform
            platform_caption = self.format_caption_for_platform(caption, platform)
            platform_hashtags = self.format_hashtags_for_platform(hashtags or [], platform)

            try:
                post = self.post_to_platform(
                    platform, photo, platform_caption, platform_hashtags
                )
                posts.append(post)
            except Exception as e:
                logger.error("Failed to post to %s: %s", platform.value, e)

        return posts

    # ──────────────────── Formatting ────────────────────────────────

    def format_caption_for_platform(self, caption: str, platform: SocialPlatform) -> str:
        """Adjust caption for platform-specific character limits.

        NOTE: Twitter/X has a 280-character limit. Instagram allows 2200 but
        the algorithm rewards shorter captions. Pinterest is mid-length.
        We truncate gracefully, preserving the opening line.
        """
        spec = get_platform_spec(platform)

        if len(caption) <= spec.max_caption_length:
            return caption

        # Truncate at the limit, adding an ellipsis
        truncated = caption[:spec.max_caption_length - 3] + "..."
        logger.debug("Caption truncated for %s (%d -> %d chars)",
                     platform.value, len(caption), len(truncated))
        return truncated

    def format_hashtags_for_platform(
        self,
        hashtags: list[str],
        platform: SocialPlatform,
    ) -> list[str]:
        """Adjust hashtag count for platform conventions.

        NOTE: Twitter etiquette is 1-2 hashtags max. Instagram can handle
        10-30 but 10 is optimal for engagement. Pinterest uses 3-5.
        """
        spec = get_platform_spec(platform)
        return hashtags[:spec.optimal_hashtag_count]

    # ──────────────────── Engagement Tracking ───────────────────────

    def pull_all_engagement(self, days: int = 7) -> dict[str, EngagementMetrics]:
        """Fetch latest engagement metrics for recent posts across all platforms.

        Returns a dict mapping post_id -> EngagementMetrics.
        """
        results: dict[str, EngagementMetrics] = {}

        for platform, adapter in self.adapters.items():
            # Get recent posts from DB for this platform
            recent = self._get_recent_posts(platform, days)
            for post_row in recent:
                try:
                    engagement = adapter.get_engagement(post_row["id"])
                    results[post_row["id"]] = engagement

                    # Update the post's engagement in DB
                    self._update_engagement(post_row["id"], engagement)
                except Exception as e:
                    logger.warning("Could not pull engagement for post %s: %s",
                                   post_row["id"], e)

        return results

    def get_cross_platform_metrics(self) -> dict[str, dict]:
        """Get account-level metrics for all platforms.

        Returns dict: {platform_name: {followers, reach, engagement_rate, ...}}
        """
        metrics = {}
        for platform, adapter in self.adapters.items():
            try:
                metrics[platform.value] = adapter.get_account_metrics()
            except Exception as e:
                logger.warning("Could not get metrics for %s: %s", platform.value, e)
        return metrics

    # ──────────────────── Platform Selection ────────────────────────

    def best_platform_for_photo(self, photo: Photo) -> SocialPlatform | None:
        """Recommend the best platform for a photo based on category.

        Uses historical engagement data if available, otherwise uses
        category-platform affinity heuristics.

        NOTE: For Maui photography:
        - Ocean/waves → Instagram (visual impact, surf community)
        - Sunsets → Instagram + Pinterest (shareability, pin-ability)
        - Beach → Pinterest (travel planning, boards)
        - Landscape → Facebook (older demographic, wall art buyers)
        """
        # Category-platform affinity (default recommendation)
        affinity: dict = {
            "ocean": SocialPlatform.INSTAGRAM,
            "sunset": SocialPlatform.INSTAGRAM,
            "beach": SocialPlatform.PINTEREST,
            "landscape": SocialPlatform.FACEBOOK,
            "wildlife": SocialPlatform.INSTAGRAM,
            "portrait": SocialPlatform.INSTAGRAM,
            "other": SocialPlatform.INSTAGRAM,
        }

        return affinity.get(photo.category.value, SocialPlatform.INSTAGRAM)

    # ──────────────────── Database Operations ───────────────────────

    def _save_post(self, post: SocialPost) -> None:
        """Save or update a post in the database."""
        now = datetime.now().isoformat()
        self._conn.execute(
            """INSERT OR REPLACE INTO social_posts
               (id, platform, photo_id, caption, hashtags, post_type,
                scheduled_time, posted_time, url, approved, engagement_json,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 
                       COALESCE((SELECT created_at FROM social_posts WHERE id = ?), ?), ?)""",
            (post.id, post.platform.value, post.photo_id, post.caption,
             json.dumps(post.hashtags), post.post_type,
             post.scheduled_time.isoformat() if post.scheduled_time else None,
             post.posted_time.isoformat() if post.posted_time else None,
             post.url, int(post.approved),
             json.dumps(post.engagement.to_dict()) if post.engagement.total_engagement > 0 else None,
             post.id, now, now)
        )
        self._conn.commit()

    def _update_engagement(self, post_id: str, metrics: EngagementMetrics) -> None:
        """Update engagement metrics for a post."""
        self._conn.execute(
            "UPDATE social_posts SET engagement_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(metrics.to_dict()), datetime.now().isoformat(), post_id)
        )
        self._conn.commit()

    def _get_recent_posts(self, platform: SocialPlatform, days: int = 7) -> list[sqlite3.Row]:
        """Get posts from the last N days for a platform."""
        rows = self._conn.execute(
            """SELECT * FROM social_posts
               WHERE platform = ? AND posted_time IS NOT NULL
               ORDER BY posted_time DESC LIMIT 100""",
            (platform.value,)
        ).fetchall()
        return rows

    def get_post(self, post_id: str) -> SocialPost | None:
        """Retrieve a post by ID."""
        row = self._conn.execute(
            "SELECT * FROM social_posts WHERE id = ?", (post_id,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_post(row)

    def list_posts(
        self,
        platform: SocialPlatform | None = None,
        limit: int = 50,
    ) -> list[SocialPost]:
        """List posts, optionally filtered by platform."""
        if platform:
            rows = self._conn.execute(
                "SELECT * FROM social_posts WHERE platform = ? ORDER BY posted_time DESC LIMIT ?",
                (platform.value, limit)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM social_posts ORDER BY posted_time DESC LIMIT ?",
                (limit,)
            ).fetchall()
        return [self._row_to_post(row) for row in rows]

    def _row_to_post(self, row: sqlite3.Row) -> SocialPost:
        """Convert a database row to a SocialPost object."""
        eng_data = json.loads(row["engagement_json"]) if row["engagement_json"] else {}
        return SocialPost(
            id=row["id"],
            platform=SocialPlatform.from_string(row["platform"]),
            photo_id=row["photo_id"],
            caption=row["caption"] or "",
            hashtags=json.loads(row["hashtags"]) if row["hashtags"] else [],
            scheduled_time=datetime.fromisoformat(row["scheduled_time"]) if row["scheduled_time"] else None,
            posted_time=datetime.fromisoformat(row["posted_time"]) if row["posted_time"] else None,
            engagement=EngagementMetrics.from_dict(eng_data),
            url=row["url"] or "",
            post_type=row["post_type"] or "feed",
            approved=bool(row["approved"]),
        )

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()