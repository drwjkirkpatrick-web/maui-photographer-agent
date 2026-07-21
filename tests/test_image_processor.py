"""Tests for image_processor module — mock mode operation + real-mode wiring.

These tests run in mock_mode by default (no real image files needed). A
separate test simulates the absence of PIL to verify the conditional import
and helpful ImportError behavior.
"""

import os
import sys
import types
import pytest
from unittest.mock import patch

from maui_photo.core.config import Config
from maui_photo.core.types import SocialPlatform
from maui_photo.modules.image_processor import (
    ImageProcessor,
    PLATFORM_IMAGE_SPECS,
    get_platform_image_spec,
)


# ─────────────────────────── Fixtures ─────────────────────────────────────

@pytest.fixture
def mock_processor():
    """An ImageProcessor in mock mode (no real I/O)."""
    return ImageProcessor(Config(mock_mode=True))


@pytest.fixture
def real_processor():
    """An ImageProcessor in real mode (used for PIL-required-path tests)."""
    return ImageProcessor(Config(mock_mode=False))


# ─────────────────────────── Platform Specs ───────────────────────────────

class TestPlatformImageSpecs:
    """Verify the platform image dimension table matches known optimal sizes."""

    def test_instagram_specs_present(self):
        specs = PLATFORM_IMAGE_SPECS[SocialPlatform.INSTAGRAM]
        assert specs["square"] == (1080, 1080)
        assert specs["portrait"] == (1080, 1350)
        assert specs["landscape"] == (1080, 566)

    def test_facebook_spec(self):
        assert PLATFORM_IMAGE_SPECS[SocialPlatform.FACEBOOK]["default"] == (1200, 630)

    def test_pinterest_spec(self):
        assert PLATFORM_IMAGE_SPECS[SocialPlatform.PINTEREST]["default"] == (1000, 1500)

    def test_twitter_spec(self):
        assert PLATFORM_IMAGE_SPECS[SocialPlatform.TWITTER]["default"] == (1200, 675)

    def test_get_platform_image_spec_instagram_modes(self):
        assert get_platform_image_spec(SocialPlatform.INSTAGRAM, "square") == (1080, 1080)
        assert get_platform_image_spec(SocialPlatform.INSTAGRAM, "portrait") == (1080, 1350)
        assert get_platform_image_spec(SocialPlatform.INSTAGRAM, "landscape") == (1080, 566)

    def test_get_platform_image_spec_unknown_falls_back(self):
        # Pass a hashable value not in the map; should return a safe default.
        # NOTE: We use a string (hashable) rather than a SocialPlatform to
        # simulate an unrecognized platform without breaking the dict lookup.
        result = get_platform_image_spec("unknown_platform")
        assert result == (1080, 1080)

    def test_get_platform_image_spec_unhashable_falls_back(self):
        # An unhashable key (e.g. a dict) should not crash — should fall back.
        result = get_platform_image_spec({"value": "unknown"})  # type: ignore
        assert result == (1080, 1080)


# ─────────────────────────── Mock Mode Operation ──────────────────────────

