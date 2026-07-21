"""Shooting plan module for the Maui Photographer Agent.

WHY: A structured shooting plan helps the photographer organize their day
around light conditions — sunrise, golden hour, midday, sunset. This
module generates a time-based plan template without hardcoding specific
locations, since the photographer knows their own spots.

WHAT IT KEEPS:
    - Day-long shooting plan generator (sunrise → midday → sunset)
    - Time-of-day recommendations (golden hour timing for Hawaii latitude)
    - Generic safety reminders (ocean, sun, terrain)
    - Custom location support — the photographer adds their own spots

WHAT WAS REMOVED (per user request):
    - Hardcoded database of specific Maui locations
    - Per-location safety notes, access info, tide/wind details
    - The photographer can find locations themselves
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from maui_photo.core.config import Config
from maui_photo.core.types import PhotoCategory

logger = logging.getLogger(__name__)


@dataclass
class CustomLocation:
    """A user-defined shooting location."""
    name: str
    best_time_of_day: str = "anytime"  # sunrise, golden_hour, sunset, midday, anytime
    notes: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "best_time_of_day": self.best_time_of_day, "notes": self.notes}


# ──────────────────── Hawaii Sun Timing ──────────────────────────────

# Approximate sunrise/sunset times for Maui by month (HST)
# NOTE: These are averages — actual times vary by a few minutes daily.
# The photographer should check a precise sun calculator for exact timing.
HAWAII_SUN_TIMES: dict[int, dict[str, str]] = {
    1:  {"sunrise": "07:10", "sunset": "18:00"},
    2:  {"sunrise": "06:55", "sunset": "18:15"},
    3:  {"sunrise": "06:35", "sunset": "18:30"},
    4:  {"sunrise": "06:10", "sunset": "18:45"},
    5:  {"sunrise": "05:50", "sunset": "19:00"},
    6:  {"sunrise": "05:45", "sunset": "19:15"},
    7:  {"sunrise": "05:50", "sunset": "19:15"},
    8:  {"sunrise": "06:00", "sunset": "19:00"},
    9:  {"sunrise": "06:10", "sunset": "18:35"},
    10: {"sunrise": "06:20", "sunset": "18:10"},
    11: {"sunrise": "06:35", "sunset": "17:50"},
    12: {"sunrise": "06:55", "sunset": "17:50"},
}

# General safety reminders for outdoor photography in Maui
GENERAL_SAFETY_TIPS = [
    "Check ocean conditions before shooting near water — never turn your back on the waves",
    "Bring water and sun protection — Maui sun is intense even on cloudy days",
    "Wear sturdy shoes for rocky or volcanic terrain",
    "Tell someone where you're going if shooting alone at remote locations",
    "Respect cultural sites and private property — research access before going",
    "Watch for flash flood signs in valleys and stream areas",
]


class ShootingPlanner:
    """Generates shooting plans and manages custom locations.

    The planner creates a time-based schedule for a photography day,
    organized around the best light conditions. The photographer adds
    their own locations — this module just structures the timing.
    """

    def __init__(self, config: Config):
        self.config = config
        self._custom_locations: list[CustomLocation] = []

    # ──────────────────── Custom Locations ──────────────────────────

    def add_location(self, name: str, best_time: str = "anytime", notes: str = "") -> CustomLocation:
        """Add a custom shooting location."""
        loc = CustomLocation(name=name, best_time_of_day=best_time, notes=notes)
        self._custom_locations.append(loc)
        logger.info("Added custom location: %s", name)
        return loc

    def list_locations(self) -> list[CustomLocation]:
        """List all custom locations."""
        return self._custom_locations

    def remove_location(self, name: str) -> bool:
        """Remove a custom location by name. Returns True if found."""
        for i, loc in enumerate(self._custom_locations):
            if loc.name.lower() == name.lower():
                self._custom_locations.pop(i)
                return True
        return False

    # ──────────────────── Sun Timing ────────────────────────────────

    def get_sun_times(self, target_date: date | None = None) -> dict:
        """Get approximate sunrise/sunset times for Maui on a given date."""
        month = (target_date or date.today()).month
        times = HAWAII_SUN_TIMES.get(month, HAWAII_SUN_TIMES[7])

        # Calculate golden hour windows (roughly 30 min after sunrise, 30 min before sunset)
        sunrise = times["sunrise"]
        sunset = times["sunset"]

        return {
            "date": (target_date or date.today()).isoformat(),
            "sunrise": sunrise,
            "sunset": sunset,
            "morning_golden_hour": f"{sunrise} - {self._add_minutes(sunrise, 60)}",
            "evening_golden_hour": f"{self._subtract_minutes(sunset, 60)} - {sunset}",
            "blue_hour_morning": f"{self._subtract_minutes(sunrise, 30)} - {sunrise}",
            "blue_hour_evening": f"{sunset} - {self._add_minutes(sunset, 30)}",
        }

    @staticmethod
    def _add_minutes(time_str: str, minutes: int) -> str:
        h, m = map(int, time_str.split(":"))
        total = h * 60 + m + minutes
        return f"{total // 60:02d}:{total % 60:02d}"

    @staticmethod
    def _subtract_minutes(time_str: str, minutes: int) -> str:
        h, m = map(int, time_str.split(":"))
        total = h * 60 + m - minutes
        return f"{total // 60:02d}:{total % 60:02d}"

    # ──────────────────── Shooting Plan ─────────────────────────────

    def generate_shooting_plan(
        self,
        target_date: date | None = None,
        categories: list[PhotoCategory] | None = None,
    ) -> list[dict]:
        """Generate a day-long shooting plan based on light conditions.

        The plan suggests time blocks:
        - Blue hour (before sunrise): low light, moody
        - Morning golden hour: warm light, best for landscapes and beaches
        - Midday: harsh light, good for underwater/forest/town
        - Afternoon: warming light, good for wildlife
        - Evening golden hour: the hero slot — sunsets and ocean
        - Blue hour (after sunset): cool tones, cityscapes

        If the photographer has custom locations, they're slotted into
        the appropriate time block based on their best_time preference.
        """
        target = target_date or date.today()
        sun = self.get_sun_times(target)

        plan: list[dict] = []
        all_categories = categories or [PhotoCategory.SUNSET, PhotoCategory.OCEAN, PhotoCategory.BEACH]

        # Blue hour morning
        matching_locs = [l for l in self._custom_locations if l.best_time_of_day == "sunrise"]
        plan.append({
            "time": sun["blue_hour_morning"],
            "light": "blue hour (pre-dawn)",
            "suggested_categories": ["landscape"],
            "location": matching_locs[0].name if matching_locs else "Your choice",
            "tips": ["Tripod essential", "Long exposures for smooth water", "Cool blue tones"],
        })

        # Morning golden hour
        matching_locs = [l for l in self._custom_locations if l.best_time_of_day in ("sunrise", "golden_hour")]
        plan.append({
            "time": sun["morning_golden_hour"],
            "light": "golden hour (morning)",
            "suggested_categories": [c.value for c in all_categories if c in (PhotoCategory.BEACH, PhotoCategory.OCEAN, PhotoCategory.LANDSCAPE)],
            "location": matching_locs[0].name if matching_locs else "Your choice",
            "tips": ["Warm directional light", "Shoot with the sun to your side or back", "Best for beaches and ocean"],
        })

        # Midday
        plan.append({
            "time": "11:00 - 14:00",
            "light": "midday (harsh)",
            "suggested_categories": ["wildlife", "portrait", "other"],
            "location": "Your choice",
            "tips": ["Use ND filter for bright conditions", "Good for forest/town/underwater", "Avoid direct sun for landscapes"],
        })

        # Evening golden hour (the hero slot)
        matching_locs = [l for l in self._custom_locations if l.best_time_of_day in ("sunset", "golden_hour")]
        plan.append({
            "time": sun["evening_golden_hour"],
            "light": "golden hour (evening)",
            "suggested_categories": [c.value for c in all_categories if c in (PhotoCategory.SUNSET, PhotoCategory.OCEAN, PhotoCategory.BEACH)],
            "location": matching_locs[0].name if matching_locs else "Your choice",
            "tips": ["The best light of the day", "Arrive 30 min early to set up", "Shoot until the sun is fully below the horizon"],
        })

        # Blue hour evening
        plan.append({
            "time": sun["blue_hour_evening"],
            "light": "blue hour (post-sunset)",
            "suggested_categories": ["landscape", "other"],
            "location": "Your choice",
            "tips": ["Rich blue tones", "Long exposures", "City lights starting to appear"],
        })

        return plan

    # ──────────────────── Safety Reminders ──────────────────────────

    def safety_reminders(self) -> list[str]:
        """Get general outdoor photography safety reminders for Maui."""
        return GENERAL_SAFETY_TIPS

    def safety_briefing(self, target_date: date | None = None) -> dict:
        """Generate a pre-shoot safety briefing."""
        sun = self.get_sun_times(target_date)
        return {
            "date": (target_date or date.today()).isoformat(),
            "sun_times": sun,
            "safety_tips": self.safety_reminders(),
            "reminder": "Always check current ocean and weather conditions before heading out. Your safety is more important than any photograph.",
        }