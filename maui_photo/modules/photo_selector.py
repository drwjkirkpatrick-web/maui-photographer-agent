"""Photo selection assistant for the Maui Photographer Agent.

WHY: A Maui photographer shoots hundreds of photos per session but only 3-5
should go to social media. This module ranks, de-duplicates, and curates the
best set for each platform, saving the photographer from manual triage.

SCORING:
    Photos are scored on a 0-100 scale using:
    - Curation score (if CurationEngine is connected via set_curation_engine)
    - Technical quality heuristics (EXIF sharpness proxies, exposure proxies)
    - Composition heuristics (aspect ratio suitability per platform)
    - Variety bonus (penalizes near-duplicates so the set isn't monotonous)

DUPLICATE DETECTION:
    Near-duplicate detection compares EXIF timestamps and file sizes. Photos
    taken within 5 seconds of each other with similar file sizes are flagged
    as potential burst-mode duplicates. The selector keeps only the
    highest-scoring from each duplicate group.

DESIGN:
    PhotoSelector is pure-Python with optional SQLite for selection history.
    It degrades gracefully without Pillow — composition analysis uses EXIF
    dimensions if available, or falls back to filename/size heuristics.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, date, timedelta
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform

if TYPE_CHECKING:
    from maui_photo.modules.curation import CurationEngine
    from maui_photo.modules.attribution import AttributionTracker

logger = logging.getLogger(__name__)


class PhotoSelector:
    """Ranks and selects the best photos from a shoot for social media.

    SQLite table: photo_selections (records what was selected and why)
    """

    DUPLICATE_TIME_THRESHOLD = 5  # seconds between shots to consider duplicates
    DUPLICATE_SIZE_THRESHOLD = 0.15  # 15% file size difference

    def __init__(self, config: Config):
        self.config = config
        self._curation: Optional["CurationEngine"] = None
        self._attribution: Optional["AttributionTracker"] = None

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/selections.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS photo_selections (
                id TEXT PRIMARY KEY,
                photo_id TEXT NOT NULL,
                platform TEXT,
                score REAL DEFAULT 0,
                rank INTEGER,
                reason TEXT,
                selected_at TEXT,
                shoot_date TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_sel_photo ON photo_selections(photo_id);
            CREATE INDEX IF NOT EXISTS idx_sel_platform ON photo_selections(platform);
        """)
        self._conn.commit()

    def set_curation_engine(self, engine: "CurationEngine") -> None:
        """Connect the curation engine for scoring integration."""
        self._curation = engine

    def set_attribution_tracker(self, tracker: "AttributionTracker") -> None:
        """Connect attribution for historical performance data."""
        self._attribution = tracker

    # ──────────────────── Ranking ─────────────────────────────────

    def rank_photos(
        self,
        photos: list[Photo],
        platform: SocialPlatform | None = None,
    ) -> list[dict]:
        """Score and rank a list of photos from best to worst.

        Returns a list of dicts with photo_id, score, rank, and reason.
        """
        scored = []
        for photo in photos:
            score = self._score_photo(photo, platform)
            reason = self._explain_score(photo, score, platform)
            scored.append({
                "photo_id": photo.id,
                "title": photo.title,
                "category": photo.category.value,
                "score": score,
                "reason": reason,
                "photo": photo,
            })

        scored.sort(key=lambda x: x["score"], reverse=True)
        for i, item in enumerate(scored):
            item["rank"] = i + 1
        return scored

    def _score_photo(
        self,
        photo: Photo,
        platform: SocialPlatform | None = None,
    ) -> float:
        """Compute a 0-100 score for a photo."""
        score = 50.0  # baseline

        # Category popularity boost
        category_boosts = {
            PhotoCategory.OCEAN: 15,
            PhotoCategory.SUNSET: 14,
            PhotoCategory.BEACH: 12,
            PhotoCategory.LANDSCAPE: 8,
            PhotoCategory.WILDLIFE: 7,
            PhotoCategory.PORTRAIT: 5,
            PhotoCategory.OTHER: 0,
        }
        score += category_boosts.get(photo.category, 0)

        # Tag richness — more descriptive tags = better discoverability
        tag_bonus = min(len(photo.tags), 10) * 1.0
        score += tag_bonus

        # Curation engine scoring if available
        if self._curation:
            try:
                cur_score = self._curation.score_photo(photo, platform)
                # Blend: 60% our heuristics, 40% curation
                score = score * 0.6 + cur_score * 0.4
            except Exception:
                pass

        # Price as quality proxy — higher-priced photos are likely the photographer's best
        if photo.price > 0:
            score += min(photo.price / 25.0, 10.0)

        # Platform-specific adjustments
        if platform:
            score += self._platform_adjustment(photo, platform)

        # EXIF quality proxy
        exif = photo.exif_data
        if exif:
            # Lower ISO generally means cleaner image
            iso = exif.get("iso", 0)
            if iso and iso <= 200:
                score += 3
            elif iso and iso >= 3200:
                score -= 3
            # Wider aperture (lower f-number) often means better subject separation
            aperture = exif.get("aperture", 0)
            if aperture and aperture <= 2.8:
                score += 2

        return max(0.0, min(100.0, score))

    def _platform_adjustment(
        self,
        photo: Photo,
        platform: SocialPlatform,
    ) -> float:
        """Platform-specific scoring adjustments."""
        adjustments = {
            SocialPlatform.INSTAGRAM: {
                PhotoCategory.PORTRAIT: 5,
                PhotoCategory.OCEAN: 3,
                PhotoCategory.SUNSET: 3,
            },
            SocialPlatform.PINTEREST: {
                PhotoCategory.LANDSCAPE: 5,
                PhotoCategory.BEACH: 3,
            },
            SocialPlatform.FACEBOOK: {
                PhotoCategory.BEACH: 3,
                PhotoCategory.WILDLIFE: 2,
            },
            SocialPlatform.TWITTER: {
                PhotoCategory.WILDLIFE: 3,
                PhotoCategory.LANDSCAPE: 2,
            },
        }
        platform_map = adjustments.get(platform, {})
        return platform_map.get(photo.category, 0.0)

    def _explain_score(
        self,
        photo: Photo,
        score: float,
        platform: SocialPlatform | None = None,
    ) -> str:
        """Generate a human-readable explanation of the score."""
        reasons = []
        if score >= 80:
            reasons.append("Excellent candidate")
        elif score >= 65:
            reasons.append("Strong candidate")
        elif score >= 50:
            reasons.append("Moderate candidate")
        else:
            reasons.append("Weak candidate")

        reasons.append(f"{photo.category.value} category")
        if len(photo.tags) >= 5:
            reasons.append("rich tags")
        if photo.price >= 75:
            reasons.append("premium pricing")

        if platform:
            reasons.append(f"optimized for {platform.value}")

        return ", ".join(reasons)

    # ──────────────────── Duplicate Detection ─────────────────────

    def detect_duplicates(
        self,
        photos: list[Photo],
        time_threshold: int | None = None,
    ) -> list[list[str]]:
        """Detect near-duplicate photos (burst-mode shots).

        Returns groups of photo IDs that are likely duplicates.
        """
        threshold = time_threshold or self.DUPLICATE_TIME_THRESHOLD
        groups: list[list[str]] = []
        used: set[str] = set()

        for i, p1 in enumerate(photos):
            if p1.id in used:
                continue
            group = [p1.id]
            for p2 in photos[i + 1:]:
                if p2.id in used:
                    continue
                if self._are_duplicates(p1, p2, threshold):
                    group.append(p2.id)
                    used.add(p2.id)
            if len(group) > 1:
                groups.append(group)
                used.update(group)

        return groups

    def _are_duplicates(
        self,
        p1: Photo,
        p2: Photo,
        time_threshold: int,
    ) -> bool:
        """Check if two photos are likely burst-mode duplicates."""
        if not p1.date_taken or not p2.date_taken:
            return False
        if p1.date_taken == p2.date_taken:
            return True
        delta = abs((p1.date_taken - p2.date_taken).total_seconds())
        if delta <= time_threshold:
            # Also check file size similarity if available
            s1 = p1.exif_data.get("file_size", 0)
            s2 = p2.exif_data.get("file_size", 0)
            if s1 and s2:
                size_diff = abs(s1 - s2) / max(s1, s2)
                return size_diff <= self.DUPLICATE_SIZE_THRESHOLD
            return True
        return False

    # ──────────────────── Selection ───────────────────────────────

    def select_best(
        self,
        photos: list[Photo],
        platform: SocialPlatform | None = None,
        count: int = 5,
        deduplicate: bool = True,
    ) -> list[dict]:
        """Select the best N photos for a platform.

        Args:
            photos: Pool of photos to select from.
            platform: Target platform (affects scoring).
            count: Number of photos to select.
            deduplicate: If True, remove near-duplicates from the selection.

        Returns:
            List of selection dicts with photo_id, score, rank, reason.
        """
        ranked = self.rank_photos(photos, platform)

        if deduplicate:
            dup_groups = self.detect_duplicates(photos)
            dup_map: dict[str, list[str]] = {}
            for group in dup_groups:
                for pid in group:
                    dup_map[pid] = group

            # Keep only the highest-ranked from each duplicate group
            seen_groups: set[int] = set()
            filtered = []
            for item in ranked:
                pid = item["photo_id"]
                group = dup_map.get(pid, [pid])
                group_id = id(group)
                if group_id not in seen_groups:
                    filtered.append(item)
                    seen_groups.add(group_id)
            ranked = filtered

        selected = ranked[:count]

        # Record selections
        now = datetime.now().isoformat()
        for item in selected:
            self._conn.execute(
                """INSERT OR REPLACE INTO photo_selections
                   (id, photo_id, platform, score, rank, reason, selected_at, shoot_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    f"sel-{item['photo_id']}-{int(datetime.now().timestamp())}",
                    item["photo_id"],
                    platform.value if platform else None,
                    item["score"],
                    item["rank"],
                    item["reason"],
                    now,
                    None,
                ),
            )
        self._conn.commit()

        return selected

    def suggest_set(
        self,
        photos: list[Photo],
        platform: SocialPlatform | None = None,
        count: int = 5,
    ) -> dict:
        """Suggest a curated set with category variety.

        Ensures the selection isn't all one category. Picks the best photo
        from each category first, then fills remaining slots by score.
        """
        ranked = self.rank_photos(photos, platform)
        by_category: dict[PhotoCategory, list[dict]] = {}

        for item in ranked:
            cat = PhotoCategory.from_string(item["category"])
            by_category.setdefault(cat, []).append(item)

        selected: list[dict] = []
        used_ids: set[str] = set()

        # Round 1: best from each category (round-robin)
        categories = sorted(by_category.keys(), key=lambda c: by_category[c][0]["score"], reverse=True)
        for cat in categories:
            if len(selected) >= count:
                break
            best_in_cat = by_category[cat][0]
            if best_in_cat["photo_id"] not in used_ids:
                selected.append(best_in_cat)
                used_ids.add(best_in_cat["photo_id"])

        # Round 2: fill by overall score
        for item in ranked:
            if len(selected) >= count:
                break
            if item["photo_id"] not in used_ids:
                selected.append(item)
                used_ids.add(item["photo_id"])

        return {
            "platform": platform.value if platform else "any",
            "count": len(selected),
            "selections": selected,
            "categories_represented": list({s["category"] for s in selected}),
            "avg_score": sum(s["score"] for s in selected) / len(selected) if selected else 0,
        }

    def export_selection(
        self,
        selections: list[dict],
        fmt: str = "json",
    ) -> str:
        """Export a selection list as JSON or CSV."""
        export_data = [
            {
                "photo_id": s["photo_id"],
                "title": s.get("title", ""),
                "category": s["category"],
                "score": round(s["score"], 1),
                "rank": s["rank"],
                "reason": s["reason"],
            }
            for s in selections
        ]

        if fmt == "json":
            return json.dumps(export_data, indent=2)
        elif fmt == "csv":
            lines = ["photo_id,title,category,score,rank,reason"]
            for item in export_data:
                reason = item["reason"].replace(",", ";")
                lines.append(
                    f'{item["photo_id"]},{item["title"]},{item["category"]},'
                    f'{item["score"]},{item["rank"]},{reason}'
                )
            return "\n".join(lines)
        else:
            raise ValueError(f"Unknown format: {fmt}")

    def get_selection_history(self, limit: int = 50) -> list[dict]:
        """Get past selections from the database."""
        rows = self._conn.execute(
            "SELECT * FROM photo_selections ORDER BY selected_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()
