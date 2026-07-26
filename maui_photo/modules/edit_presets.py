"""Social media edit presets for the Maui Photographer Agent.

WHY: Consistent visual style is what makes a photographer\'s Instagram
feed recognizable. But applying the same manual edits to every photo is
tedious. This module provides one-click presets tuned for Maui photography
categories — vibrant ocean blues, warm sunset tones, crisp beach contrast —
that can be applied in batch and customized per platform.

PRESET CATEGORIES:
    - ocean_vibrant: Enhanced blues, boosted contrast, slightly cooled
    - sunset_warm: Warm temperature, lifted shadows, golden highlights
    - beach_crisp: High contrast, vibrant greens, clean whites
    - landscape_drama: Deep shadows, punched saturation, clarity boost
    - wildlife_natural: True-to-life colors, minimal adjustments
    - portrait_glow: Soft warmth, skin tone protection, subtle blur
    - moody_cloudy: Desaturated, cool tones, lifted blacks
    - bw_classic: Black and white with deep contrast

PLATFORM TUNING:
    Presets can be platform-adjusted. Instagram favors warm, high-saturation
    looks. Pinterest prefers bright, clean, aspirational tones. Twitter/X
    benefits from higher contrast for small-screen visibility.

DESIGN:
    EditPresets is pure-Python that generates preset parameter dicts. When
    Pillow is available, it can apply presets to actual images. In mock mode,
    it returns simulated results. The parameter dicts can also be exported
    for use in external editors (Lightroom, Darktable, etc.).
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


# ────────────────────── Conditional Pillow Import ────────────────────────
try:
    from PIL import Image, ImageEnhance, ImageFilter  # type: ignore
    _PIL_AVAILABLE = True
except ImportError:
    _PIL_AVAILABLE = False
    Image = None  # type: ignore
    ImageEnhance = None  # type: ignore
    ImageFilter = None  # type: ignore


# ──────────────────── Edit Presets ────────────────────────────────────────
#
# NOTE: Each preset is a dict of adjustment parameters on a -100 to +100 scale
# (matching Lightroom-style convention). 0 = no change. These are starting
# points — the photographer fine-tunes after applying.

PRESETS: dict[str, dict[str, Any]] = {
    "ocean_vibrant": {
        "name": "Ocean Vibrant",
        "description": "Enhanced blues, boosted contrast, slightly cooled",
        "category": PhotoCategory.OCEAN,
        "params": {
            "exposure": 5,
            "contrast": 20,
            "highlights": -15,
            "shadows": 15,
            "whites": 10,
            "blacks": -10,
            "saturation": 15,
            "vibrance": 25,
            "temperature": -8,
            "tint": 5,
            "clarity": 10,
            "dehaze": 10,
            "sharpness": 15,
        },
    },
    "sunset_warm": {
        "name": "Sunset Warm",
        "description": "Warm temperature, lifted shadows, golden highlights",
        "category": PhotoCategory.SUNSET,
        "params": {
            "exposure": 3,
            "contrast": 10,
            "highlights": -20,
            "shadows": 20,
            "whites": 5,
            "blacks": -5,
            "saturation": 10,
            "vibrance": 20,
            "temperature": 15,
            "tint": 5,
            "clarity": 5,
            "dehaze": 5,
            "sharpness": 10,
        },
    },
    "beach_crisp": {
        "name": "Beach Crisp",
        "description": "High contrast, vibrant greens, clean whites",
        "category": PhotoCategory.BEACH,
        "params": {
            "exposure": 5,
            "contrast": 25,
            "highlights": -10,
            "shadows": 10,
            "whites": 15,
            "blacks": -15,
            "saturation": 10,
            "vibrance": 20,
            "temperature": 0,
            "tint": 0,
            "clarity": 15,
            "dehaze": 10,
            "sharpness": 20,
        },
    },
    "landscape_drama": {
        "name": "Landscape Drama",
        "description": "Deep shadows, punched saturation, clarity boost",
        "category": PhotoCategory.LANDSCAPE,
        "params": {
            "exposure": -5,
            "contrast": 30,
            "highlights": -25,
            "shadows": 15,
            "whites": 10,
            "blacks": -20,
            "saturation": 20,
            "vibrance": 25,
            "temperature": -5,
            "tint": 0,
            "clarity": 25,
            "dehaze": 15,
            "sharpness": 20,
        },
    },
    "wildlife_natural": {
        "name": "Wildlife Natural",
        "description": "True-to-life colors, minimal adjustments",
        "category": PhotoCategory.WILDLIFE,
        "params": {
            "exposure": 3,
            "contrast": 10,
            "highlights": -10,
            "shadows": 10,
            "whites": 5,
            "blacks": -5,
            "saturation": 5,
            "vibrance": 10,
            "temperature": 0,
            "tint": 0,
            "clarity": 10,
            "dehaze": 5,
            "sharpness": 25,
        },
    },
    "portrait_glow": {
        "name": "Portrait Glow",
        "description": "Soft warmth, skin tone protection, subtle glow",
        "category": PhotoCategory.PORTRAIT,
        "params": {
            "exposure": 5,
            "contrast": 5,
            "highlights": -15,
            "shadows": 25,
            "whites": 5,
            "blacks": -5,
            "saturation": 5,
            "vibrance": 10,
            "temperature": 8,
            "tint": 3,
            "clarity": -5,
            "dehaze": 0,
            "sharpness": 10,
            "skin_tone_protection": True,
        },
    },
    "moody_cloudy": {
        "name": "Moody Cloudy",
        "description": "Desaturated, cool tones, lifted blacks",
        "category": PhotoCategory.OTHER,
        "params": {
            "exposure": -5,
            "contrast": 15,
            "highlights": -10,
            "shadows": 5,
            "whites": -5,
            "blacks": 10,
            "saturation": -15,
            "vibrance": -10,
            "temperature": -10,
            "tint": 0,
            "clarity": 15,
            "dehaze": 10,
            "sharpness": 10,
        },
    },
    "bw_classic": {
        "name": "B&W Classic",
        "description": "Black and white with deep contrast",
        "category": PhotoCategory.OTHER,
        "params": {
            "exposure": 0,
            "contrast": 30,
            "highlights": -20,
            "shadows": 15,
            "whites": 10,
            "blacks": -25,
            "saturation": -100,
            "vibrance": 0,
            "temperature": 0,
            "tint": 0,
            "clarity": 20,
            "dehaze": 10,
            "sharpness": 15,
            "black_and_white": True,
        },
    },
}


# ──────────────────── Platform Adjustments ────────────────────────────────
#
# WHY: Each platform displays images differently. Instagram\'s feed compresses
# aggressively — slightly higher contrast and saturation compensates. Pinterest
# favors bright, clean images. Twitter/X small-screen viewing benefits from
# extra contrast.

PLATFORM_ADJUSTMENTS: dict[SocialPlatform, dict[str, int]] = {
    SocialPlatform.INSTAGRAM: {
        "contrast": 5,
        "saturation": 5,
        "vibrance": 5,
        "sharpness": 5,
    },
    SocialPlatform.PINTEREST: {
        "exposure": 5,
        "contrast": 0,
        "saturation": 5,
        "whites": 5,
    },
    SocialPlatform.FACEBOOK: {
        "contrast": 3,
        "saturation": 3,
    },
    SocialPlatform.TWITTER: {
        "contrast": 8,
        "saturation": 3,
        "sharpness": 5,
    },
}


class EditPresets:
    """Social media edit presets for Maui photography.

    SQLite table: preset_history (tracks which presets were applied to which photos)
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/presets.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS preset_history (
                id TEXT PRIMARY KEY,
                photo_id TEXT,
                preset_name TEXT,
                platform TEXT,
                params_json TEXT,
                applied_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_ph_photo ON preset_history(photo_id);
            CREATE INDEX IF NOT EXISTS idx_ph_preset ON preset_history(preset_name);
        """)
        self._conn.commit()

    # ──────────────────── Preset Management ───────────────────────

    def list_presets(self) -> list[dict]:
        """List all available presets with metadata."""
        return [
            {
                "key": key,
                "name": p["name"],
                "description": p["description"],
                "category": p["category"].value,
            }
            for key, p in PRESETS.items()
        ]

    def get_preset(self, name: str) -> dict | None:
        """Get a specific preset by key name."""
        preset = PRESETS.get(name)
        if not preset:
            return None
        return {
            "key": name,
            "name": preset["name"],
            "description": preset["description"],
            "category": preset["category"].value,
            "params": dict(preset["params"]),
        }

    def recommend_preset(self, photo: Photo) -> str:
        """Recommend the best preset for a photo based on its category."""
        # Direct category match first
        for key, preset in PRESETS.items():
            if preset["category"] == photo.category:
                return key
        # Fallback
        return "moody_cloudy"

    def get_adjusted_params(
        self,
        preset_name: str,
        platform: SocialPlatform | None = None,
        intensity: float = 1.0,
    ) -> dict[str, Any]:
        """Get preset parameters with optional platform adjustments and intensity scaling.

        Args:
            preset_name: The preset key.
            platform: Apply platform-specific adjustments.
            intensity: Scale factor 0.0-1.0+ (1.0 = full preset, 0.5 = half strength).

        Returns:
            Dict of adjustment parameters.
        """
        preset = PRESETS.get(preset_name)
        if not preset:
            raise ValueError(f"Unknown preset: {preset_name}")

        params = dict(preset["params"])

        # Scale by intensity
        if intensity != 1.0:
            params = {
                k: (v * intensity if isinstance(v, (int, float)) and k != "skin_tone_protection" and k != "black_and_white" else v)
                for k, v in params.items()
            }

        # Apply platform adjustments
        if platform:
            adjustments = PLATFORM_ADJUSTMENTS.get(platform, {})
            for key, delta in adjustments.items():
                current = params.get(key, 0)
                params[key] = current + delta

        return params

    # ──────────────────── Application ─────────────────────────────

    def apply_preset(
        self,
        photo: Photo,
        preset_name: str,
        platform: SocialPlatform | None = None,
        intensity: float = 1.0,
        output_path: str | None = None,
    ) -> dict:
        """Apply a preset to a photo.

        In mock mode, returns simulated result. With Pillow, applies actual edits.
        """
        params = self.get_adjusted_params(preset_name, platform, intensity)
        preset = PRESETS.get(preset_name, {})

        result = {
            "photo_id": photo.id,
            "preset": preset_name,
            "preset_name": preset.get("name", preset_name),
            "platform": platform.value if platform else "any",
            "intensity": intensity,
            "params": params,
            "output_path": output_path or f"processed/{photo.id}_{preset_name}.jpg",
            "applied": False,
        }

        if self.config.mock_mode:
            result["applied"] = True
            result["mock"] = True
            result["message"] = f"Mock: Would apply {preset_name} to {photo.id}"
        elif _PIL_AVAILABLE and photo.file_path and Path(photo.file_path).exists():
            try:
                self._apply_with_pillow(photo, params, result["output_path"])
                result["applied"] = True
            except Exception as e:
                result["error"] = str(e)
                logger.error("Preset application failed: %s", e)
        else:
            result["applied"] = False
            result["error"] = "Pillow not available or file not found"

        # Record in history
        self._record_history(photo.id, preset_name, platform, params)
        return result

    def _apply_with_pillow(
        self,
        photo: Photo,
        params: dict[str, Any],
        output_path: str,
    ) -> None:
        """Apply edit parameters using Pillow."""
        img = Image.open(photo.file_path)

        # B&W conversion
        if params.get("black_and_white"):
            img = img.convert("L").convert("RGB")

        # Exposure / brightness
        exposure = params.get("exposure", 0)
        if exposure:
            enhancer = ImageEnhance.Brightness(img)
            img = enhancer.enhance(1.0 + exposure / 200.0)

        # Contrast
        contrast = params.get("contrast", 0)
        if contrast:
            enhancer = ImageEnhance.Contrast(img)
            img = enhancer.enhance(1.0 + contrast / 100.0)

        # Saturation
        saturation = params.get("saturation", 0)
        if saturation:
            enhancer = ImageEnhance.Color(img)
            img = enhancer.enhance(1.0 + saturation / 100.0)

        # Sharpness
        sharpness = params.get("sharpness", 0)
        if sharpness:
            enhancer = ImageEnhance.Sharpness(img)
            img = enhancer.enhance(1.0 + sharpness / 100.0)

        # Save
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out), quality=95)

    def _record_history(
        self,
        photo_id: str,
        preset_name: str,
        platform: SocialPlatform | None,
        params: dict,
    ) -> None:
        self._conn.execute(
            """INSERT INTO preset_history (id, photo_id, preset_name, platform, params_json, applied_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                f"ph-{photo_id}-{preset_name}-{int(datetime.now().timestamp())}",
                photo_id,
                preset_name,
                platform.value if platform else None,
                json.dumps(params),
                datetime.now().isoformat(),
            ),
        )
        self._conn.commit()

    # ──────────────────── Batch Operations ────────────────────────

    def batch_apply(
        self,
        photos: list[Photo],
        preset_name: str | None = None,
        platform: SocialPlatform | None = None,
        intensity: float = 1.0,
    ) -> list[dict]:
        """Apply a preset to multiple photos. Auto-selects preset per photo if not given."""
        results = []
        for photo in photos:
            p = preset_name or self.recommend_preset(photo)
            result = self.apply_preset(photo, p, platform, intensity)
            results.append(result)
        return results

    def export_params(self, preset_name: str, platform: SocialPlatform | None = None) -> str:
        """Export preset parameters as JSON for external editors."""
        params = self.get_adjusted_params(preset_name, platform)
        return json.dumps({
            "preset": preset_name,
            "platform": platform.value if platform else "any",
            "params": params,
        }, indent=2)

    def get_history(self, photo_id: str | None = None, limit: int = 50) -> list[dict]:
        """Get preset application history."""
        if photo_id:
            rows = self._conn.execute(
                "SELECT * FROM preset_history WHERE photo_id = ? ORDER BY applied_at DESC LIMIT ?",
                (photo_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM preset_history ORDER BY applied_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()
