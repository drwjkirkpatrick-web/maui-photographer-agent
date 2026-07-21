"""Tests for LivePhotoConverter — runs entirely in mock_mode (no ffmpeg/moviepy).

WHY MOCK MODE HERE: the converter's real work needs ffmpeg-python or moviepy
and actual media files, which would make the test suite heavy and flaky. In
mock_mode every method returns a simulated path or dict, so we can verify the
full public API, platform specs, and return-shape contracts quickly and
deterministically.
"""

import pytest

from maui_photo.core.config import Config
from maui_photo.core.types import SocialPlatform
from maui_photo.modules.live_photo_converter import (
    LivePhotoConverter,
    PLATFORM_VIDEO_SPECS,
)


# ──────────────────────────── fixtures ──────────────────────────────────────

@pytest.fixture
def converter():
    """A converter in mock mode — no real files or media libs needed."""
    return LivePhotoConverter(Config(mock_mode=True))


@pytest.fixture
def live_pair():
    """A canonical Live Photo pair dict (matching stems, classic iPhone exts)."""
    return {"image_path": "/photos/IMG_1234.HEIC", "video_path": "/photos/IMG_1234.MOV"}


# ─────────────────────────── is_live_photo ──────────────────────────────────

class TestIsLivePhoto:
    def test_is_live_photo_true_in_mock_mode(self, converter, live_pair):
        """In mock mode, both paths present ⇒ True."""
        assert converter.is_live_photo(
            live_pair["image_path"], live_pair["video_path"]
        ) is True

    def test_is_live_photo_missing_video_returns_false(self, converter):
        """No video_path and (in mock mode) no auto-discovery ⇒ False."""
        assert converter.is_live_photo("/photos/IMG_1234.HEIC") is False

    def test_is_live_photo_empty_image_returns_false(self, converter):
        """An empty/None image path can never be a Live Photo."""
        assert converter.is_live_photo("", "/photos/IMG_1234.MOV") is False


# ─────────────────────────── extract_video ──────────────────────────────────

class TestExtractVideo:
    def test_extract_video_returns_mp4_path(self, converter, live_pair):
        out = converter.extract_video(live_pair)
        # The extracted video should be an .mp4 path (we re-mux to mp4).
        assert out.endswith(".mp4")
        # And it must be a non-empty string we could hand to a caller.
        assert isinstance(out, str) and len(out) > 0

    def test_extract_video_honors_output_path(self, converter, live_pair):
        """If the caller gives an explicit output_path, it should be respected."""
        out = converter.extract_video(live_pair, output_path="/out/my_clip.mov")
        # Mock mode normalizes the extension to the produced format (.mp4),
        # but the directory/name stem must come from the caller.
        assert "/out/my_clip" in out

    def test_extract_video_missing_video_path_raises(self, converter):
        """A pair dict without video_path is a caller bug, not a mock shortcut."""
        with pytest.raises(ValueError):
            converter.extract_video({"image_path": "/x.HEIC"})


# ─────────────────────────── create_short_clip ──────────────────────────────

class TestCreateShortClip:
    def test_create_short_clip_returns_mp4(self, converter, live_pair):
        out = converter.create_short_clip(
            live_pair["image_path"], live_pair["video_path"]
        )
        assert out.endswith(".mp4")

    def test_create_short_clip_default_duration_is_3(self, converter, live_pair):
        """The default `duration` must be 3.0 (native Live Photo length).

        We assert this via the method signature default rather than by
        measuring a real clip, since mock mode doesn't produce real video.
        """
        import inspect
        sig = inspect.signature(converter.create_short_clip)
        assert sig.parameters["duration"].default == 3.0

    def test_create_short_clip_custom_duration(self, converter, live_pair):
        """A custom duration should be accepted and still return a path."""
        out = converter.create_short_clip(
            live_pair["image_path"], live_pair["video_path"], duration=6.5
        )
        assert out.endswith(".mp4")

    def test_create_short_clip_custom_format(self, converter, live_pair):
        """A non-default format should surface in the returned path extension."""
        out = converter.create_short_clip(
            live_pair["image_path"], live_pair["video_path"], format="mov"
        )
        assert out.endswith(".mov")


# ─────────────────────────── add_motion_to_still ────────────────────────────

class TestAddMotionToStill:
    def test_ken_burns_motion(self, converter):
        out = converter.add_motion_to_still(
            "/photos/sunset.jpg", motion_type="ken_burns"
        )
        assert out.endswith(".mp4")
        # The motion type should be reflected in the simulated path so we
        # can tell effects apart in batch output.
        assert "ken_burns" in out

    def test_parallax_motion(self, converter):
        out = converter.add_motion_to_still(
            "/photos/beach_pano.jpg", motion_type="parallax", duration=4.0
        )
        assert out.endswith(".mp4")
        assert "parallax" in out

    def test_fade_motion(self, converter):
        out = converter.add_motion_to_still(
            "/photos/portrait.jpg", motion_type="fade", duration=2.0
        )
        assert out.endswith(".mp4")
        assert "fade" in out

    def test_unknown_motion_type_raises(self, converter):
        """A typo in motion_type should fail fast with a clear error."""
        with pytest.raises(ValueError, match="Unknown motion_type"):
            converter.add_motion_to_still("/x.jpg", motion_type="zoom")


# ─────────────────────────── optimize_for_platform ──────────────────────────

