"""Tests for the viral scheduler — time slot scoring, calendar generation, learning."""

import pytest
from datetime import datetime, date, timedelta

from maui_photo.core.config import Config, PostingSchedule
from maui_photo.core.types import (
    EngagementMetrics, Photo, PhotoCategory, SocialPlatform, SocialPost,
)
from maui_photo.modules.viral_scheduler import ViralScheduler, TimeSlotScore


@pytest.fixture
def scheduler():
    return ViralScheduler(Config(
        mock_mode=True,
        posting_schedule=PostingSchedule(posts_per_day=3, optimal_hours=[7, 12, 17]),
    ))

@pytest.fixture
def photos():
    return [
        Photo(id=f"ph-{i}", title=f"Photo {i}", category=PhotoCategory.OCEAN if i % 2 == 0 else PhotoCategory.SUNSET,
              location="Maui", tags=["maui", "ocean"])
        for i in range(10)
    ]


class TestTimeSlotScoring:
    def test_initial_scores_from_config(self, scheduler):
        """Config's optimal hours should start with higher scores."""
        score_optimal = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, datetime(2026, 7, 21, 12, 0))
        score_off = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, datetime(2026, 7, 21, 3, 0))
        assert score_optimal > score_off

    def test_score_range_0_to_100(self, scheduler):
        for hour in range(24):
            score = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, datetime(2026, 7, 21, hour, 0))
            assert 0 <= score <= 100


class TestLearnFromPost:
    def test_ema_updates_score(self, scheduler):
        """Learning from a high-engagement post should increase that slot's score."""
        dt = datetime(2026, 7, 21, 15, 0)  # 3pm — not an optimal hour initially
        initial_score = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, dt)

        # Learn from a high-engagement post
        scheduler.learn_from_post(
            SocialPlatform.INSTAGRAM, dt,
            EngagementMetrics(likes=500, comments=50, shares=100, saves=80, reach=10000),
        )

        updated_score = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, dt)
        assert updated_score > initial_score

    def test_ema_updates_score_low_engagement(self, scheduler):
        """Learning from a low-engagement post should decrease that slot's score."""
        dt = datetime(2026, 7, 21, 12, 0)  # optimal hour, starts high
        initial_score = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, dt)

        scheduler.learn_from_post(
            SocialPlatform.INSTAGRAM, dt,
            EngagementMetrics(likes=1, reach=10),
        )

        updated_score = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, dt)
        assert updated_score < initial_score

    def test_multiple_observations_converge(self, scheduler):
        """After many observations, score should converge toward observed performance."""
        dt = datetime(2026, 7, 21, 18, 0)

        # Repeatedly observe high engagement
        for _ in range(20):
            scheduler.learn_from_post(
                SocialPlatform.INSTAGRAM, dt,
                EngagementMetrics(likes=300, comments=30, shares=50, saves=40, reach=5000),
            )

        score = scheduler.score_time_slot(SocialPlatform.INSTAGRAM, dt)
        assert score > 60  # Should be high after 20 good observations


class TestOptimalPostingSlots:
    def test_returns_top_n(self, scheduler):
        slots = scheduler.optimal_posting_slots(SocialPlatform.INSTAGRAM, date(2026, 7, 21), top_n=3)
        assert len(slots) == 3

    def test_slots_sorted_by_score(self, scheduler):
        slots = scheduler.optimal_posting_slots(SocialPlatform.INSTAGRAM, date(2026, 7, 21), top_n=5)
        scores = [s["score"] for s in slots]
        assert scores == sorted(scores, reverse=True)

    def test_slots_contain_hour_and_time(self, scheduler):
        slots = scheduler.optimal_posting_slots(SocialPlatform.INSTAGRAM, date(2026, 7, 21), top_n=1)
        assert "hour" in slots[0]
        assert "time" in slots[0]
        assert "score" in slots[0]


class TestViralScore:
    def test_no_data_returns_zero(self, scheduler):
        score = scheduler.viral_score(SocialPlatform.INSTAGRAM, "nonexistent")
        assert score == 0.0


class TestContentCalendar:
    def test_generate_calendar(self, scheduler, photos):
        entries = scheduler.recommend_content_calendar(photos, days=3)
        assert len(entries) > 0
        # Should have entries across 3 days
        dates = {e.date for e in entries}
        assert len(dates) <= 3

    def test_calendar_sorted_by_datetime(self, scheduler, photos):
        entries = scheduler.recommend_content_calendar(photos, days=2)
        for i in range(1, len(entries)):
            assert (entries[i].date, entries[i].time_slot) >= (entries[i-1].date, entries[i-1].time_slot)

    def test_calendar_has_captions(self, scheduler, photos):
        entries = scheduler.recommend_content_calendar(photos, days=1)
        for entry in entries:
            assert len(entry.caption) > 0
            assert len(entry.hashtags) > 0

    def test_auto_schedule(self, scheduler, photos):
        entries = scheduler.auto_schedule(photos, days=7)
        assert len(entries) > 0


class TestAdjustStrategy:
    def test_adjust_strategy_no_data(self, scheduler):
        result = scheduler.adjust_strategy()
        assert "recommendations" in result
        assert isinstance(result["recommendations"], list)

    def test_adjust_strategy_with_data(self, scheduler):
        # Learn from some posts
        dt = datetime(2026, 7, 21, 18, 0)
        for _ in range(10):
            scheduler.learn_from_post(
                SocialPlatform.INSTAGRAM, dt,
                EngagementMetrics(likes=400, comments=40, shares=60, saves=50, reach=8000),
            )

        result = scheduler.adjust_strategy()
        assert result["best_platform"] is not None
        assert len(result["recommendations"]) > 0


class TestEngagementToScore:
    def test_zero_engagement(self, scheduler):
        score = scheduler._engagement_to_score(EngagementMetrics())
        assert score < 50  # Low score for no engagement

    def test_high_engagement(self, scheduler):
        score = scheduler._engagement_to_score(
            EngagementMetrics(likes=500, comments=100, shares=80, saves=60, reach=5000)
        )
        assert score > 50

    def test_high_share_rate_boosts_score(self, scheduler):
        """Posts with high share rates should score higher (shares drive virality)."""
        high_shares = EngagementMetrics(likes=100, comments=10, shares=80, saves=10, reach=1000)
        low_shares = EngagementMetrics(likes=100, comments=10, shares=5, saves=10, reach=1000)
        assert scheduler._engagement_to_score(high_shares) > scheduler._engagement_to_score(low_shares)

    def test_score_capped_at_100(self, scheduler):
        massive = EngagementMetrics(likes=100000, comments=50000, shares=50000, saves=50000, reach=1000000)
        score = scheduler._engagement_to_score(massive)
        assert score <= 100.0