"""Website content manager for the Maui Photographer Agent.

WHY: A photographer's website is their primary sales channel. This module
manages the behind-the-scenes content that makes a listing compelling:
  - The story behind the shot (what the photographer experienced)
  - Location details (where, when, how to get there)
  - Camera gear and settings (enthusiasts love this)
  - Editing process notes (adds perceived value)
  - SEO tags for discoverability

The module abstracts the actual website platform (Shopify, Squarespace, Wix,
etc.) behind a simple interface. In mock_mode, all "uploads" are logged
and stored locally. When a real API key is configured, the methods would
call the platform's API.

DESIGN:
    The WebsiteManager stores supplemental information in SQLite so it can
    be curated and edited before publishing. When publish_listing() is called,
    the content is "pushed" to the website (or logged in mock mode).

NOTE: This module does NOT handle image file uploads — it manages the
metadata, stories, and pricing that surround the image on the website.
Image hosting is assumed to be handled by the website platform.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory

logger = logging.getLogger(__name__)


class WebsiteManager:
    """Manages website content: photo listings, supplemental info, collections.

    SQLite tables:
        - listings: photo_id + supplemental info + publish status
        - collections: themed galleries grouping multiple photos
        - collection_items: many-to-many between collections and photos
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path(config.website_db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_tables()

    def _init_tables(self) -> None:
        """Create database tables if they don't exist."""
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS listings (
                photo_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                category TEXT,
                location TEXT,
                price REAL,
                license_type TEXT,
                status TEXT DEFAULT 'draft',   -- draft | published | unpublished
                bts_story TEXT,                 -- behind-the-scenes story
                gear_used TEXT,                 -- camera/lens info
                editing_notes TEXT,             -- post-processing description
                location_tips TEXT,             -- how to get there, best time
                seo_tags TEXT,                  -- JSON array of keywords
                published_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS collections (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                theme TEXT,                    -- e.g., "Maui Sunsets", "Ocean Waves"
                created_at TEXT,
                published INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS collection_items (
                collection_id TEXT,
                photo_id TEXT,
                sort_order INTEGER DEFAULT 0,
                PRIMARY KEY (collection_id, photo_id),
                FOREIGN KEY (collection_id) REFERENCES collections(id)
            );
        """)
        self._conn.commit()

    # ──────────────────── Listing Management ────────────────────────

    def upload_photo_listing(
        self,
        photo: Photo,
        bts_story: str = "",
        gear_used: str = "",
        editing_notes: str = "",
        location_tips: str = "",
    ) -> dict:
        """Create or update a website listing for a photo with supplemental info.

        Returns a dict with the listing data including auto-generated SEO tags.
        """
        seo_tags = self.generate_seo_tags(
            photo.title, photo.tags, photo.location, photo.category
        )

        now = datetime.now().isoformat()

        self._conn.execute(
            """INSERT OR REPLACE INTO listings
               (photo_id, title, category, location, price, license_type, status,
                bts_story, gear_used, editing_notes, location_tips, seo_tags,
                published_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, COALESCE(
                   (SELECT status FROM listings WHERE photo_id = ?), 'draft'
               ), ?, ?, ?, ?, ?, 
               (SELECT published_at FROM listings WHERE photo_id = ?), ?)""",
            (photo.id, photo.title, photo.category.value, photo.location,
             photo.price, photo.license_type.value, photo.id,
             bts_story, gear_used, editing_notes, location_tips,
             json.dumps(seo_tags), photo.id, now)
        )
        self._conn.commit()

        logger.info("Listing uploaded for photo %s: %s", photo.id, photo.title)

        return {
            "photo_id": photo.id,
            "title": photo.title,
            "status": "draft",
            "seo_tags": seo_tags,
            "has_bts_story": bool(bts_story),
            "has_gear_info": bool(gear_used),
            "has_editing_notes": bool(editing_notes),
            "has_location_tips": bool(location_tips),
        }

    def update_listing(self, photo_id: str, **fields) -> dict:
        """Update specific fields on an existing listing.

        Accepts: title, bts_story, gear_used, editing_notes, location_tips,
        price, license_type, status, location.
        """
        allowed_fields = {
            "title", "category", "location", "price", "license_type", "status",
            "bts_story", "gear_used", "editing_notes", "location_tips",
        }

        updates = {k: v for k, v in fields.items() if k in allowed_fields}
        if not updates:
            return {"photo_id": photo_id, "updated": False, "message": "No valid fields"}

        # Handle seo_tags specially if tags/location provided
        if "location" in updates or "title" in updates:
            # Regenerate SEO tags
            row = self._conn.execute(
                "SELECT title, location, category FROM listings WHERE photo_id = ?",
                (photo_id,)
            ).fetchone()
            if row:
                seo = self.generate_seo_tags(
                    updates.get("title", row["title"]),
                    [],  # tags not stored in listings table; use empty
                    updates.get("location", row["location"]),
                    PhotoCategory.from_string(row["category"]) if row["category"] else PhotoCategory.OTHER,
                )
                updates["seo_tags"] = json.dumps(seo)

        updates["updated_at"] = datetime.now().isoformat()

        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [photo_id]

        self._conn.execute(
            f"UPDATE listings SET {set_clause} WHERE photo_id = ?",
            values
        )
        self._conn.commit()

        return {"photo_id": photo_id, "updated": True, "fields": list(updates.keys())}

    def add_supplemental_info(
        self,
        photo_id: str,
        bts_story: str | None = None,
        gear_used: str | None = None,
        editing_notes: str | None = None,
        location_tips: str | None = None,
    ) -> dict:
        """Add behind-the-scenes or supplemental info to an existing listing.

        NOTE: This is the key feature the photographer uses to enrich listings
        with the story and context that makes prints more valuable. Buyers
        connect with the experience, not just the image.
        """
        updates = {}
        if bts_story is not None:
            updates["bts_story"] = bts_story
        if gear_used is not None:
            updates["gear_used"] = gear_used
        if editing_notes is not None:
            updates["editing_notes"] = editing_notes
        if location_tips is not None:
            updates["location_tips"] = location_tips

        if not updates:
            return {"photo_id": photo_id, "added": False}

        return self.update_listing(photo_id, **updates)

    def publish_listing(self, photo_id: str) -> dict:
        """Publish a listing to the website (make it visible to customers)."""
        now = datetime.now().isoformat()

        if self.config.mock_mode:
            logger.info("[MOCK] Publishing listing for photo %s to website", photo_id)
        else:
            # Real implementation would call website API here
            logger.info("Publishing listing for photo %s via website API", photo_id)

        self._conn.execute(
            "UPDATE listings SET status = 'published', published_at = ?, updated_at = ? WHERE photo_id = ?",
            (now, now, photo_id)
        )
        self._conn.commit()

        return {"photo_id": photo_id, "status": "published", "published_at": now}

    def unpublish_listing(self, photo_id: str) -> dict:
        """Remove a listing from public view (keep data, just hide it)."""
        self._conn.execute(
            "UPDATE listings SET status = 'unpublished', updated_at = ? WHERE photo_id = ?",
            (datetime.now().isoformat(), photo_id)
        )
        self._conn.commit()

        return {"photo_id": photo_id, "status": "unpublished"}

    def get_listing(self, photo_id: str) -> dict | None:
        """Get full listing data including supplemental info."""
        row = self._conn.execute(
            "SELECT * FROM listings WHERE photo_id = ?", (photo_id,)
        ).fetchone()

        if row is None:
            return None

        result = dict(row)
        result["seo_tags"] = json.loads(result["seo_tags"]) if result["seo_tags"] else []
        return result

    def list_published(self, category: str | None = None) -> list[dict]:
        """List all published listings, optionally filtered by category."""
        if category:
            rows = self._conn.execute(
                "SELECT * FROM listings WHERE status = 'published' AND category = ? ORDER BY published_at DESC",
                (category,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM listings WHERE status = 'published' ORDER BY published_at DESC"
            ).fetchall()

        results = []
        for row in rows:
            d = dict(row)
            d["seo_tags"] = json.loads(d["seo_tags"]) if d["seo_tags"] else []
            results.append(d)
        return results

    # ──────────────────── SEO & Keywords ────────────────────────────

    def generate_seo_tags(
        self,
        title: str,
        tags: list[str],
        location: str,
        category: PhotoCategory | str,
    ) -> list[str]:
        """Generate SEO keyword tags for a listing.

        Combines: title words, explicit tags, location keywords, category
        keywords, and Maui-specific terms. Deduplicates and returns sorted.

        NOTE: Maui-specific SEO is important — "Maui photography" has less
        competition than "Hawaii photography" and converts better for
        print buyers who visited Maui.
        """
        keywords: set[str] = set()

        # From title (extract meaningful words, skip short ones)
        title_words = re.findall(r'\b[A-Za-z]{4,}\b', title.lower())
        keywords.update(title_words)

        # From explicit tags
        for tag in tags:
            keywords.add(tag.lower().strip())

        # From location
        if location:
            # Extract place names from location string
            loc_parts = re.split(r'[,\s]+', location.lower())
            keywords.update(p for p in loc_parts if len(p) > 2)
            # Always add "maui" if location mentions Maui
            if "maui" in location.lower():
                keywords.add("maui")
                keywords.add("hawaii")

        # From category — add category-specific SEO terms
        cat = category if isinstance(category, PhotoCategory) else PhotoCategory.from_string(str(category))
        category_keywords = {
            PhotoCategory.OCEAN: ["ocean", "wave", "sea", "water", "pacific"],
            PhotoCategory.SUNSET: ["sunset", "golden hour", "dusk", "twilight"],
            PhotoCategory.BEACH: ["beach", "sand", "shore", "coast"],
            PhotoCategory.LANDSCAPE: ["landscape", "nature", "scenic", "panorama"],
            PhotoCategory.WILDLIFE: ["wildlife", "nature", "animal"],
            PhotoCategory.PORTRAIT: ["portrait", "people"],
        }
        keywords.update(category_keywords.get(cat, []))

        # Always include core Maui photography terms
        keywords.add("maui photography")
        keywords.add("maui photographer")

        # Sort and return as list
        return sorted(keywords)

    # ──────────────────── Collections / Galleries ───────────────────

    def create_collection(
        self,
        collection_id: str,
        name: str,
        description: str = "",
        theme: str = "",
    ) -> dict:
        """Create a themed collection (gallery) to group photos.

        Example: "Maui Sunsets" collection grouping all sunset photos for
        a dedicated gallery page on the website.
        """
        now = datetime.now().isoformat()

        self._conn.execute(
            """INSERT OR REPLACE INTO collections
               (id, name, description, theme, created_at, published)
               VALUES (?, ?, ?, ?, ?, 0)""",
            (collection_id, name, description, theme, now)
        )
        self._conn.commit()

        logger.info("Collection created: %s (%s)", name, collection_id)
        return {
            "id": collection_id,
            "name": name,
            "description": description,
            "theme": theme,
            "created_at": now,
        }

    def add_to_collection(
        self,
        collection_id: str,
        photo_id: str,
        sort_order: int = 0,
    ) -> dict:
        """Add a photo to a collection."""
        self._conn.execute(
            "INSERT OR REPLACE INTO collection_items (collection_id, photo_id, sort_order) VALUES (?, ?, ?)",
            (collection_id, photo_id, sort_order)
        )
        self._conn.commit()

        return {"collection_id": collection_id, "photo_id": photo_id, "sort_order": sort_order}

    def list_collections(self) -> list[dict]:
        """List all collections with their photo counts."""
        rows = self._conn.execute(
            """SELECT c.*, COUNT(ci.photo_id) as photo_count
               FROM collections c
               LEFT JOIN collection_items ci ON c.id = ci.collection_id
               GROUP BY c.id
               ORDER BY c.created_at DESC"""
        ).fetchall()
        return [dict(row) for row in rows]

    def get_collection_photos(self, collection_id: str) -> list[dict]:
        """Get all photos in a collection, ordered by sort_order."""
        rows = self._conn.execute(
            """SELECT l.*, ci.sort_order
               FROM collection_items ci
               JOIN listings l ON ci.photo_id = l.photo_id
               WHERE ci.collection_id = ?
               ORDER BY ci.sort_order""",
            (collection_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()