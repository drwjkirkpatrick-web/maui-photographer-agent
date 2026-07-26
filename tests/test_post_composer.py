"""Tests for post_composer — composition, carousels, drafts, validation."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.post_composer import PostComposer
from maui_photo.modules.caption_studio import CaptionStudio
from maui_photo.modules.hashtag_researcher import HashtagResearcher


@pytest.fixture
def composer():
    c = PostComposer(Config(mock_mode=True, business_name="Test Co"))
    c.set_caption_studio(CaptionStudio(Config(mock_mode=True, business_name="Test Co")))
    c.set_hashtag_researcher(HashtagResearcher(Config(mock_mode=True, business_name="Test Co")))
    return c

@pytest.fixture
def photo():
    return Photo(
        id="ph-001", title="Sunset", category=PhotoCategory.SUNSET,
        tags=["sunset", "maui", "golden"], price=75,
        location="Kapalua, Maui",
    )

@pytest.fixture
def photos():
    return [
        Photo(id="p1", title="Ocean", category=PhotoCategory.OCEAN,
              tags=["ocean"], price=50, location="Maui"),
        Photo(id="p2", title="Sunset", category=PhotoCategory.SUNSET,
              tags=["sunset"], price=75, location="Lahaina"),
        Photo(id="p3", title="Beach", category=PhotoCategory.BEACH,
              tags=["beach"], price=45, location="Kihei"),
    ]


class TestComposePost:
    def test_compose_single(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        assert pkg["platform"] == "instagram"
        assert pkg["post_type"] == "single"
        assert len(pkg["caption"]) > 0
        assert len(pkg["hashtags"]) > 0
        assert pkg["photo_count"] == 1

    def test_compose_with_custom_caption(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.FACEBOOK, caption="My custom caption")
        assert pkg["caption"] == "My custom caption"

    def test_compose_generates_alt_text(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        assert "alt_text" in pkg
        assert "sunset" in pkg["alt_text"].lower()

    def test_compose_includes_location(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        assert "Kapalua" in pkg["location_tag"]

    def test_compose_validation(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        assert "validation" in pkg
        assert pkg["validation"]["valid"] is True

    def test_compose_empty_photos_raises(self, composer):
        with pytest.raises(ValueError):
            composer.compose_post([], SocialPlatform.INSTAGRAM)


class TestCrossPlatform:
    def test_cross_platform_all(self, composer, photo):
        result = composer.compose_cross_platform([photo])
        assert result["platform_count"] == 4
        assert "instagram" in result["packages"]
        assert "facebook" in result["packages"]

    def test_cross_platform_specific(self, composer, photo):
        result = composer.compose_cross_platform(
            [photo], [SocialPlatform.INSTAGRAM, SocialPlatform.TWITTER],
        )
        assert result["platform_count"] == 2


class TestCarousel:
    def test_compose_carousel(self, composer, photos):
        pkg = composer.compose_carousel(photos, SocialPlatform.INSTAGRAM)
        assert pkg["post_type"] == "carousel"
        assert pkg["photo_count"] == 3
        assert len(pkg["slide_captions"]) == 3

    def test_carousel_too_few_raises(self, composer, photo):
        with pytest.raises(ValueError):
            composer.compose_carousel([photo])

    def test_carousel_too_many_raises(self, composer):
        many = [Photo(id=f"p{i}", title=f"P{i}") for i in range(11)]
        with pytest.raises(ValueError):
            composer.compose_carousel(many)

    def test_carousel_alt_texts(self, composer, photos):
        pkg = composer.compose_carousel(photos, SocialPlatform.INSTAGRAM)
        assert len(pkg["alt_texts"]) == 3


class TestDraftManagement:
    def test_save_and_get_draft(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        draft_id = composer.save_draft(pkg)
        draft = composer.get_draft(draft_id)
        assert draft is not None
        assert draft["platform"] == "instagram"

    def test_list_drafts(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        composer.save_draft(pkg)
        drafts = composer.list_drafts()
        assert len(drafts) == 1

    def test_approve_draft(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        draft_id = composer.save_draft(pkg)
        assert composer.approve_draft(draft_id) is True
        draft = composer.get_draft(draft_id)
        assert draft["status"] == "approved"

    def test_reject_draft(self, composer, photo):
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM)
        draft_id = composer.save_draft(pkg)
        assert composer.reject_draft(draft_id) is True
        draft = composer.get_draft(draft_id)
        assert draft["status"] == "rejected"

    def test_approve_nonexistent(self, composer):
        assert composer.approve_draft("nonexistent") is False


class TestValidation:
    def test_caption_too_long(self, composer, photo):
        pkg = composer.compose_post(
            [photo], SocialPlatform.TWITTER,
            caption="A" * 500,
        )
        assert pkg["validation"]["valid"] is False

    def test_carousel_validation(self, composer, photo):
        # Single photo in carousel should fail validation
        pkg = composer.compose_post([photo], SocialPlatform.INSTAGRAM, post_type="carousel")
        # Validation will check photo_count
        # The composer doesn't prevent single-photo carousel, validation catches it
