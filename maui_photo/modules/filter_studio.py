"""Advanced filter studio for the Maui Photographer Agent.

WHY: Beyond global adjustments (exposure, contrast, saturation), social media
photos benefit from localized filters — gradient filters for sky darkening,
radial filters for subject spotlighting, split toning for cinematic color
grading, and vignettes for focus drawing. This module provides those tools
in a pure-Python interface that works with or without Pillow.

FILTER TYPES:
    - gradient: Linear gradient filter (top-to-bottom or bottom-to-top).
      Common use: darken overexposed skies while keeping foreground bright.
    - radial: Circular gradient centered on a point.
      Common use: brighten a subject\'s face, draw attention to a focal point.
    - split_tone: Apply different color tones to shadows vs highlights.
      Common use: teal-orange cinematic look (cool shadows, warm highlights).
    - vignette: Darken or lighten edges to draw focus to center.
      Common use: portrait focus, dramatic landscape edges.
    - selective: Apply adjustments to a rectangular region only.
      Common use: brighten a specific area without affecting the rest.

DESIGN:
    FilterStudio generates filter parameter dicts and (when Pillow is available)
    applies them to actual images. In mock mode, returns simulated results.
    Parameters can be combined and chained for complex looks.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform

logger = logging.getLogger(__name__)

try:
    from PIL import Image, ImageEnhance, ImageDraw, ImageFilter  # type: ignore
    _PIL_AVAILABLE = True
except ImportError:
    _PIL_AVAILABLE = False
    Image = None  # type: ignore
    ImageEnhance = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFilter = None  # type: ignore


# ──────────────────── Split Tone Presets ──────────────────────────────────

SPLIT_TONE_PRESETS: dict[str, dict[str, Any]] = {
    "teal_orange": {
        "name": "Teal & Orange (Cinematic)",
        "description": "Cool teal shadows, warm orange highlights",
        "shadow_color": {"r": 0, "g": 80, "b": 100},
        "shadow_balance": 60,
        "highlight_color": {"r": 255, "g": 150, "b": 60},
        "highlight_balance": 60,
    },
    "matte_film": {
        "name": "Matte Film",
        "description": "Faded film look with warm shadows, cool highlights",
        "shadow_color": {"r": 80, "g": 60, "b": 50},
        "shadow_balance": 30,
        "highlight_color": {"r": 200, "g": 210, "b": 220},
        "highlight_balance": 20,
    },
    "maui_golden": {
        "name": "Maui Golden",
        "description": "Warm golden shadows, soft warm highlights",
        "shadow_color": {"r": 100, "g": 70, "b": 30},
        "shadow_balance": 40,
        "highlight_color": {"r": 255, "g": 200, "b": 100},
        "highlight_balance": 50,
    },
    "pacific_blue": {
        "name": "Pacific Blue",
        "description": "Deep blue shadows, bright cyan highlights",
        "shadow_color": {"r": 10, "g": 30, "b": 80},
        "shadow_balance": 50,
        "highlight_color": {"r": 150, "g": 200, "b": 230},
        "highlight_balance": 40,
    },
    "vintage_warm": {
        "name": "Vintage Warm",
        "description": "Warm vintage tones throughout",
        "shadow_color": {"r": 90, "g": 50, "b": 30},
        "shadow_balance": 40,
        "highlight_color": {"r": 255, "g": 220, "b": 180},
        "highlight_balance": 30,
    },
}


class FilterStudio:
    """Advanced filtering: gradient, radial, split tone, vignette, selective.

    SQLite table: filter_history (tracks applied filters)
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/filters.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS filter_history (
                id TEXT PRIMARY KEY,
                photo_id TEXT,
                filter_type TEXT,
                filter_name TEXT,
                params_json TEXT,
                applied_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_fh_photo ON filter_history(photo_id);
            CREATE INDEX IF NOT EXISTS idx_fh_type ON filter_history(filter_type);
        """)
        self._conn.commit()

    # ──────────────────── Gradient Filter ─────────────────────────

    def create_gradient_filter(
        self,
        direction: str = "top_down",
        exposure: float = -20,
        contrast: float = 10,
        saturation: float = 0,
        feather: float = 50,
    ) -> dict:
        """Create a gradient filter for sky/foreground adjustment.

        Args:
            direction: top_down (darken sky) or bottom_up (brighten foreground).
            exposure: Exposure adjustment in the filtered region (-100 to +100).
            contrast: Contrast adjustment in the filtered region.
            saturation: Saturation adjustment.
            feather: Blending softness (0=hard edge, 100=very soft).

        Returns:
            Filter parameter dict.
        """
        return {
            "type": "gradient",
            "direction": direction,
            "exposure": exposure,
            "contrast": contrast,
            "saturation": saturation,
            "feather": feather,
        }

    # ──────────────────── Radial Filter ───────────────────────────

    def create_radial_filter(
        self,
        center_x: float = 0.5,
        center_y: float = 0.5,
        radius: float = 0.3,
        exposure: float = 15,
        contrast: float = 10,
        saturation: float = 5,
        invert: bool = False,
    ) -> dict:
        """Create a radial filter for subject spotlighting.

        Args:
            center_x, center_y: Center of the radial as a fraction of image (0.0-1.0).
            radius: Radius as a fraction of image width (0.0-1.0).
            exposure: Adjustment inside the radial.
            invert: If True, adjustment applies OUTSIDE the radial.
        """
        return {
            "type": "radial",
            "center_x": center_x,
            "center_y": center_y,
            "radius": radius,
            "exposure": exposure,
            "contrast": contrast,
            "saturation": saturation,
            "invert": invert,
        }

    # ──────────────────── Split Toning ────────────────────────────

    def list_split_tones(self) -> list[dict]:
        """List available split tone presets."""
        return [
            {
                "key": key,
                "name": st["name"],
                "description": st["description"],
            }
            for key, st in SPLIT_TONE_PRESETS.items()
        ]

    def get_split_tone(self, name: str) -> dict | None:
        """Get a split tone preset by name."""
        st = SPLIT_TONE_PRESETS.get(name)
        if not st:
            return None
        return {"type": "split_tone", **st}

    def create_custom_split_tone(
        self,
        shadow_color: dict[str, int],
        highlight_color: dict[str, int],
        shadow_balance: float = 50,
        highlight_balance: float = 50,
    ) -> dict:
        """Create a custom split tone."""
        return {
            "type": "split_tone",
            "name": "Custom",
            "description": "User-defined split tone",
            "shadow_color": shadow_color,
            "shadow_balance": shadow_balance,
            "highlight_color": highlight_color,
            "highlight_balance": highlight_balance,
        }

    # ──────────────────── Vignette ────────────────────────────────

    def create_vignette(
        self,
        amount: float = -30,
        midpoint: float = 50,
        feather: float = 50,
        shape: str = "round",
    ) -> dict:
        """Create a vignette filter.

        Args:
            amount: Negative darkens edges, positive brightens (-100 to +100).
            midpoint: Where the vignette starts (0=center, 100=edges).
            feather: Softness of the vignette edge (0=hard, 100=very soft).
            shape: "round" or "elliptical".
        """
        return {
            "type": "vignette",
            "amount": amount,
            "midpoint": midpoint,
            "feather": feather,
            "shape": shape,
        }

    # ──────────────────── Selective Filter ────────────────────────

    def create_selective_filter(
        self,
        region: tuple[float, float, float, float],
        exposure: float = 10,
        contrast: float = 5,
        saturation: float = 0,
    ) -> dict:
        """Create a selective (rectangular region) filter.

        Args:
            region: (x1, y1, x2, y2) as fractions of image (0.0-1.0).
            exposure, contrast, saturation: Adjustments within the region.
        """
        return {
            "type": "selective",
            "region": list(region),
            "exposure": exposure,
            "contrast": contrast,
            "saturation": saturation,
        }

    # ──────────────────── Apply Filters ───────────────────────────

    def apply_filter(
        self,
        photo: Photo,
        filter_params: dict,
        output_path: str | None = None,
    ) -> dict:
        """Apply a single filter to a photo."""
        result = {
            "photo_id": photo.id,
            "filter_type": filter_params.get("type", "unknown"),
            "params": filter_params,
            "output_path": output_path or f"filtered/{photo.id}_{filter_params['type']}.jpg",
            "applied": False,
        }

        if self.config.mock_mode:
            result["applied"] = True
            result["mock"] = True
        elif _PIL_AVAILABLE and photo.file_path and Path(photo.file_path).exists():
            try:
                self._apply_with_pillow(photo, filter_params, result["output_path"])
                result["applied"] = True
            except Exception as e:
                result["error"] = str(e)
        else:
            result["error"] = "Pillow not available or file not found"

        self._record_history(photo.id, filter_params.get("type", "unknown"),
                             filter_params.get("name", ""), filter_params)
        return result

    def apply_filter_stack(
        self,
        photo: Photo,
        filters: list[dict],
        output_path: str | None = None,
    ) -> dict:
        """Apply multiple filters in sequence to a photo."""
        results = []
        current_photo = photo
        current_path = photo.file_path

        for i, f in enumerate(filters):
            out = output_path if i == len(filters) - 1 else f"filtered/{photo.id}_step{i}.jpg"
            r = self.apply_filter(current_photo, f, out)
            results.append(r)
            if not r.get("applied"):
                break
            # Update for next iteration
            current_photo = Photo(
                id=photo.id, title=photo.title, category=photo.category,
                file_path=r["output_path"],
            )

        return {
            "photo_id": photo.id,
            "filter_count": len(filters),
            "results": results,
            "output_path": results[-1]["output_path"] if results else "",
            "all_applied": all(r.get("applied") for r in results),
        }

    def _apply_with_pillow(
        self,
        photo: Photo,
        params: dict,
        output_path: str,
    ) -> None:
        """Apply a filter using Pillow."""
        img = Image.open(photo.file_path).convert("RGB")
        ftype = params.get("type")

        if ftype == "vignette":
            img = self._apply_vignette_pillow(img, params)
        elif ftype == "gradient":
            img = self._apply_gradient_pillow(img, params)
        elif ftype == "radial":
            img = self._apply_radial_pillow(img, params)
        elif ftype == "split_tone":
            img = self._apply_split_tone_pillow(img, params)

        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out), quality=95)

    def _apply_vignette_pillow(self, img, params):
        """Apply vignette using Pillow."""
        w, h = img.size
        amount = params.get("amount", -30) / 100.0
        midpoint = params.get("midpoint", 50) / 100.0
        feather = params.get("feather", 50) / 100.0

        # Create a radial gradient mask
        mask = Image.new("L", (w, h), 0)
        draw = ImageDraw.Draw(mask)
        max_dim = max(w, h)
        center = (w // 2, h // 2)

        steps = 50
        for i in range(steps):
            ratio = i / steps
            if ratio > midpoint:
                intensity = int(255 * amount * ((ratio - midpoint) / (1 - midpoint)))
                radius = int(max_dim * (1 - ratio * 0.3))
                draw.ellipse(
                    [center[0] - radius, center[1] - radius,
                     center[0] + radius, center[1] + radius],
                    fill=128 + intensity,
                )

        # Apply as overlay
        overlay = Image.new("RGB", (w, h), (0, 0, 0) if amount < 0 else (255, 255, 255))
        img = Image.composite(img, overlay, mask)
        return img

    def _apply_gradient_pillow(self, img, params):
        """Apply gradient filter using Pillow."""
        w, h = img.size
        direction = params.get("direction", "top_down")
        exposure = params.get("exposure", 0) / 100.0

        # Create gradient mask
        mask = Image.new("L", (w, h), 128)
        for y in range(h):
            ratio = y / h
            if direction == "top_down":
                val = int(128 + exposure * 255 * (1 - ratio))
            else:
                val = int(128 + exposure * 255 * ratio)
            for x in range(w):
                mask.putpixel((x, y), max(0, min(255, val)))

        overlay = Image.new("RGB", (w, h), (0, 0, 0) if exposure < 0 else (255, 255, 255))
        return Image.composite(img, overlay, mask)

    def _apply_radial_pillow(self, img, params):
        """Apply radial filter using Pillow (simplified)."""
        w, h = img.size
        cx = int(params.get("center_x", 0.5) * w)
        cy = int(params.get("center_y", 0.5) * h)
        radius = int(params.get("radius", 0.3) * max(w, h))
        exposure = params.get("exposure", 0) / 100.0

        mask = Image.new("L", (w, h), 128)
        draw = ImageDraw.Draw(mask)
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                     fill=int(128 + exposure * 127))

        overlay = Image.new("RGB", (w, h), (0, 0, 0) if exposure < 0 else (255, 255, 255))
        return Image.composite(img, overlay, mask)

    def _apply_split_tone_pillow(self, img, params):
        """Apply split toning using Pillow (simplified)."""
        shadow_color = params.get("shadow_color", {"r": 0, "g": 0, "b": 0})
        highlight_color = params.get("highlight_color", {"r": 255, "g": 255, "b": 255})

        # Convert to grayscale for luminance map
        gray = img.convert("L")

        # Create shadow overlay (dark areas)
        shadow_overlay = Image.new("RGB", img.size,
                                   (shadow_color["r"], shadow_color["g"], shadow_color["b"]))
        shadow_mask = gray.point(lambda x: 255 - x)  # invert: dark = high mask

        # Create highlight overlay
        highlight_overlay = Image.new("RGB", img.size,
                                      (highlight_color["r"], highlight_color["g"], highlight_color["b"]))
        highlight_mask = gray

        # Blend
        balance = params.get("shadow_balance", 50) / 100.0
        img = Image.blend(img, Image.composite(img, shadow_overlay, shadow_mask), balance * 0.3)
        balance_h = params.get("highlight_balance", 50) / 100.0
        img = Image.blend(img, Image.composite(img, highlight_overlay, highlight_mask), balance_h * 0.3)

        return img

    def _record_history(
        self,
        photo_id: str,
        filter_type: str,
        filter_name: str,
        params: dict,
    ) -> None:
        self._conn.execute(
            """INSERT INTO filter_history (id, photo_id, filter_type, filter_name, params_json, applied_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                f"fh-{photo_id}-{filter_type}-{int(datetime.now().timestamp())}",
                photo_id, filter_type, filter_name,
                json.dumps(params), datetime.now().isoformat(),
            ),
        )
        self._conn.commit()

    def get_history(self, photo_id: str | None = None, limit: int = 50) -> list[dict]:
        """Get filter application history."""
        if photo_id:
            rows = self._conn.execute(
                "SELECT * FROM filter_history WHERE photo_id = ? ORDER BY applied_at DESC LIMIT ?",
                (photo_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM filter_history ORDER BY applied_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()
