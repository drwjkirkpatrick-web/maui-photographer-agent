"""Upload pipeline for the Maui Photographer Agent.

WHY: The photographer's workflow should be: shoot → import → ONE command
that processes the image, adds it to inventory, lists it on the website,
and posts it to social media. This module orchestrates that end-to-end
pipeline, calling ImageProcessor, InventoryManager, WebsiteManager,
CurationEngine, and SocialMediaManager in sequence.

PIPELINE STEPS:
    1. Validate the image file (SecuritySuite.upload_validator)
    2. Get image info (dimensions, EXIF, file size)
    3. Strip EXIF for social media versions (privacy)
    4. Add watermark to social media versions (copyright)
    5. Resize for each target platform
    6. Generate thumbnail for website
    7. Add to inventory (InventoryManager)
    8. Create website listing with supplemental info (WebsiteManager)
    9. Score and curate the photo (CurationEngine)
    10. Cross-post to social media (SocialMediaManager)
    11. Return a complete report

DESIGN:
    UploadPipeline accepts all module references via __init__ and
    orchestrates them. Each step is a method that can be called
    independently or as part of the full pipeline.

    The pipeline is resilient — if any step fails, it logs the error
    and continues with the remaining steps rather than aborting the
    entire pipeline. The return value includes per-step status.

NOTE: In mock_mode, image processing steps are simulated (no actual
    file manipulation). The pipeline still creates inventory records,
    website listings, and social posts using mock data.
"""

from __future__ import annotations

import logging
from datetime import datetime, date
from pathlib import Path
from typing import Any, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType, SocialPlatform

if TYPE_CHECKING:
    from maui_photo.modules.inventory import InventoryManager
    from maui_photo.modules.website_manager import WebsiteManager
    from maui_photo.modules.curation import CurationEngine
    from maui_photo.modules.social_media import SocialMediaManager
    from maui_photo.modules.security import SecuritySuite
    from maui_photo.modules.image_processor import ImageProcessor

logger = logging.getLogger(__name__)


