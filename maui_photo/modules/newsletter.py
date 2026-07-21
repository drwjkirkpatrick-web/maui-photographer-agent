"""Newsletter and email capture module for the Maui Photographer Agent.

WHY: An email list is the most reliable marketing channel for a
photographer. Social platforms change their algorithms; email goes
straight to the buyer's inbox. This module captures emails on the
website and sends collection announcements.

FEATURES:
    - Email capture widget HTML (inline form for the website)
    - Subscriber management (add, unsubscribe, list)
    - Collection announcement emails (new photos, limited editions)
    - Segmentation: buyers vs browsers, by interest category
    - Double opt-in support (configurable)
    - Unsubscribe handling
    - Export to CSV for external email tools

NOTE: This module does NOT send real emails — it generates email
    content and tracks sends. Actual email delivery requires an SMTP
    provider (SendGrid, Mailgun, etc.) configured separately.
"""

from __future__ import annotations

import csv
import json
import logging
import sqlite3
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory

logger = logging.getLogger(__name__)


class NewsletterManager:
    """Email capture, subscriber management, and announcement generation.

    SQLite tables:
        - subscribers: email list
        - announcements: sent newsletters
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/newsletter.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

        if config.mock_mode:
            self._seed_mock_subscribers()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS subscribers (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                name TEXT,
                source TEXT,              -- website, social, checkout, manual
                interests TEXT,           -- JSON list of categories
                is_buyer INTEGER DEFAULT 0,
                confirmed INTEGER DEFAULT 1,  -- double opt-in
                subscribed_at TEXT,
                unsubscribed_at TEXT,
                status TEXT DEFAULT 'active'  -- active | unsubscribed
            );

            CREATE TABLE IF NOT EXISTS announcements (
                id TEXT PRIMARY KEY,
                subject TEXT,
                body TEXT,
                recipient_count INTEGER,
                sent_at TEXT,
                announcement_type TEXT    -- new_collection, limited_edition, promotion
            );

            CREATE INDEX IF NOT EXISTS idx_sub_email ON subscribers(email);
            CREATE INDEX IF NOT EXISTS idx_sub_status ON subscribers(status);
        """)
        self._conn.commit()

    def _seed_mock_subscribers(self) -> None:
        """Pre-seed mock subscribers for testing."""
        mock_subs = [
            ("alice@example.com", "Alice", "website", ["ocean", "sunset"], True),
            ("bob@example.com", "Bob", "social", ["beach"], False),
            ("carol@example.com", "Carol", "checkout", ["sunset", "landscape"], True),
            ("dave@example.com", "Dave", "website", ["ocean"], False),
            ("eve@example.com", "Eve", "social", ["wildlife"], False),
        ]
        now = datetime.now().isoformat()
        for email, name, source, interests, is_buyer in mock_subs:
            sid = f"sub_{email.split('@')[0]}"
            self._conn.execute(
                """INSERT OR IGNORE INTO subscribers
                   (id, email, name, source, interests, is_buyer, confirmed, subscribed_at, status)
                   VALUES (?, ?, ?, ?, ?, ?, 1, ?, 'active')""",
                (sid, email, name, source, json.dumps(interests),
                 int(is_buyer), now)
            )
        self._conn.commit()

    # ──────────────────── Subscriber Management ─────────────────────

    def add_subscriber(
        self,
        email: str,
        name: str = "",
        source: str = "website",
        interests: list[str] | None = None,
        is_buyer: bool = False,
    ) -> dict:
        """Add a new subscriber. Returns confirmation."""
        sub_id = f"sub_{email.replace('@', '_at_').replace('.', '_')}"
        now = datetime.now().isoformat()

        self._conn.execute(
            """INSERT OR IGNORE INTO subscribers
               (id, email, name, source, interests, is_buyer, confirmed, subscribed_at, status)
               VALUES (?, ?, ?, ?, ?, ?, 1, ?, 'active')""",
            (sub_id, email, name, source, json.dumps(interests or []),
             int(is_buyer), now)
        )
        self._conn.commit()

        return {"id": sub_id, "email": email, "status": "subscribed"}

    def unsubscribe(self, email: str) -> dict:
        """Unsubscribe an email address."""
        now = datetime.now().isoformat()
        self._conn.execute(
            "UPDATE subscribers SET status = 'unsubscribed', unsubscribed_at = ? WHERE email = ?",
            (now, email)
        )
        self._conn.commit()
        return {"email": email, "status": "unsubscribed"}

    def list_subscribers(self, status: str = "active", buyers_only: bool = False) -> list[dict]:
        """List subscribers, optionally filtered."""
        query = "SELECT * FROM subscribers WHERE status = ?"
        params: list = [status]

        if buyers_only:
            query += " AND is_buyer = 1"

        query += " ORDER BY subscribed_at DESC"
        rows = self._conn.execute(query, params).fetchall()

        results = []
        for row in rows:
            d = dict(row)
            d["interests"] = json.loads(d["interests"]) if d["interests"] else []
            results.append(d)
        return results

    def subscriber_count(self) -> dict:
        """Get subscriber count stats."""
        total = self._conn.execute(
            "SELECT COUNT(*) as c FROM subscribers WHERE status = 'active'"
        ).fetchone()
        buyers = self._conn.execute(
            "SELECT COUNT(*) as c FROM subscribers WHERE status = 'active' AND is_buyer = 1"
        ).fetchone()
        return {
            "total": total["c"] if total else 0,
            "buyers": buyers["c"] if buyers else 0,
            "browsers": (total["c"] if total else 0) - (buyers["c"] if buyers else 0),
        }

    # ──────────────────── Announcement Generation ───────────────────

    def generate_collection_announcement(
        self,
        photos: list[Photo],
        collection_name: str = "New Collection",
    ) -> dict:
        """Generate a new collection announcement email.

        Returns {subject, body, recipient_count}.
        Does NOT send the email — just generates the content.
        """
        # Build email body
        photo_lines = []
        for photo in photos[:5]:  # Top 5 photos
            photo_lines.append(
                f"  • {photo.title} ({photo.category.value}) — ${photo.price}"
            )

        subject = f"🌅 New from {self.config.business_name}: {collection_name}"

        body = f"""Aloha!

We just added {len(photos)} new photos to our {collection_name} collection.

Here are some highlights:
{chr(10).join(photo_lines)}

View the full collection: {self.config.website_url}/store

Each print is produced on museum-grade archival paper, signed and numbered.
Behind every photo is a story — the hike, the light, the moment.

Mahalo for following our work,
{self.config.photographer_name}
{self.config.business_name}

---
You're receiving this because you subscribed at {self.config.website_url}
To unsubscribe, reply with 'unsubscribe'."""

        # Determine recipients (all active subscribers)
        count = self.subscriber_count()["total"]

        return {
            "subject": subject,
            "body": body,
            "recipient_count": count,
            "photo_count": len(photos),
        }

    def generate_limited_edition_announcement(
        self,
        photo: Photo,
        edition_size: int = 25,
    ) -> dict:
        """Generate a limited edition announcement."""
        subject = f"⭐ Limited Edition: {photo.title} — Only {edition_size} prints"

        body = f"""Aloha,

We're releasing a limited edition of "{photo.title}" — only {edition_size} prints will ever be made.

{photo.title}
Location: {photo.location or 'Maui'}
Category: {photo.category.value}
Price: ${photo.price}

Each print in this edition is:
  • Signed and numbered (1 of {edition_size})
  • Printed on museum-grade archival paper
  • Accompanied by a certificate of authenticity
  • Includes the behind-the-scenes story

Once they're gone, they're gone. No reprints.

Buy now: {self.config.website_url}/store

Mahalo,
{self.config.photographer_name}

---
Reply 'unsubscribe' to stop receiving emails."""

        count = self.subscriber_count()["total"]
        return {
            "subject": subject,
            "body": body,
            "recipient_count": count,
            "edition_size": edition_size,
        }

    def record_announcement(self, announcement_id: str, subject: str, body: str,
                            recipient_count: int, ann_type: str = "new_collection") -> None:
        """Record that an announcement was sent."""
        self._conn.execute(
            """INSERT OR REPLACE INTO announcements
               (id, subject, body, recipient_count, sent_at, announcement_type)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (announcement_id, subject, body, recipient_count,
             datetime.now().isoformat(), ann_type)
        )
        self._conn.commit()

    # ──────────────────── HTML Widget ───────────────────────────────

    def generate_signup_widget(self) -> str:
        """Generate an email signup widget for the website."""
        return f"""
        <div class="newsletter-signup">
            <h3>Stay Connected</h3>
            <p>Get notified when we add new photos and limited editions.</p>
            <form id="newsletterForm" onsubmit="return subscribeNewsletter()">
                <input type="email" id="newsletterEmail" placeholder="Your email" required>
                <button type="submit">Subscribe</button>
            </form>
            <p class="newsletter-note">No spam. Just beautiful photos. Unsubscribe anytime.</p>
            <style>
            .newsletter-signup {{ background: #1a2735; border-radius: 16px; padding: 30px; text-align: center; border: 1px solid #2a3a4a; max-width: 500px; margin: 40px auto; }}
            .newsletter-signup h3 {{ color: #4ecdc4; margin-bottom: 8px; }}
            .newsletter-signup p {{ color: #8899aa; margin-bottom: 16px; font-size: 0.9rem; }}
            .newsletter-signup form {{ display: flex; gap: 8px; }}
            .newsletter-signup input {{ flex: 1; background: #0f1923; border: 1px solid #2a3a4a; border-radius: 8px; padding: 12px; color: #e0e0e0; }}
            .newsletter-signup button {{ background: #4ecdc4; color: #0f1923; border: none; padding: 12px 20px; border-radius: 8px; font-weight: bold; cursor: pointer; }}
            .newsletter-note {{ margin-top: 12px; font-size: 0.8rem; }}
            </style>
        </div>"""

    # ──────────────────── Export ────────────────────────────────────

    def export_subscribers_csv(self, output_path: str) -> dict:
        """Export subscriber list to CSV for external email tools."""
        subs = self.list_subscribers()

        if self.config.mock_mode:
            return {"success": True, "path": output_path, "count": len(subs), "mock": True}

        try:
            with open(output_path, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["Email", "Name", "Source", "Is Buyer", "Interests", "Subscribed At"])
                for s in subs:
                    writer.writerow([
                        s["email"], s.get("name", ""), s.get("source", ""),
                        "Yes" if s.get("is_buyer") else "No",
                        "; ".join(s.get("interests", [])),
                        s.get("subscribed_at", ""),
                    ])
            return {"success": True, "path": output_path, "count": len(subs)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def close(self) -> None:
        self._conn.close()