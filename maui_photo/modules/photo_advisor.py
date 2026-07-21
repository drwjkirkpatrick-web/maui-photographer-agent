"""Photography technical advisor for the Maui Photographer Agent.

WHY THIS MODULE EXISTS:
    Self-employed photographers working alone on Maui don't have a studio
    mentor or a second shooter to bounce technical questions off of. When
    the light is changing fast at Haleakala summit or a whale breaches off
    Lahaina, there's no time to search photography forums. This module
    packages a field-tested technical knowledge base — camera settings,
    lens choices, composition guidance, Maui-specific shooting advice, a
    Q&A responder, a gear checklist, a troubleshooter, and an exposure-
    triangle reference — into a single object the orchestrator (or
    dashboard) can call instantly.

    The knowledge base is entirely static (no API calls), so it works
    identically in mock_mode and production. Mock mode is accepted by the
    constructor for interface consistency with the rest of the codebase,
    but it does not change behavior.

DESIGN PHILOSOPHY:
    - Advice is Maui-relevant first, general-photography second. Maui's
      tropical sun, reflective sand, trade winds, and latitude (~20.8°N)
      shift the "standard" rules: golden hour is short, midday light is
      brutally contrasty, and ND filters are almost mandatory at the beach.
    - Conditions-aware: recommend_settings() adjusts for light, subject
      distance, and motion so the same category yields different settings
      for a golden-hour portrait vs. a midday one.
    - Keyword matching for Q&A and troubleshoot() is deliberately simple
      and transparent — no opaque model calls, easy to extend.

NOTE: All dicts below are module-level constants so they load once and
can be inspected/debugged without instantiating the class.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import PhotoCategory

logger = logging.getLogger(__name__)


# ──────────────────── Camera Settings Knowledge Base ──────────────────────
# Per-category baseline settings. recommend_settings() returns a COPY of the
# relevant entry and then applies condition overrides on top, so the baseline
# is never mutated.
#
# Keys in each entry: aperture, shutter_speed, iso, white_balance,
# shooting_mode, notes. `notes` carries Maui-specific context.

CAMERA_SETTINGS: dict[PhotoCategory, dict[str, Any]] = {
    PhotoCategory.OCEAN: {
        "aperture": "f/8",
        "shutter_speed": "1/1000",
        "iso": 200,
        "white_balance": "Daylight",
        "shooting_mode": "Shutter Priority (Tv/S)",
        "notes": (
            "Maui's ocean is bright and reflective — expect 1–2 stops more "
            "light than a mainland coast. Fast shutter freezes wave spray; "
            "stop down to f/8 for edge-to-edge sharpness on the water surface."
        ),
    },
    PhotoCategory.SUNSET: {
        "aperture": "f/11",
        "shutter_speed": "1/250",
        "iso": 100,
        "white_balance": "Cloudy or Shade",
        "shooting_mode": "Aperture Priority (Av/A)",
        "notes": (
            "Hawaii sunsets color up fast and the sun drops below the horizon "
            "quickly at ~20°N latitude. Shoot RAW to recover highlight detail "
            "in the sky. Cloudy/Shade WB warms the golden tones."
        ),
    },
    PhotoCategory.BEACH: {
        "aperture": "f/8",
        "shutter_speed": "1/500",
        "iso": 100,
        "white_balance": "Daylight",
        "shooting_mode": "Aperture Priority (Av/A)",
        "notes": (
            "Maui sand is highly reflective (+1 to +2 stops vs. grass). Use "
            "an ND filter in midday sun to avoid stopping down past f/16 "
            "(diffraction softening). Watch for salt spray on the front element."
        ),
    },
    PhotoCategory.LANDSCAPE: {
        "aperture": "f/11",
        "shutter_speed": "1/125",
        "iso": 100,
        "white_balance": "Daylight",
        "shooting_mode": "Aperture Priority (Av/A) or Manual",
        "notes": (
            "For Haleakala and the West Maui Mountains, carry a tripod — "
            "wind at elevation will shake even a sturdy setup. Hyperfocal "
            "focus at f/11 keeps everything from foreground to crater rim sharp."
        ),
    },
    PhotoCategory.WILDLIFE: {
        "aperture": "f/5.6",
        "shutter_speed": "1/2000",
        "iso": 800,
        "white_balance": "Daylight",
        "shooting_mode": "Shutter Priority (Tv/S) or Manual",
        "notes": (
            "Hawaiian green sea turtles (honu) and humpback whales (Dec–Apr) "
            "are the stars. Whales require 1/2000+ and a long lens (400mm+). "
            "Keep 150 ft from whales by law; 10 ft from turtles. ISO 800 is a "
            "safe starting point — modern sensors clean up nicely in post."
        ),
    },
    PhotoCategory.PORTRAIT: {
        "aperture": "f/2.8",
        "shutter_speed": "1/250",
        "iso": 100,
        "white_balance": "Daylight",
        "shooting_mode": "Aperture Priority (Av/A)",
        "notes": (
            "Maui's golden hour is short (~30 min of prime light) — plan to "
            "start 45 min before sunset. f/2.8 separates subject from the "
            "beach/ocean backdrop. Watch for hard shadows under the nose in "
            "midday sun; use a reflector or open shade."
        ),
    },
    PhotoCategory.OTHER: {
        "aperture": "f/5.6",
        "shutter_speed": "1/250",
        "iso": 200,
        "white_balance": "Auto",
        "shooting_mode": "Program (P)",
        "notes": (
            "General-purpose starting point for uncategorized work on Maui. "
            "Adjust based on the specific subject and light."
        ),
    },
}

# ──────────────────── Condition Overrides ─────────────────────────────────
# When a `conditions` dict is passed to recommend_settings(), these overrides
# refine the baseline. Each condition key maps to a dict of setting patches.
# Light conditions are the most impactful on Maui (bright sand → blown skies).

LIGHT_OVERRIDES: dict[str, dict[str, Any]] = {
    # Golden hour: warm, low-angle, fast-changing — protect highlights, go low ISO
    "golden_hour": {
        "iso": 100,
        "white_balance": "Cloudy or Shade",  # warm the golden tones
        "notes_suffix": (
            " Golden hour on Maui is brief (~25–35 min before sunset). "
            "Bracket exposures — the dynamic range between sun and shadow "
            "exceeds a single frame."
        ),
    },
    # Midday on Maui: harsh, contrasty, reflective — stop down or use ND
    "midday": {
        "iso": 100,
        "shutter_speed": "1/1000",
        "white_balance": "Daylight",
        "notes_suffix": (
            " Midday tropical sun is harsh; use a circular polarizer or ND "
            "filter to cut glare and allow wider apertures. Avoid blown "
            "highlights — check the histogram, not the LCD."
        ),
    },
    # Overcast: nature's softbox — great for portraits & flowers, flat for landscapes
    "overcast": {
        "iso": 200,
        "white_balance": "Cloudy",  # warm up the cool cloud light
        "notes_suffix": (
            " Overcast Maui days are a softbox — ideal for portraits and "
            "macro. Landscapes may look flat; increase contrast in post."
        ),
    },
    # Low light: predawn/after dusk, or deep under canopy — raise ISO, brace it
    "low_light": {
        "iso": 1600,
        "shooting_mode": "Manual",
        "white_balance": "Auto",
        "notes_suffix": (
            " Low light: raise ISO freely (modern sensors are clean to 3200+), "
            "open the aperture, and use a tripod. For astro at Haleakala, "
            "shoot f/2.8, 15s, ISO 3200 — the 500-rule limits exposure time."
        ),
    },
}

# Subject distance mainly affects focal-length/lens advice, but it nudges
# aperture here: close subjects want shallower DOF (subject separation),
# far subjects want deeper DOF (keep distant detail sharp).
SUBJECT_DISTANCE_OVERRIDES: dict[str, dict[str, Any]] = {
    "close": {"aperture": "f/2.8"},   # shallow DOF, separate subject
    "medium": {"aperture": "f/5.6"},  # balanced
    "far": {"aperture": "f/11"},      # deep DOF, distant detail stays sharp
}

# Motion is the biggest shutter-speed driver: fast motion = fast shutter.
MOTION_OVERRIDES: dict[str, dict[str, Any]] = {
    "static": {"shutter_speed": "1/125"},
    "slow": {"shutter_speed": "1/500"},
    "fast": {"shutter_speed": "1/2000"},
}

# ──────────────────── Lens Recommendations ────────────────────────────────
# Each entry: {focal_length, lens_type, why, budget_tier}.
# `budget_tier` is one of "budget" | "mid" | "pro".
# `why` explains the Maui-specific reasoning for this lens on this category.

LENS_RECOMMENDATIONS: dict[PhotoCategory, list[dict[str, str]]] = {
    PhotoCategory.OCEAN: [
        {
            "focal_length": "24-70mm",
            "lens_type": "Standard zoom",
            "why": (
                "Versatile for wave patterns, shorebreak, and ocean-to-beach "
                "context. The workhorse for Maui ocean work."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "70-200mm",
            "lens_type": "Telephoto zoom",
            "why": (
                "Compress distant waves and pull in surfers at Hookipa. Fast "
                "AF and weather sealing handle salt spray."
            ),
            "budget_tier": "pro",
        },
        {
            "focal_length": "16-35mm",
            "lens_type": "Wide-angle zoom",
            "why": (
                "Dramatic near-shorebreak perspective; puts the viewer in the "
                "water. Use a waterproof housing if getting close."
            ),
            "budget_tier": "mid",
        },
    ],
    PhotoCategory.SUNSET: [
        {
            "focal_length": "24-70mm",
            "lens_type": "Standard zoom",
            "why": (
                "Framing flexibility as the sun drops and colors shift. Fast "
                "enough for golden-hour shutter speeds handheld."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "16-35mm",
            "lens_type": "Wide-angle zoom",
            "why": (
                "Expansive Maui sky + ocean horizon. Great for Kapalua and "
                "Ka'anapali where the horizon is wide open."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "70-200mm",
            "lens_type": "Telephoto zoom",
            "why": (
                "Compress the sun against foreground silhouettes (palm trees, "
                "canoes) for a graphic sunset composition."
            ),
            "budget_tier": "pro",
        },
    ],
    PhotoCategory.BEACH: [
        {
            "focal_length": "24-70mm",
            "lens_type": "Standard zoom",
            "why": (
                "All-purpose beach coverage — wide enough for the landscape, "
                "long enough for people and details."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "50mm",
            "lens_type": "Prime (nifty fifty)",
            "why": (
                "Light, fast, cheap — perfect for beach lifestyle and candid "
                "shots. f/1.8 lets in light for late-afternoon sessions."
            ),
            "budget_tier": "budget",
        },
        {
            "focal_length": "16-35mm",
            "lens_type": "Wide-angle zoom",
            "why": (
                "Big-sky beachscapes and environmental portraits with the "
                "subject embedded in the Maui landscape."
            ),
            "budget_tier": "mid",
        },
    ],
    PhotoCategory.LANDSCAPE: [
        {
            "focal_length": "16-35mm",
            "lens_type": "Wide-angle zoom",
            "why": (
                "The classic landscape lens. Capture Haleakala crater, Iao "
                "Valley, and the Road to Hana in full grandeur."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "24-105mm",
            "lens_type": "Standard zoom",
            "why": (
                "One-lens solution for varied terrain. Covers wide vistas "
                "and compressed detail without swapping glass in the dust."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "70-200mm",
            "lens_type": "Telephoto zoom",
            "why": (
                "Compress layered ridges on the West Maui Mountains and pull "
                "distant waterfalls closer along the Hana coast."
            ),
            "budget_tier": "pro",
        },
    ],
    PhotoCategory.WILDLIFE: [
        {
            "focal_length": "100-400mm",
            "lens_type": "Telephoto zoom",
            "why": (
                "Essential for whales (Dec–Apr, 150-ft legal distance) and "
                "birds. The reach is non-negotiable for Maui wildlife."
            ),
            "budget_tier": "pro",
        },
        {
            "focal_length": "70-200mm",
            "lens_type": "Telephoto zoom",
            "why": (
                "Good for turtles at Honolua Bay and relatively approachable "
                "subjects. Add a 1.4x teleconverter for extra reach."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "55-250mm (APS-C) or 70-300mm",
            "lens_type": "Budget telephoto",
            "why": (
                "Entry-level reach for whales and birds. Lighter for long "
                "days on the boat; accept softer images at the long end."
            ),
            "budget_tier": "budget",
        },
    ],
    PhotoCategory.PORTRAIT: [
        {
            "focal_length": "85mm",
            "lens_type": "Prime portrait",
            "why": (
                "The classic Maui portrait lens — flattering compression, "
                "creamy bokeh at f/1.8 that melts the beach background."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "50mm",
            "lens_type": "Prime (nifty fifty)",
            "why": (
                "Budget-friendly portrait prime. f/1.8 gives separation; "
                "lightweight for walking Wailea beach sessions."
            ),
            "budget_tier": "budget",
        },
        {
            "focal_length": "70-200mm f/2.8",
            "lens_type": "Telephoto zoom",
            "why": (
                "Pro portrait workhorse. Tight headshots, creamy bokeh, and "
                "working distance that keeps subjects relaxed."
            ),
            "budget_tier": "pro",
        },
    ],
    PhotoCategory.OTHER: [
        {
            "focal_length": "24-70mm",
            "lens_type": "Standard zoom",
            "why": (
                "General-purpose lens covering most situations. A safe "
                "default for uncategorized Maui work."
            ),
            "budget_tier": "mid",
        },
        {
            "focal_length": "50mm",
            "lens_type": "Prime (nifty fifty)",
            "why": "Cheap, fast, light — always useful in the bag.",
            "budget_tier": "budget",
        },
    ],
}

# ──────────────────── Composition Tips ────────────────────────────────────
# Category-specific composition guidance, Maui-flavored where useful.

COMPOSITION_TIPS: dict[PhotoCategory, list[str]] = {
    PhotoCategory.OCEAN: [
        "Use a slow shutter (1/4s–1s) with a tripod to smooth water into mist — dramatic at rocky shores like Nakalele.",
        "Get low and close to the shorebreak for a viewer-in-the-water perspective (use a waterproof housing).",
        "Include a foreground element (rock, tidepool, driftwood) to anchor wide ocean shots.",
        "Watch for leading lines: receding waves create natural diagonals toward the horizon.",
        "Shoot into the sun at golden hour for silhouettes of waves and spray — expose for the sky.",
    ],
    PhotoCategory.SUNSET: [
        "Arrive 45 minutes before sunset; Maui's best color often comes AFTER the sun drops below the horizon (civil twilight).",
        "Include a silhouette foreground — palm trees, canoes, lava rocks — to give the sky a subject.",
        "Bracket exposures or shoot HDR; the sky-to-foreground dynamic range is extreme.",
        "Use the Rule of Thirds: place the horizon on the lower third to emphasize a dramatic sky, upper third to emphasize ocean reflections.",
        "Turn around! The light bouncing off the ocean often creates a gorgeous 'alpenglow' on the West Maui Mountains behind you.",
    ],
    PhotoCategory.BEACH: [
        "Use the S-curve of the shoreline as a leading line through the frame.",
        "Include people for scale and story — an empty beach is pretty; a beach with a wanderer is a narrative.",
        "Shoot at a low angle to emphasize the texture and pattern in the sand, especially at low tide.",
        "Frame through palm fronds or lava-rock arches to add depth and a sense of place.",
        "Avoid midday top-light; schedule beach shoots for early morning or late afternoon for long, raking shadows.",
    ],
    PhotoCategory.LANDSCAPE: [
        "Use foreground interest: a flower, a rock, a trail — leads the eye into the scene.",
        "Shoot at f/11 and focus one-third into the scene for hyperfocal depth of field.",
        "At Haleakala summit, include the crater's shadow line for a sense of altitude and scale.",
        "Use a telephoto to compress layered ridges and valleys — the West Maui Mountains compress beautifully from a distance.",
        "Check the sky: dramatic clouds (common with trade winds) make or break a landscape. A clear sky is rarely compelling.",
    ],
    PhotoCategory.WILDLIFE: [
        "Focus on the eye — always. A sharp eye makes the whole image feel sharp.",
        "Shoot at eye level with the animal for an intimate, non-zoo perspective (get low for turtles on the sand).",
        "Leave space in the frame for the animal to 'move into' — don't crop the direction of travel.",
        "Use a fast shutter (1/2000+) for whales breaching; a slower one (1/250) for slow-moving turtles.",
        "Respect legal distances — 150 ft from whales, 10 ft from turtles. A longer lens, not closer feet, is the answer.",
    ],
    PhotoCategory.PORTRAIT: [
        "Shoot at eye level (or slightly below) for flattering proportions — especially important at the beach where people tend to look down into the camera.",
        "Use a wide aperture (f/1.8–f/2.8) to melt the busy beach background into bokeh.",
        "Position the subject with the sun behind them (backlit) and expose for the face — use a reflector or fill flash for the shadow side.",
        "Use the ocean or sunset as a backdrop, not a competitor — keep the horizon line clean and unobtrusive.",
        "Shoot in open shade (under a beach tree, or facing away from the sun) for soft, even light on faces.",
    ],
    PhotoCategory.OTHER: [
        "Identify your subject before framing — even an abstract needs a focal point.",
        "Check the edges of the frame for distractions before pressing the shutter.",
        "Move your feet before you move your zoom — changing position changes perspective, zooming only crops.",
        "When in doubt, simplify — remove everything that isn't contributing to the subject.",
    ],
}

# ──────────────────── Maui-Specific Shooting Advice ───────────────────────
# Location-keyed advice. `location` arg to maui_shooting_advice() is matched
# case-insensitively as a substring; the first matching key wins. Falls back
# to a general Maui advice dict if no location matches.

MAUI_LOCATION_ADVICE: dict[str, dict[str, Any]] = {
    "kapalua": {
        "best_time": (
            "Golden hour (45 min before sunset) for the bay and bay-side "
            "sunset shots. Morning (8–10am) for calm, glassy water and "
            "turtle activity at Honolua Bay."
        ),
        "access_info": (
            "Park at Kapalua Bay Beach public lot (small; arrive early). "
            "Honolua Bay requires a short hike down a dirt path — sturdy "
            "shoes, no flip-flops."
        ),
        "tide_considerations": (
            "Low tide exposes tide pools and lava-rock foregrounds; high "
            "tide fills the bay and softens the shoreline. Check the NOAA "
            "Honolua tide chart before going."
        ),
        "wind_considerations": (
            "Kapalua is on the windward side of West Maui's north tip — "
            "afternoon trade winds (15–25 mph) are common. Use a tripod "
            "and weight it; avoid wide apertures on long lenses in gusts."
        ),
        "safety_notes": (
            "Never turn your back on the ocean — rogue waves are real on "
            "this coast. Wet lava rock is extremely slippery. Don't stand "
            "on wet rocks near the surf line."
        ),
        "gear_recommendations": [
            "Polarizing filter (cuts ocean glare, saturates water color)",
            "ND filter for long-exposure water smoothing",
            "Microfiber cloths — salt spray is constant (rinse cloths often)",
            "Tripod with weight hook for trade-wind stability",
            "Waterproof housing if shooting shorebreak",
        ],
    },
    "kaanapali": {
        "best_time": (
            "Golden hour facing west over the Pacific; the sun sets directly "
            "off the beach. Morning for calm water and fewer people."
        ),
        "access_info": (
            "Public beach access via multiple walkways off Ka'anapali "
            "Parkway. Park at Whalers Village (paid) or the small public "
            "lot near Black Rock."
        ),
        "tide_considerations": (
            "Low tide reveals the sand bridge to Black Rock; high tide "
            "makes for dramatic wave crash against the rock. Both have merit."
        ),
        "wind_considerations": (
            "Afternoon trade winds pick up around 1–2pm. By golden hour "
            "winds often calm, but plan for a breezy setup."
        ),
        "safety_notes": (
            "Black Rock cliff jumping is popular — don't set up directly "
            "below. Watch for swimmers in your frame at the shorebreak. "
            "Sunscreen and hat; there's no shade."
        ),
        "gear_recommendations": [
            "Polarizing filter for water clarity",
            "Fast telephoto for cliff jumpers (70-200mm)",
            "Reflector for portrait sessions on the beach",
            "Waterproof bag for the camera near the surf line",
        ],
    },
    "haleakala": {
        "best_time": (
            "Sunrise (permit required) or sunset; both are spectacular. "
            "Astro: shoot 1.5–2 hours after sunset on a new-moon night."
        ),
        "access_info": (
            "Summit is at 10,023 ft — drive takes ~2 hours from Kahului. "
            "Sunrise reservations required via recreation.gov. $25 park "
            "entry fee (valid 3 days)."
        ),
        "tide_considerations": (
            "N/A — summit is at 10,000 ft. Weather changes fast; check the "
            "summit forecast, not the beach forecast."
        ),
        "wind_considerations": (
            "Summit winds can exceed 40 mph and the wind chill drops below "
            "freezing even in summer. Weight your tripod heavily; consider "
            "hanging the camera bag from the center column."
        ),
        "safety_notes": (
            "Altitude: take it slow, hydrate, watch for dizziness. The "
            "temperature drop from sea level can be 30–40°F — bring a "
            "jacket, gloves, and a beanie. Stay on trails; the silversword "
            "plant is endangered and fragile."
        ),
        "gear_recommendations": [
            "Warm layers and gloves (essential — summit is cold)",
            "Sturdy tripod (weighted) for long exposures and astro",
            "Wide-angle (16-35mm) for the crater and Milky Way",
            "Fast prime (f/1.4–f/2.8) for astro",
            "Headlamp with red light (preserves night vision)",
            "Lens cloth — summit is dry and dusty",
        ],
    },
    "road to hana": {
        "best_time": (
            "Full day (sunrise to sunset). Start early (6–7am) to beat "
            "tour buses and have waterfalls to yourself."
        ),
        "access_info": (
            "Highway 360, ~64 miles with 620 curves and 59 bridges. Allow "
            "3+ hours each way with stops. Gas up in Paia — no stations "
            "past Hana."
        ),
        "tide_considerations": (
            "Tide matters at Wai'anapanapa black sand beach and the Hana "
            "coast. Low tide exposes more beach; high tide is dramatic."
        ),
        "wind_considerations": (
            "This is the wet, windward side — rain and mist are common, "
            "which is the POINT (waterfalls, rainforest). Protect gear; "
            "carry a rain cover and microfiber cloths."
        ),
        "safety_notes": (
            "Don't stop on blind curves; pull fully into numbered stops. "
            "Flash floods can occur — never cross a flooded stream. Respect "
            "private property; many waterfalls are on private land."
        ),
        "gear_recommendations": [
            "Rain cover for camera and bag",
            "Microfiber cloths (lots — it's humid and misty)",
            "Polarizing filter (saturates the rainforest greens)",
            "ND filter for long-exposure waterfall shots (1–4s)",
            "Bug spray for the photographer",
            "Sturdy shoes — trails are muddy and slick",
        ],
    },
    "wailea": {
        "best_time": (
            "Golden hour along the coastal boardwalk; the sun sets behind "
            "Kaho'olawe and Molokini. Morning for calm, resort-light portraits."
        ),
        "access_info": (
            "Public beach access points along the Wailea Coastal Trail. "
            "Park at Ulua Beach or the public access walkways."
        ),
        "tide_considerations": (
            "Low tide exposes reef and tide pools at Ulua; high tide is "
            "better for wave action. Check tide charts for pool shoots."
        ),
        "wind_considerations": (
            "Wailea is somewhat sheltered by the south coast — winds are "
            "typically lighter than west/north shores. Still, weight the "
            "tripod for long exposures."
        ),
        "safety_notes": (
            "Respect the resorts' private beach areas (stay below the "
            "high-water mark, which is public). Watch for sharp reef at "
            "Ulua; wear reef shoes if wading."
        ),
        "gear_recommendations": [
            "Polarizing filter (water clarity and sky saturation)",
            "Reflector and off-camera flash for portrait sessions",
            "Tripod for boardwalk golden-hour long exposures",
            "Reef shoes for tide-pool work",
        ],
    },
    "hookipa": {
        "best_time": (
            "Afternoon (2–6pm) for windsurfers and kite surfers — wind "
            "peaks mid-afternoon. Golden hour for silhouettes against the "
            "setting sun."
        ),
        "access_info": (
            "Park at the Hookipa Beach Park lot. The bluff above the beach "
            "is the prime shooting position — you're above the action."
        ),
        "tide_considerations": (
            "Tide is less critical here than wind; the action is on the "
            "water regardless. Low tide exposes more beach for setup."
        ),
        "wind_considerations": (
            "This IS the wind spot — 20–35 mph is normal. Sand will blow. "
            "Protect the camera; keep it in the bag when not shooting and "
            "use a UV filter as a sacrificial front element."
        ),
        "safety_notes": (
            "Don't walk on the windsurfers' launch area. Sand and salt "
            "spray are brutal on gear — wipe down immediately after. "
            "Secure loose items; gusts will blow hats and bags."
        ),
        "gear_recommendations": [
            "Long telephoto (100-400mm or 200-600mm) for distant action",
            "UV filter as sacrificial front element (salt/sand)",
            "Rain cover or plastic bag for the camera",
            "Lens cloth and blower for constant sand management",
            "Weight for the tripod (gusts shake long lenses)",
        ],
    },
}

# General fallback when no specific location matches
GENERAL_MAUI_ADVICE: dict[str, Any] = {
    "best_time": (
        "Golden hour: ~6:15–6:45am (sunrise) and ~6:30–7:15pm (sunset) "
        "depending on season. Maui's low latitude (~20.8°N) means golden "
        "hour is shorter than the mainland — roughly 25–35 minutes of "
        "prime light. Arrive 45 min early."
    ),
    "access_info": (
        "Most Maui beaches have public access via dedicated walkways, even "
        "when fronted by resorts (stay below the high-water mark). Check "
        "for parking and trail conditions before heading out."
    ),
    "tide_considerations": (
        "Always check the NOAA tide chart for your location. Low tide "
        "exposes reef and tide pools; high tide delivers wave drama. "
        "Rogue waves are a real danger on rocky coasts — never turn your "
        "back on the ocean."
    ),
    "wind_considerations": (
        "Trade winds (NE, 10–25 mph) blow almost daily, strongest in the "
        "afternoon. They cool you but shake long lenses and blow sand. "
        "Weight the tripod, shoot into the wind to keep spray off the "
        "front element, and protect gear in a bag when not shooting."
    ),
    "safety_notes": (
        "Never turn your back on the ocean — rogue waves are the #1 cause "
        "of tourist injuries on Maui. Wet lava rock is extremely slippery. "
        "Hydrate; the tropical sun dehydrates faster than you notice. "
        "Reapply reef-safe sunscreen."
    ),
    "gear_recommendations": [
        "Polarizing filter (the single most useful filter on Maui)",
        "ND filter (3–10 stop) for bright beach and long-exposure water",
        "Microfiber cloths — at least 4; salt spray is constant",
        "Camera rain cover or large ziplock (rain + spray protection)",
        "Tripod with weight hook (trade-wind stability)",
        "Lens cleaning kit (blower + wipes) — sand and salt are relentless",
        "Extra batteries (tropical heat drains them faster)",
        "Hat, reef-safe sunscreen, and water for yourself",
    ],
}

# ──────────────────── Technical Q&A Knowledge Base ────────────────────────
# Keyword → answer mapping. answer_question() lowercases the input and
# scans for keyword substrings; the FIRST matching topic wins. Order the
# dict so the most specific topics come first (e.g. "nd filter" before
# "filter"). Each answer is a single helpful paragraph (or short list).
#
# WHY keyword matching instead of an LLM: fast, deterministic, offline,
# no API cost, easy to audit and extend. The orchestrator can escalate to
# a model-based answer if the keyword responder returns the generic fallback.

QA_KNOWLEDGE: list[dict[str, Any]] = [
    {
        "keywords": ["aperture", "f-stop", "f stop", "depth of field", "bokeh"],
        "answer": (
            "Aperture is the opening in the lens, measured in f-stops (f/1.4, "
            "f/2.8, f/8, f/16). LOWER f-numbers = WIDER opening = more light "
            "and SHALLOWER depth of field (blurry background / bokeh). HIGHER "
            "f-numbers = SMALLER opening = less light and DEEPER depth of field "
            "(more in focus). For Maui portraits, shoot f/1.8–f/2.8 to melt "
            "the beach background; for landscapes, shoot f/8–f/11 for front-to-"
            "back sharpness. Avoid f/16+ unless you need it — diffraction "
            "softens the image past f/11."
        ),
    },
    {
        "keywords": ["shutter speed", "shutter", "motion blur", "freeze motion", "blur"],
        "answer": (
            "Shutter speed is how long the sensor is exposed, measured in "
            "seconds (1/1000, 1/60, 2s). FAST shutter (1/1000+) freezes "
            "motion — essential for Maui ocean waves, whales, and surfers. "
            "SLOW shutter (1/15 or longer) blurs motion — smooth water into "
            "mist, streak clouds. Rule of thumb for handheld: keep shutter "
            "faster than 1/focal-length (1/200mm on a 200mm lens) to avoid "
            "camera shake. Below that, use a tripod. For whales breaching, "
            "1/2000 minimum; for silky waterfalls on the Road to Hana, "
            "1–4 seconds with an ND filter."
        ),
    },
    {
        "keywords": ["iso", "sensor sensitivity", "noise", "grain"],
        "answer": (
            "ISO is the sensor's sensitivity to light. LOW ISO (100–200) gives "
            "the cleanest, least noisy image — use it whenever there's enough "
            "light. RAISE ISO when you need faster shutter or smaller aperture "
            "in low light: 800 for overcast wildlife, 1600–3200 for golden-"
            "hour action, 3200–6400 for astro at Haleakala. Modern camera "
            "sensors are clean to ISO 3200+; don't be afraid to raise it — a "
            "sharp, slightly noisy photo beats a blurry, noise-free one every "
            "time. Noise is easier to remove in post than motion blur."
        ),
    },
    {
        "keywords": ["white balance", "wb", "color temperature", "kelvin"],
        "answer": (
            "White balance (WB) tells the camera what 'white' looks like under "
            "different light, measured in Kelvin (K). Daylight (~5500K) is "
            "neutral; Cloudy/Shade (~6000–7000K) warms the image; Tungsten "
            "(~3200K) cools it. On Maui: use Daylight for bright midday, "
            "Cloudy/Shade for golden hour to warm the sunset tones, and Auto "
            "for tricky mixed light (e.g., shade under a beach tree with bright "
            "background). Shoot RAW — you can change WB in post with zero "
            "quality loss. JPEG shooters must get it right in-camera."
        ),
    },
    {
        "keywords": ["golden hour", "magic hour", "blue hour", "best light"],
        "answer": (
            "Golden hour is the ~30 minutes after sunrise and before sunset "
            "when the sun is low and the light is warm, soft, and directional "
            "— the photographer's favorite light. On Maui (latitude ~20.8°N), "
            "golden hour is SHORTER than the mainland (~25–35 min) because the "
            "sun drops at a steep angle. Arrive 45 minutes early to scout and "
            "set up. Blue hour is the 20–30 minutes AFTER sunset (or before "
            "sunrise) when the sky turns deep blue — stunning for cityscapes "
            "and silhouettes. Tip: the best sunset color often comes 10–15 "
            "minutes AFTER the sun disappears — don't pack up too early."
        ),
    },
    {
        "keywords": ["nd filter", "neutral density", "nd grad", "graduated nd"],
        "answer": (
            "A Neutral Density (ND) filter is like sunglasses for your lens — "
            "it reduces light entering the camera WITHOUT changing color. This "
            "lets you use slower shutter speeds or wider apertures in bright "
            "light. On Maui, an ND filter is almost mandatory: bright tropical "
            "sun + reflective sand means you'll often hit your camera's shutter "
            "speed or aperture limits. Use a 3-stop ND for portraits at f/1.8 "
            "in midday sun; a 6–10 stop ND for long-exposure water (1–30 "
            "seconds to smooth waves into mist). A graduated ND (ND grad) "
            "darkens only the sky — essential for sunset shots to balance the "
            "sky/foreground exposure."
        ),
    },
    {
        "keywords": ["raw", "jpeg", "jpg", "raw vs jpeg", "file format"],
        "answer": (
            "RAW is the unprocessed sensor data; JPEG is an in-camera-processed, "
            "compressed, 8-bit file. RAW gives you vastly more recovery headroom "
            "— you can rescue blown highlights, fix white balance, and pull "
            "detail from shadows that are permanently lost in JPEG. File sizes "
            "are larger and RAW requires post-processing (Lightroom, Capture "
            "One). On Maui, ALWAYS shoot RAW: the dynamic range between bright "
            "sky and shadowed valleys exceeds what JPEG can capture. The only "
            "reason to shoot JPEG is if you need to deliver images immediately "
            "(e.g., real-time social posts) and can't edit. Best: RAW + JPEG "
            "if your camera supports it."
        ),
    },
    {
        "keywords": ["polarizer", "polarizing", "cpl", "circular polarizer"],
        "answer": (
            "A circular polarizing (CPL) filter reduces glare and reflections "
            "from water, glass, and foliage, and deepens blue skies. It works "
            "best when the sun is 90° to your shooting direction (so, shoot "
            "north or south at midday for maximum sky effect). On Maui it's the "
            "single most useful filter: it cuts ocean glare so you see into the "
            "water (turtles, reef), saturates the blue Pacific, and tames the "
            "bright sand. Cost: 1–2 stops of light. Rotate the filter to adjust "
            "the effect. NOTE: CPLs don't work well on ultra-wide lenses (16mm "
            "and wider) — the sky develops an uneven dark band."
        ),
    },
    {
        "keywords": ["tripod", "monopod", "stability", "camera shake"],
        "answer": (
            "A tripod is essential for shutter speeds slower than 1/focal-"
            "length (e.g., below 1/200 on a 200mm lens). On Maui you need one "
            "for: long-exposure water (1s+), golden-hour landscapes at low ISO, "
            "astro at Haleakala (15s+), and HDR/bracketing. Maui trade winds "
            "shake even a decent tripod — weight the center column (hang your "
            "bag) and avoid extending the center column fully (the legs alone "
            "are sturdier). A monopod is a compromise for wildlife (mobility + "
            "some support) but won't hold for true long exposures. Carbon fiber "
            "tripods are worth the cost: lighter for travel, dampen vibrations "
            "better than aluminum."
        ),
    },
    {
        "keywords": ["exposure triangle", "exposure", "stop", "stops"],
        "answer": (
            "The exposure triangle is the relationship between aperture, "
            "shutter speed, and ISO — the three controls that determine how "
            "much light reaches the sensor. A 'stop' is a doubling or halving "
            "of light. Increase one and you must decrease another to keep the "
            "same exposure: open aperture by a stop (+light), shorten shutter "
            "by a stop (-light), same exposure, but shallower depth of field "
            "and frozen motion. Each setting has a creative side effect: "
            "aperture = depth of field, shutter = motion (freeze or blur), "
            "ISO = noise. Photography is balancing these three for the creative "
            "effect you want while maintaining correct exposure. See "
            "exposure_triangle_guide() for a structured breakdown."
        ),
    },
    {
        "keywords": ["focal length", "wide angle", "telephoto", "lens mm", "mm lens"],
        "answer": (
            "Focal length (in mm) determines the angle of view and magnification. "
            "WIDE (16–35mm): broad vistas, big skies, environmental context — "
            "great for Maui landscapes and expansive beaches. NORMAL (50mm): "
            "natural perspective close to the human eye; versatile for walk-"
            "around and portraits. TELEPHOTO (70–200mm+): magnifies distant "
            "subjects, compresses perspective (backgrounds look closer) — "
            "essential for wildlife (whales), surfers, and compressed sunset "
            "compositions. KEY: focal length changes PERSPECTIVE only by where "
            "you stand; zooming doesn't change perspective, moving does. To "
            "compress a subject against the sunset, use a long lens and back up."
        ),
    },
    {
        "keywords": ["rule of thirds", "composition", "framing", "leading lines"],
        "answer": (
            "The Rule of Thirds: divide the frame into a 3x3 grid and place "
            "subjects at the intersections or along the lines — off-center is "
            "generally more dynamic than dead-center. Leading lines (a shoreline, "
            "a trail, a fence) draw the eye into the frame toward the subject. "
            "Foreground interest (a rock, a tidepool, a flower) gives depth. "
            "On Maui: place the horizon on the lower third for dramatic sunset "
            "skies, upper third to emphasize ocean reflections. Frame through "
            "palm fronds or lava-rock arches for a sense of place. Rules are "
            "guidelines — break them intentionally when a centered or "
            "symmetrical composition serves the image better."
        ),
    },
]

# ──────────────────── Troubleshooting Knowledge Base ───────────────────────
# Problem-keyword → diagnosis mapping. troubleshoot() lowercases the input
# and scans for keyword substrings; FIRST match wins.

TROUBLESHOOTING: list[dict[str, Any]] = [
    {
        "keywords": ["blurry", "soft", "out of focus", "not sharp", "focus"],
        "answer": (
            "Diagnosis: blurry photos usually have ONE of three causes — "
            "(1) CAMERA SHAKE: shutter speed too slow for the focal length. "
            "Rule: keep shutter ≥ 1/focal-length (1/200 on a 200mm lens). "
            "Raise ISO or open aperture to allow a faster shutter; use a "
            "tripod or image stabilization. (2) MISSED FOCUS: the AF point "
            "locked onto the wrong subject. Use single-point AF, place the "
            "point on the subject's eye (for portraits/wildlife), and "
            "refocus if the subject moves. (3) SUBJECT MOTION: the subject "
            "moved during exposure. Raise shutter to 1/500+ for people, "
            "1/1000+ for Maui waves, 1/2000+ for wildlife/whales. Also check "
            "the front element for salt spray — a smeared lens looks like "
            "a soft photo."
        ),
    },
    {
        "keywords": ["overexposed", "blown out", "washed out", "too bright", "white sky", "bright sky"],
        "answer": (
            "Diagnosis: overexposed/blown-out images — the highlights have "
            "exceeded the sensor's range and detail is permanently lost. Fixes: "
            "(1) Enable HIGHLIGHT ALERT (the 'blinkies') on your camera LCD and "
            "watch the histogram — keep the graph off the right wall. (2) Use "
            "EXPOSURE COMPENSATION: dial in -1/3 to -1 for bright Maui sand, "
            "snow, or white clouds. (3) For high-contrast scenes (bright sky + "
            "dark foreground), use a GRADUATED ND filter to darken the sky, or "
            "shoot HDR/bracketing. (4) Shoot RAW — you can recover 1–2 stops "
            "of blown highlight in post that JPEG permanently destroys. "
            "(5) A polarizing filter cuts 1–2 stops of light and tames reflective "
            "glare on water/sand."
        ),
    },
    {
        "keywords": ["underexposed", "too dark", "black", "shadow", "noisy", "noise", "grain"],
        "answer": (
            "Diagnosis: underexposed/noisy images — too little light reached "
            "the sensor, forcing high ISO in post (which adds noise). Fixes: "
            "(1) Open the aperture (lower f-number: f/2.8, f/1.8) to let in "
            "more light. (2) Slow the shutter (but watch for motion blur — "
            "use a tripod). (3) Raise ISO in-camera: ISO 1600 is far cleaner "
            "than brightening an ISO 100 shot in post. (4) Add light: a "
            "reflector for portraits, a flash, or move to a brighter spot. "
            "(5) For Maui low-light (golden hour's tail end, Haleakala astro), "
            "embrace higher ISO — modern sensors are clean to ISO 3200+, and "
            "noise is far easier to remove in post than motion blur."
        ),
    },
    {
        "keywords": ["color cast", "wrong color", "color balance", "tint", "magenta", "green cast"],
        "answer": (
            "Diagnosis: unwanted color casts — the white balance is off. Fixes: "
            "(1) Set white balance to match the light: Daylight for sun, "
            "Cloudy/Shade to warm, Tungsten for indoor. (2) Use a CUSTOM white "
            "balance by photographing a white/gray card under the shooting "
            "light. (3) Shoot RAW — WB is fully adjustable in post with zero "
            "quality loss. (4) Maui-specific: deep shade under the rainforest "
            "canopy (Road to Hana) often goes blue/green; warm it up with "
            "Cloudy WB or +500K in post. Golden-hour sunsets can oversaturate "
            "orange — back off the Cloudy/Shade WB or use Daylight."
        ),
    },
    {
        "keywords": ["lens flare", "flare", "ghosting", "sun spots", "sun in frame"],
        "answer": (
            "Diagnosis: lens flare — light scattering inside the lens, creating "
            "spots, streaks, or a washed-out look when shooting toward the sun. "
            "Fixes: (1) Use a LENS HOOD — it blocks off-axis light and is the "
            "first line of defense. (2) Shield the lens with your hand or a hat "
            "(just keep it out of the frame). (3) Remove any protective filters "
            "(cheap UV filters create extra flare surfaces). (4) Stop DOWN "
            "(higher f-number) — flare is worse at wide apertures. (5) Sometimes "
            "flare is a creative choice (Maui sunsets with intentional starburst "
            "at f/16); use it deliberately, not accidentally. (6) Prime lenses "
            "and high-quality coatings flare less than kit zooms."
        ),
    },
    {
        "keywords": ["soft images", "lens soft", "corner soft", "not sharp corners", "soft corners"],
        "answer": (
            "Diagnosis: soft corners or general softness — often lens-related, "
            "not technique. Fixes: (1) STOP DOWN to f/8 or f/11 — most lenses "
            "are sharpest 2 stops down from wide open. Cheap zooms are soft at "
            "their widest aperture and longest focal length. (2) Check focus — "
            "a soft image is often a missed focus, not a soft lens. (3) Clean "
            "the front element (salt spray on Maui is a constant culprit). "
            "(4) Use a tripod and remote shutter or 2-second timer to eliminate "
            "shake. (5) Diffraction softens images past f/16 — if you're at "
            "f/22 for a sunstar, accept some softness or focus-stack instead. "
            "(6) If corners are ALWAYS soft on a specific lens, it may need "
            "calibration or it's a low-quality optic — consider an upgrade."
        ),
    },
    {
        "keywords": ["sensor dust", "dust spot", "spot on image", "dark spot", "dust"],
        "answer": (
            "Diagnosis: sensor dust — dark spots appearing at the same position "
            "on every image, most visible in sky/background areas. Fixes: "
            "(1) CLEAN the sensor: use a rocket blower first (never compressed "
            "air). If spots persist, use a sensor swab (dry or wet) or have it "
            "professionally cleaned. (2) PREVENT: turn the camera OFF when "
            "changing lenses (the sensor has a static charge that attracts dust "
            "when powered). Change lenses with the opening facing DOWN, quickly, "
            "out of wind. (3) On Maui, salt spray and volcanic dust make sensor "
            "cleaning a regular need — carry a blower and check skies in your "
            "test shots. (4) Spots are easy to remove in Lightroom (heal tool) "
            "but cleaning the sensor is the real fix."
        ),
    },
]

# ──────────────────── Gear Checklists ─────────────────────────────────────
# session_type-tuned checklists. gear_checklist() layers the base Maui gear
# on top of session-specific additions (and optional category-specific extras).

GEAR_CHECKLIST_BASE: list[str] = [
    "Camera body (with freshly charged battery)",
    "Memory cards (at least 2, formatted) — 64GB+ for a full session",
    "Primary lens for the session",
    "Polarizing filter (the single most useful filter on Maui)",
    "Microfiber cloths — at least 4 (salt spray is constant)",
    "Rocket blower and lens cleaning wipes",
    "Camera bag with rain cover or ziplock liner",
    "Tripod (carbon fiber preferred; weight hook for trade winds)",
    "Extra battery (tropical heat drains them faster)",
    "Hat, reef-safe sunscreen, and water for yourself",
]

GEAR_SESSION_ADDITIONS: dict[str, list[str]] = {
    "beach": [
        "ND filter (3–10 stop) for bright sand and long-exposure water",
        "Waterproof housing or dry bag if shooting near the surf line",
        "Reef-safe sunscreen (reapply every 2 hours)",
        "Beach towel (kneel without soaking your clothes)",
        "Water shoes for wading on reef/rocky shore",
    ],
    "sunrise": [
        "Headlamp with red light (preserves night vision during setup)",
        "Warm layer (pre-dawn Maui can be 70°F with wind chill)",
        "Tripod (essential for low-light long exposures)",
        "ND grad filter to balance the brightening sky",
        "Thermos of coffee — you'll be there 45 min early",
    ],
    "sunset": [
        "ND grad filter to balance sky and foreground exposure",
        "Tripod for the golden-to-blue-hour transition",
        "Flashlight for the walk back after blue hour",
        "Extra battery (long sessions drain power)",
        "Long-sleeve shirt (evening winds cool quickly post-sunset)",
    ],
    "wildlife": [
        "Long telephoto lens (100–400mm or 200–600mm)",
        "Monopod or gimbal head for tracking moving subjects",
        "Fast memory card (UHS-II) for burst shooting",
        "Binoculars for spotting (helps find whales before pointing the camera)",
        "Lens rain cover (salt spray at sea level is constant)",
    ],
    "landscape": [
        "Wide-angle lens (16–35mm) and standard zoom (24–70mm)",
        "Sturdy tripod (weighted for wind)",
        "Remote shutter release or 2-second timer",
        "ND filter (for waterfall and water-smoothing long exposures)",
        "Level (spirit or in-camera) for straight horizons",
    ],
    "astro": [
        "Fast wide prime (f/1.4–f/2.8, 14–24mm) for Milky Way",
        "Sturdy tripod (essential — exposures are 15–30s)",
        "Intervalometer or remote shutter",
        "Headlamp with red light",
        "Dew heater strap (Haleakala summit gets damp at night)",
        "Extra batteries (cold drains them fast at 10,000 ft)",
        "Warm layers — summit is 30–40°F colder than the beach",
    ],
    "portrait": [
        "Portrait prime (85mm f/1.8 or 50mm f/1.8) for bokeh",
        "Reflector (5-in-1) for fill light on faces",
        "Off-camera flash and trigger for golden-hour fill",
        "Lens hood (controls flare when shooting toward the sun)",
        "Diffuser to soften harsh midday light",
    ],
}

# Category-specific gear extras, layered on top of the session additions
# when a category is provided to gear_checklist().
GEAR_CATEGORY_ADDITIONS: dict[PhotoCategory, list[str]] = {
    PhotoCategory.OCEAN: [
        "Waterproof housing if getting close to shorebreak",
        "Fast telephoto (70-200mm) for distant wave/surfer compression",
    ],
    PhotoCategory.SUNSET: [
        "ND grad filter (hard or soft edge) for the sky-foreground balance",
        "Telephoto (70-200mm) for compressed sunset silhouettes",
    ],
    PhotoCategory.WILDLIFE: [
        "Long telephoto (400mm+) for whales and birds",
        "1.4x teleconverter for extra reach",
        "Bean bag for shooting from a vehicle or boat rail",
    ],
    PhotoCategory.LANDSCAPE: [
        "ND filter (6–10 stop) for long-exposure water/cloud smoothing",
        "Cable release for sharp tripod-mounted long exposures",
    ],
    PhotoCategory.PORTRAIT: [
        "Reflector for fill light on faces in hard Maui sun",
        "Off-camera flash and softbox for control over the light",
    ],
}

# ──────────────────── Exposure Triangle Guide ─────────────────────────────
# Structured reference returned by exposure_triangle_guide().

EXPOSURE_TRIANGLE: dict[str, Any] = {
    "aperture": {
        "name": "Aperture",
        "definition": (
            "The physical opening in the lens, measured in f-stops (f/1.4, "
            "f/2.8, f/8, f/16). Controls how much light passes through."
        ),
        "light_effect": "Wider opening (LOWER f-number) = MORE light.",
        "creative_effect": (
            "Depth of field (DOF): wide apertures (f/1.8–f/2.8) give shallow "
            "DOF (blurry background = bokeh); small apertures (f/8–f/16) give "
            "deep DOF (everything in focus)."
        ),
        "maui_tip": (
            "Use f/2.8 for beach portraits to separate the subject from the "
            "busy shore; use f/11 for landscape depth from foreground to "
            "Haleakala crater rim."
        ),
        "trade_off": (
            "Diffraction softens images past f/16. Most lenses are sharpest "
            "2–3 stops down from their widest aperture (the 'sweet spot')."
        ),
    },
    "shutter_speed": {
        "name": "Shutter Speed",
        "definition": (
            "How long the sensor is exposed to light, measured in seconds or "
            "fractions (1/2000, 1/60, 2s)."
        ),
        "light_effect": "Longer shutter = MORE light reaching the sensor.",
        "creative_effect": (
            "Motion: fast shutter (1/1000+) freezes motion; slow shutter "
            "(1/15 or longer) blurs motion — silky water, streaked clouds, "
            "light trails."
        ),
        "maui_tip": (
            "1/2000+ for whales breaching and Hookipa windsurfers; 1–4s with "
            "an ND filter for smooth waterfall shots on the Road to Hana."
        ),
        "trade_off": (
            "Handheld rule: keep shutter ≥ 1/focal-length to avoid camera "
            "shake. Below that, use a tripod. Slow shutter also risks subject "
            "motion blur even if the camera is still."
        ),
    },
    "iso": {
        "name": "ISO",
        "definition": (
            "The sensor's amplification of the light signal. Higher ISO = "
            "more sensitivity to light, at the cost of noise (grain)."
        ),
        "light_effect": "Higher ISO = MORE effective light (amplified signal).",
        "creative_effect": (
            "Enables faster shutter and smaller aperture in low light — "
            "freezing motion and deep DOF when there isn't much light to work with."
        ),
        "maui_tip": (
            "ISO 100–200 for bright beaches; 800 for overcast wildlife; "
            "1600–3200 for golden-hour action; 3200–6400 for Haleakala astro."
        ),
        "trade_off": (
            "Higher ISO adds noise (grain) and reduces dynamic range. Modern "
            "sensors are clean to ISO 3200+ — don't be afraid to raise it. "
            "A sharp, slightly noisy photo beats a blurry, noise-free one."
        ),
    },
    "relationship": (
        "The three settings are interdependent: changing one requires "
        "adjusting another to maintain the same exposure. A 'stop' is a "
        "doubling or halving of light. Open aperture 1 stop (+light), shorten "
        "shutter 1 stop (-light) → same exposure, but shallower DOF and "
        "frozen motion. Each setting has a creative side effect: aperture = "
        "depth of field, shutter = motion, ISO = noise. Photography is the "
        "art of choosing the right balance for your creative intent."
    ),
    "stops_table": [
        {"setting": "Aperture", "full_stops": "f/1.4 → f/2 → f/2.8 → f/4 → f/5.6 → f/8 → f/11 → f/16"},
        {"setting": "Shutter Speed", "full_stops": "1/2000 → 1/1000 → 1/500 → 1/250 → 1/125 → 1/60 → 1/30 → 1/15"},
        {"setting": "ISO", "full_stops": "100 → 200 → 400 → 800 → 1600 → 3200 → 6400 → 12800"},
    ],
}


class PhotoAdvisor:
    """Photography technical advisor with a Maui-focused knowledge base.

    Provides camera settings, lens recommendations, composition tips,
    Maui-specific shooting advice, a Q&A responder, gear checklists, a
    troubleshooter, and an exposure-triangle reference — all from a static,
    offline knowledge base (no API calls).

    Mock mode is accepted for interface consistency but does NOT change
    behavior, since the knowledge base is static and has no external
    dependencies.

    Usage:
        advisor = PhotoAdvisor(config)
        settings = advisor.recommend_settings(PhotoCategory.OCEAN,
                                              conditions={"motion": "fast"})
        lenses = advisor.recommend_lens(PhotoCategory.WILDLIFE, budget="pro")
        answer = advisor.answer_question("what is aperture?")
        advice = advisor.maui_shooting_advice("Kapalua")
    """

    def __init__(self, config: Config) -> None:
        # Store the config — mock_mode is read for logging/consistency but
        # does not alter behavior (see module docstring).
        self.config = config
        logger.debug(
            "PhotoAdvisor initialized (photographer=%s, mock_mode=%s)",
            config.photographer_name,
            config.mock_mode,
        )

    # ──────────────────── Camera Settings ──────────────────────────

    def recommend_settings(
        self,
        category: PhotoCategory,
        conditions: Optional[dict] = None,
    ) -> dict:
        """Recommend camera settings for a category, refined by conditions.

        Args:
            category: PhotoCategory enum (OCEAN, SUNSET, BEACH, etc.).
            conditions: Optional dict that may contain:
                - light: "golden_hour" | "midday" | "overcast" | "low_light"
                - subject_distance: "close" | "medium" | "far"
                - motion: "static" | "slow" | "fast"
                These refine the baseline settings; see the *_OVERRIDES dicts.

        Returns:
            dict with keys: aperture, shutter_speed, iso, white_balance,
            shooting_mode, notes. The notes string is Maui-contextualized and
            may include condition-specific suffixes.

        NOTE: We return a fresh copy so callers can mutate freely without
        affecting the shared baseline (defensive copy pattern).
        """
        # Start from the category baseline; fall back to OTHER if unknown.
        # Copy so we never mutate the shared CAMERA_SETTINGS constant.
        settings = dict(CAMERA_SETTINGS.get(category, CAMERA_SETTINGS[PhotoCategory.OTHER]))
        # Deep-ish copy the notes string (strings are immutable, so a plain
        # dict copy is sufficient; we just rebuild notes from str ops).
        settings["notes"] = str(settings["notes"])

        # If no conditions given, we still need `conditions` to be a dict for
        # uniform downstream handling.
        conditions = conditions or {}

        # ── Light overrides: most impactful on Maui ──
        # WHY light first: it sets the ISO/WB baseline that distance/motion
        # then refine. Applying in this order produces coherent settings.
        light = conditions.get("light")
        if light and light in LIGHT_OVERRIDES:
            override = LIGHT_OVERRIDES[light]
            # Patch each setting from the override (iso, white_balance, etc.)
            for key, value in override.items():
                if key == "notes_suffix":
                    # Append the condition-specific guidance to the notes
                    settings["notes"] += override["notes_suffix"]
                else:
                    settings[key] = value

        # ── Subject distance overrides: nudge aperture for DOF ──
        distance = conditions.get("subject_distance")
        if distance and distance in SUBJECT_DISTANCE_OVERRIDES:
            for key, value in SUBJECT_DISTANCE_OVERRIDES[distance].items():
                settings[key] = value

        # ── Motion overrides: set shutter speed to freeze/blur ──
        # WHY motion last: for fast-motion wildlife/ocean, a fast shutter is
        # more important than the baseline's suggestion, so it should win.
        motion = conditions.get("motion")
        if motion and motion in MOTION_OVERRIDES:
            for key, value in MOTION_OVERRIDES[motion].items():
                settings[key] = value

        logger.debug(
            "recommend_settings(category=%s, conditions=%s) -> %s",
            category.value if isinstance(category, PhotoCategory) else category,
            conditions,
            {k: v for k, v in settings.items() if k != "notes"},
        )
        return settings

    # ──────────────────── Lens Recommendations ────────────────────

    def recommend_lens(
        self,
        category: PhotoCategory,
        budget: str = "any",
    ) -> list[dict]:
        """Recommend lenses for a category, optionally filtered by budget tier.

        Args:
            category: PhotoCategory enum.
            budget: "budget" | "mid" | "pro" | "any". Filters to a single tier
                when not "any".

        Returns:
            list of dicts, each: {focal_length, lens_type, why, budget_tier}.
            Empty list if no lenses match the budget filter (unlikely for
            "any", possible for a narrow tier).
        """
        lenses = LENS_RECOMMENDATIONS.get(category, LENS_RECOMMENDATIONS[PhotoCategory.OTHER])
        # Return shallow copies so callers can annotate without mutating the
        # shared knowledge base.
        candidates = [dict(lens) for lens in lenses]

        if budget and budget.lower() != "any":
            # Normalize the budget filter to lowercase for robust matching.
            tier = budget.lower()
            candidates = [l for l in candidates if l.get("budget_tier", "").lower() == tier]

        logger.debug(
            "recommend_lens(category=%s, budget=%s) -> %d results",
            category.value if isinstance(category, PhotoCategory) else category,
            budget,
            len(candidates),
        )
        return candidates

    # ──────────────────── Composition Tips ─────────────────────────

    def composition_tips(self, category: PhotoCategory) -> list[str]:
        """Return composition tips specific to the photo category.

        Args:
            category: PhotoCategory enum.

        Returns:
            list of tip strings. Falls back to OTHER tips if the category
            has no dedicated tips (defensive — every category is covered, but
            this guards against future enum additions).
        """
        tips = COMPOSITION_TIPS.get(category)
        if not tips:
            # Defensive fallback — every current category has tips, but a
            # new enum value added later would otherwise return [] silently.
            tips = COMPOSITION_TIPS[PhotoCategory.OTHER]
        # Return a copy so the caller can't mutate the shared list.
        return list(tips)

    # ──────────────────── Maui Shooting Advice ─────────────────────

    def maui_shooting_advice(
        self,
        location: str = "",
        category: Optional[PhotoCategory] = None,
    ) -> dict:
        """Return Maui-specific shooting advice for a location.

        Args:
            location: A free-text location string (e.g., "Kapalua Bay",
                "Haleakala summit", "Road to Hana"). Matched case-insensitively
                as a substring against the MAUI_LOCATION_ADVICE keys. The
                FIRST matching key wins. If empty or no match, returns general
                Maui advice.
            category: Optional PhotoCategory. Currently advisory only — does
                not filter the advice dict but could be used in future to
                tailor recommendations. Accepted for forward compatibility.

        Returns:
            dict with keys: best_time, access_info, tide_considerations,
            wind_considerations, safety_notes, gear_recommendations.

        NOTE: We return a deep copy (via dict() + list() for the gear list)
        so callers can mutate freely without affecting the shared knowledge.
        """
        advice = None
        if location:
            loc_lower = location.lower()
            # Substring match: "kapalua bay" matches key "kapalua".
            # First match wins — order the dict so more specific keys first.
            for key, value in MAUI_LOCATION_ADVICE.items():
                if key in loc_lower:
                    advice = value
                    break

        if advice is None:
            advice = GENERAL_MAUI_ADVICE

        # Defensive deep copy: the gear_recommendations list must be copied
        # too, or a caller mutation would leak into the shared constant.
        result = {
            "best_time": advice["best_time"],
            "access_info": advice["access_info"],
            "tide_considerations": advice["tide_considerations"],
            "wind_considerations": advice["wind_considerations"],
            "safety_notes": advice["safety_notes"],
            "gear_recommendations": list(advice.get("gear_recommendations", [])),
        }

        logger.debug(
            "maui_shooting_advice(location=%s, category=%s)",
            location,
            category.value if isinstance(category, PhotoCategory) else category,
        )
        return result

    # ──────────────────── Q&A Responder ────────────────────────────

    def answer_question(self, question: str) -> str:
        """Answer a common photography question via keyword matching.

        Scans the question (case-insensitive) for topic keywords. The FIRST
        matching topic in QA_KNOWLEDGE wins — so the list is ordered with the
        most specific topics first (e.g., "nd filter" before "filter").

        Args:
            question: A free-text photography question (e.g., "what is ISO?",
                "how do I use an ND filter?").

        Returns:
            A helpful answer string. If no topic matches, returns a general
            guidance message suggesting the user rephrase or consult the
            exposure-triangle guide.
        """
        if not question or not question.strip():
            return self._general_guidance()

        q_lower = question.lower()
        for topic in QA_KNOWLEDGE:
            # A topic matches if ANY of its keywords appear as a substring.
            # Substring (not word-boundary) matching is more forgiving for
            # questions like "what's the best fstop for portraits?" → "fstop".
            if any(kw in q_lower for kw in topic["keywords"]):
                return topic["answer"]

        # No keyword matched — return general guidance so the caller gets a
        # useful, non-empty response instead of a bare "I don't know."
        return self._general_guidance()

    @staticmethod
    def _general_guidance() -> str:
        """Fallback message when answer_question can't match a topic."""
        return (
            "I don't have a specific answer for that in my knowledge base. "
            "Here's general guidance: photography on Maui rewards preparation "
            "— arrive early for golden hour (it's short, ~25–35 min), protect "
            "your gear from salt spray and trade winds, and shoot RAW to handle "
            "the extreme dynamic range between bright sky and shadowed valleys. "
            "Try asking about a specific topic: aperture, shutter speed, ISO, "
            "white balance, golden hour, ND filters, polarizing filters, RAW vs "
            "JPEG, tripods, focal length, the exposure triangle, or composition. "
            "You can also call exposure_triangle_guide() for a structured "
            "reference on aperture, shutter speed, and ISO."
        )

    # ──────────────────── Gear Checklist ───────────────────────────

    def gear_checklist(
        self,
        category: Optional[PhotoCategory] = None,
        session_type: str = "beach",
    ) -> list[str]:
        """Build a gear checklist for a Maui photography session.

        Layers three sources:
          1. GEAR_CHECKLIST_BASE — always carry these on Maui.
          2. GEAR_SESSION_ADDITIONS[session_type] — session-tuned extras.
          3. GEAR_CATEGORY_ADDITIONS[category] — category-specific extras.

        Duplicates are removed (a category and session may both suggest a
        polarizer, for instance) while preserving order (base → session →
        category).

        Args:
            category: Optional PhotoCategory. Adds category-specific items.
            session_type: One of "beach", "sunrise", "sunset", "wildlife",
                "landscape", "astro", "portrait". Defaults to "beach".

        Returns:
            Deduplicated, ordered list of gear items.
        """
        checklist: list[str] = list(GEAR_CHECKLIST_BASE)

        # Layer session-specific additions (normalize the session key).
        session_key = session_type.lower() if session_type else "beach"
        session_additions = GEAR_SESSION_ADDITIONS.get(session_key, [])
        checklist.extend(session_additions)

        # Layer category-specific additions if a category was provided.
        if category is not None:
            category_additions = GEAR_CATEGORY_ADDITIONS.get(category, [])
            checklist.extend(category_additions)

        # Deduplicate while preserving first-occurrence order. WHY order-
        # preserving: the base checklist is the most important, so its items
        # stay on top; session and category extras append below. Using dict
        # fromkeys is a clean Python idiom for ordered dedup.
        deduped = list(dict.fromkeys(checklist))
        return deduped

    # ──────────────────── Troubleshooter ───────────────────────────

    def troubleshoot(self, problem: str) -> str:
        """Diagnose a common photography problem and suggest solutions.

        Scans the problem (case-insensitive) for keyword substrings. The
        FIRST matching entry in TROUBLESHOOTING wins.

        Args:
            problem: A free-text description of the problem (e.g., "my photos "
                "are blurry", "the sky is blown out and white").

        Returns:
            A diagnosis + solutions string. If no problem matches, returns a
            general troubleshooting prompt listing the known problem types.
        """
        if not problem or not problem.strip():
            return self._general_troubleshoot()

        p_lower = problem.lower()
        for entry in TROUBLESHOOTING:
            if any(kw in p_lower for kw in entry["keywords"]):
                return entry["answer"]

        return self._general_troubleshoot()

    @staticmethod
    def _general_troubleshoot() -> str:
        """Fallback message when troubleshoot() can't match a problem."""
        known = ", ".join(
            ", ".join(entry["keywords"][:2]) for entry in TROUBLESHOOTING
        )
        return (
            "I couldn't match that to a specific problem in my knowledge base. "
            f"Known problem types include: {known}. Try describing the symptom "
            "more specifically — e.g., 'my photos are blurry', 'the sky is "
            "blown out', 'images are too dark and noisy', 'wrong colors', "
            "'lens flare when shooting into the sun', 'soft corners', or "
            "'dust spots on every photo'."
        )

    # ──────────────────── Exposure Triangle Guide ──────────────────

    def exposure_triangle_guide(self) -> dict:
        """Return a structured guide on aperture, shutter speed, and ISO.

        Returns:
            A deep copy of EXPOSURE_TRIANGLE so callers can mutate it freely.
            Keys: aperture, shutter_speed, iso, relationship, stops_table.
            Each element dict has: name, definition, light_effect,
            creative_effect, maui_tip, trade_off.
        """
        # Deep copy: the nested dicts/lists must be copied too, or a caller
        # could mutate the shared EXPOSURE_TRIANGLE constant.
        import copy
        return copy.deepcopy(EXPOSURE_TRIANGLE)