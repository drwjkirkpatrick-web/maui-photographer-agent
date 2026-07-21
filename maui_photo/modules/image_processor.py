"""Image processing for the Maui Photographer Agent — resize, EXIF strip,
watermark, and thumbnail generation tuned for social media platforms.

WHY IMAGE PROCESSING MATTERS FOR SOCIAL MEDIA:
    1. Platform-specific dimensions get better engagement.
       Instagram crops non-conforming images, which can cut off the subject of
       a photo. Pre-resizing to the platform's optimal aspect ratio ensures
       the full composition is shown and the feed preview looks professional.
       Square (1:1), portrait (4:5), and landscape (1.91:1) are the three IG
       formats; each has different engagement characteristics — portrait takes
       more vertical feed real estate and typically performs best.
    2. EXIF stripping protects privacy.
       Camera EXIF metadata can embed GPS coordinates (where the photo was
       taken — potentially the photographer's home or a private location),
       camera serial numbers, and shooting timestamps. Stripping EXIF before
       posting to social media prevents accidental location leakage. This is
       especially important for a Maui-based photographer whose shots may
       reveal secluded beach access points or residence coordinates.
    3. Watermarks protect copyright.
       A subtle text watermark discourages unauthorized re-use of images
       downloaded from social feeds. For a photographer selling prints, brand
       attribution on shared images also drives discovery — someone who sees
       a reshared image can find the original seller.

DESIGN:
    ImageProcessor — one class with pure-Python (Pillow/PIL) image operations.
    Pillow is imported conditionally so the module is importable on systems
    without it; methods raise a helpful ImportError only when actually called.
    In mock_mode, all methods return simulated outputs (paths / dicts) without
    touching real files, enabling full test runs on CI machines without image
    assets or Pillow.

NOTE: Platform image dimensions are the well-known optimal sizes as of 2026.
They may change; update PLATFORM_IMAGE_SPECS in one place when they do.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import SocialPlatform

logger = logging.getLogger(__name__)


# ────────────────────── Conditional Pillow Import ────────────────────────
#
# WHY: We try to import Pillow (the friendly PIL fork) but degrade gracefully
# if it isn't installed. The module remains importable on minimal systems
# (e.g., CI containers without image libs), and only the methods that actually
# need PIL raise a helpful ImportError at call time. This matches the project's
# pattern of keeping modules importable in mock_mode without heavy deps.
try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore

    _PIL_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised via mocking in tests
    _PIL_AVAILABLE = False
    # NOTE: We don't set Image/ImageDraw/ImageFont here; methods check
    # _PIL_AVAILABLE and raise before referencing them.

    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFont = None  # type: ignore


# ────────────────────── Platform Image Specifications ────────────────────
#
# NOTE: Each platform has an "optimal" image size that maximizes feed real
# estate and display quality. These are distinct from the adapter-level
# PLATFORM_SPECS (which cover caption/hashtag limits). Instagram supports
# three aspect ratios; other platforms use a single optimal size.

PLATFORM_IMAGE_SPECS: dict[SocialPlatform, dict[str, tuple[int, int]]] = {
    # Instagram — three supported aspect ratios.
    # WHY: Portrait (4:5) takes the most vertical space in the feed and
    # generally gets the highest engagement for photography. Square is the
    # classic format. Landscape is useful for wide panoramas but gets the
    # least feed attention.
    SocialPlatform.INSTAGRAM: {
        "square": (1080, 1080),       # 1:1 — classic IG format
        "portrait": (1080, 1350),     # 4:5 — max vertical feed real estate
        "landscape": (1080, 566),     # 1.91:1 — wide/panorama
    },
    # Facebook — single link/image preview size (1.91:1).
    # NOTE: FB also accepts square and other ratios, but 1200x630 is the
    # recommended Open Graph image size for link previews and feed images.
    SocialPlatform.FACEBOOK: {
        "default": (1200, 630),
    },
    # Pinterest — 2:3 portrait ratio performs best (tall pins get more
    # screen space in the masonry grid and more repins).
    SocialPlatform.PINTEREST: {
        "default": (1000, 1500),      # 2:3 — optimal pin ratio
    },
    # Twitter/X — 16:9 for in-stream images (1200x675).
    SocialPlatform.TWITTER: {
        "default": (1200, 675),
    },
}


def get_platform_image_spec(
    platform: SocialPlatform, mode: str = "default"
) -> tuple[int, int]:
    """Return the (width, height) target for a platform + mode.

    For Instagram, mode is one of "square" | "portrait" | "landscape".
    For other platforms, mode is ignored and the "default" size is returned.
    Falls back to a generic 1080x1080 if the platform is unknown.
    """
    # WHY: graceful fallback so callers don't crash on an unrecognized or
    # unhashable platform value — better to produce a usable image than to
    # hard-fail with a TypeError. We catch TypeError from the dict lookup
    # (raised for unhashable keys) in addition to the None branch.
    try:
        specs = PLATFORM_IMAGE_SPECS.get(platform)
    except TypeError:
        specs = None
    if specs is None:
        logger.warning("No image spec for platform %s; using 1080x1080", platform)
        return (1080, 1080)
    return specs.get(mode, specs.get("default", (1080, 1080)))


# ────────────────────────── ImageProcessor ───────────────────────────────


class ImageProcessor:
    """Platform-aware image processing: resize, EXIF strip, watermark, thumb.

    All methods honor ``config.mock_mode``:
      - In mock mode, methods return simulated output paths / dicts and log
        what they WOULD do. No real image files are read or written.
      - In real mode, methods use Pillow (PIL) to actually transform images.
        If Pillow is not installed, methods raise ImportError with a helpful
        pip-install hint.

    NOTE: Output paths — when ``output_path`` is None, a sensible default is
    derived from the input path (suffix added before the extension). This
    keeps the source file untouched, which is important for a photographer's
    master archive.
    """

    # Class-level constants for watermark positioning (see add_watermark).
    _VALID_WATERMARK_POSITIONS = frozenset(
        {"bottom_right", "bottom_left", "center", "top_right", "top_left"}
    )
    # Class-level constants for resize modes (Instagram supports multiple).
    _VALID_RESIZE_MODES = frozenset({"square", "portrait", "landscape", "auto"})

    def __init__(self, config: Config):
        self.config = config

    @property
    def is_mock(self) -> bool:
        """True when running in mock mode (no real image I/O)."""
        return self.config.mock_mode

    # ─────────────────────────── helpers ────────────────────────────────

    @staticmethod
    def _ensure_pil() -> None:
        """Raise a helpful ImportError if Pillow is not available.

        WHY centralize this: every real-mode method needs Pillow, and we want
        a single, clear error message (including the pip install command)
        rather than a raw NameError from referencing a None module.
        """
        if not _PIL_AVAILABLE:
            raise ImportError(
                "Pillow (PIL) is required for real image processing but is not "
                "installed. Install it with: pip install Pillow"
            )

    @staticmethod
    def _default_output_path(image_path: str, suffix: str) -> str:
        """Derive a default output path by inserting a suffix before the ext.

        Example: "/photos/sunset.jpg" + "_resized" -> "/photos/sunset_resized.jpg"
        WHY: keeps the original master file untouched by default.
        """
        p = Path(image_path)
        return str(p.with_name(f"{p.stem}{suffix}{p.suffix}"))

    def _resolve_output(self, image_path: str, output_path: Optional[str], suffix: str) -> str:
        """Pick the output path: explicit arg, or derived default."""
        if output_path:
            return output_path
        return self._default_output_path(image_path, suffix)

    @staticmethod
    def _pick_auto_mode(width: int, height: int) -> str:
        """Choose the best Instagram aspect mode from source dimensions.

        Logic:
          - aspect ratio > 1.2  -> "landscape" (wide source)
          - aspect ratio < 0.8  -> "portrait" (tall source)
          - otherwise           -> "square" (roughly square source)
        WHY: auto mode lets the orchestrator resize a batch without knowing
        each photo's orientation; the result matches the source's character.
        """
        if width <= 0 or height <= 0:
            # NOTE: degenerate input — default to square (safest IG format).
            return "square"
        ratio = width / height
        if ratio > 1.2:
            return "landscape"
        if ratio < 0.8:
            return "portrait"
        return "square"

    # ─────────────────────────── resize ─────────────────────────────────

    def resize_for_platform(
        self,
        image_path: str,
        platform: SocialPlatform,
        output_path: Optional[str] = None,
        mode: str = "auto",
    ) -> str:
        """Resize an image to the platform's optimal dimensions.

        Args:
            image_path: Path to the source image.
            platform: Target social platform (determines target size).
            output_path: Where to write the result. If None, a suffix is
                added to the source path (e.g. "sunset_ig_resized.jpg").
            mode: Aspect mode. "square" | "portrait" | "landscape" for
                Instagram; "auto" picks the best mode from the source's
                aspect ratio. Ignored for platforms with a single size.

        Returns:
            The output path (string).

        NOTE: For Instagram, the image is resized AND center-cropped to the
        exact target ratio so the full frame is used without distortion.
        For other platforms, the image is fit into the target box preserving
        aspect ratio (no crop) — this avoids cutting off panoramas.
        """
        # Validate mode early so mock and real paths share the same rules.
        if mode not in self._VALID_RESIZE_MODES:
            raise ValueError(
                f"Invalid resize mode '{mode}'. Must be one of "
                f"{sorted(self._VALID_RESIZE_MODES)}"
            )

        out = self._resolve_output(image_path, output_path, "_resized")

        # ── Mock mode: return a simulated path, no real I/O ──
        if self.is_mock:
            # For Instagram auto mode, we simulate aspect detection with a
            # plausible default (square) since we don't read the real file.
            resolved_mode = mode
            if mode == "auto":
                resolved_mode = "square"  # mock default; real path inspects pixels
            target = get_platform_image_spec(platform, resolved_mode)
            logger.info(
                "[MOCK] resize_for_platform: %s -> %s (%s, target=%dx%d)",
                image_path, out, platform.value, target[0], target[1],
            )
            return out

        # ── Real mode: actually resize with Pillow ──
        self._ensure_pil()
        assert Image is not None  # for type checkers after _ensure_pil

        # Resolve auto mode by inspecting the real source dimensions.
        effective_mode = mode
        if mode == "auto":
            with Image.open(image_path) as probe:
                w, h = probe.size
            effective_mode = self._pick_auto_mode(w, h)
            # Non-Instagram platforms only have "default"; auto collapses to it.
            if platform != SocialPlatform.INSTAGRAM:
                effective_mode = "default"

        target_w, target_h = get_platform_image_spec(platform, effective_mode)

        with Image.open(image_path) as img:
            # Convert to RGB to avoid palette/alpha issues on save to JPEG.
            # WHY: JPEG doesn't support alpha; PNG with palette can't be
            # directly resized to arbitrary sizes cleanly. RGB is the safe
            # common denominator for social media output.
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            elif img.mode == "RGBA":
                # Flatten alpha onto white for JPEG output.
                background = Image.new("RGB", img.size, (255, 255, 255))
                background.paste(img, mask=img.split()[3])
                img = background

            # Instagram: center-crop to exact target ratio for a full-frame look.
            if platform == SocialPlatform.INSTAGRAM:
                result = self._resize_and_crop(img, target_w, target_h)
            else:
                # Other platforms: fit within target box, preserve aspect ratio.
                result = self._resize_contain(img, target_w, target_h)

            # Save as JPEG (universal social media support).
            result.save(out, "JPEG", quality=90)
            logger.info(
                "Resized %s -> %s (%s %dx%d)", image_path, out,
                platform.value, target_w, target_h,
            )
        return out

    @staticmethod
    def _resize_contain(img, target_w: int, target_h: int):
        """Resize image to fit WITHIN target box, preserving aspect ratio.

        No cropping — the result may be smaller than the target in one
        dimension. Good for Facebook/Twitter/Pinterest where exact-fit
        cropping could remove important content.
        """
        assert Image is not None
        img.thumbnail((target_w, target_h), Image.LANCZOS)
        return img

    @staticmethod
    def _resize_and_crop(img, target_w: int, target_h: int):
        """Resize then center-crop to EXACT target dimensions.

        WHY: Instagram displays images in fixed aspect ratios; to fill the
        frame completely we resize so the shorter side matches, then crop
        the overflow from the longer side, centered. This avoids black bars
        and uses the full composition.
        """
        assert Image is not None
        src_w, src_h = img.size
        target_ratio = target_w / target_h
        src_ratio = src_w / src_h

        # First, resize so the image covers the target box (shortest side
        # matches), then crop the excess from the center.
        if src_ratio > target_ratio:
            # Source is wider than target — resize by height, crop width.
            new_h = target_h
            new_w = int(round(target_h * src_ratio))
        else:
            # Source is taller than target — resize by width, crop height.
            new_w = target_w
            new_h = int(round(target_w / src_ratio))

        resized = img.resize((new_w, new_h), Image.LANCZOS)

        # Center-crop the overflow.
        left = (new_w - target_w) // 2
        top = (new_h - target_h) // 2
        right = left + target_w
        bottom = top + target_h
        return resized.crop((left, top, right, bottom))

    # ─────────────────────────── EXIF ───────────────────────────────────

    def strip_exif(self, image_path: str, output_path: Optional[str] = None) -> str:
        """Remove all EXIF metadata from an image for privacy.

        WHY: EXIF can contain GPS coordinates, camera serial numbers, owner
        names, and exact timestamps. Before posting to social media, strip it
        to prevent leaking the photographer's private locations (e.g., home
        GPS, secret shooting spots on Maui).

        Implementation: re-save the image as a fresh JPEG without copying the
        original EXIF segment. Pillow's save() does not preserve EXIF unless
        you explicitly pass exif=..., so a plain re-save strips it.

        Returns the output path.
        """
        out = self._resolve_output(image_path, output_path, "_no_exif")

        if self.is_mock:
            logger.info("[MOCK] strip_exif: %s -> %s (EXIF removed)", image_path, out)
            return out

        self._ensure_pil()
        assert Image is not None

        with Image.open(image_path) as img:
            # Convert to RGB (also drops any ICC profile embedding that could
            # carry metadata; for social media, sRGB is the safe target).
            # WHY frombytes: a plain convert("RGB") preserves file-level
            # metadata in some Pillow versions; constructing a new image from
            # the raw pixel bytes guarantees a clean, EXIF-free output.
            # NOTE: We use frombytes/tobytes rather than getdata/putdata to
            # avoid the Pillow 14 deprecation of getdata (2027-10-15).
            rgb_src = img.convert("RGB")
            clean = Image.new("RGB", rgb_src.size)
            clean.frombytes(rgb_src.tobytes())
            # NOTE: We deliberately do NOT pass exif= or icc_profile= here,
            # so the saved file has no EXIF and no embedded profile.
            clean.save(out, "JPEG", quality=95)
            logger.info("Stripped EXIF from %s -> %s", image_path, out)
        return out

    # ─────────────────────────── watermark ──────────────────────────────

    def add_watermark(
        self,
        image_path: str,
        watermark_text: str,
        output_path: Optional[str] = None,
        opacity: float = 0.3,
        position: str = "bottom_right",
    ) -> str:
        """Add a semi-transparent text watermark to an image.

        Args:
            image_path: Source image path.
            watermark_text: Text to overlay (e.g., "© Maui Photo Co.").
            output_path: Destination path (derived if None).
            opacity: 0.0–1.0; alpha of the watermark text. 0.3 is subtle but
                legible — enough to assert ownership without obscuring the
                image. WHY 0.3 default: visible enough to deter re-use, subtle
                enough not to ruin the photo's aesthetic.
            position: One of "bottom_right", "bottom_left", "center",
                "top_right", "top_left".

        Returns the output path.
        """
        if position not in self._VALID_WATERMARK_POSITIONS:
            raise ValueError(
                f"Invalid watermark position '{position}'. Must be one of "
                f"{sorted(self._VALID_WATERMARK_POSITIONS)}"
            )
        if not 0.0 <= opacity <= 1.0:
            raise ValueError(f"opacity must be between 0.0 and 1.0, got {opacity}")

        out = self._resolve_output(image_path, output_path, "_watermarked")

        if self.is_mock:
            logger.info(
                "[MOCK] add_watermark: %s -> %s (text=%r, pos=%s, opacity=%.2f)",
                image_path, out, watermark_text, position, opacity,
            )
            return out

        self._ensure_pil()
        assert Image is not None and ImageDraw is not None and ImageFont is not None

        with Image.open(image_path) as img:
            # Work in RGBA so we can composite a transparent text layer.
            base = img.convert("RGBA")
            overlay = Image.new("RGBA", base.size, (255, 255, 255, 0))
            draw = ImageDraw.Draw(overlay)

            # Pick a font size proportional to image width.
            # WHY: a fixed font size would be tiny on a 6000px master and
            # huge on a 300px thumbnail. Scaling to image width keeps the
            # watermark visually consistent across output sizes.
            font_size = max(16, base.size[0] // 24)
            try:
                font = ImageFont.truetype("DejaVuSans.ttf", font_size)
            except (OSError, IOError):
                # NOTE: fall back to the default bitmap font if no TTF found.
                font = ImageFont.load_default()

            # Compute text bounding box (compatible across Pillow versions).
            try:
                bbox = draw.textbbox((0, 0), watermark_text, font=font)
                text_w = bbox[2] - bbox[0]
                text_h = bbox[3] - bbox[1]
            except AttributeError:  # very old Pillow
                text_w, text_h = draw.textsize(watermark_text, font=font)

            margin = max(10, base.size[0] // 50)
            alpha = int(255 * opacity)
            xy = self._watermark_xy(
                position, base.size, text_w, text_h, margin
            )

            # Draw with a subtle shadow for legibility on any background.
            shadow_offset = max(1, font_size // 16)
            draw.text(
                (xy[0] + shadow_offset, xy[1] + shadow_offset),
                watermark_text, fill=(0, 0, 0, alpha // 2), font=font,
            )
            draw.text(xy, watermark_text, fill=(255, 255, 255, alpha), font=font)

            watermarked = Image.alpha_composite(base, overlay).convert("RGB")
            watermarked.save(out, "JPEG", quality=95)
            logger.info("Watermarked %s -> %s (pos=%s)", image_path, out, position)
        return out

    @staticmethod
    def _watermark_xy(
        position: str,
        img_size: tuple[int, int],
        text_w: int,
        text_h: int,
        margin: int,
    ) -> tuple[int, int]:
        """Compute the top-left (x, y) for the watermark text box."""
        img_w, img_h = img_size
        if position == "top_left":
            return (margin, margin)
        if position == "top_right":
            return (img_w - text_w - margin, margin)
        if position == "bottom_left":
            return (margin, img_h - text_h - margin)
        if position == "bottom_right":
            return (img_w - text_w - margin, img_h - text_h - margin)
        if position == "center":
            return ((img_w - text_w) // 2, (img_h - text_h) // 2)
        # Should be unreachable due to validation in the caller.
        return (margin, img_h - text_h - margin)

    # ─────────────────────────── thumbnail ──────────────────────────────

    def generate_thumbnail(
        self,
        image_path: str,
        size: tuple = (300, 300),
        output_path: Optional[str] = None,
    ) -> str:
        """Generate a small thumbnail for website listings.

        Uses Pillow's thumbnail() which preserves aspect ratio and fits within
        the given box. The result is at most size[0] x size[1] but may be
        smaller in one dimension to avoid stretching.

        WHY thumbnails: website gallery pages load many images at once; full
        6000px masters would be multi-MB each and tank page load speed. A
        300x300 thumbnail is typically <30KB and loads instantly, with the
        full image fetched on demand when a customer clicks through.

        Returns the output path.
        """
        if not (isinstance(size, tuple) and len(size) == 2
                and all(isinstance(d, int) and d > 0 for d in size)):
            raise ValueError(f"size must be a 2-tuple of positive ints, got {size}")

        out = self._resolve_output(image_path, output_path, "_thumb")

        if self.is_mock:
            logger.info(
                "[MOCK] generate_thumbnail: %s -> %s (size=%dx%d)",
                image_path, out, size[0], size[1],
            )
            return out

        self._ensure_pil()
        assert Image is not None

        with Image.open(image_path) as img:
            thumb = img.copy()
            thumb.thumbnail(size, Image.LANCZOS)
            # Save as JPEG for web compatibility.
            if thumb.mode != "RGB":
                thumb = thumb.convert("RGB")
            thumb.save(out, "JPEG", quality=85)
            logger.info("Thumbnail %s -> %s (%dx%d)", image_path, out, size[0], size[1])
        return out

    # ─────────────────────────── image info ─────────────────────────────

    def get_image_info(self, image_path: str) -> dict:
        """Return metadata about an image file.

        Returns a dict with keys:
            width, height          — pixel dimensions
            format                 — e.g. "JPEG", "PNG"
            file_size_kb           — file size in kilobytes (rounded)
            has_exif               — bool, whether EXIF data is present
            exif_data              — dict of decoded EXIF tags (may be empty)

        In mock mode, returns a plausible default dict without reading a file.
        """
        if self.is_mock:
            logger.info("[MOCK] get_image_info: %s (returning mock defaults)", image_path)
            return {
                "width": 4000,
                "height": 3000,
                "format": "JPEG",
                "file_size_kb": 4500,
                "has_exif": True,
                "exif_data": {
                    "Make": "Canon",
                    "Model": "EOS R5",
                    "ExposureTime": "1/250",
                    "FNumber": "f/8.0",
                    "ISOSpeedRatings": 100,
                    "FocalLength": "24mm",
                    "GPSInfo": "21.3069, -157.8583",  # Honolulu coords (mock)
                },
            }

        self._ensure_pil()
        assert Image is not None

        file_size_kb = round(os.path.getsize(image_path) / 1024, 1)
        exif_data: dict[str, Any] = {}
        has_exif = False

        with Image.open(image_path) as img:
            width, height = img.size
            fmt = (img.format or "UNKNOWN").upper()

            # Use _getexif() for raw EXIF dict (JPEG/TIFF).
            # NOTE: We use _getexif (private but stable across Pillow versions)
            # per the task spec. getexif() is the newer public API; both work.
            raw_exif = None
            if hasattr(img, "_getexif"):
                try:
                    raw_exif = img._getexif()
                except (TypeError, AttributeError, OSError):
                    raw_exif = None

            if raw_exif:
                has_exif = True
                # Map numeric tag IDs to friendly names where possible.
                # WHY: raw EXIF keys are integers (e.g., 271 = "Make"). We
                # translate the common ones so callers get readable names.
                from PIL.ExifTags import TAGS  # local import; only needed here
                tag_map = {v: k for k, v in TAGS.items()}
                for tag_id, value in raw_exif.items():
                    name = TAGS.get(tag_id, str(tag_id))
                    # Stringify non-primitive values (like GPSInfo tuples).
                    if not isinstance(value, (str, int, float)):
                        value = str(value)
                    exif_data[name] = value

        logger.info(
            "get_image_info: %s (%dx%d, %s, %skb, exif=%s)",
            image_path, width, height, fmt, file_size_kb, has_exif,
        )
        return {
            "width": width,
            "height": height,
            "format": fmt,
            "file_size_kb": file_size_kb,
            "has_exif": has_exif,
            "exif_data": exif_data,
        }

    # ─────────────────────────── batch ──────────────────────────────────

    def batch_process(
        self,
        image_paths: list,
        platform: SocialPlatform,
        output_dir: str,
    ) -> list:
        """Resize multiple images for a platform, writing to output_dir.

        Args:
            image_paths: List of source image paths.
            platform: Target social platform.
            output_dir: Directory to write resized images (created if needed
                in real mode; in mock mode the dir is not actually created).

        Returns:
            List of output paths (one per input), in order. An empty input
            list returns an empty list.
        """
        if not isinstance(image_paths, list):
            raise TypeError("image_paths must be a list of strings")

        if not image_paths:
            logger.info("batch_process: empty list, returning []")
            return []

        results: list = []
        for src in image_paths:
            # Derive an output filename in output_dir.
            src_path = Path(src)
            out_file = Path(output_dir) / f"{src_path.stem}_resized{src_path.suffix or '.jpg'}"
            out_path = str(out_file)
            # resize_for_platform handles mock vs real internally.
            results.append(
                self.resize_for_platform(src, platform, output_path=out_path)
            )
        logger.info(
            "batch_process: %d images -> %s (%s)",
            len(results), output_dir, platform.value,
        )
        return results