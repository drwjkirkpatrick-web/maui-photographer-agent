"""Tests for caption_studio — tone generation, variants, hooks, CTAs."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.caption_studio import CaptionStudio


@pytest.fixture
def studio():
    return CaptionStudio(Config(mock_mode=True, business_name="Test Photo Co"))

@pytest.fixture
def photo():
    return Photo(
        id="ph-001", title="Test Sunset",
        category=PhotoCategory.SUNSET, tags=["sunset", "maui", "golden"],
        price=75.0, date_taken=date(2026, 7, 15), location="Kapalua, Maui",
    )


class TestGenerateCaption:
    def test_inspirational_caption(self, studio, photo):
        cap = studio.generate_caption(photo, tone="inspirational")
        assert len(cap) > 10
        assert "Kapalua" in cap  # location filled in

    def test_minimal_caption(self, studio, photo):
        cap = studio.generate_caption(photo, tone="minimal")
        assert len(cap) < 200  # minimal should be short

    def test_promotional_caption_with_cta(self, studio, photo):
        cap = studio.generate_caption(photo, tone="promotional", cta_type="sell")
        assert "link in bio" in cap.lower() or "print" in cap.lower() or "dm" in cap.lower()

    def test_platform_truncation(self, studio, photo):
        cap = studio.generate_caption(photo, tone="storytelling", platform=SocialPlatform.TWITTER)
        assert len(cap) <= 280

    def test_community_tone_engages(self, studio, photo):
        cap = studio.generate_caption(photo, tone="community")
        # Community captions should either ask a question or invite interaction
        assert "?" in cap or "tag" in cap.lower() or "rate" in cap.lower() or "comment" in cap.lower()


class TestGenerateVariants:
    def test_multiple_variants(self, studio, photo):
        variants = studio.generate_variants(photo, platform=SocialPlatform.INSTAGRAM, count=3)
        assert len(variants) == 3

    def test_variants_different_tones(self, studio, photo):
        variants = studio.generate_variants(
            photo, tones=["inspirational", "storytelling", "community"], count=3,
        )
        tones = [v["tone"] for v in variants]
        assert "inspirational" in tones
        assert "storytelling" in tones

    def test_variant_has_hook_strength(self, studio, photo):
        variants = studio.generate_variants(photo, count=2)
        for v in variants:
            assert 0 <= v["hook_strength"] <= 100

    def test_variant_has_length(self, studio, photo):
        variants = studio.generate_variants(photo, count=1)
        assert variants[0]["length"] > 0


class TestHooks:
    def test_generate_hooks(self, studio, photo):
        hooks = studio.generate_hooks(photo, count=3)
        assert len(hooks) == 3
        for h in hooks:
            assert len(h) > 5

    def test_hooks_for_ocean(self, studio):
        ocean = Photo(id="p", title="Ocean", category=PhotoCategory.OCEAN, location="Maui")
        hooks = studio.generate_hooks(ocean, count=2)
        assert len(hooks) == 2


class TestCTA:
    def test_suggest_cta_engage(self, studio, photo):
        cta = studio.suggest_cta(photo, SocialPlatform.INSTAGRAM, "engage")
        assert len(cta) > 5

    def test_suggest_cta_sell(self, studio, photo):
        cta = studio.suggest_cta(photo, SocialPlatform.INSTAGRAM, "sell")
        assert "print" in cta.lower() or "link" in cta.lower() or "dm" in cta.lower()


class TestABTesting:
    def test_record_variant(self, studio, photo):
        vid = studio.record_variant(
            photo.id, SocialPlatform.INSTAGRAM, "inspirational",
            "Test caption", "engage", "post-1", 75.5,
        )
        assert vid.startswith("cap-")

    def test_variant_performance(self, studio, photo):
        studio.record_variant(photo.id, SocialPlatform.INSTAGRAM, "inspirational", "cap1", "engage", "p1", 80)
        studio.record_variant(photo.id, SocialPlatform.INSTAGRAM, "storytelling", "cap2", "engage", "p2", 50)
        perf = studio.get_variant_performance()
        assert len(perf) == 2
        # Inspirational (80) should be higher than storytelling (50)
        assert perf[0]["avg_engagement"] >= perf[1]["avg_engagement"]

    def test_best_tone_for_platform(self, studio, photo):
        studio.record_variant(photo.id, SocialPlatform.INSTAGRAM, "inspirational", "cap1", "engage", "p1", 90)
        studio.record_variant(photo.id, SocialPlatform.INSTAGRAM, "minimal", "cap2", "engage", "p2", 40)
        best = studio.best_tone_for_platform(SocialPlatform.INSTAGRAM)
        assert best == "inspirational"

    def test_best_tone_no_data(self, studio):
        assert studio.best_tone_for_platform(SocialPlatform.PINTEREST) is None
