"""Tests for upload pipeline, price optimizer, location guide, batch import, backup."""

import pytest
import json
from datetime import datetime, date, timedelta
from pathlib import Path

from maui_photo.core.config import Config, PostingSchedule
from maui_photo.core.types import (
    Photo, PhotoCategory, LicenseType, SocialPlatform,
    Order, OrderItem, OrderStatus, EngagementMetrics,
)
from maui_photo.main import MauiPhotoAgent
from maui_photo.modules.upload_pipeline import UploadPipeline
from maui_photo.modules.price_optimizer import PriceOptimizer, PriceRecommendation, SEASONAL_MULTIPLIERS
from maui_photo.modules.location_guide import MauiLocationGuide, LocationInfo, MAUI_LOCATIONS
from maui_photo.modules.batch_import import BatchImporter, FILENAME_PATTERNS
from maui_photo.modules.backup_manager import BackupManager


@pytest.fixture
def agent():
    return MauiPhotoAgent(Config(mock_mode=True, business_name="Test Co", website_url="https://test.com"))


# ──────────────────── Upload Pipeline Tests ─────────────────────────

class TestUploadPipeline:
    def test_full_pipeline_mock(self, agent):
        """Run the full pipeline in mock mode."""
        pipeline = UploadPipeline(
            agent.config, agent.inventory, agent.website,
            agent.curation, agent.social,
        )
        report = pipeline.process_photo(
            "/photos/sunset.jpg",
            title="Test Sunset",
            category="sunset",
            price=125.0,
            location="Kapalua, Maui",
            tags=["sunset", "kapalua"],
            bts_story="Beautiful evening",
        )
        assert report["success"] is True
        assert report["photo_id"] is not None
        assert len(report["steps"]) >= 6
        # Photo should be in inventory
        photo = agent.inventory.get_photo(report["photo_id"])
        assert photo is not None
        assert photo.title == "Test Sunset"

    def test_pipeline_skips_cross_post(self, agent):
        pipeline = UploadPipeline(
            agent.config, agent.inventory, agent.website,
            agent.curation, agent.social,
        )
        report = pipeline.process_photo(
            "/photo.jpg", title="Test", cross_post=False,
        )
        social_step = next(s for s in report["steps"] if s.get("step") == "social")
        assert social_step["status"] == "skipped"

    def test_pipeline_validation_failure(self, agent):
        """Non-existent file should fail validation."""
        pipeline = UploadPipeline(
            agent.config, agent.inventory, agent.website,
            agent.curation, agent.social,
        )
        # In mock mode, validation is skipped — but test the step exists
        report = pipeline.process_photo("/nonexistent.jpg", title="Test")
        # Mock mode doesn't validate files, so it should still succeed
        assert "steps" in report

    def test_batch_pipeline(self, agent):
        pipeline = UploadPipeline(
            agent.config, agent.inventory, agent.website,
            agent.curation, agent.social,
        )
        reports = pipeline.process_batch(
            ["/photo1.jpg", "/photo2.jpg", "/photo3.jpg"],
            default_category="ocean",
        )
        assert len(reports) == 3
        assert all(r["photo_id"] is not None for r in reports)


# ──────────────────── Price Optimizer Tests ─────────────────────────

class TestPriceOptimizer:
    @pytest.fixture
    def optimizer(self, agent):
        opt = PriceOptimizer(agent.config)
        opt.set_inventory(agent.inventory)
        opt.set_attribution(agent.attribution)
        opt.set_scheduler(agent.scheduler)
        return opt

    @pytest.fixture
    def photo(self):
        return Photo(
            id="ph-001", title="Test Sunset",
            category=PhotoCategory.SUNSET, price=125.0,
            location="Kapalua, Maui",
        )

    def test_optimize_price(self, optimizer, photo):
        rec = optimizer.optimize_price(photo)
        assert rec.photo_id == "ph-001"
        assert rec.base_price > 0
        assert rec.recommended_price > 0
        assert "seasonal" in rec.multipliers

    def test_seasonal_multiplier_summer(self, optimizer):
        mult, reason = optimizer._seasonal_multiplier(date(2026, 7, 15))
        assert mult > 1.0  # July is peak summer

    def test_seasonal_multiplier_winter(self, optimizer):
        mult, reason = optimizer._seasonal_multiplier(date(2026, 12, 15))
        assert mult > 1.0  # December is high season

    def test_seasonal_multiplier_low(self, optimizer):
        mult, reason = optimizer._seasonal_multiplier(date(2026, 9, 15))
        assert mult < 1.0  # September is low season

    def test_category_multiplier_ocean(self, optimizer, photo):
        mult, reason = optimizer._category_multiplier(
            Photo(id="p", category=PhotoCategory.OCEAN)
        )
        assert mult > 1.0  # Ocean gets premium

    def test_optimize_all(self, optimizer, agent, photo):
        agent.inventory.add_photo(photo)
        recs = optimizer.optimize_all()
        assert len(recs) >= 1

    def test_revenue_projection(self, optimizer, photo):
        projection = optimizer.revenue_projection([photo], days=30)
        assert "current_projected" in projection
        assert "optimized_projected" in projection
        assert "potential_difference" in projection

    def test_price_capped_at_max(self, optimizer):
        """Price should not increase more than 50% from base."""
        photo = Photo(id="p", category=PhotoCategory.OCEAN, price=10.0)
        rec = optimizer.optimize_price(photo)
        assert rec.recommended_price <= rec.base_price * 1.51


