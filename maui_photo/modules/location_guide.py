"""Maui location guide for the Maui Photographer Agent.

WHY: Maui has dozens of world-class photography locations, each with
specific best times, access requirements, tide conditions, and safety
considerations. This module is a built-in field guide so the photographer
always knows where to go and when.

DATABASE:
    Module-level dict of known Maui locations with:
    - Best time of day (golden hour, blue hour, midday for reefs)
    - Best season (winter for big surf, summer for calm water)
    - Access info (parking, hike required, boat access, etc.)
    - Tide considerations (some locations only work at low tide)
    - Wind considerations (trade winds affect wave patterns)
    - Safety notes (flash flood risk, rogue waves, sun exposure)
    - Recommended gear (ND filters, wide-angle, tripod, etc.)
    - Category affinity (which photo categories work best here)
    - GPS coordinates (approximate)

NOTE: Safety is paramount. Several Maui locations have dangerous conditions
    that can be fatal — especially for photographers focused on their
    camera and not the ocean. Every location entry includes safety notes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, date, time
from typing import Any

from maui_photo.core.config import Config
from maui_photo.core.types import PhotoCategory

logger = logging.getLogger(__name__)


@dataclass
class LocationInfo:
    """Information about a Maui photography location."""
    name: str
    region: str                # West, South, North, East, Central, Upcountry
    latitude: float = 0.0
    longitude: float = 0.0
    best_time_of_day: str = ""  # golden_hour, blue_hour, sunrise, sunset, midday, anytime
    best_season: str = ""       # winter, summer, spring, fall, year_round
    access: str = ""            # easy, moderate, difficult, boat_required
    parking: str = ""           # free, paid, limited, none
    hike_required: str = ""     # none, short, moderate, strenuous
    tide_considerations: str = ""
    wind_considerations: str = ""
    safety_notes: str = ""
    gear_recommendations: list[str] = field(default_factory=list)
    categories: list[PhotoCategory] = field(default_factory=list)
    description: str = ""
    tips: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "region": self.region,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "best_time_of_day": self.best_time_of_day,
            "best_season": self.best_season,
            "access": self.access,
            "parking": self.parking,
            "hike_required": self.hike_required,
            "tide_considerations": self.tide_considerations,
            "wind_considerations": self.wind_considerations,
            "safety_notes": self.safety_notes,
            "gear_recommendations": self.gear_recommendations,
            "categories": [c.value for c in self.categories],
            "description": self.description,
            "tips": self.tips,
        }


# ──────────────────── Maui Location Database ──────────────────────────

MAUI_LOCATIONS: dict[str, LocationInfo] = {
    "kapalua_bay": LocationInfo(
        name="Kapalua Bay",
        region="West",
        latitude=21.0044, longitude=-156.6589,
        best_time_of_day="sunset",
        best_season="year_round",
        access="easy",
        parking="free",
        hike_required="none",
        tide_considerations="Low tide reveals more beach and rocky foreground. High tide brings waves closer for dramatic shots.",
        wind_considerations="Trade winds from the northeast — use them for motion in palm trees but watch for spray on lenses.",
        safety_notes="Generally safe. Watch for occasional rogue waves on the rocks. Sun exposure is intense — bring shade.",
        gear_recommendations=["wide-angle lens (16-35mm)", "ND filter for long exposures", "tripod", "graduated ND filter"],
        categories=[PhotoCategory.SUNSET, PhotoCategory.BEACH, PhotoCategory.OCEAN],
        description="One of Maui's most iconic sunset locations. The bay curves northwest, giving unobstructed views of the setting sun. Rocky outcrops on the north end provide dramatic foregrounds.",
        tips=["Arrive 45 min before sunset for golden hour", "North end rocks make great foreground elements", "Low tide is better for foreground rocks"],
    ),

    "kaanapali_beach": LocationInfo(
        name="Ka'anapali Beach",
        region="West",
        latitude=20.9000, longitude=-156.6780,
        best_time_of_day="sunset",
        best_season="year_round",
        access="easy",
        parking="paid",
        hike_required="none",
        tide_considerations="Any tide works. Low tide exposes sand patterns.",
        wind_considerations="Typically calm in the morning, trade winds pick up by afternoon.",
        safety_notes="Tourist area — watch for beachgoers in your frame. The cliff jump at Black Rock is dangerous; don't shoot from the edge.",
        gear_recommendations=["wide-angle lens", "polarizing filter", "tripod"],
        categories=[PhotoCategory.BEACH, PhotoCategory.SUNSET, PhotoCategory.OCEAN],
        description="3 miles of white sand with Black Rock (Puu Kekaa) at the north end. One of Maui's most photographed beaches.",
        tips=["Black Rock is the iconic feature — frame it against the sunset", "Morning has fewer people", "The cliff jumpers at Black Rock make great action shots"],
    ),

    "haleakala_summit": LocationInfo(
        name="Haleakalā Summit",
        region="Upcountry",
        latitude=20.7081, longitude=-156.2539,
        best_time_of_day="sunrise",
        best_season="year_round",
        access="moderate",
        parking="free",
        hike_required="none (for summit viewing)",
        tide_considerations="N/A — mountain location at 10,023 ft",
        wind_considerations="Can be very windy and cold. Wind chill drops temperature significantly.",
        safety_notes="Above 10,000 ft — altitude sickness risk. Bring water. Temperature can drop to 30°F. Sunrise reservations required (National Park). Do NOT leave the road — fragile ecosystem.",
        gear_recommendations=["wide-angle lens", "telephoto for detail shots", "tripod (essential for sunrise)", "warm jacket", "gloves"],
        categories=[PhotoCategory.LANDSCAPE],
        description="10,023 ft volcanic summit above the clouds. Sunrise here is legendary — the sun rises above a sea of clouds. The crater is otherworldly.",
        tips=["RESERVATIONS REQUIRED for sunrise (recreation.gov)", "Arrive by 4:30am for sunrise", "Stay after sunrise — the crater light gets better", "Bring WARM clothes — it's 30-40°F at dawn"],
    ),

    "road_to_hana": LocationInfo(
        name="Road to Hana",
        region="East",
        latitude=20.7950, longitude=-156.1500,
        best_time_of_day="anytime",
        best_season="year_round",
        access="moderate",
        parking="limited",
        hike_required="varies",
        tide_considerations="Various stops — check each individually.",
        wind_considerations="Rainforest side — expect rain and humidity. Protect gear.",
        safety_notes="620 curves and 59 bridges — drive carefully. Flash flood risk at waterfall stops — check weather. Do NOT swim in waterfall pools after heavy rain. Allow full day.",
        gear_recommendations=["waterproof camera bag", "wide-angle lens", "macro lens for flowers", "rain cover"],
        categories=[PhotoCategory.LANDSCAPE, PhotoCategory.WILDLIFE],
        description="64-mile scenic drive with waterfalls, rainforest, and coastal views. Countless photo stops.",
        tips=["Start early (7am) to avoid crowds", "Bring snacks and water — few services", "Wai'anapanapa State Park (black sand beach) requires reservation", "Don't rush — the journey IS the destination"],
    ),

    "waianapanapa": LocationInfo(
        name="Wai'anapanapa State Park",
        region="East",
        latitude=20.7860, longitude=-156.2020,
        best_time_of_day="midday",
        best_season="year_round",
        access="moderate",
        parking="limited",
        hike_required="short",
        tide_considerations="Low tide best for beach access. High tide covers parts of the black sand.",
        wind_considerations="Exposed coastal location — wind can be strong.",
        safety_notes="RESERVATIONS REQUIRED. Sharp lava rock — wear sturdy shoes. Flash flood risk in caves. Do not disturb cultural sites.",
        gear_recommendations=["wide-angle lens", "polarizing filter", "sturdy shoes (sharp lava)"],
        categories=[PhotoCategory.BEACH, PhotoCategory.LANDSCAPE],
        description="Black sand beach (Kaihalulu) formed by volcanic lava meeting the ocean. One of Maui's most unique landscapes.",
        tips=["RESERVATIONS REQUIRED ( Hawai'i state parks website)", "The black sand is the hero — contrast it with blue water", "Caves are culturally significant — photograph respectfully"],
    ),

    "hookipa_beach": LocationInfo(
        name="Ho'okipa Beach Park",
        region="North",
        latitude=20.9250, longitude=-156.3740,
        best_time_of_day="anytime",
        best_season="winter",
        access="easy",
        parking="free",
        hike_required="none",
        tide_considerations="Any tide — waves are dramatic year-round.",
        wind_considerations="Wind is the point — this is Maui's premier windsurfing spot.",
        safety_notes="Big surf in winter — stay on the bluff for photos. Do NOT go in the water unless experienced. Watch for sea turtles on the beach — keep 10ft distance (federal law).",
        gear_recommendations=["telephoto lens (200-600mm for surfers/turtles)", "wide-angle for landscape", "polarizing filter"],
        categories=[PhotoCategory.OCEAN, PhotoCategory.WILDLIFE],
        description="World-famous windsurfing and surfing beach. Sea turtles bask on the sand in the afternoon. The lookout bluff gives great elevated views.",
        tips=["Afternoon is best for turtle photos (they come up to rest)", "Winter has the biggest waves", "Use the overlook parking for the best elevated angle"],
    ),

    "big_beach": LocationInfo(
        name="Makena / Big Beach",
        region="South",
        latitude=20.6280, longitude=-156.4450,
        best_time_of_day="sunset",
        best_season="year_round",
        access="easy",
        parking="free",
        hike_required="none",
        tide_considerations="Any tide. Beach is very wide at low tide.",
        wind_considerations="Often windy — Makena means 'abundant'.",
        safety_notes="DANGEROUS shore break in summer — the wave breaks directly on the sand. Do NOT swim here unless very experienced. Serious injuries occur. Stay back from the waterline for photos.",
        gear_recommendations=["wide-angle lens", "ND filter", "tripod"],
        categories=[PhotoCategory.BEACH, PhotoCategory.OCEAN, PhotoCategory.SUNSET],
        description="2/3 mile of pristine white sand, backed by volcanic cinder cone. One of Maui's most dramatic beaches — and most dangerous for swimming.",
        tips=["The cinder cone (Pu'u Ola'i) makes a great backdrop", "Keep distance from the shore break — it's powerful", "Little Beach (nude beach) is over the south headland — culturally sensitive area"],
    ),

    "molokini_crater": LocationInfo(
        name="Molokini Crater",
        region="South",
        latitude=20.6330, longitude=-156.4920,
        best_time_of_day="midday",
        best_season="year_round",
        access="boat_required",
        parking="N/A (boat departure from Ma'alaea)",
        hike_required="none",
        tide_considerations="Any tide — visibility is excellent year-round.",
        wind_considerations="Morning trips are calmer. Afternoon trade winds create chop.",
        safety_notes="Boat access only. Book a morning tour for calmest conditions. Snorkeling is the main activity — underwater photography recommended.",
        gear_recommendations=["underwater camera or housing", "wide-angle lens", "polarizing filter for aerial shots from boat"],
        categories=[PhotoCategory.OCEAN, PhotoCategory.WILDLIFE],
        description="Partially submerged volcanic crater with world-class snorkeling. The crescent shape is iconic from above (helicopter/drone permits required).",
        tips=["Book morning tours for calm water", "Underwater visibility can exceed 100 feet", "Drone flights require FAA registration and park permits"],
    ),

    "paia_town": LocationInfo(
        name="Pa'ia Town",
        region="North",
        latitude=20.8640, longitude=-156.3740,
        best_time_of_day="anytime",
        best_season="year_round",
        access="easy",
        parking="free",
        hike_required="none",
        tide_considerations="N/A — town location",
        wind_considerations="N/A",
        safety_notes="Normal town safety. Watch traffic — small roads.",
        gear_recommendations=["35mm or 50mm prime for street", "wide-angle for architecture"],
        categories=[PhotoCategory.PORTRAIT, PhotoCategory.OTHER],
        description="Historic plantation town turned surf/hippie enclave. Colorful storefronts, great street photography, and the gateway to the North Shore.",
        tips=["Morning light is best for storefronts", "Local characters are friendly but ask before photographing", "Mangos is a great lunch spot between locations"],
    ),

    "iapapa_valley": LocationInfo(
        name="Īao Valley",
        region="Central",
        latitude=20.8870, longitude=-156.3720,
        best_time_of_day="midday",
        best_season="year_round",
        access="easy",
        parking="paid",
        hike_required="short",
        tide_considerations="N/A — inland valley",
        wind_considerations="Often misty — rain is common. Protect gear.",
        safety_notes="Flash flood risk — do NOT enter during or after heavy rain. Stay on paved paths. Culturally significant site — photograph respectfully.",
        gear_recommendations=["wide-angle lens", "tripod for long exposures of the stream", "rain cover", "polarizing filter"],
        categories=[PhotoCategory.LANDSCAPE],
        description="Lush volcanic valley with the iconic Īao Needle (Kūka'emoku). Sacred site in Hawaiian culture. Rainforest scenery with permanent mist.",
        tips=["Mist creates ethereal conditions — embrace it", "Arrive early to avoid tour buses", "The Needle is best photographed from the lookout", "Check weather — flash floods are dangerous here"],
    ),
}


class MauiLocationGuide:
    """Built-in field guide for Maui photography locations.

    Provides location information, shooting advice, and safety notes
    for the photographer. Also helps the curation engine by mapping
    photo locations to known shooting spots.
    """

    def __init__(self, config: Config):
        self.config = config
        self._locations: dict[str, LocationInfo] = dict(MAUI_LOCATIONS)

    def get_location(self, name: str) -> LocationInfo | None:
        """Look up a location by name (fuzzy match)."""
        name_lower = name.lower().strip()

        # Direct key match
        if name_lower in self._locations:
            return self._locations[name_lower]

        # Fuzzy: match against location names
        for key, loc in self._locations.items():
            if name_lower in key or name_lower in loc.name.lower():
                return loc

        # Match against partial location string (e.g., "Kapalua" → kapalua_bay)
        for key, loc in self._locations.items():
            if any(word in name_lower for word in loc.name.lower().split()):
                return loc

        return None

    def list_locations(
        self,
        region: str | None = None,
        category: PhotoCategory | None = None,
    ) -> list[LocationInfo]:
        """List all locations, optionally filtered by region or category."""
        results = list(self._locations.values())

        if region:
            results = [l for l in results if l.region.lower() == region.lower()]

        if category:
            results = [l for l in results if category in l.categories]

        return results

    def best_locations_for(
        self,
        category: PhotoCategory,
        time_of_day: str | None = None,
        season: str | None = None,
    ) -> list[LocationInfo]:
        """Find the best locations for a given photo category and conditions."""
        candidates = self.list_locations(category=category)

        if time_of_day:
            candidates = [
                l for l in candidates
                if l.best_time_of_day == time_of_day or l.best_time_of_day == "anytime"
            ]

        if season:
            candidates = [
                l for l in candidates
                if l.best_season == season or l.best_season == "year_round"
            ]

        return candidates

    def shooting_plan(
        self,
        target_date: date,
        categories: list[PhotoCategory] | None = None,
    ) -> list[dict]:
        """Generate a day-long shooting plan for a target date.

        Suggests locations by time of day:
        - Sunrise: Haleakalā or east-facing beaches
        - Golden hour morning: beaches, landscapes
        - Midday: underwater, forest, town
        - Golden hour evening: west-facing beaches for sunset
        - Sunset: Kapalua, Ka'anapali, Big Beach

        Returns list of {time, location, category, tips} dicts.
        """
        month = target_date.month
        season = "winter" if month in (12, 1, 2) else "summer" if month in (6, 7, 8) else "shoulder"

        plan: list[dict] = []
        all_categories = categories or [PhotoCategory.SUNSET, PhotoCategory.OCEAN, PhotoCategory.BEACH]

        # Sunrise (5:30-7:00am depending on season)
        sunrise_locs = self.best_locations_for(PhotoCategory.LANDSCAPE, time_of_day="sunrise", season=season)
        if sunrise_locs:
            loc = sunrise_locs[0]
            plan.append({
                "time": "05:30",
                "location": loc.name,
                "category": "landscape",
                "tips": loc.tips,
                "safety": loc.safety_notes,
            })

        # Morning golden hour (7:00-9:00am)
        if PhotoCategory.BEACH in all_categories or PhotoCategory.OCEAN in all_categories:
            beach_locs = self.best_locations_for(PhotoCategory.BEACH, season=season)
            if beach_locs:
                plan.append({
                    "time": "07:00",
                    "location": beach_locs[0].name,
                    "category": "beach",
                    "tips": beach_locs[0].tips,
                    "safety": beach_locs[0].safety_notes,
                })

        # Midday (underwater, town, forest)
        plan.append({
            "time": "12:00",
            "location": "Ho'okipa Beach (turtles)",
            "category": "wildlife",
            "tips": ["Afternoon is best for turtles resting on beach", "Stay 10ft from turtles (federal law)"],
            "safety": "Watch for big surf. Stay on the bluff.",
        })

        # Sunset golden hour (varies by season — roughly 5:30-7:00pm)
        sunset_locs = self.best_locations_for(PhotoCategory.SUNSET, season=season)
        if sunset_locs:
            loc = sunset_locs[0]
            plan.append({
                "time": "17:30",
                "location": loc.name,
                "category": "sunset",
                "tips": loc.tips,
                "safety": loc.safety_notes,
            })

        return plan

    def safety_check(self, location_name: str) -> dict:
        """Get safety information for a location."""
        loc = self.get_location(location_name)
        if loc is None:
            return {"found": False, "message": f"Unknown location: {location_name}"}

        return {
            "found": True,
            "location": loc.name,
            "safety_notes": loc.safety_notes,
            "access": loc.access,
            "hike_required": loc.hike_required,
            "tide_considerations": loc.tide_considerations,
            "wind_considerations": loc.wind_considerations,
            "dangerous": any(word in loc.safety_notes.lower() for word in ["danger", "fatal", "do not", "flash flood", "rogue wave"]),
        }

    def add_location(self, key: str, location: LocationInfo) -> None:
        """Add a custom location to the guide."""
        self._locations[key] = location