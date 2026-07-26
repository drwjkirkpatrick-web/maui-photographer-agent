"""Tests for crop_advisor — crop recommendations, grids, safe zones."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.crop_advisor import CropAdvisor


@pytest.fixture
def advisor():
    return CropAdvisor(Config(mock_mode=True))

@pytest.fixture
def photo():
    return Photo(
        id="ph-001", title="Test", category=PhotoCategory.OCEAN,
        tags=["ocean"], price=75, location="Kapalua",
        file_path="/photos/test.jpg",
        exif_data={"width": 6000, "height": 4000},
    )


class TestCropRecommendation:
    def test_recommend_for_instagram(self, advisor, photo):
        rec = advisor.recommend_crop(photo, SocialPlatform.INSTAGRAM)
        assert rec["platform"] == "instagram"
        assert "crop_region" in rec
        assert len(rec["crop_region"]) == 4
        assert "composition_advice" in rec

    def test_recommend_for_pinterest(self, advisor, photo):
        rec = advisor.recommend_crop(photo, SocialPlatform.PINTEREST)
        assert rec["platform"] == "pinterest"
        # Pinterest is 2:3 (portrait) — should crop from a landscape
        x1, y1, x2, y2 = rec["crop_region"]
        crop_w = x2 - x1
        crop_h = y2 - y1
        assert crop_h > crop_w  # portrait crop

    def test_recommend_all_platforms(self, advisor, photo):
        recs = advisor.recommend_all_platforms(photo)
        assert len(recs) == 4  # one per platform

    def test_quality_score(self, advisor, photo):
        rec = advisor.recommend_crop(photo, SocialPlatform.INSTAGRAM)
        assert 0 <= rec["quality_score"] <= 100

    def test_crop_region_pct(self, advisor, photo):
        rec = advisor.recommend_crop(photo, SocialPlatform.TWITTER)
        assert len(rec["crop_region_pct"]) == 4
        for v in rec["crop_region_pct"]:
            assert 0 <= v <= 1


class TestGridOverlays:
    def test_rule_of_thirds(self, advisor):
        grid = advisor.get_grid_overlay("rule_of_thirds")
        assert grid["name"] == "Rule of Thirds"
        assert len(grid["lines"]) == 4
        assert len(grid["points"]) == 4

    def test_golden_ratio(self, advisor):
        grid = advisor.get_grid_overlay("golden_ratio")
        assert grid["name"] == "Golden Ratio"
        assert len(grid["lines"]) == 4

    def test_center_cross(self, advisor):
        grid = advisor.get_grid_overlay("center_cross")
        assert len(grid["lines"]) == 2

    def test_invalid_grid(self, advisor):
        with pytest.raises(ValueError):
            advisor.get_grid_overlay("nonexistent")

    def test_list_grids(self, advisor):
        grids = advisor.list_grids()
        assert len(grids) == 3


class TestSafeZone:
    def test_safe_zone(self, advisor):
        sz = advisor.get_safe_zone()
        assert "x1_pct" in sz
        assert "description" in sz
        assert sz["x1_pct"] < sz["x2_pct"]


class TestApplyCrop:
    def test_apply_mock(self, advisor, photo):
        result = advisor.apply_crop(photo, SocialPlatform.INSTAGRAM)
        assert result["applied"] is True
        assert result["mock"] is True

    def test_apply_with_custom_region(self, advisor, photo):
        result = advisor.apply_crop(
            photo, SocialPlatform.INSTAGRAM,
            crop_region=(0, 0, 1000, 1000),
        )
        assert result["crop_region"] == (0, 0, 1000, 1000)


class TestHistory:
    def test_history_recorded(self, advisor, photo):
        advisor.recommend_crop(photo, SocialPlatform.INSTAGRAM)
        history = advisor.get_history(photo_id="ph-001")
        assert len(history) == 1
