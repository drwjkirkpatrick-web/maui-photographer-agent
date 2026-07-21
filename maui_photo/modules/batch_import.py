"""Batch import module for the Maui Photographer Agent.

WHY: Photographers come back from a shoot with dozens or hundreds of photos.
Manually adding each one to inventory is tedious. This module scans a folder,
extracts EXIF metadata, auto-detects categories, and bulk-imports everything
into the inventory.

AUTO-DETECTION:
    Category is detected from:
    1. EXIF tags/keywords (if present)
    2. Filename patterns (e.g., "sunset_001.jpg" → SUNSET)
    3. Folder name (e.g., "/ocean_shots/" → OCEAN)
    4. Fallback: OTHER, let the photographer reclassify

EXIF EXTRACTION:
    Uses Pillow (PIL) to read EXIF data — camera model, lens, focal length,
    aperture, shutter speed, ISO, GPS coordinates, date taken. If PIL is not
    available, falls back to filename-based metadata.

NOTE: In mock_mode, EXIF extraction returns simulated data so the import
    pipeline can be tested without real image files.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, date
from pathlib import Path
from typing import Any, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType

if TYPE_CHECKING:
    from maui_photo.modules.inventory import InventoryManager
    from maui_photo.modules.image_processor import ImageProcessor

logger = logging.getLogger(__name__)


# ──────────────────── Category Detection Patterns ────────────────────

# Filename → category mapping (case-insensitive)
FILENAME_PATTERNS: dict[PhotoCategory, list[str]] = {
    PhotoCategory.OCEAN: ["ocean", "wave", "sea", "pacific", "surf", "water", "reef", "coral"],
    PhotoCategory.SUNSET: ["sunset", "dusk", "golden", "twilight", "evening", "sundown"],
    PhotoCategory.BEACH: ["beach", "sand", "shore", "coast", "lagoon", "bay", "kapalua", "kaanapali", "makena"],
    PhotoCategory.LANDSCAPE: ["landscape", "mountain", "valley", "crater", "haleakala", "hana", "forest", "jungle"],
    PhotoCategory.WILDLIFE: ["wildlife", "turtle", "bird", "fish", "whale", "dolphin", "seal", "monk"],
    PhotoCategory.PORTRAIT: ["portrait", "people", "person", "face", "model", "family", "couple"],
}

# Folder name → category mapping
FOLDER_PATTERNS: dict[PhotoCategory, list[str]] = {
    PhotoCategory.OCEAN: ["ocean", "waves", "surf", "water"],
    PhotoCategory.SUNSET: ["sunset", "golden_hour", "dusk"],
    PhotoCategory.BEACH: ["beach", "shore", "coast"],
    PhotoCategory.LANDSCAPE: ["landscape", "mountain", "valley", "haleakala"],
    PhotoCategory.WILDLIFE: ["wildlife", "turtles", "whales", "birds"],
    PhotoCategory.PORTRAIT: ["portrait", "people", "models", "family"],
}

# Supported image extensions
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".tiff", ".tif", ".raw", ".cr2", ".arw"}


class BatchImporter:
    """Scans folders and bulk-imports photos into inventory.

    Workflow:
        1. Scan a directory for image files
        2. For each image: detect category, extract EXIF, create Photo object
        3. Bulk add to InventoryManager
        4. Return an import report
    """

    def __init__(self, config: Config):
        self.config = config
        self._inventory: "InventoryManager | None" = None
        self._image_processor: "ImageProcessor | None" = None

    def set_inventory(self, inv: "InventoryManager") -> None:
        self._inventory = inv

    def set_image_processor(self, ip: "ImageProcessor") -> None:
        self._image_processor = ip

    # ──────────────────── Folder Scanning ───────────────────────────

    def scan_folder(self, folder_path: str, recursive: bool = True) -> list[str]:
        """Scan a folder for image files. Returns list of file paths.

        Args:
            folder_path: Directory to scan
            recursive: If True, scans subdirectories too
        """
        folder = Path(folder_path)
        if not folder.exists() or not folder.is_dir():
            logger.warning("Folder not found: %s", folder_path)
            return []

        images: list[str] = []
        if recursive:
            for root, dirs, files in os.walk(folder):
                for f in files:
                    if Path(f).suffix.lower() in IMAGE_EXTENSIONS:
                        images.append(str(Path(root) / f))
        else:
            for f in folder.iterdir():
                if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS:
                    images.append(str(f))

        images.sort()
        logger.info("Scanned %s: found %d images", folder_path, len(images))
        return images

    # ──────────────────── Category Detection ────────────────────────

    def detect_category(
        self,
        file_path: str,
        exif_data: dict | None = None,
    ) -> PhotoCategory:
        """Auto-detect photo category from filename, folder, and EXIF.

        Priority:
            1. EXIF keywords/tags (most reliable if present)
            2. Filename patterns
            3. Parent folder name
            4. Fallback: OTHER
        """
        # 1. Check EXIF keywords
        if exif_data:
            keywords = str(exif_data.get("keywords", "")).lower()
            tags = str(exif_data.get("tags", "")).lower()
            combined = f"{keywords} {tags}"
            for category, patterns in FILENAME_PATTERNS.items():
                if any(p in combined for p in patterns):
                    return category

        # 2. Filename patterns
        filename = Path(file_path).stem.lower()
        for category, patterns in FILENAME_PATTERNS.items():
            if any(p in filename for p in patterns):
                return category

        # 3. Parent folder name
        parent_folder = Path(file_path).parent.name.lower()
        for category, patterns in FOLDER_PATTERNS.items():
            if any(p in parent_folder for p in patterns):
                return category

        # 4. Fallback
        return PhotoCategory.OTHER

    # ──────────────────── EXIF Extraction ───────────────────────────

    def extract_exif(self, file_path: str) -> dict:
        """Extract EXIF metadata from an image file.

        In mock_mode, returns simulated EXIF data.
        If PIL is available, reads real EXIF. Otherwise returns empty dict.
        """
        if self.config.mock_mode:
            return {
                "camera": "Sony A7IV",
                "lens": "24-70mm f/2.8",
                "focal_length": "35mm",
                "aperture": "f/8",
                "shutter_speed": "1/250",
                "iso": "100",
                "date_taken": date.today().isoformat(),
                "gps": None,
            }

        # Try PIL
        try:
            from PIL import Image as PILImage
            from PIL.ExifTags import TAGS

            img = PILImage.open(file_path)
            exif_raw = img._getexif()
            if not exif_raw:
                return {}

            exif_data: dict[str, Any] = {}
            for tag_id, value in exif_raw.items():
                tag = TAGS.get(tag_id, tag_id)
                exif_data[tag] = str(value) if not isinstance(value, (int, float, str)) else value

            # Normalize common fields
            return {
                "camera": exif_data.get("Model", ""),
                "lens": exif_data.get("LensModel", ""),
                "focal_length": str(exif_data.get("FocalLength", "")),
                "aperture": str(exif_data.get("FNumber", "")),
                "shutter_speed": str(exif_data.get("ExposureTime", "")),
                "iso": str(exif_data.get("ISOSpeedRatings", "")),
                "date_taken": str(exif_data.get("DateTimeOriginal", "")),
                "gps": None,  # GPS extraction is complex; placeholder
            }
        except ImportError:
            logger.debug("PIL not available — skipping EXIF extraction")
            return {}
        except Exception as e:
            logger.warning("EXIF extraction failed for %s: %s", file_path, e)
            return {}

    # ──────────────────── Import Workflow ───────────────────────────

    def import_folder(
        self,
        folder_path: str,
        recursive: bool = True,
        default_price: float | None = None,
        default_license: LicenseType = LicenseType.PRINT_ONLY,
        auto_status: str = "cataloged",
    ) -> dict:
        """Scan a folder and import all images into inventory.

        Returns an import report:
            {total_found, imported, skipped, errors, photos: list[Photo.to_dict()]}
        """
        report: dict[str, Any] = {
            "folder": folder_path,
            "total_found": 0,
            "imported": 0,
            "skipped": 0,
            "errors": [],
            "photos": [],
            "categories_detected": {},
        }

        # Scan for images
        images = self.scan_folder(folder_path, recursive)
        report["total_found"] = len(images)

        if not images:
            return report

        # Default price from config
        if default_price is None:
            default_price = self.config.get_price_for_size("8x10")

        # Process each image
        for img_path in images:
            try:
                photo = self._create_photo_from_file(
                    img_path, default_price, default_license, auto_status
                )

                # Add to inventory
                if self._inventory:
                    self._inventory.add_photo(photo)
                    report["imported"] += 1
                    report["photos"].append(photo.to_dict())

                    # Track category distribution
                    cat = photo.category.value
                    report["categories_detected"][cat] = report["categories_detected"].get(cat, 0) + 1
                else:
                    report["skipped"] += 1
                    report["errors"].append("No inventory manager connected")

            except Exception as e:
                report["skipped"] += 1
                report["errors"].append(f"{img_path}: {e}")
                logger.warning("Import failed for %s: %s", img_path, e)

        logger.info("Import complete: %d found, %d imported, %d skipped",
                    report["total_found"], report["imported"], report["skipped"])
        return report

    def _create_photo_from_file(
        self,
        file_path: str,
        price: float,
        license_type: LicenseType,
        status: str,
    ) -> Photo:
        """Create a Photo object from a file path with auto-detection."""
        # Extract EXIF
        exif_data = self.extract_exif(file_path)

        # Detect category
        category = self.detect_category(file_path, exif_data)

        # Generate ID from filename + timestamp
        file_stem = Path(file_path).stem
        photo_id = f"ph_{file_stem}_{int(datetime.now().timestamp())}"

        # Parse date taken from EXIF
        date_taken = None
        if exif_data.get("date_taken"):
            try:
                # EXIF dates are typically "YYYY:MM:DD HH:MM:SS"
                date_str = str(exif_data["date_taken"]).replace(":", "-", 2)
                date_taken = datetime.fromisoformat(date_str.split()[0]).date()
            except (ValueError, IndexError):
                pass

        # Create photo object
        photo = Photo(
            id=photo_id,
            title=file_stem.replace("_", " ").title(),
            category=category,
            file_path=file_path,
            tags=[],  # Could auto-generate from filename
            price=price,
            license_type=license_type,
            date_taken=date_taken,
            location="",  # Could extract from GPS
            exif_data=exif_data,
            status=status,
            created_at=datetime.now(),
        )

        return photo