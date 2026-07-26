"""Tests for engagement_predictor — prediction, scoring, recommendations."""

import pytest
from datetime import datetime, date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.engagement_predictor import EngagementPredictor


@pytest.fixture
def predictor():
    return EngagementPredictor(Config(mock_mode=True))

@pytest.fixture
def photo():
    return Photo(
        id="ph-001", title="Ocean", category=PhotoCategory.OCEAN,
        tags=["ocean", "wave", "blue", "pacific", "maui"], price=125,
        location="Kapalua", date_taken=date(2026, 7, 15),
    )


class TestPredict:
    def test_basic_prediction(self, predictor, photo):
        result = predictor.predict(photo, SocialPlatform.INSTAGRAM, caption="Beautiful Maui ocean!")
        assert "predicted_score" in result
        assert 0 <= result["predicted_score"] <= 100
        assert "confidence" in result
        assert "predicted_engagement" in result

    def test_prediction_has_factors(self, predictor, photo):
        result = predictor.predict(photo, SocialPlatform.INSTAGRAM, caption="Test", hashtags=["maui", "ocean"])
        assert "factors" in result
        assert "photo_score" in result["factors"]
        assert "caption_quality" in result["factors"]
        assert "timing_score" in result["factors"]

    def test_prediction_has_recommendation(self, predictor, photo):
        result = predictor.predict(photo, SocialPlatform.INSTAGRAM, caption="Great shot!")
        assert len(result["recommendation"]) > 10

    def test_prediction_saved(self, predictor, photo):
        predictor.predict(photo, SocialPlatform.INSTAGRAM, caption="Test")
        history = predictor.get_prediction_history()
        assert len(history) == 1


class TestScoringFactors:
    def test_good_caption_scores_higher(self, predictor, photo):
        good = predictor.predict(photo, SocialPlatform.INSTAGRAM,
                                  caption="Maui magic at golden hour! Link in bio for prints. Tag a friend who needs to see this!")
        bad = predictor.predict(photo, SocialPlatform.INSTAGRAM, caption="x")
        assert good["factors"]["caption_quality"] > bad["factors"]["caption_quality"]

    def test_good_hashtags_score_higher(self, predictor, photo):
        good = predictor.predict(photo, SocialPlatform.INSTAGRAM,
                                  hashtags=["maui", "ocean", "wave", "pacific", "hawaii",
                                           "oceanphotography", "mauilife", "aloha"])
        bad = predictor.predict(photo, SocialPlatform.INSTAGRAM, hashtags=[])
        assert good["factors"]["hashtag_quality"] > bad["factors"]["hashtag_quality"]

    def test_optimal_timing(self, predictor, photo):
        # 5pm should be a good slot for Instagram
        good_time = datetime(2026, 7, 16, 17, 0)
        bad_time = datetime(2026, 7, 16, 3, 0)
        good = predictor.predict(photo, SocialPlatform.INSTAGRAM, post_time=good_time)
        bad = predictor.predict(photo, SocialPlatform.INSTAGRAM, post_time=bad_time)
        assert good["factors"]["timing_score"] > bad["factors"]["timing_score"]


class TestRecommendations:
    def test_high_score_recommendation(self, predictor, photo):
        result = predictor.predict(
            photo, SocialPlatform.INSTAGRAM,
            caption="Amazing Maui ocean at golden hour! Link in bio for prints!",
            hashtags=["maui", "ocean", "wave", "pacific", "hawaii"],
        )
        assert "confidence" in result["recommendation"].lower() or "strong" in result["recommendation"].lower() or "good" in result["recommendation"].lower() or "moderate" in result["recommendation"].lower() or "weak" in result["recommendation"].lower()

    def test_low_score_has_suggestions(self, predictor):
        bad_photo = Photo(id="bad", title="Bad", category=PhotoCategory.OTHER, tags=[])
        result = predictor.predict(bad_photo, SocialPlatform.TWITTER, caption="x", hashtags=[])
        assert len(result["recommendation"]) > 20


class TestPredictionTracking:
    def test_resolve_prediction(self, predictor, photo):
        result = predictor.predict(photo, SocialPlatform.INSTAGRAM, caption="Test")
        resolved = predictor.resolve_prediction(result["prediction_id"], 150)
        assert resolved is True

    def test_accuracy_with_data(self, predictor, photo):
        # Make and resolve several predictions
        for i in range(5):
            r = predictor.predict(photo, SocialPlatform.INSTAGRAM, caption=f"Test {i}")
            predictor.resolve_prediction(r["prediction_id"], 100 + i * 20)
        accuracy = predictor.get_prediction_accuracy()
        assert accuracy["count"] == 5
        assert "avg_error_pct" in accuracy