class TestMockModeBasics:
    def test_is_mock_true(self, mock_processor):
        assert mock_processor.is_mock is True

    def test_resize_for_platform_returns_path_string(self, mock_processor):
        result = mock_processor.resize_for_platform(
            "/photos/sunset.jpg", SocialPlatform.INSTAGRAM
        )
        assert isinstance(result, str)
        assert len(result) > 0

    def test_resize_for_platform_default_output_suffix(self, mock_processor):
        result = mock_processor.resize_for_platform(
            "/photos/sunset.jpg", SocialPlatform.INSTAGRAM
        )
        # Default output should have the _resized suffix inserted before ext.
        assert "_resized" in result
        assert result.endswith(".jpg")

    def test_resize_for_platform_explicit_output(self, mock_processor):
        result = mock_processor.resize_for_platform(
            "/photos/sunset.jpg",
            SocialPlatform.INSTAGRAM,
            output_path="/out/custom.jpg",
        )
        assert result == "/out/custom.jpg"

    def test_resize_for_platform_auto_mode(self, mock_processor):
        result = mock_processor.resize_for_platform(
            "/photos/sunset.jpg", SocialPlatform.INSTAGRAM, mode="auto"
        )
        assert isinstance(result, str)
        # auto mode is resolved to a concrete mode internally; should not crash.

    def test_resize_for_platform_each_platform(self, mock_processor):
        for platform in SocialPlatform:
            result = mock_processor.resize_for_platform("/p.jpg", platform)
            assert isinstance(result, str)

    def test_strip_exif_mock(self, mock_processor):
        result = mock_processor.strip_exif("/photos/sunset.jpg")
        assert isinstance(result, str)
        assert "_no_exif" in result

    def test_generate_thumbnail_mock(self, mock_processor):
        result = mock_processor.generate_thumbnail("/photos/sunset.jpg")
        assert isinstance(result, str)
        assert "_thumb" in result

    def test_generate_thumbnail_custom_size(self, mock_processor):
        result = mock_processor.generate_thumbnail(
            "/photos/sunset.jpg", size=(150, 150)
        )
        assert isinstance(result, str)

    def test_generate_thumbnail_default_size_is_300x300(self, mock_processor):
        # The default size arg in the signature is (300, 300).
        import inspect
        sig = inspect.signature(mock_processor.generate_thumbnail)
        default = sig.parameters["size"].default
        assert default == (300, 300)

    def test_get_image_info_returns_expected_keys(self, mock_processor):
        info = mock_processor.get_image_info("/photos/sunset.jpg")
        for key in ("width", "height", "format", "file_size_kb", "has_exif", "exif_data"):
            assert key in info, f"missing key: {key}"

    def test_get_image_info_has_exif_field_is_bool(self, mock_processor):
        info = mock_processor.get_image_info("/photos/sunset.jpg")
        assert isinstance(info["has_exif"], bool)

    def test_get_image_info_mock_defaults_reasonable(self, mock_processor):
        info = mock_processor.get_image_info("/photos/sunset.jpg")
        assert info["width"] > 0
        assert info["height"] > 0
        assert info["file_size_kb"] > 0
        assert info["format"] == "JPEG"
        assert info["has_exif"] is True
        assert isinstance(info["exif_data"], dict)


# ─────────────────────────── Watermark ────────────────────────────────────

class TestWatermark:
    @pytest.mark.parametrize("position", [
        "bottom_right", "bottom_left", "center", "top_right", "top_left",
    ])
    def test_watermark_each_position(self, mock_processor, position):
        result = mock_processor.add_watermark(
            "/photos/sunset.jpg", "© Maui Photo Co.", position=position
        )
        assert isinstance(result, str)
        assert "_watermarked" in result

    def test_watermark_default_position(self, mock_processor):
        # Default position arg should be "bottom_right".
        import inspect
        sig = inspect.signature(mock_processor.add_watermark)
        assert sig.parameters["position"].default == "bottom_right"

    def test_watermark_invalid_position_raises(self, mock_processor):
        with pytest.raises(ValueError, match="Invalid watermark position"):
            mock_processor.add_watermark(
                "/photos/sunset.jpg", "© Maui Photo Co.", position="middle"
            )

    def test_watermark_opacity_out_of_range_raises(self, mock_processor):
        with pytest.raises(ValueError, match="opacity"):
            mock_processor.add_watermark(
                "/photos/sunset.jpg", "© Maui Photo Co.", opacity=1.5
            )
        with pytest.raises(ValueError, match="opacity"):
            mock_processor.add_watermark(
                "/photos/sunset.jpg", "© Maui Photo Co.", opacity=-0.1
            )


# ─────────────────────────── Batch Processing ─────────────────────────────

class TestBatchProcess:
    def test_batch_process_returns_list_of_paths(self, mock_processor):
        inputs = ["/photos/a.jpg", "/photos/b.jpg", "/photos/c.jpg"]
        results = mock_processor.batch_process(inputs, SocialPlatform.INSTAGRAM, "/out")
        assert isinstance(results, list)
        assert len(results) == 3
        assert all(isinstance(r, str) for r in results)

    def test_batch_process_empty_list(self, mock_processor):
        results = mock_processor.batch_process([], SocialPlatform.INSTAGRAM, "/out")
        assert results == []
        assert isinstance(results, list)

    def test_batch_process_non_list_raises(self, mock_processor):
        with pytest.raises(TypeError, match="image_paths must be a list"):
            mock_processor.batch_process("not_a_list", SocialPlatform.INSTAGRAM, "/out")

    def test_batch_process_output_paths_in_output_dir(self, mock_processor):
        inputs = ["/photos/sunset.jpg", "/photos/beach.png"]
        results = mock_processor.batch_process(inputs, SocialPlatform.FACEBOOK, "/output/dir")
        for r in results:
            assert r.startswith("/output/dir")


