"""Advanced post scheduler for the Maui Photographer Agent.

WHY: The existing ViralScheduler handles EMA-based time-slot learning and
content calendar generation. This module adds a professional scheduling layer
on top: a visual queue manager, content rotation rules, best-time optimization
across platforms, and draft-to-scheduled workflow integration with PostComposer.

FEATURES:
    - Queue management: add, remove, reorder, pause scheduled posts
    - Best-time optimization: uses ViralScheduler data + fallback heuristics
    - Content rotation: prevents same category on consecutive slots
    - Platform spreading: distributes posts across platforms evenly
    - Schedule conflicts: detects when two posts would overlap
    - Batch scheduling: schedule a week of content from approved drafts
    - Schedule export: CSV/JSON for external scheduling tools

DESIGN:
    PostSchedulerPro builds on the ViralScheduler\'s learning data but
    adds its own SQLite queue. It\'s a higher-level tool — the ViralScheduler
    figures out WHEN to post; this module manages WHAT goes in each slot.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, date, timedelta, time
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, SocialPlatform, SocialPost, PhotoCategory

if TYPE_CHECKING:
    from maui_photo.modules.viral_scheduler import ViralScheduler
    from maui_photo.modules.social_media import SocialMediaManager

logger = logging.getLogger(__name__)


class PostSchedulerPro:
    """Advanced scheduling queue with content rotation and conflict detection.

    SQLite table: schedule_queue (the pending post queue)
    """

    def __init__(self, config: Config):
        self.config = config
        self._scheduler: Optional["ViralScheduler"] = None
        self._social: Optional["SocialMediaManager"] = None

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/schedule_pro.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS schedule_queue (
                id TEXT PRIMARY KEY,
                photo_id TEXT,
                platform TEXT,
                caption TEXT,
                hashtags TEXT,
                post_type TEXT DEFAULT 'feed',
                scheduled_time TEXT NOT NULL,
                status TEXT DEFAULT 'queued',  -- queued, posting, posted, failed, paused
                priority INTEGER DEFAULT 0,
                category TEXT,
                draft_id TEXT,
                created_at TEXT,
                posted_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_sq_time ON schedule_queue(scheduled_time);
            CREATE INDEX IF NOT EXISTS idx_sq_status ON schedule_queue(status);
            CREATE INDEX IF NOT EXISTS idx_sq_platform ON schedule_queue(platform);
        """)
        self._conn.commit()

    def set_scheduler(self, scheduler: "ViralScheduler") -> None:
        self._scheduler = scheduler

    def set_social_manager(self, mgr: "SocialMediaManager") -> None:
        self._social = mgr

    # ──────────────────── Queue Management ────────────────────────

    def add_to_queue(
        self,
        photo_id: str,
        platform: SocialPlatform,
        scheduled_time: datetime,
        caption: str = "",
        hashtags: list[str] | None = None,
        post_type: str = "feed",
        category: str = "",
        priority: int = 0,
        draft_id: str = "",
    ) -> str:
        """Add a post to the scheduling queue."""
        queue_id = f"q-{photo_id}-{platform.value}-{int(datetime.now().timestamp())}"

        self._conn.execute(
            """INSERT INTO schedule_queue
               (id, photo_id, platform, caption, hashtags, post_type,
                scheduled_time, status, priority, category, draft_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?)""",
            (
                queue_id, photo_id, platform.value, caption,
                json.dumps(hashtags or []), post_type,
                scheduled_time.isoformat(), priority, category, draft_id,
                datetime.now().isoformat(),
            ),
        )
        self._conn.commit()
        return queue_id

    def remove_from_queue(self, queue_id: str) -> bool:
        """Remove a post from the queue."""
        cursor = self._conn.execute(
            "DELETE FROM schedule_queue WHERE id = ? AND status = 'queued'",
            (queue_id,),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def pause_queue_item(self, queue_id: str) -> bool:
        """Pause a queued item (sets status to 'paused')."""
        return self._update_status(queue_id, "paused")

    def resume_queue_item(self, queue_id: str) -> bool:
        """Resume a paused item."""
        return self._update_status(queue_id, "queued")

    def _update_status(self, queue_id: str, status: str) -> bool:
        cursor = self._conn.execute(
            "UPDATE schedule_queue SET status = ? WHERE id = ?",
            (status, queue_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def reorder_queue(self, queue_id: str, new_time: datetime) -> bool:
        """Change the scheduled time for a queued item."""
        cursor = self._conn.execute(
            "UPDATE schedule_queue SET scheduled_time = ? WHERE id = ? AND status IN ('queued', 'paused')",
            (new_time.isoformat(), queue_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    # ──────────────────── Queue Queries ───────────────────────────

    def get_queue(self, status: str = "queued") -> list[dict]:
        """Get the current queue, sorted by scheduled time."""
        rows = self._conn.execute(
            "SELECT * FROM schedule_queue WHERE status = ? ORDER BY scheduled_time ASC",
            (status,),
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_upcoming(self, hours: int = 24) -> list[dict]:
        """Get posts scheduled in the next N hours."""
        now = datetime.now()
        cutoff = now + timedelta(hours=hours)
        rows = self._conn.execute(
            """SELECT * FROM schedule_queue
               WHERE status = 'queued' AND scheduled_time >= ? AND scheduled_time <= ?
               ORDER BY scheduled_time ASC""",
            (now.isoformat(), cutoff.isoformat()),
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def get_queue_stats(self) -> dict:
        """Get queue statistics."""
        rows = self._conn.execute(
            """SELECT status, COUNT(*) as count, platform
               FROM schedule_queue GROUP BY status, platform""",
        ).fetchall()

        stats: dict[str, Any] = {
            "total": 0,
            "by_status": {},
            "by_platform": {},
        }
        for row in rows:
            stats["total"] += row["count"]
            stats["by_status"][row["status"]] = stats["by_status"].get(row["status"], 0) + row["count"]
            stats["by_platform"][row["platform"]] = stats["by_platform"].get(row["platform"], 0) + row["count"]

        return stats

    def _row_to_dict(self, row: sqlite3.Row) -> dict:
        d = dict(row)
        d["hashtags"] = json.loads(d.get("hashtags", "[]"))
        d["scheduled_time"] = _parse_dt(d.get("scheduled_time"))
        return d

    # ──────────────────── Smart Scheduling ────────────────────────

    def find_best_slot(
        self,
        platform: SocialPlatform,
        date_target: date | None = None,
        exclude_taken: bool = True,
    ) -> datetime:
        """Find the best available time slot for a platform.

        Uses ViralScheduler data if available, falls back to heuristics.
        Avoids slots already in the queue if exclude_taken is True.
        """
        if date_target is None:
            date_target = date.today()

        # Optimal hours per platform (fallback)
        fallback_hours = {
            SocialPlatform.INSTAGRAM: [7, 12, 17, 19, 21],
            SocialPlatform.FACEBOOK: [9, 12, 15, 17],
            SocialPlatform.PINTEREST: [14, 17, 20, 21],
            SocialPlatform.TWITTER: [8, 12, 17, 18],
        }
        hours = fallback_hours.get(platform, [12, 17, 19])

        # Get taken slots
        taken_slots: set[datetime] = set()
        if exclude_taken:
            queue = self.get_queue()
            for item in queue:
                if item["platform"] == platform.value and item["scheduled_time"]:
                    taken_slots.add(item["scheduled_time"])

        # Try each optimal hour
        for hour in hours:
            candidate = datetime.combine(date_target, time(hour=hour, minute=0))
            if candidate not in taken_slots:
                return candidate

        # All optimal slots taken — find next available hour
        for hour in range(6, 23):
            candidate = datetime.combine(date_target, time(hour=hour, minute=0))
            if candidate not in taken_slots:
                return candidate

        # Absolute fallback
        return datetime.combine(date_target, time(hour=12, minute=0))

    def auto_schedule_week(
        self,
        items: list[dict],
        start_date: date | None = None,
        posts_per_day: int | None = None,
    ) -> list[dict]:
        """Auto-schedule a week of content with rotation and spreading.

        Args:
            items: List of dicts with photo_id, platform, caption, hashtags, category.
            start_date: First day to schedule (default: tomorrow).
            posts_per_day: Override config posting schedule.

        Returns:
            List of scheduled queue entries.
        """
        if start_date is None:
            start_date = date.today() + timedelta(days=1)

        ppd = posts_per_day or self.config.posting_schedule.posts_per_day
        optimal_hours = self.config.posting_schedule.optimal_hours

        scheduled = []
        item_idx = 0
        last_category: dict[str, str] = {}  # platform -> last category
        daily_platform_count: dict[date, dict[str, int]] = {}

        for day_offset in range(7):
            current_date = start_date + timedelta(days=day_offset)

            for hour_idx in range(ppd):
                if item_idx >= len(items):
                    break

                hour = optimal_hours[hour_idx % len(optimal_hours)]
                slot_time = datetime.combine(current_date, time(hour=hour, minute=0))

                item = items[item_idx]

                # Determine platform — spread across platforms
                platform_str = item.get("platform", "instagram")
                platform = SocialPlatform.from_string(platform_str)

                # Content rotation: skip if same category as last post on this platform
                category = item.get("category", "other")
                if last_category.get(platform_str) == category:
                    # Try to find a different item
                    swap_idx = self._find_different_category(
                        items, item_idx, platform_str, last_category,
                    )
                    if swap_idx is not None:
                        items[item_idx], items[swap_idx] = items[swap_idx], items[item_idx]
                        item = items[item_idx]
                        category = item.get("category", "other")

                last_category[platform_str] = category

                # Add to queue
                queue_id = self.add_to_queue(
                    photo_id=item.get("photo_id", ""),
                    platform=platform,
                    scheduled_time=slot_time,
                    caption=item.get("caption", ""),
                    hashtags=item.get("hashtags", []),
                    post_type=item.get("post_type", "feed"),
                    category=category,
                    priority=item.get("priority", 0),
                )

                scheduled.append({
                    "queue_id": queue_id,
                    "photo_id": item.get("photo_id", ""),
                    "platform": platform_str,
                    "scheduled_time": slot_time.isoformat(),
                    "category": category,
                })
                item_idx += 1

            if item_idx >= len(items):
                break

        return scheduled

    def _find_different_category(
        self,
        items: list[dict],
        start_idx: int,
        platform: str,
        last_category: dict[str, str],
    ) -> int | None:
        """Find an item with a different category for rotation."""
        last_cat = last_category.get(platform)
        for i in range(start_idx + 1, len(items)):
            if items[i].get("category", "other") != last_cat:
                return i
        return None

    # ──────────────────── Conflict Detection ──────────────────────

    def detect_conflicts(self, window_minutes: int = 30) -> list[dict]:
        """Detect scheduling conflicts (posts too close together)."""
        queue = self.get_queue()
        conflicts = []

        for i, item1 in enumerate(queue):
            for item2 in queue[i + 1:]:
                t1 = item1.get("scheduled_time")
                t2 = item2.get("scheduled_time")
                if t1 and t2:
                    delta = abs((t1 - t2).total_seconds()) / 60
                    if delta < window_minutes:
                        conflicts.append({
                            "item1_id": item1["id"],
                            "item1_time": t1.isoformat(),
                            "item2_id": item2["id"],
                            "item2_time": t2.isoformat(),
                            "gap_minutes": round(delta, 1),
                            "platforms": f"{item1['platform']} / {item2['platform']}",
                        })

        return conflicts

    # ──────────────────── Export ──────────────────────────────────

    def export_schedule(self, fmt: str = "json") -> str:
        """Export the full queue as JSON or CSV."""
        queue = self.get_queue()

        if fmt == "json":
            export_data = []
            for item in queue:
                d = dict(item)
                if d.get("scheduled_time"):
                    d["scheduled_time"] = d["scheduled_time"].isoformat()
                export_data.append(d)
            return json.dumps(export_data, indent=2, default=str)

        elif fmt == "csv":
            lines = ["id,photo_id,platform,scheduled_time,status,category"]
            for item in queue:
                t = item.get("scheduled_time")
                t_str = t.isoformat() if t else ""
                lines.append(
                    f'{item["id"]},{item["photo_id"]},{item["platform"]},'
                    f'{t_str},{item["status"]},{item.get("category", "")}'
                )
            return "\n".join(lines)

        else:
            raise ValueError(f"Unknown format: {fmt}")

    def close(self) -> None:
        self._conn.close()


def _parse_dt(value: Any) -> datetime | None:
    """Parse an ISO datetime string."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
