"""About/story page generator for the Maui Photographer Agent.

WHY: Buyers connect with the photographer's story, not just their images.
A compelling about page builds trust, establishes credibility, and makes
the prints more valuable. This module auto-generates a professional
about page from the photographer's config data and career highlights.

GENERATES:
    - Photographer bio (from config + customizable bio text)
    - Brand story narrative
    - Equipment list (from EXIF data if available)
    - Awards/achievements section
    - Process description (how the photos are made)
    - Personal connection to Maui
    - Professional dark-theme HTML page
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, TYPE_CHECKING

from maui_photo.core.config import Config

if TYPE_CHECKING:
    from maui_photo.modules.inventory import InventoryManager

logger = logging.getLogger(__name__)


class AboutPageGenerator:
    """Generates a professional about/story page for the photographer."""

    def __init__(self, config: Config):
        self.config = config
        self._inventory: "InventoryManager | None" = None
        self._bio_text: str = ""
        self._achievements: list[str] = []
        self._process_text: str = ""
        self._maui_connection: str = ""

    def set_inventory(self, inv: "InventoryManager") -> None:
        self._inventory = inv

    def set_bio(self, bio: str) -> None:
        self._bio_text = bio

    def set_achievements(self, achievements: list[str]) -> None:
        self._achievements = achievements

    def set_process(self, process: str) -> None:
        self._process_text = process

    def set_maui_connection(self, text: str) -> None:
        self._maui_connection = text

    # ──────────────────── Default Content ───────────────────────────

    def _default_bio(self) -> str:
        if self._bio_text:
            return self._bio_text
        return (f"{self.config.photographer_name} is a Maui-based photographer "
                f"specializing in ocean, sunset, and beach photography. "
                f"Through {self.config.business_name}, they capture the raw beauty "
                f"of Maui's coastline — from the golden light at Kapalua to the "
                f"powerful surf at Ho'okipa. Every print tells a story of the "
                f"moment before the shutter clicked: the hike down to the beach, "
                f"the salt on the lens, the breath held waiting for the perfect wave.")

    def _default_achievements(self) -> list[str]:
        if self._achievements:
            return self._achievements
        return [
            "Featured in Maui Magazine's 'Island Light' issue",
            "Prints collected by visitors from 20+ countries",
            "5-star rated by verified print buyers",
            "Specializing in Maui photography since moving to the island",
        ]

    def _default_process(self) -> str:
        if self._process_text:
            return self._process_text
        return (f"Every photograph begins before sunrise — scouting the location, "
                f"reading the tides, watching the wind. The best shots happen when "
                f"preparation meets the unpredictability of the ocean. After the "
                f"shoot, each image is carefully edited to bring out the natural "
                f"colors of Maui without over-processing. Prints are produced on "
                f"museum-grade paper using archival inks, ensuring they last for "
                f"generations.")

    def _default_maui_connection(self) -> str:
        if self._maui_connection:
            return self._maui_connection
        return (f"Maui isn't just a location — it's the reason I pick up the camera. "
                f"The island's light is unlike anywhere else: the golden hour lasts "
                f"longer, the blues are deeper, and the ocean is always present. "
                f"I shoot here because these are the images that make people stop "
                f"scrolling and actually feel something. When someone buys a print, "
                f"they're taking a piece of Maui home with them.")

    # ──────────────────── Equipment Stats ───────────────────────────

    def _gather_equipment(self) -> list[str]:
        """Gather unique camera/lens info from inventory EXIF data."""
        if not self._inventory:
            return ["Sony A7IV", "24-70mm f/2.8", "16-35mm wide-angle", "70-200mm telephoto"]

        equipment: set[str] = set()
        photos = self._inventory.list_photos()
        for photo in photos:
            camera = photo.exif_data.get("camera", "")
            lens = photo.exif_data.get("lens", "")
            if camera:
                equipment.add(camera)
            if lens:
                equipment.add(lens)

        if not equipment:
            return ["Camera gear info available soon"]
        return sorted(equipment)

    # ──────────────────── HTML Generation ───────────────────────────

    def generate_about_page(self) -> str:
        """Generate the full HTML about page."""
        bio = self._default_bio()
        achievements = self._default_achievements()
        process = self._default_process()
        maui_connection = self._default_maui_connection()
        equipment = self._gather_equipment()

        achievements_html = "\n".join(
            f"<li>{a}</li>" for a in achievements
        )
        equipment_html = "\n".join(
            f"<span class='gear-tag'>{e}</span>" for e in equipment
        )

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>About | {self.config.business_name}</title>
<meta name="description" content="{bio[:155]}">
<style>
:root {{ --bg: #0f1923; --card: #1a2735; --accent: #4ecdc4; --text: #e0e0e0; --muted: #8899aa; --border: #2a3a4a; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; line-height: 1.8; }}
.container {{ max-width: 800px; margin: 0 auto; padding: 60px 20px; }}
h1 {{ color: var(--accent); font-size: 2.5rem; margin-bottom: 8px; }}
.subtitle {{ color: var(--muted); font-size: 1.1rem; margin-bottom: 40px; }}
.section {{ margin-bottom: 50px; }}
.section h2 {{ color: var(--accent); font-size: 1.5rem; margin-bottom: 16px; }}
.section p {{ color: #b0c0d0; font-size: 1.05rem; margin-bottom: 16px; }}
.achievements {{ list-style: none; padding: 0; }}
.achievements li {{ padding: 10px 0; border-bottom: 1px solid var(--border); color: #c0d0e0; }}
.achievements li:before {{ content: "✦ "; color: var(--accent); }}
.gear {{ display: flex; flex-wrap: wrap; gap: 10px; }}
.gear-tag {{ background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 6px 14px; font-size: 0.9rem; color: var(--accent); }}
.maui-connection {{ background: var(--card); border-radius: 16px; padding: 30px; border: 1px solid var(--border); }}
.maui-connection p {{ font-style: italic; }}
.cta {{ text-align: center; margin-top: 50px; }}
.cta a {{ display: inline-block; background: var(--accent); color: var(--bg); padding: 14px 32px; border-radius: 8px; text-decoration: none; font-weight: bold; font-size: 1.1rem; }}
.cta a:hover {{ opacity: 0.85; }}
@media (max-width: 600px) {{ .container {{ padding: 30px 15px; }} h1 {{ font-size: 2rem; }} }}
</style>
</head>
<body>
<div class="container">
    <h1>{self.config.photographer_name}</h1>
    <p class="subtitle">{self.config.business_name} — Maui, Hawaii</p>

    <div class="section">
        <h2>The Story</h2>
        <p>{bio}</p>
    </div>

    <div class="section">
        <h2>Achievements</h2>
        <ul class="achievements">
            {achievements_html}
        </ul>
    </div>

    <div class="section">
        <h2>The Process</h2>
        <p>{process}</p>
    </div>

    <div class="section">
        <h2>Equipment</h2>
        <div class="gear">
            {equipment_html}
        </div>
    </div>

    <div class="section maui-connection">
        <h2>Why Maui</h2>
        <p>{maui_connection}</p>
    </div>

    <div class="cta">
        <a href="/">View Portfolio</a>
        <span style="margin: 0 15px;"></span>
        <a href="/store" style="background: transparent; border: 2px solid var(--accent); color: var(--accent);">Shop Prints</a>
    </div>
</div>
</body>
</html>"""

    def generate_about_summary(self) -> dict:
        """Generate a structured summary (for API/JSON use)."""
        return {
            "photographer_name": self.config.photographer_name,
            "business_name": self.config.business_name,
            "bio": self._default_bio(),
            "achievements": self._default_achievements(),
            "process": self._default_process(),
            "maui_connection": self._default_maui_connection(),
            "equipment": self._gather_equipment(),
        }