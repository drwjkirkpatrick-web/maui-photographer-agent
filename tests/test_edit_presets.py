"""Tests for edit_presets — preset listing, recommendation, application."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.edit_presets import EditPresets


@pytest.fixture
def presets():
    return EditPresets(Config(mock_mode=True))


@pytest.fixture
def ocean_photo():
    return Photo(
        id="ph-001", title="Ocean", category=PhotoCategory.OCEAN,
        tags=["ocean"], price=75, location="Kapalua",
        file_path="/photos/ocean.jpg",
    )

@pytest.fixture
def sunset_photo():
    return Photo(
        id="ph-002", title="Sunset", category=PhotoCategory.SUNSET,
        tags=["sunset"], price=50, location="Lahaina",
    )


class TestPresetListing:
    def test_list_presets(self, presets):
        plist = presets.list_presets()
        assert len(plist) == 8
        keys = [p["key"] for p in plist]
        assert "ocean_vibrant" in keys
        assert "sunset_warm" in keys
        assert "bw_classic" in keys

    def test_get_preset(self, presets):
        p = presets.get_preset("ocean_vibrant")
        assert p is not None
        assert p["name"] == "Ocean Vibrant"
        assert "params" in p

    def test_get_preset_not_found(self, presets):
        assert presets.get_preset("nonexistent") is None


class TestRecommendPreset:
    def test_recommend_for_ocean(self, presets, ocean_photo):
        rec = presets.recommend_preset(ocean_photo)
        assert rec == "ocean_vibrant"

    def test_recommend_for_sunset(self, presets, sunset_photo):
        rec = presets.recommend_preset(sunset_photo)
        assert rec == "sunset_warm"


class TestAdjustedParams:
    def test_basic_params(self, presets):
        params = presets.get_adjusted_params("ocean_vibrant")
        assert "contrast" in params
        assert "saturation" in params

    def test_platform_adjustment(self, presets):
        base = presets.get_adjusted_params("ocean_vibrant")
        adjusted = presets.get_adjusted_params("ocean_vibrant", SocialPlatform.INSTAGRAM)
        assert adjusted["contrast"] >= base["contrast"]

    def test_intensity_scaling(self, presets):
        full = presets.get_adjusted_params("ocean_vibrant")
        half = presets.get_adjusted_params("ocean_vibrant", intensity=0.5)
        assert abs(half["contrast"]) <= abs(full["contrast"])

    def test_bw_flag_preserved(self, presets):
        params = presets.get_adjusted_params("bw_classic", intensity=0.5)
        assert params.get("black_and_white") is True

    def test_unknown_preset_raises(self, presets):
        with pytest.raises(ValueError):
            presets.get_adjusted_params("nonexistent")


class TestApplyPreset:
    def test_apply_mock_mode(self, presets, ocean_photo):
        result = presets.apply_preset(ocean_photo, "ocean_vibrant")
        assert result["applied"] is True
        assert result["mock"] is True
        assert "params" in result

    def test_apply_with_platform(self, presets, ocean_photo):
        result = presets.apply_preset(ocean_photo, "ocean_vibrant", SocialPlatform.INSTAGRAM)
        assert result["applied"] is True
        assert result["platform"] == "instagram"

    def test_apply_records_history(self, presets, ocean_photo):
        presets.apply_preset(ocean_photo, "ocean_vibrant")
        history = presets.get_history(photo_id="ph-001")
        assert len(history) == 1


class TestBatchApply:
    def test_batch_apply(self, presets, ocean_photo, sunset_photo):
        results = presets.batch_apply([ocean_photo, sunset_photo])
        assert len(results) == 2
        assert all(r["applied"] for r in results)

    def test_batch_auto_preset(self, presets, ocean_photo, sunset_photo):
        results = presets.batch_apply([ocean_photo, sunset_photo])
        # Ocean photo should get ocean_vibrant, sunset should get sunset_warm
        assert results[0]["preset"] == "ocean_vibrant"
        assert results[1]["preset"] == "sunset_warm"


class TestExport:
    def test_export_params_json(self, presets):
        exported = presets.export_params("ocean_vibrant")
        assert '"preset"' in exported
        assert '"params"' in exported
