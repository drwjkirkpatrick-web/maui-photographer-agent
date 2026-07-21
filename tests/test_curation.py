"""Tests for the photo curation engine — scoring, captions, hashtags, batch."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType, SocialPlatform
from maui_photo.modules.curation import CurationEngine, CATEGORY_POPULARITY


@pytest.fixture
def engine():
    return CurationEngine(Config(mock_mode=True, business_name="Maui Photo Co.", website_url="https://example.com"))

@pytest.fixture
def ocean_photo():
    return Photo(
        id="ph-ocean-1", title="Turquoise Pacific at Ka'anapali",
        category=PhotoCategory.OCEAN, file_path="/photos/ocean1.jpg",
        tags=["ocean", "waves", "kaanapali", "pacific"],
        price=125.0, license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2026, 7, 15), location="Ka'anapali Beach, Maui",
    )

@pytest.fixture
def sunset_photo():
    return Photo(
        id="ph-sunset-1", title="Kapalua Golden Hour",
        category=PhotoCategory.SUNSET, file_path="/photos/sunset1.jpg",
        tags=["sunset", "golden hour", "kapalua"],
        price=75.0, date_taken=date(2026, 7, 15),
        location="Kapalua Bay, Maui",
    )

@pytest.fixture
def other_photo():
    return Photo(
        id="ph-other-1", title="Random Shot",
        category=PhotoCategory.OTHER, file_path="/photos/other.jpg",
        tags=["test"], price=10.0, location="Somewhere",
    )


class TestScorePhoto:
    def test_ocean_scores_high(self, engine, ocean_photo):
        score = engine.score_photo(ocean_photo)
        # Ocean + famous location + 4 tags + summer date
        assert score >= 60

    def test_sunset_scores_high(self, engine, sunset_photo):
        score = engine.score_photo(sunset_photo)
        assert score >= 55

    def test_other_scores_lower(self, engine, ocean_photo, other_photo):
        other_score = engine.score_photo(other_photo)
        ocean_score = engine.score_photo(ocean_photo)
        assert other_score < ocean_score

    def test_famous_location_boost(self, engine):
        """Photo at famous location should score higher than same photo elsewhere."""
        famous = Photo(id="p1", title="Test", category=PhotoCategory.OCEAN, location="Ka'anapali, Maui", tags=["ocean"])
        generic = Photo(id="p2", title="Test", category=PhotoCategory.OCEAN, location="Some Random Beach", tags=["ocean"])
        assert engine.score_photo(famous) > engine.score_photo(generic)

    def test_more_tags_score_higher(self, engine):
        few_tags = Photo(id="p1", title="Test", category=PhotoCategory.OCEAN, location="Maui", tags=["ocean"])
        many_tags = Photo(id="p2", title="Test", category=PhotoCategory.OCEAN, location="Maui", tags=["ocean", "wave", "pacific", "blue", "water"])
        assert engine.score_photo(many_tags) > engine.score_photo(few_tags)

    def test_score_max_100(self, engine, ocean_photo):
        score = engine.score_photo(ocean_photo)
        assert score <= 100.0


class TestSelectForPosting:
    def test_select_top_n(self, engine, ocean_photo, sunset_photo, other_photo):
        selected = engine.select_for_posting([other_photo, ocean_photo, sunset_photo], n=2)
        assert len(selected) == 2
        # Ocean should be in top 2
        assert ocean_photo in selected

    def test_select_one(self, engine, ocean_photo, other_photo):
        selected = engine.select_for_posting([ocean_photo, other_photo], n=1)
        assert len(selected) == 1
        assert selected[0] == ocean_photo


class TestSuggestCaption:
    def test_caption_contains_location(self, engine, ocean_photo):
        caption = engine.suggest_caption(ocean_photo)
        assert "Ka'anapali" in caption

    def test_caption_contains_business_name(self, engine, ocean_photo):
        caption = engine.suggest_caption(ocean_photo)
        assert "Maui Photo Co." in caption

    def test_caption_contains_cta(self, engine, ocean_photo):
        caption = engine.suggest_caption(ocean_photo)
        assert "Prints available" in caption or "link in bio" in caption

    def test_different_categories_get_different_templates(self, engine, ocean_photo, sunset_photo):
        ocean_cap = engine.suggest_caption(ocean_photo)
        sunset_cap = engine.suggest_caption(sunset_photo)
        assert ocean_cap != sunset_cap

    def test_caption_deterministic(self, engine, ocean_photo):
        """Same photo always gets same caption (hash-based selection)."""
        cap1 = engine.suggest_caption(ocean_photo)
        cap2 = engine.suggest_caption(ocean_photo)
        assert cap1 == cap2


class TestSuggestHashtags:
    def test_instagram_hashtags(self, engine, ocean_photo):
        tags = engine.suggest_hashtags(ocean_photo, SocialPlatform.INSTAGRAM)
        # Should have the optimal count for IG (10)
        assert len(tags) <= 10
        # All should have # prefix
        assert all(t.startswith("#") for t in tags)
        # Should include maui
        assert any("maui" in t for t in tags)

    def test_twitter_fewer_hashtags(self, engine, ocean_photo):
        ig_tags = engine.suggest_hashtags(ocean_photo, SocialPlatform.INSTAGRAM)
        tw_tags = engine.suggest_hashtags(ocean_photo, SocialPlatform.TWITTER)
        assert len(tw_tags) < len(ig_tags)
        assert len(tw_tags) <= 2

    def test_hashtags_include_branded(self, engine, ocean_photo):
        tags = engine.suggest_hashtags(ocean_photo, SocialPlatform.INSTAGRAM)
        branded = [t for t in tags if "mauiphotoco" in t or "mauiphotographer" in t]
        assert len(branded) >= 1

    def test_hashtags_include_category_tags(self, engine, sunset_photo):
        tags = engine.suggest_hashtags(sunset_photo, SocialPlatform.INSTAGRAM)
        hashtags_str = " ".join(tags).lower()
        assert "sunset" in hashtags_str

    def test_no_duplicate_hashtags(self, engine, ocean_photo):
        tags = engine.suggest_hashtags(ocean_photo, SocialPlatform.INSTAGRAM)
        clean = [t.lstrip("#") for t in tags]
        assert len(clean) == len(set(clean))


class TestBatchCurate:
    def test_batch_curate_returns_sorted(self, engine, ocean_photo, sunset_photo, other_photo):
        results = engine.batch_curate([other_photo, ocean_photo, sunset_photo])
        # Should be sorted by score descending
        scores = [r["score"] for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_batch_curate_includes_captions_and_hashtags(self, engine, ocean_photo):
        results = engine.batch_curate([ocean_photo])
        assert len(results) == 1
        assert "caption" in results[0]
        assert "hashtags" in results[0]
        assert len(results[0]["caption"]) > 0
        assert len(results[0]["hashtags"]) > 0

    def test_batch_curate_post_type_assignment(self, engine, ocean_photo, other_photo):
        results = engine.batch_curate([ocean_photo, other_photo])
        # High-scoring photo should get "feed"
        ocean_result = next(r for r in results if r["photo_id"] == "ph-ocean-1")
        assert ocean_result["post_type"] == "feed"


class TestCurateCollection:
    def test_curate_collection_max_count(self, engine):
        photos = [
            Photo(id=f"p{i}", title=f"Photo {i}", category=PhotoCategory.OCEAN, location="Maui", tags=["ocean"])
            for i in range(10)
        ]
        selected = engine.curate_collection(photos, max_count=5)
        assert len(selected) <= 5

    def test_curate_collection_theme_filter(self, engine):
        photos = [
            Photo(id="p1", title="Ocean", category=PhotoCategory.OCEAN, location="Maui", tags=["ocean"]),
            Photo(id="p2", title="Sunset", category=PhotoCategory.SUNSET, location="Maui", tags=["sunset"]),
        ]
        # Filter by "ocean" theme
        selected = engine.curate_collection(photos, theme="ocean", max_count=10)
        assert all(p.category == PhotoCategory.OCEAN for p in selected)