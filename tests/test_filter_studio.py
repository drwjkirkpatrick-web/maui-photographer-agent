"""Tests for filter_studio — gradient, radial, split tone, vignette, selective."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.filter_studio import FilterStudio


@pytest.fixture
def studio():
    return FilterStudio(Config(mock_mode=True))

@pytest.fixture
def photo():
    return Photo(
        id="ph-001", title="Test", category=PhotoCategory.OCEAN,
        tags=["ocean"], price=75, location="Maui",
        file_path="/photos/test.jpg",
    )


class TestGradientFilter:
    def test_create_gradient(self, studio):
        f = studio.create_gradient_filter(direction="top_down", exposure=-20)
        assert f["type"] == "gradient"
        assert f["direction"] == "top_down"
        assert f["exposure"] == -20

    def test_gradient_with_feather(self, studio):
        f = studio.create_gradient_filter(feather=75)
        assert f["feather"] == 75


class TestRadialFilter:
    def test_create_radial(self, studio):
        f = studio.create_radial_filter(center_x=0.5, center_y=0.3, radius=0.25)
        assert f["type"] == "radial"
        assert f["center_x"] == 0.5
        assert f["radius"] == 0.25

    def test_radial_invert(self, studio):
        f = studio.create_radial_filter(invert=True)
        assert f["invert"] is True


class TestSplitTone:
    def test_list_split_tones(self, studio):
        tones = studio.list_split_tones()
        assert len(tones) == 5
        keys = [t["key"] for t in tones]
        assert "teal_orange" in keys
        assert "maui_golden" in keys

    def test_get_split_tone(self, studio):
        st = studio.get_split_tone("teal_orange")
        assert st is not None
        assert st["type"] == "split_tone"
        assert "shadow_color" in st
        assert "highlight_color" in st

    def test_get_split_tone_not_found(self, studio):
        assert studio.get_split_tone("nonexistent") is None

    def test_custom_split_tone(self, studio):
        st = studio.create_custom_split_tone(
            shadow_color={"r": 10, "g": 20, "b": 30},
            highlight_color={"r": 200, "g": 180, "b": 100},
        )
        assert st["type"] == "split_tone"
        assert st["shadow_color"]["r"] == 10


class TestVignette:
    def test_create_vignette(self, studio):
        v = studio.create_vignette(amount=-30, midpoint=50)
        assert v["type"] == "vignette"
        assert v["amount"] == -30

    def test_vignette_shapes(self, studio):
        v = studio.create_vignette(shape="elliptical")
        assert v["shape"] == "elliptical"


class TestSelectiveFilter:
    def test_create_selective(self, studio):
        f = studio.create_selective_filter(region=(0.1, 0.1, 0.9, 0.9), exposure=10)
        assert f["type"] == "selective"
        assert len(f["region"]) == 4


class TestApplyFilter:
    def test_apply_mock(self, studio, photo):
        f = studio.create_vignette(amount=-20)
        result = studio.apply_filter(photo, f)
        assert result["applied"] is True
        assert result["mock"] is True

    def test_apply_records_history(self, studio, photo):
        f = studio.create_vignette()
        studio.apply_filter(photo, f)
        history = studio.get_history(photo_id="ph-001")
        assert len(history) == 1


class TestFilterStack:
    def test_apply_stack(self, studio, photo):
        filters = [
            studio.create_vignette(amount=-20),
            studio.create_gradient_filter(exposure=-10),
        ]
        result = studio.apply_filter_stack(photo, filters)
        assert result["filter_count"] == 2
        assert result["all_applied"] is True

    def test_empty_stack(self, studio, photo):
        result = studio.apply_filter_stack(photo, [])
        assert result["filter_count"] == 0