class TestOptimizeForPlatform:
    def test_optimize_instagram(self, converter):
        out = converter.optimize_for_platform("/v/clip.mp4", SocialPlatform.INSTAGRAM)
        assert out.endswith(".mp4")
        assert "instagram" in out

    def test_optimize_facebook(self, converter):
        out = converter.optimize_for_platform("/v/clip.mp4", SocialPlatform.FACEBOOK)
        assert "facebook" in out

    def test_optimize_pinterest(self, converter):
        out = converter.optimize_for_platform("/v/clip.mp4", SocialPlatform.PINTEREST)
        assert "pinterest" in out

    def test_optimize_twitter(self, converter):
        out = converter.optimize_for_platform("/v/clip.mp4", SocialPlatform.TWITTER)
        assert "twitter" in out

    def test_optimize_unknown_platform_raises(self, converter):
        with pytest.raises(ValueError, match="No video spec"):
            converter.optimize_for_platform("/v/clip.mp4", "myspace")


# ─────────────────────────── batch_convert ──────────────────────────────────

class TestBatchConvert:
    def test_batch_convert_multiple_pairs(self, converter):
        pairs = [
            {"image_path": "/p/IMG_0001.HEIC", "video_path": "/p/IMG_0001.MOV"},
            {"image_path": "/p/IMG_0002.HEIC", "video_path": "/p/IMG_0002.MOV"},
            {"image_path": "/p/IMG_0003.HEIC", "video_path": "/p/IMG_0003.MOV"},
        ]
        results = converter.batch_convert_live_photos(pairs, "/out")
        assert len(results) == 3
        # Every result should be a .mp4 path.
        assert all(r.endswith(".mp4") for r in results)

    def test_batch_convert_with_platform_optimization(self, converter):
        pairs = [
            {"image_path": "/p/IMG_0001.HEIC", "video_path": "/p/IMG_0001.MOV"},
            {"image_path": "/p/IMG_0002.HEIC", "video_path": "/p/IMG_0002.MOV"},
        ]
        results = converter.batch_convert_live_photos(
            pairs, "/out", platform=SocialPlatform.INSTAGRAM
        )
        assert len(results) == 2
        # Platform-optimized outputs should carry the platform tag.
        assert all("instagram" in r for r in results)

    def test_batch_convert_empty_list_returns_empty(self, converter):
        """An empty input list must return an empty list (no error)."""
        assert converter.batch_convert_live_photos([], "/out") == []


# ─────────────────────────── get_video_info ─────────────────────────────────

class TestGetVideoInfo:
    def test_get_video_info_returns_expected_keys(self, converter):
        info = converter.get_video_info("/v/clip.mp4")
        expected_keys = {"duration", "width", "height", "format", "file_size_mb", "fps"}
        assert set(info.keys()) == expected_keys

    def test_get_video_info_mock_defaults_are_reasonable(self, converter):
        """Mock defaults should look like a real iPhone Live Photo export:
        ~3s, vertical 1080x1920, 30fps, small file."""
        info = converter.get_video_info("/v/clip.mp4")
        assert info["duration"] == 3.0
        assert info["width"] == 1080
        assert info["height"] == 1920
        assert info["format"] == "mp4"
        assert info["fps"] == 30
        assert info["file_size_mb"] > 0


# ─────────────────────────── platform specs ─────────────────────────────────

class TestPlatformVideoSpecs:
    def test_instagram_reels_is_9_16_vertical(self):
        """Instagram Reels must be 1080x1920 (vertical 9:16)."""
        spec = PLATFORM_VIDEO_SPECS[SocialPlatform.INSTAGRAM]
        assert spec["width"] == 1080
        assert spec["height"] == 1920
        assert spec["aspect_ratio"] == "9:16"
        # Vertical: height > width.
        assert spec["height"] > spec["width"]

    def test_instagram_stories_dimensions(self):
        """Stories share the 1080x1920 canvas but cap at 15s per segment."""
        spec = PLATFORM_VIDEO_SPECS["instagram_stories"]
        assert spec["width"] == 1080
        assert spec["height"] == 1920
        assert spec["max_duration_s"] == 15

    def test_all_platforms_have_required_fields(self):
        """Every spec entry must define width, height, aspect, and max duration."""
        for key, spec in PLATFORM_VIDEO_SPECS.items():
            assert "width" in spec, f"{key} missing width"
            assert "height" in spec, f"{key} missing height"
            assert "aspect_ratio" in spec, f"{key} missing aspect_ratio"
            assert "max_duration_s" in spec, f"{key} missing max_duration_s"

    def test_facebook_and_twitter_are_16_9_landscape(self):
        for platform in (SocialPlatform.FACEBOOK, SocialPlatform.TWITTER):
            spec = PLATFORM_VIDEO_SPECS[platform]
            assert spec["aspect_ratio"] == "16:9"
            assert spec["width"] == 1280
            assert spec["height"] == 720

    def test_pinterest_is_2_3_vertical(self):
        spec = PLATFORM_VIDEO_SPECS[SocialPlatform.PINTEREST]
        assert spec["width"] == 1000
        assert spec["height"] == 1500
        assert spec["aspect_ratio"] == "2:3"


# ─────────────────────────── mock-mode path contract ────────────────────────

class TestMockModePaths:
    """All mock-mode methods should return simulated-looking paths (not real)."""

    def test_mock_paths_are_simulated_not_real(self, converter, live_pair):
        """Every mock-mode output should be a string under /mock/output or
        the caller-supplied path — never a real on-disk artifact."""
        extracted = converter.extract_video(live_pair)
        clip = converter.create_short_clip(
            live_pair["image_path"], live_pair["video_path"]
        )
        motion = converter.add_motion_to_still(live_pair["image_path"])
        optimized = converter.optimize_for_platform(
            clip, SocialPlatform.INSTAGRAM
        )

        for p in (extracted, clip, motion, optimized):
            assert isinstance(p, str)
            assert p.endswith(".mp4")
            # Mock paths either live under /mock/output or honor a caller path,
            # but in all cases the file must not actually exist on disk.
            import os
            assert not os.path.exists(p), f"mock mode should not create {p}"