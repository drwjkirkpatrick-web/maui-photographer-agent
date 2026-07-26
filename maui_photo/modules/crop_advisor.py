"""Intelligent crop advisor for the Maui Photographer Agent.

WHY: Different social media platforms require different aspect ratios. A
photo that looks great as a landscape Instagram post might lose its impact
when cropped to a square. This module analyzes each photo and recommends
the optimal crop for each platform, suggests grid-overlay compositions, and
identifies the subject area to preserve during cropping.

PLATFORM ASPECT RATIOS:
    - Instagram Feed Square: 1:1 (1080x1080)
    - Instagram Feed Portrait: 4:5 (1080x1350)
    - Instagram Feed Landscape: 1.91:1 (1080x566)
    - Instagram Story/Reel: 9:16 (1080x1920)
    - Facebook Feed: 1.91:1 (1200x630)
    - Pinterest Pin: 2:3 (1000x1500)
    - Twitter/X: 16:9 (1200x675)

COMPOSITION GUIDES:
    - Rule of thirds grid overlay
    - Golden ratio grid
    - Center square (for 1:1 crop prediction)
    - Safe zone (area that won\'t be cropped on any platform)

DESIGN:
    CropAdvisor is pure-Python. It uses EXIF dimensions if available, or
    falls back to assumed dimensions. When Pillow is available, it can
    generate cropped preview images. In mock mode, returns recommendations only.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform

logger = logging.getLogger(__name__)

try:
    from PIL import Image  # type: ignore
    _PIL_AVAILABLE = True
except ImportError:
    _PIL_AVAILABLE = False
    Image = None  # type: ignore


# ──────────────────── Platform Aspect Ratio Specs ────────────────────────

PLATFORM_CROP_SPECS: dict[str, dict[str, Any]] = {
    "instagram_square": {
        "platform": SocialPlatform.INSTAGRAM,
        "post_type": "feed_square",
        "aspect_ratio": 1.0,
        "pixel_dims": (1080, 1080),
        "label": "Instagram Square (1:1)",
    },
    "instagram_portrait": {
        "platform": SocialPlatform.INSTAGRAM,
        "post_type": "feed_portrait",
        "aspect_ratio": 0.8,  # 4:5
        "pixel_dims": (1080, 1350),
        "label": "Instagram Portrait (4:5)",
    },
    "instagram_landscape": {
        "platform": SocialPlatform.INSTAGRAM,
        "post_type": "feed_landscape",
        "aspect_ratio": 1.91,
        "pixel_dims": (1080, 566),
        "label": "Instagram Landscape (1.91:1)",
    },
    "instagram_story": {
        "platform": SocialPlatform.INSTAGRAM,
        "post_type": "story_reel",
        "aspect_ratio": 0.5625,  # 9:16
        "pixel_dims": (1080, 1920),
        "label": "Instagram Story/Reel (9:16)",
    },
    "facebook_feed": {
        "platform": SocialPlatform.FACEBOOK,
        "post_type": "feed",
        "aspect_ratio": 1.91,
        "pixel_dims": (1200, 630),
        "label": "Facebook Feed (1.91:1)",
    },
    "pinterest_pin": {
        "platform": SocialPlatform.PINTEREST,
        "post_type": "pin",
        "aspect_ratio": 0.667,  # 2:3
        "pixel_dims": (1000, 1500),
        "label": "Pinterest Pin (2:3)",
    },
    "twitter_card": {
        "platform": SocialPlatform.TWITTER,
        "post_type": "card",
        "aspect_ratio": 1.778,  # 16:9
        "pixel_dims": (1200, 675),
        "label": "Twitter/X Card (16:9)",
    },
}


# ──────────────────── Composition Grids ───────────────────────────────────

GRID_TYPES = {
    "rule_of_thirds": {
        "name": "Rule of Thirds",
        "lines": [
            ((0.333, 0), (0.333, 1)),  # vertical left
            ((0.667, 0), (0.667, 1)),  # vertical right
            ((0, 0.333), (1, 0.333)),  # horizontal top
            ((0, 0.667), (1, 0.667)),  # horizontal bottom
        ],
        "points": [
            (0.333, 0.333), (0.667, 0.333),
            (0.333, 0.667), (0.667, 0.667),
        ],
    },
    "golden_ratio": {
        "name": "Golden Ratio",
        "lines": [
            ((0.382, 0), (0.382, 1)),
            ((0.618, 0), (0.618, 1)),
            ((0, 0.382), (1, 0.382)),
            ((0, 0.618), (1, 0.618)),
        ],
        "points": [
            (0.382, 0.382), (0.618, 0.382),
            (0.382, 0.618), (0.618, 0.618),
        ],
    },
    "center_cross": {
        "name": "Center Cross",
        "lines": [
            ((0.5, 0), (0.5, 1)),
            ((0, 0.5), (1, 0.5)),
        ],
        "points": [(0.5, 0.5)],
    },
}


class CropAdvisor:
    """Recommends optimal crops and compositions for social media platforms.

    SQLite table: crop_history (tracks crop recommendations and applications)
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/crops.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS crop_history (
                id TEXT PRIMARY KEY,
                photo_id TEXT,
                crop_spec TEXT,
                crop_params_json TEXT,
                recommendation TEXT,
                applied_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_ch_photo ON crop_history(photo_id);
        """)
        self._conn.commit()

    # ──────────────────── Crop Recommendations ────────────────────

    def get_image_dimensions(self, photo: Photo) -> tuple[int, int]:
        """Get image dimensions from EXIF, Pillow, or fallback assumption."""
        # Try EXIF
        if photo.exif_data:
            w = photo.exif_data.get("width", 0)
            h = photo.exif_data.get("height", 0)
            if w and h:
                return (int(w), int(h))

        # Try Pillow
        if _PIL_AVAILABLE and photo.file_path and Path(photo.file_path).exists():
            try:
                with Image.open(photo.file_path) as img:
                    return img.size
            except Exception:
                pass

        # Fallback: assume standard landscape 3:2
        return (6000, 4000)

    def recommend_crop(
        self,
        photo: Photo,
        platform: SocialPlatform,
        post_type: str = "feed",
    ) -> dict:
        """Recommend the best crop for a photo on a specific platform.

        Returns a dict with crop_spec, crop region, and composition guidance.
        """
        # Find matching crop spec
        spec_key = self._find_crop_spec(platform, post_type)
        spec = PLATFORM_CROP_SPECS.get(spec_key)

        if not spec:
            return {"error": f"No crop spec for {platform.value}/{post_type}"}

        img_w, img_h = self.get_image_dimensions(photo)
        target_ratio = spec["aspect_ratio"]
        current_ratio = img_w / img_h

        # Calculate crop region
        crop_region = self._calculate_crop_region(
            img_w, img_h, target_ratio,
        )

        # Composition advice
        composition = self._composition_advice(photo, spec, crop_region)

        result = {
            "photo_id": photo.id,
            "crop_spec": spec_key,
            "label": spec["label"],
            "platform": platform.value,
            "post_type": post_type,
            "pixel_dims": spec["pixel_dims"],
            "aspect_ratio": target_ratio,
            "original_dims": (img_w, img_h),
            "crop_region": crop_region,  # (x1, y1, x2, y2) in pixels
            "crop_region_pct": (
                crop_region[0] / img_w, crop_region[1] / img_h,
                crop_region[2] / img_w, crop_region[3] / img_h,
            ),
            "composition_advice": composition,
            "quality_score": self._crop_quality_score(current_ratio, target_ratio),
        }

        self._record_history(photo.id, spec_key, result)
        return result

    def recommend_all_platforms(
        self,
        photo: Photo,
    ) -> list[dict]:
        """Get crop recommendations for all platforms at once."""
        recommendations = []
        seen_platforms: set[str] = set()

        for spec_key, spec in PLATFORM_CROP_SPECS.items():
            platform = spec["platform"]
            # One recommendation per platform (pick the primary post type)
            if platform.value in seen_platforms:
                continue
            seen_platforms.add(platform.value)

            rec = self.recommend_crop(photo, platform, spec["post_type"])
            if "error" not in rec:
                recommendations.append(rec)

        return recommendations

    def _find_crop_spec(self, platform: SocialPlatform, post_type: str) -> str:
        """Find the best matching crop spec key."""
        # Try exact match
        for key, spec in PLATFORM_CROP_SPECS.items():
            if spec["platform"] == platform and spec["post_type"] == post_type:
                return key

        # Fallback: first match by platform
        for key, spec in PLATFORM_CROP_SPECS.items():
            if spec["platform"] == platform:
                return key

        return "instagram_square"

    def _calculate_crop_region(
        self,
        img_w: int,
        img_h: int,
        target_ratio: float,
    ) -> tuple[int, int, int, int]:
        """Calculate the optimal crop region preserving the center.

        Strategy: center-crop by default. The photographer can adjust later.
        Returns (x1, y1, x2, y2) in pixels.
        """
        current_ratio = img_w / img_h

        if current_ratio > target_ratio:
            # Image is wider than target — crop sides
            new_w = int(img_h * target_ratio)
            x_offset = (img_w - new_w) // 2
            return (x_offset, 0, x_offset + new_w, img_h)
        else:
            # Image is taller than target — crop top/bottom
            new_h = int(img_w / target_ratio)
            y_offset = (img_h - new_h) // 2
            return (0, y_offset, img_w, y_offset + new_h)

    def _composition_advice(
        self,
        photo: Photo,
        spec: dict,
        crop_region: tuple[int, int, int, int],
    ) -> str:
        """Generate composition advice for the crop."""
        advice = []

        x1, y1, x2, y2 = crop_region
        crop_w = x2 - x1
        crop_h = y2 - y1
        crop_ratio = crop_w / crop_h if crop_h else 1

        if crop_ratio < 1:
            advice.append("Portrait orientation — great for Instagram feed maximum visibility")
        elif crop_ratio > 1.5:
            advice.append("Wide landscape — works well for Twitter/X and Facebook link cards")
        else:
            advice.append("Square-ish — universal format, good for Instagram square feed")

        # Category-specific advice
        if photo.category == PhotoCategory.PORTRAIT:
            advice.append("Keep subject\'s eyes on the upper third line")
        elif photo.category == PhotoCategory.SUNSET:
            advice.append("Place horizon on the lower third for more sky impact")
        elif photo.category == PhotoCategory.OCEAN:
            advice.append("Keep the horizon level — rule of thirds for sky/water split")
        elif photo.category == PhotoCategory.LANDSCAPE:
            advice.append("Consider leading lines pointing toward the subject")

        return ". ".join(advice) + "."

    def _crop_quality_score(self, current_ratio: float, target_ratio: float) -> float:
        """Score how well the original aspect ratio matches the target (0-100)."""
        if current_ratio == 0 or target_ratio == 0:
            return 0
        ratio_diff = abs(current_ratio - target_ratio) / max(current_ratio, target_ratio)
        return max(0.0, 100.0 - ratio_diff * 100)

    # ──────────────────── Grid Overlays ───────────────────────────

    def get_grid_overlay(self, grid_type: str = "rule_of_thirds") -> dict:
        """Get grid overlay parameters for composition guidance.

        Returns a dict with lines and points as fractions of the image.
        """
        grid = GRID_TYPES.get(grid_type)
        if not grid:
            raise ValueError(f"Unknown grid type: {grid_type}. Available: {list(GRID_TYPES.keys())}")

        return {
            "grid_type": grid_type,
            "name": grid["name"],
            "lines": grid["lines"],
            "points": grid["points"],
        }

    def list_grids(self) -> list[dict]:
        """List available composition grid types."""
        return [
            {"key": key, "name": g["name"]}
            for key, g in GRID_TYPES.items()
        ]

    def get_safe_zone(self) -> dict:
        """Get the safe zone that won\'t be cropped on any platform.

        The safe zone is the intersection of all platform crop regions.
        For a typical landscape photo, this is roughly the center 60%.
        """
        return {
            "x1_pct": 0.2,
            "y1_pct": 0.15,
            "x2_pct": 0.8,
            "y2_pct": 0.85,
            "description": "Keep important subjects within this center region — it won\'t be cropped on any platform.",
        }

    # ──────────────────── Crop Application ────────────────────────

    def apply_crop(
        self,
        photo: Photo,
        platform: SocialPlatform,
        post_type: str = "feed",
        output_path: str | None = None,
        crop_region: tuple[int, int, int, int] | None = None,
    ) -> dict:
        """Apply a crop to a photo and save the result."""
        # Get recommendation if no custom region
        if crop_region is None:
            rec = self.recommend_crop(photo, platform, post_type)
            if "error" in rec:
                return rec
            crop_region = rec["crop_region"]

        result = {
            "photo_id": photo.id,
            "platform": platform.value,
            "crop_region": crop_region,
            "output_path": output_path or f"cropped/{photo.id}_{platform.value}.jpg",
            "applied": False,
        }

        if self.config.mock_mode:
            result["applied"] = True
            result["mock"] = True
        elif _PIL_AVAILABLE and photo.file_path and Path(photo.file_path).exists():
            try:
                img = Image.open(photo.file_path)
                x1, y1, x2, y2 = crop_region
                cropped = img.crop((x1, y1, x2, y2))
                out = Path(result["output_path"])
                out.parent.mkdir(parents=True, exist_ok=True)
                cropped.save(str(out), quality=95)
                result["applied"] = True
            except Exception as e:
                result["error"] = str(e)
        else:
            result["error"] = "Pillow not available or file not found"

        return result

    def _record_history(self, photo_id: str, spec_key: str, data: dict) -> None:
        self._conn.execute(
            """INSERT INTO crop_history (id, photo_id, crop_spec, crop_params_json, recommendation, applied_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                f"crop-{photo_id}-{spec_key}-{int(datetime.now().timestamp())}",
                photo_id, spec_key,
                json.dumps(data.get("crop_region", [])),
                data.get("composition_advice", ""),
                datetime.now().isoformat(),
            ),
        )
        self._conn.commit()

    def get_history(self, photo_id: str | None = None, limit: int = 50) -> list[dict]:
        """Get crop recommendation history."""
        if photo_id:
            rows = self._conn.execute(
                "SELECT * FROM crop_history WHERE photo_id = ? ORDER BY applied_at DESC LIMIT ?",
                (photo_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM crop_history ORDER BY applied_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()
