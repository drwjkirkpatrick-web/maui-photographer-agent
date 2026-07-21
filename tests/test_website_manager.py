"""Tests for website manager — listings, supplemental info, collections, SEO."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType
from maui_photo.modules.website_manager import WebsiteManager


@pytest.fixture
def wm():
    """WebsiteManager with mock config (in-memory DB)."""
    return WebsiteManager(Config(mock_mode=True))

@pytest.fixture
def sample_photo():
    return Photo(
        id="ph-001",
        title="Golden Hour at Kapalua",
        category=PhotoCategory.SUNSET,
        file_path="/photos/kapalua_sunset.jpg",
        tags=["sunset", "kapalua", "golden hour"],
        price=125.00,
        license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2026, 7, 15),
        location="Kapalua Bay, Maui",
        status="active",
    )


class TestListingManagement:
    def test_upload_photo_listing(self, wm, sample_photo):
        result = wm.upload_photo_listing(
            sample_photo,
            bts_story="Hiked down to Kapalua at 5:30am to catch the first light.",
            gear_used="Sony A7IV, 24-70mm f/2.8",
            editing_notes="Lightroom: +0.5 exposure, warm WB, dehaze 10",
            location_tips="Park at Kapalua Bay lot, walk north 10 min",
        )
        assert result["photo_id"] == "ph-001"
        assert result["status"] == "draft"
        assert result["has_bts_story"] is True
        assert result["has_gear_info"] is True
        assert len(result["seo_tags"]) > 0

    def test_get_listing(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo, bts_story="Test story")
        listing = wm.get_listing("ph-001")
        assert listing is not None
        assert listing["title"] == "Golden Hour at Kapalua"
        assert listing["bts_story"] == "Test story"
        assert isinstance(listing["seo_tags"], list)

    def test_get_listing_not_found(self, wm):
        assert wm.get_listing("nonexistent") is None

    def test_publish_listing(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        result = wm.publish_listing("ph-001")
        assert result["status"] == "published"
        listing = wm.get_listing("ph-001")
        assert listing["status"] == "published"

    def test_unpublish_listing(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        wm.publish_listing("ph-001")
        result = wm.unpublish_listing("ph-001")
        assert result["status"] == "unpublished"
        listing = wm.get_listing("ph-001")
        assert listing["status"] == "unpublished"

    def test_list_published(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        wm.publish_listing("ph-001")
        published = wm.list_published()
        assert len(published) == 1
        assert published[0]["photo_id"] == "ph-001"

    def test_list_published_empty(self, wm):
        published = wm.list_published()
        assert len(published) == 0

    def test_list_published_filtered_by_category(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        wm.publish_listing("ph-001")
        # Filter by sunset category
        published = wm.list_published(category="sunset")
        assert len(published) == 1
        # Filter by different category
        published_ocean = wm.list_published(category="ocean")
        assert len(published_ocean) == 0


class TestSupplementalInfo:
    def test_add_supplemental_info(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        result = wm.add_supplemental_info(
            "ph-001",
            bts_story="New story",
            gear_used="New gear",
        )
        assert result["updated"] is True
        listing = wm.get_listing("ph-001")
        assert listing["bts_story"] == "New story"
        assert listing["gear_used"] == "New gear"

    def test_add_supplemental_info_no_fields(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        result = wm.add_supplemental_info("ph-001")
        assert result["added"] is False

    def test_update_listing_fields(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        result = wm.update_listing("ph-001", title="New Title", price=150.0)
        assert result["updated"] is True
        listing = wm.get_listing("ph-001")
        assert listing["title"] == "New Title"
        assert listing["price"] == 150.0

    def test_update_listing_no_valid_fields(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        result = wm.update_listing("ph-001", invalid_field="x")
        assert result["updated"] is False


class TestSEO:
    def test_generate_seo_tags_basic(self, wm):
        tags = wm.generate_seo_tags(
            "Maui Ocean Sunset",
            ["waves", "pacific"],
            "Ka'anapali Beach, Maui",
            PhotoCategory.SUNSET,
        )
        assert "maui" in tags
        assert "hawaii" in tags
        assert "ocean" in tags
        assert "sunset" in tags
        assert "maui photography" in tags

    def test_generate_seo_tags_deduplication(self, wm):
        tags = wm.generate_seo_tags(
            "Sunset Sunset Sunset",
            ["sunset", "sunset"],
            "Maui Maui",
            PhotoCategory.SUNSET,
        )
        # Should not have duplicates
        assert len(tags) == len(set(tags))

    def test_generate_seo_tags_category_keywords(self, wm):
        tags = wm.generate_seo_tags(
            "Ocean View",
            [],
            "Maui",
            PhotoCategory.OCEAN,
        )
        assert "ocean" in tags
        assert "wave" in tags
        assert "pacific" in tags


class TestCollections:
    def test_create_collection(self, wm):
        result = wm.create_collection("col-001", "Maui Sunsets", "Best sunset shots", "sunset")
        assert result["id"] == "col-001"
        assert result["name"] == "Maui Sunsets"

    def test_add_to_collection(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        wm.create_collection("col-001", "Maui Sunsets")
        result = wm.add_to_collection("col-001", "ph-001", sort_order=1)
        assert result["collection_id"] == "col-001"
        assert result["photo_id"] == "ph-001"

    def test_list_collections(self, wm):
        wm.create_collection("col-001", "Sunsets")
        wm.create_collection("col-002", "Ocean")
        collections = wm.list_collections()
        assert len(collections) == 2

    def test_list_collections_with_count(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        wm.create_collection("col-001", "Sunsets")
        wm.add_to_collection("col-001", "ph-001")
        collections = wm.list_collections()
        assert collections[0]["photo_count"] == 1

    def test_get_collection_photos(self, wm, sample_photo):
        wm.upload_photo_listing(sample_photo)
        wm.create_collection("col-001", "Sunsets")
        wm.add_to_collection("col-001", "ph-001", sort_order=1)
        photos = wm.get_collection_photos("col-001")
        assert len(photos) == 1
        assert photos[0]["photo_id"] == "ph-001"