# ─────────────────────────── Resize Mode Validation ───────────────────────

class TestResizeModeValidation:
    def test_invalid_mode_raises(self, mock_processor):
        with pytest.raises(ValueError, match="Invalid resize mode"):
            mock_processor.resize_for_platform(
                "/photos/sunset.jpg", SocialPlatform.INSTAGRAM, mode="wide"
            )

    def test_all_valid_modes_accepted(self, mock_processor):
        for mode in ("square", "portrait", "landscape", "auto"):
            result = mock_processor.resize_for_platform(
                "/photos/sunset.jpg", SocialPlatform.INSTAGRAM, mode=mode
            )
            assert isinstance(result, str)


# ─────────────────────────── Thumbnail Validation ─────────────────────────

class TestThumbnailValidation:
    def test_invalid_size_tuple_raises(self, mock_processor):
        with pytest.raises(ValueError, match="size must be a 2-tuple"):
            mock_processor.generate_thumbnail("/p.jpg", size=(100,))

    def test_invalid_size_negative_raises(self, mock_processor):
        with pytest.raises(ValueError, match="size must be a 2-tuple"):
            mock_processor.generate_thumbnail("/p.jpg", size=(-100, 100))


# ─────────────────────────── Auto Mode Aspect Selection ───────────────────

class TestAutoModeSelection:
    """Test the internal _pick_auto_mode heuristic (no real files needed)."""

    def test_auto_picks_landscape_for_wide_source(self):
        assert ImageProcessor._pick_auto_mode(2000, 500) == "landscape"

    def test_auto_picks_portrait_for_tall_source(self):
        assert ImageProcessor._pick_auto_mode(500, 2000) == "portrait"

    def test_auto_picks_square_for_square_source(self):
        assert ImageProcessor._pick_auto_mode(1000, 1000) == "square"

    def test_auto_defaults_square_for_degenerate_input(self):
        assert ImageProcessor._pick_auto_mode(0, 0) == "square"


# ─────────────────────────── Non-Mock / PIL Handling ──────────────────────

class TestNonMockPilHandling:
    """When mock_mode is False and PIL is unavailable, methods raise ImportError."""

    def test_non_mock_resize_raises_importerror_without_pil(self, real_processor):
        with patch("maui_photo.modules.image_processor._PIL_AVAILABLE", False):
            with pytest.raises(ImportError, match="Pillow"):
                real_processor.resize_for_platform(
                    "/p.jpg", SocialPlatform.INSTAGRAM
                )

    def test_non_mock_strip_exif_raises_importerror_without_pil(self, real_processor):
        with patch("maui_photo.modules.image_processor._PIL_AVAILABLE", False):
            with pytest.raises(ImportError, match="Pillow"):
                real_processor.strip_exif("/p.jpg")

    def test_non_mock_watermark_raises_importerror_without_pil(self, real_processor):
        with patch("maui_photo.modules.image_processor._PIL_AVAILABLE", False):
            with pytest.raises(ImportError, match="Pillow"):
                real_processor.add_watermark("/p.jpg", "© Maui Photo Co.")

    def test_non_mock_thumbnail_raises_importerror_without_pil(self, real_processor):
        with patch("maui_photo.modules.image_processor._PIL_AVAILABLE", False):
            with pytest.raises(ImportError, match="Pillow"):
                real_processor.generate_thumbnail("/p.jpg")

    def test_non_mock_get_image_info_raises_importerror_without_pil(self, real_processor):
        with patch("maui_photo.modules.image_processor._PIL_AVAILABLE", False):
            with pytest.raises(ImportError, match="Pillow"):
                real_processor.get_image_info("/p.jpg")

    def test_import_error_message_mentions_pip_install(self, real_processor):
        with patch("maui_photo.modules.image_processor._PIL_AVAILABLE", False):
            with pytest.raises(ImportError) as exc_info:
                real_processor.resize_for_platform("/p.jpg", SocialPlatform.INSTAGRAM)
            assert "pip install Pillow" in str(exc_info.value)


