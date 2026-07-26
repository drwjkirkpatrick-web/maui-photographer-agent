"""Tests for post_scheduler_pro — queue, smart scheduling, conflicts, export."""

import pytest
from datetime import datetime, date, timedelta

from maui_photo.core.config import Config
from maui_photo.core.types import SocialPlatform
from maui_photo.modules.post_scheduler_pro import PostSchedulerPro


@pytest.fixture
def scheduler():
    return PostSchedulerPro(Config(mock_mode=True))


class TestQueueManagement:
    def test_add_to_queue(self, scheduler):
        qid = scheduler.add_to_queue(
            "ph-001", SocialPlatform.INSTAGRAM,
            datetime(2026, 7, 27, 17, 0),
            caption="Test post", hashtags=["maui", "sunset"],
        )
        assert qid.startswith("q-")
        queue = scheduler.get_queue()
        assert len(queue) == 1

    def test_remove_from_queue(self, scheduler):
        qid = scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 17, 0))
        assert scheduler.remove_from_queue(qid) is True
        assert len(scheduler.get_queue()) == 0

    def test_remove_nonexistent(self, scheduler):
        assert scheduler.remove_from_queue("nonexistent") is False

    def test_pause_and_resume(self, scheduler):
        qid = scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 17, 0))
        assert scheduler.pause_queue_item(qid) is True
        assert len(scheduler.get_queue()) == 0  # paused not in queued
        assert len(scheduler.get_queue("paused")) == 1
        assert scheduler.resume_queue_item(qid) is True
        assert len(scheduler.get_queue()) == 1

    def test_reorder(self, scheduler):
        qid = scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 17, 0))
        new_time = datetime(2026, 7, 28, 12, 0)
        assert scheduler.reorder_queue(qid, new_time) is True
        queue = scheduler.get_queue()
        assert queue[0]["scheduled_time"] == new_time


class TestQueueQueries:
    def test_get_upcoming(self, scheduler):
        now = datetime.now()
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, now + timedelta(hours=2))
        scheduler.add_to_queue("ph-002", SocialPlatform.FACEBOOK, now + timedelta(hours=6))
        scheduler.add_to_queue("ph-003", SocialPlatform.TWITTER, now + timedelta(hours=48))
        upcoming = scheduler.get_upcoming(hours=24)
        assert len(upcoming) == 2

    def test_queue_stats(self, scheduler):
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 17, 0))
        scheduler.add_to_queue("ph-002", SocialPlatform.FACEBOOK, datetime(2026, 7, 27, 12, 0))
        stats = scheduler.get_queue_stats()
        assert stats["total"] == 2
        assert stats["by_status"]["queued"] == 2


class TestSmartScheduling:
    def test_find_best_slot(self, scheduler):
        slot = scheduler.find_best_slot(SocialPlatform.INSTAGRAM, date(2026, 7, 27))
        assert slot.date() == date(2026, 7, 27)
        assert 6 <= slot.hour <= 22

    def test_find_best_slot_avoids_taken(self, scheduler):
        target_date = date(2026, 7, 27)
        # Fill the 12pm slot
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime.combine(target_date, datetime.min.time().replace(hour=12)))
        slot = scheduler.find_best_slot(SocialPlatform.INSTAGRAM, target_date)
        assert slot.hour != 12  # should avoid the taken slot


class TestAutoScheduleWeek:
    def test_auto_schedule(self, scheduler):
        items = [
            {"photo_id": "p1", "platform": "instagram", "caption": "cap1", "category": "ocean"},
            {"photo_id": "p2", "platform": "instagram", "caption": "cap2", "category": "sunset"},
            {"photo_id": "p3", "platform": "facebook", "caption": "cap3", "category": "beach"},
            {"photo_id": "p4", "platform": "instagram", "caption": "cap4", "category": "ocean"},
            {"photo_id": "p5", "platform": "pinterest", "caption": "cap5", "category": "landscape"},
        ]
        scheduled = scheduler.auto_schedule_week(items, posts_per_day=1)
        assert len(scheduled) == 5
        # Check each has a queue_id and scheduled_time
        for s in scheduled:
            assert "queue_id" in s
            assert "scheduled_time" in s

    def test_auto_schedule_rotation(self, scheduler):
        items = [
            {"photo_id": "p1", "platform": "instagram", "caption": "cap1", "category": "ocean"},
            {"photo_id": "p2", "platform": "instagram", "caption": "cap2", "category": "ocean"},
            {"photo_id": "p3", "platform": "instagram", "caption": "cap3", "category": "sunset"},
        ]
        scheduled = scheduler.auto_schedule_week(items, posts_per_day=1)
        # First and third should be different categories (rotation)
        cats = [s["category"] for s in scheduled]
        if len(cats) >= 2:
            assert cats[0] != cats[1] or len(cats) < 3


class TestConflictDetection:
    def test_detect_conflicts(self, scheduler):
        t = datetime(2026, 7, 27, 17, 0)
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, t)
        scheduler.add_to_queue("ph-002", SocialPlatform.FACEBOOK, t + timedelta(minutes=10))
        conflicts = scheduler.detect_conflicts(window_minutes=30)
        assert len(conflicts) == 1

    def test_no_conflicts(self, scheduler):
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 10, 0))
        scheduler.add_to_queue("ph-002", SocialPlatform.FACEBOOK, datetime(2026, 7, 27, 17, 0))
        conflicts = scheduler.detect_conflicts(window_minutes=30)
        assert len(conflicts) == 0


class TestExport:
    def test_export_json(self, scheduler):
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 17, 0))
        exported = scheduler.export_schedule("json")
        assert '"photo_id"' in exported

    def test_export_csv(self, scheduler):
        scheduler.add_to_queue("ph-001", SocialPlatform.INSTAGRAM, datetime(2026, 7, 27, 17, 0))
        exported = scheduler.export_schedule("csv")
        assert "photo_id" in exported