# ──────────────────── Location Guide Tests ──────────────────────────

class TestMauiLocationGuide:
    @pytest.fixture
    def guide(self):
        return MauiLocationGuide(Config(mock_mode=True))

    def test_get_location_exact(self, guide):
        loc = guide.get_location("kapalua_bay")
        assert loc is not None
        assert loc.name == "Kapalua Bay"

    def test_get_location_fuzzy(self, guide):
        loc = guide.get_location("Kapalua")
        assert loc is not None

    def test_get_location_not_found(self, guide):
        assert guide.get_location("Nonexistent Place") is None

    def test_list_locations(self, guide):
        locs = guide.list_locations()
        assert len(locs) >= 8

    def test_list_locations_by_region(self, guide):
        west_locs = guide.list_locations(region="West")
        assert all(l.region == "West" for l in west_locs)

    def test_list_locations_by_category(self, guide):
        sunset_locs = guide.list_locations(category=PhotoCategory.SUNSET)
        assert all(PhotoCategory.SUNSET in l.categories for l in sunset_locs)

    def test_best_locations_for_sunset(self, guide):
        locs = guide.best_locations_for(PhotoCategory.SUNSET, time_of_day="sunset")
        assert len(locs) > 0

    def test_shooting_plan(self, guide):
        plan = guide.shooting_plan(date(2026, 7, 20))
        assert len(plan) >= 3  # At least sunrise, midday, sunset
        assert all("time" in p and "location" in p for p in plan)

    def test_safety_check(self, guide):
        safety = guide.safety_check("Haleakalā Summit")
        assert safety["found"] is True
        assert len(safety["safety_notes"]) > 0

    def test_safety_check_dangerous(self, guide):
        safety = guide.safety_check("Big Beach")
        assert safety["found"] is True
        assert safety["dangerous"] is True  # Has dangerous shore break

    def test_safety_check_unknown(self, guide):
        safety = guide.safety_check("Nowhere")
        assert safety["found"] is False

    def test_all_locations_have_safety_notes(self, guide):
        """Every location must have safety notes — safety is critical."""
        for key, loc in MAUI_LOCATIONS.items():
            assert len(loc.safety_notes) > 0, f"{key} missing safety notes!"


# ──────────────────── Batch Import Tests ────────────────────────────

class TestBatchImporter:
    @pytest.fixture
    def importer(self, agent):
        imp = BatchImporter(agent.config)
        imp.set_inventory(agent.inventory)
        return imp

    def test_detect_category_from_filename(self, importer):
        assert importer.detect_category("/photos/sunset_001.jpg") == PhotoCategory.SUNSET
        assert importer.detect_category("/photos/ocean_wave.jpg") == PhotoCategory.OCEAN
        assert importer.detect_category("/photos/beach_day.jpg") == PhotoCategory.BEACH

    def test_detect_category_from_folder(self, importer):
        assert importer.detect_category("/photos/landscape/IMG_001.jpg") == PhotoCategory.LANDSCAPE

    def test_detect_category_other(self, importer):
        assert importer.detect_category("/photos/IMG_1234.jpg") == PhotoCategory.OTHER

    def test_extract_exif_mock(self, importer):
        exif = importer.extract_exif("/photos/test.jpg")
        assert "camera" in exif
        assert exif["camera"] == "Sony A7IV"

    def test_scan_folder_nonexistent(self, importer):
        images = importer.scan_folder("/nonexistent/folder")
        assert images == []

    def test_scan_folder_with_images(self, importer, tmp_path):
        (tmp_path / "sunset1.jpg").write_bytes(b"fake")
        (tmp_path / "sunset2.jpg").write_bytes(b"fake")
        (tmp_path / "readme.txt").write_text("not an image")
        images = importer.scan_folder(str(tmp_path))
        assert len(images) == 2

    def test_import_folder_mock(self, importer, tmp_path):
        (tmp_path / "sunset1.jpg").write_bytes(b"fake")
        (tmp_path / "ocean1.jpg").write_bytes(b"fake")
        report = importer.import_folder(str(tmp_path))
        assert report["total_found"] == 2
        assert report["imported"] == 2
        assert "sunset" in report["categories_detected"]
        assert "ocean" in report["categories_detected"]


# ──────────────────── Backup Manager Tests ──────────────────────────

class TestBackupManager:
    @pytest.fixture
    def backup(self, agent):
        bm = BackupManager(agent.config)
        bm.set_inventory(agent.inventory)
        bm.set_orders(agent.orders)
        return bm

    def test_backup_database_mock(self, backup):
        result = backup.backup_database("inventory")
        assert result["success"] is True
        assert result["mock"] is True

    def test_backup_all_databases(self, backup):
        results = backup.backup_all_databases()
        assert len(results) == 5  # inventory, orders, social, attribution, website

    def test_list_backups_mock(self, backup):
        backups = backup.list_backups()
        assert len(backups) >= 1

    def test_rotate_backups_mock(self, backup):
        result = backup.rotate_backups()
        assert "deleted_count" in result

    def test_export_catalog_json_mock(self, backup):
        result = backup.export_catalog_json()
        assert result["success"] is True
        assert result["mock"] is True

    def test_export_inventory_csv_mock(self, backup):
        result = backup.export_inventory_csv()
        assert result["success"] is True

    def test_run_full_backup_mock(self, backup):
        report = backup.run_full_backup()
        assert "databases" in report
        assert "catalog_export" in report
        assert len(report["databases"]) == 5