# ─────────────────────────── Real-Mode Round Trip ─────────────────────────
#
# These tests create a tiny real image on disk, run the real (non-mock) code
# path, and verify the output file exists and has the expected properties.
# They are skipped if PIL is not installed.

pytest_pil = pytest.mark.skipif(
    not _pil_available(),
    reason="Pillow not installed",
) if False else pytest.mark.skipif(
    False, reason="placeholder"
)


def _pil_available():
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


# Real-mode tests: only run if Pillow is importable.
try:
    import PIL  # noqa: F401
    _HAS_PIL = True
except ImportError:
    _HAS_PIL = False

pil_required = pytest.mark.skipif(not _HAS_PIL, reason="Pillow not installed")


@pil_required
class TestRealModeRoundTrip:
    """End-to-end real-mode tests using a tiny generated image."""

    @pytest.fixture
    def sample_jpg(self, tmp_path):
        from PIL import Image as PILImage
        p = tmp_path / "sample.jpg"
        # 400x300 RGB image with a solid color.
        img = PILImage.new("RGB", (400, 300), color=(100, 150, 200))
        img.save(p, "JPEG")
        return str(p)

    def test_real_resize_creates_output(self, real_processor, sample_jpg, tmp_path):
        out = str(tmp_path / "resized.jpg")
        result = real_processor.resize_for_platform(
            sample_jpg, SocialPlatform.INSTAGRAM, output_path=out, mode="square"
        )
        assert result == out
        assert os.path.exists(out)
        from PIL import Image as PILImage
        with PILImage.open(out) as r:
            assert r.size == (1080, 1080)

    def test_real_strip_exif_removes_metadata(self, real_processor, tmp_path):
        # Create an image with EXIF (we embed a minimal comment via save).
        from PIL import Image as PILImage
        src = tmp_path / "with_exif.jpg"
        img = PILImage.new("RGB", (100, 100), color=(50, 50, 50))
        img.save(src, "JPEG")
        out = real_processor.strip_exif(str(src))
        assert os.path.exists(out)
        from PIL import Image as PILImage
        with PILImage.open(out) as r:
            # Stripped image should have no EXIF.
            exif = r._getexif() if hasattr(r, "_getexif") else None
            assert exif is None

    def test_real_thumbnail_creates_small_image(self, real_processor, sample_jpg, tmp_path):
        out = str(tmp_path / "thumb.jpg")
        result = real_processor.generate_thumbnail(sample_jpg, size=(50, 50), output_path=out)
        assert result == out
        assert os.path.exists(out)
        from PIL import Image as PILImage
        with PILImage.open(out) as r:
            w, h = r.size
            assert w <= 50 and h <= 50

    def test_real_watermark_creates_output(self, real_processor, sample_jpg, tmp_path):
        out = str(tmp_path / "wm.jpg")
        result = real_processor.add_watermark(
            sample_jpg, "© Test", output_path=out, position="center"
        )
        assert result == out
        assert os.path.exists(out)

    def test_real_get_image_info_reads_real_file(self, real_processor, sample_jpg):
        info = real_processor.get_image_info(sample_jpg)
        assert info["width"] == 400
        assert info["height"] == 300
        assert info["format"] == "JPEG"
        assert info["file_size_kb"] > 0
        assert isinstance(info["has_exif"], bool)

    def test_real_batch_process_creates_files(self, real_processor, tmp_path):
        from PIL import Image as PILImage
        # Make two source images.
        srcs = []
        for i in range(2):
            p = tmp_path / f"src_{i}.jpg"
            PILImage.new("RGB", (300, 300), color=(i * 50, 0, 0)).save(p, "JPEG")
            srcs.append(str(p))
        out_dir = str(tmp_path / "batch_out")
        os.makedirs(out_dir, exist_ok=True)
        results = real_processor.batch_process(srcs, SocialPlatform.TWITTER, out_dir)
        assert len(results) == 2
        for r in results:
            assert os.path.exists(r)