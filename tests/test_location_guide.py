"""Tests for shooting planner — sun timing, custom locations, safety reminders."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import PhotoCategory
from maui_photo.modules.location_guide import ShootingPlanner, CustomLocation, HAWAII_SUN_TIMES


@pytest.fixture
def planner():
    return ShootingPlanner(Config(mock_mode=True))


class TestCustomLocations:
    def test_add_location(self, planner):
        loc = planner.add_location("My Secret Spot", "sunset", "Park at the end of the road")
        assert loc.name == "My Secret Spot"
        assert loc.best_time_of_day == "sunset"
        assert len(planner.list_locations()) == 1

    def test_add_multiple_locations(self, planner):
        planner.add_location("Spot A", "sunrise")
        planner.add_location("Spot B", "sunset")
        planner.add_location("Spot C", "midday")
        assert len(planner.list_locations()) == 3

    def test_remove_location(self, planner):
        planner.add_location("To Remove", "anytime")
        assert planner.remove_location("To Remove") is True
        assert len(planner.list_locations()) == 0

    def test_remove_not_found(self, planner):
        assert planner.remove_location("Nonexistent") is False

    def test_remove_case_insensitive(self, planner):
        planner.add_location("My Spot", "sunset")
        assert planner.remove_location("my spot") is True


class TestSunTimes:
    def test_july_summer(self, planner):
        times = planner.get_sun_times(date(2026, 7, 20))
        assert "sunrise" in times
        assert "sunset" in times
        assert "morning_golden_hour" in times
        assert "evening_golden_hour" in times

    def test_december_winter(self, planner):
        times = planner.get_sun_times(date(2026, 12, 15))
        assert "sunrise" in times
        assert "sunset" in times

    def test_all_months_have_times(self, planner):
        for month in range(1, 13):
            d = date(2026, month, 15)
            times = planner.get_sun_times(d)
            assert times["sunrise"] is not None
            assert times["sunset"] is not None

    def test_blue_hour_exists(self, planner):
        times = planner.get_sun_times(date(2026, 7, 20))
        assert "blue_hour_morning" in times
        assert "blue_hour_evening" in times


class TestShootingPlan:
    def test_plan_has_time_blocks(self, planner):
        plan = planner.generate_shooting_plan(date(2026, 7, 20))
        assert len(plan) >= 4
        for entry in plan:
            assert "time" in entry
            assert "light" in entry
            assert "suggested_categories" in entry
            assert "tips" in entry

    def test_plan_includes_golden_hours(self, planner):
        plan = planner.generate_shooting_plan(date(2026, 7, 20))
        light_types = [e["light"] for e in plan]
        assert any("golden hour" in lt for lt in light_types)

    def test_plan_with_custom_locations(self, planner):
        planner.add_location("Favorite Beach", "sunset", "Great for sunsets")
        plan = planner.generate_shooting_plan(date(2026, 7, 20))
        sunset_entry = next(e for e in plan if "evening" in e["light"])
        assert "Favorite Beach" in sunset_entry["location"]

    def test_plan_with_categories(self, planner):
        plan = planner.generate_shooting_plan(
            date(2026, 7, 20),
            categories=[PhotoCategory.OCEAN, PhotoCategory.SUNSET],
        )
        all_cats = []
        for e in plan:
            all_cats.extend(e["suggested_categories"])
        assert "ocean" in all_cats or "sunset" in all_cats

    def test_plan_default_location_is_your_choice(self, planner):
        plan = planner.generate_shooting_plan(date(2026, 7, 20))
        for entry in plan:
            assert entry["location"] == "Your choice"


class TestSafety:
    def test_safety_reminders_nonempty(self, planner):
        tips = planner.safety_reminders()
        assert len(tips) >= 5

    def test_safety_briefing(self, planner):
        briefing = planner.safety_briefing(date(2026, 7, 20))
        assert "safety_tips" in briefing
        assert "sun_times" in briefing
        assert "reminder" in briefing
        assert len(briefing["safety_tips"]) >= 5

    def test_safety_mentions_ocean(self, planner):
        tips = planner.safety_reminders()
        combined = " ".join(tips).lower()
        assert "ocean" in combined or "water" in combined or "waves" in combined