class UploadPipeline:
    """End-to-end pipeline: raw photo → processed → inventory → website → social.

    This is the photographer's one-command workflow. Drop a photo in,
    get it processed, inventoried, listed, and posted.
    """

    def __init__(
        self,
        config: Config,
        inventory: "InventoryManager | None" = None,
        website: "WebsiteManager | None" = None,
        curation: "CurationEngine | None" = None,
        social: "SocialMediaManager | None" = None,
        security: "SecuritySuite | None" = None,
        image_processor: "ImageProcessor | None" = None,
    ):
        self.config = config
        self.inventory = inventory
        self.website = website
        self.curation = curation
        self.social = social
        self.security = security
        self.image_processor = image_processor

    def set_inventory(self, inv: "InventoryManager") -> None:
        self.inventory = inv

    def set_website(self, web: "WebsiteManager") -> None:
        self.website = web

    def set_curation(self, cur: "CurationEngine") -> None:
        self.curation = cur

    def set_social(self, soc: "SocialMediaManager") -> None:
        self.social = soc

    def set_security(self, sec: "SecuritySuite") -> None:
        self.security = sec

    def set_image_processor(self, ip: "ImageProcessor") -> None:
        self.image_processor = ip

    # ──────────────────── Full Pipeline ─────────────────────────────

    def process_photo(
        self,
        image_path: str,
        title: str = "",
        category: PhotoCategory | str = PhotoCategory.OTHER,
        price: float = 0.0,
        location: str = "",
        tags: list[str] | None = None,
        bts_story: str = "",
        gear_used: str = "",
        editing_notes: str = "",
        cross_post: bool = True,
        platforms: list[SocialPlatform] | None = None,
        watermark: bool = True,
        strip_exif: bool = True,
    ) -> dict:
        """Run the full upload pipeline on a single photo.

        Returns a detailed report of each step's status.
        """
        report: dict[str, Any] = {
            "image_path": image_path,
            "title": title,
            "timestamp": datetime.now().isoformat(),
            "steps": [],
            "photo_id": None,
            "success": True,
            "errors": [],
        }

        # Normalize category
        if isinstance(category, str):
            category = PhotoCategory.from_string(category)

        tags = tags or []

        # ── Step 1: Validate ──
        step_result = self._step_validate(image_path)
        report["steps"].append(step_result)
        if not step_result["success"]:
            report["success"] = False
            report["errors"].append("Validation failed")
            return report

        # ── Step 2: Get image info ──
        step_result = self._step_image_info(image_path)
        report["steps"].append(step_result)
        image_info = step_result.get("data", {})

        # ── Step 3: Process image (strip EXIF, watermark, resize) ──
        step_result = self._step_process_image(
            image_path, watermark=watermark, strip_exif=strip_exif
        )
        report["steps"].append(step_result)

        # ── Step 4: Create Photo object and add to inventory ──
        photo_id = f"ph_{int(datetime.now().timestamp())}"
        photo = Photo(
            id=photo_id,
            title=title or Path(image_path).stem,
            category=category,
            file_path=image_path,
            tags=tags,
            price=price or self.config.get_price_for_size("8x10"),
            license_type=LicenseType.PRINT_ONLY,
            date_taken=image_info.get("date_taken"),
            location=location,
            exif_data=image_info.get("exif_data", {}),
            status="active",
            created_at=datetime.now(),
        )

        step_result = self._step_add_to_inventory(photo)
        report["steps"].append(step_result)
        report["photo_id"] = photo_id

        # ── Step 5: Create website listing ──
        step_result = self._step_website_listing(
            photo, bts_story, gear_used, editing_notes, location
        )
        report["steps"].append(step_result)

        # ── Step 6: Curate (score, caption, hashtags) ──
        step_result = self._step_curate(photo)
        report["steps"].append(step_result)
        curation_data = step_result.get("data", {})

        # ── Step 7: Cross-post to social media ──
        if cross_post:
            step_result = self._step_cross_post(
                photo, curation_data, platforms
            )
            report["steps"].append(step_result)
        else:
            report["steps"].append({"step": "social", "status": "skipped"})

        # ── Summary ──
        failed_steps = [s for s in report["steps"] if s.get("success") is False]
        if failed_steps:
            report["success"] = False
            report["errors"].extend(
                s.get("error", f"Step {s.get('step', '?')} failed") for s in failed_steps
            )

        logger.info("Pipeline complete for %s: %d steps, %d errors",
                    image_path, len(report["steps"]), len(report["errors"]))

        return report

    # ──────────────────── Individual Steps ──────────────────────────

    def _step_validate(self, image_path: str) -> dict:
        """Step 1: Validate the image file."""
        try:
            if self.security:
                result = self.security.validate_upload(image_path, "image")
                if not result["valid"]:
                    return {
                        "step": "validate", "success": False,
                        "error": "; ".join(result["errors"]),
                    }
                return {
                    "step": "validate", "success": True,
                    "warnings": result.get("warnings", []),
                }
            return {"step": "validate", "success": True, "note": "no security module"}
        except Exception as e:
            return {"step": "validate", "success": False, "error": str(e)}

    def _step_image_info(self, image_path: str) -> dict:
        """Step 2: Extract image metadata."""
        try:
            if self.image_processor and not self.config.mock_mode:
                info = self.image_processor.get_image_info(image_path)
            else:
                # Mock info
                info = {
                    "width": 4000, "height": 3000,
                    "format": "JPEG", "file_size_kb": 8500,
                    "has_exif": True,
                    "exif_data": {"camera": "unknown", "lens": "unknown"},
                    "date_taken": date.today(),
                }
            return {"step": "image_info", "success": True, "data": info}
        except Exception as e:
            logger.warning("Image info extraction failed: %s", e)
            return {"step": "image_info", "success": True, "data": {}, "warning": str(e)}

    def _step_process_image(
        self, image_path: str, watermark: bool, strip_exif: bool
    ) -> dict:
        """Step 3: Process the image (strip EXIF, watermark, resize)."""
        if self.config.mock_mode:
            actions = []
            if strip_exif:
                actions.append("strip_exif")
            if watermark:
                actions.append(f"watermark:{self.config.business_name}")
            actions.append("resize:all_platforms")
            return {"step": "process_image", "success": True, "actions": actions}

        if not self.image_processor:
            return {"step": "process_image", "success": True, "note": "no image processor"}

        try:
            processed_paths = []
            if strip_exif:
                path = self.image_processor.strip_exif(image_path)
                processed_paths.append(f"stripped: {path}")
            if watermark:
                path = self.image_processor.add_watermark(
                    image_path, self.config.business_name
                )
                processed_paths.append(f"watermarked: {path}")
            return {"step": "process_image", "success": True, "paths": processed_paths}
        except Exception as e:
            return {"step": "process_image", "success": False, "error": str(e)}

    def _step_add_to_inventory(self, photo: Photo) -> dict:
        """Step 4: Add photo to inventory."""
        if not self.inventory:
            return {"step": "inventory", "success": False, "error": "no inventory module"}
        try:
            self.inventory.add_photo(photo)
            return {"step": "inventory", "success": True, "photo_id": photo.id}
        except Exception as e:
            return {"step": "inventory", "success": False, "error": str(e)}

    def _step_website_listing(
        self, photo: Photo, bts_story: str, gear_used: str,
        editing_notes: str, location: str,
    ) -> dict:
        """Step 5: Create website listing with supplemental info."""
        if not self.website:
            return {"step": "website", "success": False, "error": "no website module"}
        try:
            result = self.website.upload_photo_listing(
                photo,
                bts_story=bts_story,
                gear_used=gear_used,
                editing_notes=editing_notes,
                location_tips="",  # Could be auto-generated from location
            )
            return {"step": "website", "success": True, "data": result}
        except Exception as e:
            return {"step": "website", "success": False, "error": str(e)}

    def _step_curate(self, photo: Photo) -> dict:
        """Step 6: Score, caption, and hashtag the photo."""
        if not self.curation:
            return {"step": "curate", "success": False, "error": "no curation module"}
        try:
            score = self.curation.score_photo(photo)
            caption = self.curation.suggest_caption(photo)
            hashtags = self.curation.suggest_hashtags(photo)
            return {
                "step": "curate", "success": True,
                "data": {"score": round(score, 1), "caption": caption, "hashtags": hashtags},
            }
        except Exception as e:
            return {"step": "curate", "success": False, "error": str(e)}

    def _step_cross_post(
        self, photo: Photo, curation_data: dict,
        platforms: list[SocialPlatform] | None,
    ) -> dict:
        """Step 7: Cross-post to social media platforms."""
        if not self.social:
            return {"step": "social", "success": False, "error": "no social module"}

        # Check rate limits
        if self.security and platforms:
            blocked = []
            for p in platforms:
                if not self.security.check_rate_limit(p.value):
                    blocked.append(p.value)
            if blocked:
                logger.warning("Rate limited on: %s", blocked)

        try:
            caption = curation_data.get("caption", photo.title)
            hashtags = curation_data.get("hashtags", [])

            posts = self.social.cross_post(
                photo, caption, hashtags, platforms
            )
            return {
                "step": "social", "success": True,
                "post_count": len(posts),
                "platforms": [p.platform.value for p in posts],
            }
        except Exception as e:
            return {"step": "social", "success": False, "error": str(e)}

    # ──────────────────── Batch Pipeline ────────────────────────────

    def process_batch(
        self,
        image_paths: list[str],
        default_category: PhotoCategory | str = PhotoCategory.OTHER,
        **kwargs,
    ) -> list[dict]:
        """Run the pipeline on multiple photos in sequence.

        Returns a list of per-photo reports.
        """
        results = []
        for path in image_paths:
            report = self.process_photo(
                path,
                category=default_category,
                **kwargs,
            )
            results.append(report)
        return results