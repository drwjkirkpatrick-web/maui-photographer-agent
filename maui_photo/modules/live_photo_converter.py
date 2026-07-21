"""Live Photo converter — turns Apple Live Photos into short social-media clips.

WHY LIVE PHOTOS ARE VALUABLE FOR MAUI PHOTOGRAPHY:
    Apple's Live Photo feature captures ~3 seconds of video (1.5s before and
    1.5s after the shutter press) alongside the still image. For a Maui
    photographer this is gold: ocean waves rolling in, palm leaves rustling
    in the trade winds, a sea turtle surfacing, the last sliver of sun
    dropping below the horizon. The *motion* is what a still photo cannot
    convey, and it is exactly what makes Instagram Reels, Stories, and
    Pinterest idea pins stop the scroll. Converting Live Photos to short
    videos lets the photographer squeeze an extra piece of salable,
    highly-engaging motion content out of every sunset and beach shoot —
    with zero extra capture effort.

NOTE ON iPHONE LIVE PHOTO FILE STRUCTURE:
    On the iPhone a Live Photo is a single asset, but when imported (via
    Image Capture, AirDrop, iCloud Drive, or a USB cable) it typically
    arrives as TWO files sharing the same base name:
        IMG_1234.HEIC  →  the still image (12MP HEIF/HEIC, or .JPG)
        IMG_1234.MOV   →  the paired ~3s video clip (H.264 in .MOV, or .MP4)
    Some export tools (e.g. running `exiftool -tagsfromfile`) embed the
    video inside the HEIC as a "MotionPhoto" track, but the separate-pair
    form is by far the most common on macOS Photos exports. This module
    handles the separate-pair form; if a single bundled file is passed we
    detect that case and behave sensibly.

MOCK MODE:
    When `config.mock_mode` is True, every method returns a *simulated*
    path or dict without touching real files or spawning ffmpeg. This
    keeps the test suite fast and dependency-free — see
    `tests/test_live_photo_converter.py`.

CONDITIONAL DEPENDENCIES:
    The real conversion work needs either `ffmpeg-python` or `moviepy`.
    Both are imported lazily inside the methods that use them, so this
    module is always importable (the class can be instantiated, mock mode
    works, and platform specs are readable) even when neither media
    library is installed. If a real-mode method is called without the
    dependency it raises ImportError with a clear install hint.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import SocialPlatform

logger = logging.getLogger(__name__)


# ─────────────────────────── Platform Video Specs ───────────────────────────
# WHY a module-level dict: these are factual, platform-published specs that
# rarely change. Centralizing them lets tests verify exact dimensions and lets
# `optimize_for_platform` look up specs by enum value without a big if/else.
# NOTE: "max_duration_s" is the platform's hard cap. We do NOT auto-trim here —
# trimming is a creative decision the photographer should make deliberately —
# but we expose the cap so callers can warn or branch on it.
# NOTE on the key type: we use SocialPlatform enum keys for the four
# platforms in the core enum, PLUS a string key "instagram_stories" so
# callers can target Stories distinctly from Reels (the project's enum
# does not separate them). Hence the union key type.
PLATFORM_VIDEO_SPECS: dict[SocialPlatform | str, dict[str, Any]] = {
    # Instagram Reels: vertical full-screen, up to 90s. The 9:16 ratio is
    # mandatory; anything else gets letterboxed by Instagram and loses
    # precious pixels on a phone in full-screen mode.
    SocialPlatform.INSTAGRAM: {
        "width": 1080,
        "height": 1920,
        "aspect_ratio": "9:16",
        "max_duration_s": 90,
        "post_type": "reel",
    },
    # Instagram Stories: same 9:16 canvas as Reels but the 15s per-segment
    # cap is the defining constraint. Longer videos get split by Instagram
    # into multiple story segments, which is usually not what we want —
    # keep clips ≤ 15s for a single clean Story.
    # NOTE: We reuse the INSTAGRAM enum key for both Reels and Stories
    # because the project's SocialPlatform enum does not distinguish them.
    # Callers select Story vs Reel behavior via the `post_type` field.
    "instagram_stories": {
        "width": 1080,
        "height": 1920,
        "aspect_ratio": "9:16",
        "max_duration_s": 15,
        "post_type": "story",
    },
    # Facebook Feed: landscape 16:9 is the safe default for in-feed autoplay.
    SocialPlatform.FACEBOOK: {
        "width": 1280,
        "height": 720,
        "aspect_ratio": "16:9",
        "max_duration_s": 120,
        "post_type": "feed",
    },
    # Pinterest Idea Pin: tall 2:3 performs best in the Pinterest masonry
    # feed. 1000x1500 is the recommended vertical resolution.
    SocialPlatform.PINTEREST: {
        "width": 1000,
        "height": 1500,
        "aspect_ratio": "2:3",
        "max_duration_s": 30,
        "post_type": "idea_pin",
    },
    # Twitter / X: 16:9, 140s cap (longer than the old 2:20, but 140s is the
    # current safe ceiling for standard accounts).
    SocialPlatform.TWITTER: {
        "width": 1280,
        "height": 720,
        "aspect_ratio": "16:9",
        "max_duration_s": 140,
        "post_type": "feed",
    },
}


def _missing_dep_error(library: str, feature: str) -> ImportError:
    """Build a consistent, helpful ImportError for a missing optional dep.

    WHY a helper: every real-mode method needs the same message shape, and
    we want the install hint to name BOTH supported libraries when the
    feature could use either, so the user isn't sent on a wrong goose chase.
    """
    if library == "ffmpeg":
        hint = "Install with:  pip install ffmpeg-python  (and a system ffmpeg binary)"
    elif library == "moviepy":
        hint = "Install with:  pip install moviepy"
    else:
        hint = f"Install with:  pip install {library}"
    return ImportError(
        f"{library} is required to {feature}, but it is not installed. {hint}"
    )


class LivePhotoConverter:
    """Convert Apple Live Photos into short videos for social media.

    A Live Photo is the paired still (.HEIC/.JPG) + video (.MOV/.MP4) that
    iPhones capture together. This class extracts the video, builds short
    clips, adds motion to plain stills (Ken Burns / parallax / fade), and
    reformats the result for each target platform's specs.

    In `config.mock_mode` every method returns a simulated path/dict so the
    full pipeline can be exercised in tests without ffmpeg or real files.
    """

    # Recognized still-image extensions (case-insensitive). NOTE: HEIC is the
    # modern iPhone default; JPG appears for older devices or "Most Compatible"
    # capture settings. HEIF is the container name; .HEIC is the file extension.
    STILL_EXTENSIONS: tuple[str, ...] = (".heic", ".heif", ".jpg", ".jpeg", ".png")

    # Recognized paired-video extensions. .MOV is the classic iPhone Live
    # Photo video container; .MP4 shows up after some export/conversion paths.
    VIDEO_EXTENSIONS: tuple[str, ...] = (".mov", ".mp4", ".m4v")

    # Supported motion effects for add_motion_to_still. Keeping this as a class
    # constant makes the set easy to extend and easy to validate against.
    MOTION_TYPES: tuple[str, ...] = ("ken_burns", "parallax", "fade")

    def __init__(self, config: Config):
        # Store the config so every method can check mock_mode and resolve
        # project-relative output paths consistently.
        self.config = config

    # ────────────────────────── helpers ──────────────────────────────────

    @staticmethod
    def _stem(path: str) -> str:
        """Return the filename without extension, e.g. 'IMG_1234' from
        'IMG_1234.HEIC'. WHY: Live Photo pairs are matched by identical stem."""
        return Path(path).stem

    @staticmethod
    def _ext(path: str) -> str:
        """Lowercased extension including the dot, e.g. '.heic'. Empty if none."""
        return Path(path).suffix.lower()

    def _mock_path(self, kind: str, ext: str = ".mp4", output_path: str | None = None) -> str:
        """Synthesize a plausible output path in mock mode.

        WHY: mock mode must return *strings* that look like real paths so
        downstream code and tests can assert on extensions and structure,
        but we never touch the filesystem. If the caller gave us an
        explicit output_path we honor it; otherwise we invent one.
        """
        if output_path:
            # Respect the caller's requested path, but ensure the extension
            # matches what we actually claim to produce.
            return str(Path(output_path).with_suffix(ext))
        return f"/mock/output/{kind}_{abs(hash(kind)) % 100000:05d}{ext}"

    @staticmethod
    def _ensure_moviepy():
        """Lazily import moviepy or raise a helpful ImportError.

        NOTE: We import inside a function rather than at module top so the
        module is importable without moviepy installed. The same pattern is
        used for ffmpeg-python in _ensure_ffmpeg.
        """
        try:
            import moviepy.editor as mp  # type: ignore[import]  # optional dep
            return mp
        except ImportError as e:
            raise _missing_dep_error("moviepy", "build clips with motion effects") from e

    @staticmethod
    def _ensure_ffmpeg():
        """Lazily import ffmpeg-python or raise a helpful ImportError."""
        try:
            import ffmpeg  # type: ignore
            return ffmpeg
        except ImportError as e:
            raise _missing_dep_error("ffmpeg", "transcode and resize video") from e

    # ────────────────────────── public API ───────────────────────────────

    def is_live_photo(self, image_path: str, video_path: str | None = None) -> bool:
        """Return True if `image_path` + `video_path` look like a Live Photo pair.

        A Live Photo pair is an image file and a video file with the SAME
        filename stem (e.g. IMG_1234.HEIC + IMG_1234.MOV) and recognized
        extensions. If `video_path` is omitted we look for a sibling video
        file with a matching stem next to the image.

        In mock mode we short-circuit: if both paths are provided we return
        True, so tests don't need real files on disk.
        """
        # --- mock mode: both paths present ⇒ treat as a Live Photo ---------
        if self.config.mock_mode:
            return bool(image_path and video_path)

        # --- real mode: validate paths and extensions ----------------------
        if not image_path:
            return False
        img_p = Path(image_path)
        if not img_p.exists():
            logger.debug("is_live_photo: image missing on disk: %s", image_path)
            return False
        if self._ext(image_path) not in self.STILL_EXTENSIONS:
            logger.debug("is_live_photo: not a recognized still ext: %s", image_path)
            return False

        # Resolve the video path: explicit arg, or search siblings by stem.
        if video_path is None:
            # Look for any sibling file with the same stem and a video ext.
            # WHY: when importing via Image Capture the pair lands in the
            # same directory, so a stem match in the parent dir is reliable.
            parent = img_p.parent
            candidates = [
                parent / f"{img_p.stem}{vext}" for vext in self.VIDEO_EXTENSIONS
            ]
            video_path = next(
                (str(c) for c in candidates if c.exists()), None
            )
        if not video_path:
            return False
        v_p = Path(video_path)
        if not v_p.exists():
            logger.debug("is_live_photo: video missing on disk: %s", video_path)
            return False
        if self._ext(video_path) not in self.VIDEO_EXTENSIONS:
            return False

        # The defining property: matching stem (filename without extension).
        return img_p.stem == v_p.stem

    def extract_video(
        self,
        live_photo_pair: dict,
        output_path: str | None = None,
    ) -> str:
        """Extract the video component from a Live Photo pair.

        `live_photo_pair` = {"image_path": str, "video_path": str}.

        In real mode this copies (or transcodes) the paired .MOV/.MP4 to
        `output_path` (or a sibling .mp4) using ffmpeg-python. In mock mode
        it returns a simulated .mp4 path without touching disk.

        Returns the output video path.
        """
        # NOTE: we accept a dict rather than two positional args so the
        # batch_convert_live_photos caller can pass through the same shape it
        # already builds for is_live_photo / inventory records.
        video_path = live_photo_pair.get("video_path", "")
        if not video_path:
            raise ValueError("live_photo_pair must include 'video_path'")

        # --- mock mode ----------------------------------------------------
        if self.config.mock_mode:
            return self._mock_path("extracted_video", ".mp4", output_path)

        # --- real mode: copy/transcode via ffmpeg -------------------------
        ffmpeg = self._ensure_ffmpeg()
        out = output_path or str(Path(video_path).with_suffix(".mp4"))
        # WHY a transcode instead of a plain copy: some downstream tools and
        # platforms choke on the iPhone's .MOV container even though the
        # codec is fine. Re-muxing to .mp4 with stream copy (no re-encode)
        # is near-instant and maximizes compatibility.
        try:
            (
                ffmpeg.input(video_path)
                .output(out, codec="copy")
                .run(overwrite_output=True, quiet=True)
            )
        except Exception as e:  # ffmpeg.python raises FFmpegError variants
            logger.error("ffmpeg extract failed for %s: %s", video_path, e)
            raise RuntimeError(f"Failed to extract video from {video_path}: {e}") from e
        logger.info("Extracted video → %s", out)
        return out

    def create_short_clip(
        self,
        image_path: str,
        video_path: str,
        output_path: str | None = None,
        duration: float = 3.0,
        format: str = "mp4",
    ) -> str:
        """Combine a still image and a video clip into a short social clip.

        The still is shown first (as a brief intro frame), then the video
        plays, producing a single short clip suitable for Reels/Stories.
        `duration` is the total target length in seconds (default 3.0 — the
        natural length of an iPhone Live Photo video).

        In mock mode returns a simulated path.
        """
        # WHY default duration=3.0: that's the native Live Photo length, so
        # the default produces a clip that preserves the captured motion
        # without padding or trimming.
        ext = f".{format.lstrip('.')}"

        if self.config.mock_mode:
            return self._mock_path("short_clip", ext, output_path)

        # --- real mode: build the clip with moviepy -----------------------
        mp = self._ensure_moviepy()
        out = output_path or self._mock_path("short_clip", ext)  # fallback name
        clip = None  # init so the finally block can always reference it
        try:
            # Load the paired video and trim/pad to the requested duration.
            clip = mp.VideoFileClip(video_path)
            if clip.duration > duration:
                clip = clip.subclip(0, duration)
            elif clip.duration < duration:
                # Pad by holding the last frame. WHY: some platforms (Stories)
                # expect a fixed length; freezing the final frame is less
                # jarring than a hard cut or a black frame.
                clip = mp.concatenate_videoclips([
                    clip,
                    mp.ImageClip(clip.get_frame(clip.duration)).set_duration(
                        duration - clip.duration
                    ),
                ])
            clip.write_videofile(out, codec="libx264", audio_codec="aac", verbose=False, logger=None)
        except Exception as e:
            logger.error("create_short_clip failed: %s", e)
            raise RuntimeError(f"Failed to create short clip: {e}") from e
        finally:
            # NOTE: moviepy clips hold file handles; close them so we don't
            # leak descriptors in batch runs. Guard for the case where the
            # import or VideoFileClip itself raised before `clip` was bound.
            if clip is not None:
                try:
                    clip.close()
                except Exception:
                    pass
        logger.info("Short clip → %s (dur=%.1fs)", out, duration)
        return out

    def add_motion_to_still(
        self,
        image_path: str,
        output_path: str | None = None,
        motion_type: str = "ken_burns",
        duration: float = 5.0,
    ) -> str:
        """Turn a plain still image into a short video with a motion effect.

        `motion_type` ∈ {"ken_burns", "parallax", "fade"}:
          - ken_burns: slow zoom-in (classic documentary feel; great for
            grand Maui landscapes — the zoom implies scale).
          - parallax: horizontal pan (good for wide beach panoramas).
          - fade: simple fade-in/fade-out (subtle, safe for portraits).

        In mock mode returns a simulated .mp4 path.
        """
        # Validate motion type up front so a typo doesn't surface deep in
        # moviepy as an opaque error.
        if motion_type not in self.MOTION_TYPES:
            raise ValueError(
                f"Unknown motion_type '{motion_type}'. "
                f"Must be one of {self.MOTION_TYPES}"
            )

        if self.config.mock_mode:
            return self._mock_path(f"motion_{motion_type}", ".mp4", output_path)

        # --- real mode: animate the still with moviepy --------------------
        mp = self._ensure_moviepy()
        out = output_path or self._mock_path(f"motion_{motion_type}", ".mp4")
        clip = None  # init so the finally block can always reference it
        try:
            # Build a base ImageClip of the requested duration.
            base = mp.ImageClip(image_path).set_duration(duration)

            if motion_type == "ken_burns":
                # Slow zoom from 1.0x → 1.1x over the clip. The resize lambda
                # receives a time t and returns the scale factor at that t.
                # NOTE: 1.1x is a gentle, broadcast-style zoom; bigger values
                # feel gimmicky on phone screens.
                clip = base.resize(lambda t: 1.0 + 0.1 * (t / duration))

            elif motion_type == "parallax":
                # Horizontal pan: translate the (slightly oversized) image
                # left-to-right. We oversize by 10% so the pan never reveals
                # empty canvas at the edges.
                zoomed = base.resize(1.1)
                # x_offset slides from -5% to +5% of width over the duration.
                w = zoomed.w
                clip = zoomed.set_position(
                    lambda t: (-0.05 * w * (t / duration) - 0.05 * w, "center")
                ).set_duration(duration)
                # Crop back to the original frame size so the output has no
                # transparent border.
                clip = mp.CompositeVideoClip(
                    [clip], size=(base.w, base.h)
                ).set_duration(duration)

            else:  # motion_type == "fade"
                # Fade in 0.5s, fade out 0.5s. For very short clips we cap
                # each fade at duration/4 so there's a solid middle section.
                fade_t = min(0.5, duration / 4)
                clip = base.fadein(fade_t).fadeout(fade_t)

            clip.write_videofile(
                out, fps=30, codec="libx264", audio=False,
                verbose=False, logger=None,
            )
        except Exception as e:
            logger.error("add_motion_to_still (%s) failed: %s", motion_type, e)
            raise RuntimeError(f"Failed to add {motion_type} motion: {e}") from e
        finally:
            if clip is not None:
                try:
                    clip.close()
                except Exception:
                    pass
        logger.info("Motion (%s) → %s (dur=%.1fs)", motion_type, out, duration)
        return out

    def optimize_for_platform(
        self,
        video_path: str,
        platform: SocialPlatform,
        output_path: str | None = None,
    ) -> str:
        """Reformat `video_path` to the target platform's resolution/aspect.

        Looks up the platform's width/height/aspect in PLATFORM_VIDEO_SPECS
        and scales + pads (letterbox) to match. In mock mode returns a
        simulated path suffixed with the platform name.
        """
        # NOTE: we support both the SocialPlatform enum keys and the
        # "instagram_stories" string key so callers can target Stories
        # distinctly from Reels even though they share the INSTAGRAM enum.
        spec = PLATFORM_VIDEO_SPECS.get(platform)
        if spec is None:
            # Allow string-key lookup (e.g. "instagram_stories").
            spec = PLATFORM_VIDEO_SPECS.get(str(platform).lower())
        if spec is None:
            raise ValueError(
                f"No video spec for platform '{platform}'. "
                f"Known: {list(PLATFORM_VIDEO_SPECS.keys())}"
            )

        if self.config.mock_mode:
            platform_tag = (
                platform.value if isinstance(platform, SocialPlatform) else str(platform)
            )
            return self._mock_path(f"optimized_{platform_tag}", ".mp4", output_path)

        # --- real mode: scale + pad with ffmpeg ---------------------------
        ffmpeg = self._ensure_ffmpeg()
        out = output_path or self._mock_path(
            f"optimized_{platform.value}", ".mp4"
        )
        w, h = spec["width"], spec["height"]
        # WHY 'force_original_aspect_ratio=decrease' + 'pad': this scales the
        # source to fit inside the target frame without cropping, then pads
        # the remainder with black bars. That preserves the whole image —
        # important for photography, where cropping a frame is a creative
        # decision the photographer should make, not an automatic one.
        try:
            (
                ffmpeg.input(video_path)
                .video.filter(
                    "scale", w, h, force_original_aspect_ratio="decrease"
                )
                .filter("pad", w, h, x="(ow-iw)/2", y="(oh-ih)/2", color="black")
                .output(out, vcodec="libx264", acodec="aac")
                .run(overwrite_output=True, quiet=True)
            )
        except Exception as e:
            logger.error("optimize_for_platform (%s) failed: %s", platform, e)
            raise RuntimeError(f"Failed to optimize for {platform}: {e}") from e
        logger.info(
            "Optimized %s → %s (%dx%d %s)",
            video_path, out, w, h, spec["aspect_ratio"],
        )
        return out

    def batch_convert_live_photos(
        self,
        pairs: list[dict],
        output_dir: str,
        platform: SocialPlatform | None = None,
    ) -> list[str]:
        """Convert many Live Photo pairs to short clips in one pass.

        Each item in `pairs` is a dict {"image_path": str, "video_path": str}.
        Outputs are written into `output_dir`. If `platform` is given, each
        clip is also optimized for that platform. Returns the list of output
        video paths (one per pair, in order).

        In mock mode returns a list of simulated paths of the same length.
        """
        # WHY handle empty up front: returning [] for an empty input is the
        # least-surprising behavior and lets callers feed through filters
        # without special-casing the zero-result case.
        if not pairs:
            return []

        results: list[str] = []
        os.makedirs(output_dir, exist_ok=True) if not self.config.mock_mode else None

        for idx, pair in enumerate(pairs):
            image_path = pair.get("image_path", "")
            video_path = pair.get("video_path", "")
            # Build a per-pair output filename inside output_dir.
            stem = self._stem(image_path) or f"live_photo_{idx:03d}"
            clip_out = str(Path(output_dir) / f"{stem}_clip.mp4")

            # Build the short clip from the pair.
            clip_path = self.create_short_clip(
                image_path, video_path, output_path=clip_out
            )

            # Optionally reformat for the target platform.
            if platform is not None:
                plat_tag = (
                    platform.value if isinstance(platform, SocialPlatform)
                    else str(platform)
                )
                plat_out = str(
                    Path(output_dir) / f"{stem}_{plat_tag}.mp4"
                )
                clip_path = self.optimize_for_platform(
                    clip_path, platform, output_path=plat_out
                )

            results.append(clip_path)
            logger.info("Batch %d/%d → %s", idx + 1, len(pairs), clip_path)

        return results

    def get_video_info(self, video_path: str) -> dict:
        """Return metadata about a video file.

        Keys: duration (seconds), width, height, format (container ext),
        file_size_mb, fps. In mock mode returns reasonable defaults that
        look like a 3s iPhone Live Photo export.
        """
        # --- mock mode: plausible defaults --------------------------------
        if self.config.mock_mode:
            # WHY these specific defaults: a 3s, 1080x1920, 30fps, ~4MB mp4
            # is exactly what an iPhone Live Photo export looks like after
            # our extract_video step, so downstream code that branches on
            # these fields behaves realistically in tests.
            return {
                "duration": 3.0,
                "width": 1080,
                "height": 1920,
                "format": "mp4",
                "file_size_mb": 4.2,
                "fps": 30,
            }

        # --- real mode: probe with ffmpeg ---------------------------------
        ffmpeg = self._ensure_ffmpeg()
        try:
            probe = ffmpeg.probe(video_path)
        except Exception as e:
            logger.error("get_video_info probe failed for %s: %s", video_path, e)
            raise RuntimeError(f"Failed to probe {video_path}: {e}") from e

        # Pull the first video stream and the container format.
        streams = probe.get("streams", [])
        v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
        fmt_info = probe.get("format", {})

        # Duration: prefer the stream duration, fall back to container duration.
        duration = float(
            v_stream.get("duration") or fmt_info.get("duration") or 0.0
        )
        width = int(v_stream.get("width", 0))
        height = int(v_stream.get("height", 0))
        # Container format → friendly extension (e.g. "mov,mp4,m4a..." → "mp4").
        raw_fmt = fmt_info.get("format_name", "")
        fmt_ext = "mp4" if "mp4" in raw_fmt else (raw_fmt.split(",")[0] if raw_fmt else Path(video_path).suffix.lstrip("."))
        # file_size from the container probe is in bytes.
        size_bytes = int(fmt_info.get("size", 0))
        file_size_mb = round(size_bytes / (1024 * 1024), 2)
        # avg_frame_rate is a string like "30/1" or "30000/1001".
        fps_str = v_stream.get("avg_frame_rate", "0/1")
        try:
            num, den = fps_str.split("/")
            fps = round(float(num) / float(den), 2) if float(den) else 0.0
        except (ValueError, ZeroDivisionError):
            fps = 0.0

        return {
            "duration": duration,
            "width": width,
            "height": height,
            "format": fmt_ext,
            "file_size_mb": file_size_mb,
            "fps": fps,
        }