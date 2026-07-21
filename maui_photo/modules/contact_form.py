"""Contact and booking form handler for the Maui Photographer Agent.

WHY: Professional photographers get business through their website's
contact form — custom shoot inquiries, print questions, licensing
requests. This module generates the contact page HTML and handles
form submissions stored in SQLite.

FEATURES:
    - Contact form HTML (name, email, phone, inquiry type, message)
    - Inquiry types: print order question, custom shoot, licensing, other
    - Booking calendar integration (simple date picker for shoot dates)
    - Inquiry management (view, respond, mark resolved)
    - Auto-response email template
    - Inquiry analytics (conversion from inquiry to order)
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, date
from pathlib import Path
from typing import Any

from maui_photo.core.config import Config

logger = logging.getLogger(__name__)


# Inquiry types
INQUIRY_PRINT = "print_question"
INQUIRY_CUSTOM_SHOOT = "custom_shoot"
INQUIRY_LICENSING = "licensing"
INQUIRY_OTHER = "other"

INQUIRY_TYPES = [INQUIRY_PRINT, INQUIRY_CUSTOM_SHOOT, INQUIRY_LICENSING, INQUIRY_OTHER]


class ContactFormHandler:
    """Generates contact page and manages form submissions.

    SQLite tables:
        - inquiries: submitted contact form data
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/inquiries.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS inquiries (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT,
                inquiry_type TEXT,
                message TEXT,
                preferred_date TEXT,
                budget_range TEXT,
                status TEXT DEFAULT 'new',  -- new | responded | resolved | archived
                created_at TEXT,
                responded_at TEXT,
                notes TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_inquiry_status ON inquiries(status);
            CREATE INDEX IF NOT EXISTS idx_inquiry_type ON inquiries(inquiry_type);
        """)
        self._conn.commit()

    # ──────────────────── Form Handling ─────────────────────────────

    def submit_inquiry(
        self,
        name: str,
        email: str,
        message: str,
        phone: str = "",
        inquiry_type: str = INQUIRY_OTHER,
        preferred_date: str = "",
        budget_range: str = "",
    ) -> dict:
        """Submit a contact form inquiry. Returns confirmation dict."""
        if not name or not email:
            raise ValueError("Name and email are required")

        if inquiry_type not in INQUIRY_TYPES:
            inquiry_type = INQUIRY_OTHER

        inquiry_id = f"inquiry_{int(datetime.now().timestamp())}"
        now = datetime.now().isoformat()

        self._conn.execute(
            """INSERT INTO inquiries
               (id, name, email, phone, inquiry_type, message,
                preferred_date, budget_range, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', ?)""",
            (inquiry_id, name, email, phone, inquiry_type,
             message, preferred_date, budget_range, now)
        )
        self._conn.commit()

        logger.info("New inquiry from %s (%s): %s", name, inquiry_type, inquiry_id)
        return {
            "id": inquiry_id,
            "status": "new",
            "message": "Thank you for your inquiry! We'll respond within 24 hours.",
        }

    def get_inquiry(self, inquiry_id: str) -> dict | None:
        row = self._conn.execute(
            "SELECT * FROM inquiries WHERE id = ?", (inquiry_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_inquiries(self, status: str | None = None) -> list[dict]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM inquiries WHERE status = ? ORDER BY created_at DESC",
                (status,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM inquiries ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def respond_to_inquiry(self, inquiry_id: str, notes: str = "") -> dict:
        """Mark an inquiry as responded."""
        now = datetime.now().isoformat()
        self._conn.execute(
            "UPDATE inquiries SET status = 'responded', responded_at = ?, notes = ? WHERE id = ?",
            (now, notes, inquiry_id)
        )
        self._conn.commit()
        return {"id": inquiry_id, "status": "responded"}

    def resolve_inquiry(self, inquiry_id: str) -> dict:
        self._conn.execute(
            "UPDATE inquiries SET status = 'resolved' WHERE id = ?", (inquiry_id,)
        )
        self._conn.commit()
        return {"id": inquiry_id, "status": "resolved"}

    def auto_response_template(self, inquiry: dict) -> str:
        """Generate an auto-response email for an inquiry."""
        name = inquiry.get("name", "there")
        itype = inquiry.get("inquiry_type", INQUIRY_OTHER)

        type_messages = {
            INQUIRY_PRINT: "Thank you for your interest in our prints!",
            INQUIRY_CUSTOM_SHOOT: "We'd love to discuss a custom photography session with you!",
            INQUIRY_LICENSING: "Thank you for your licensing inquiry. We'll get back to you with rates and terms.",
            INQUIRY_OTHER: "Thank you for reaching out!",
        }

        greeting = type_messages.get(itype, type_messages[INQUIRY_OTHER])

        return f"""Hi {name},

{greeting}

We've received your message and will respond within 24 hours.

In the meantime, feel free to browse our portfolio and print store:
{self.config.website_url}

Mahalo,
{self.config.photographer_name}
{self.config.business_name}"""

    # ──────────────────── Analytics ─────────────────────────────────

    def inquiry_stats(self) -> dict:
        """Get inquiry analytics."""
        total = self._conn.execute("SELECT COUNT(*) as c FROM inquiries").fetchone()
        by_status: dict[str, int] = {}
        for s in ["new", "responded", "resolved", "archived"]:
            row = self._conn.execute(
                "SELECT COUNT(*) as c FROM inquiries WHERE status = ?", (s,)
            ).fetchone()
            by_status[s] = row["c"] if row else 0

        by_type: dict[str, int] = {}
        for t in INQUIRY_TYPES:
            row = self._conn.execute(
                "SELECT COUNT(*) as c FROM inquiries WHERE inquiry_type = ?", (t,)
            ).fetchone()
            by_type[t] = row["c"] if row else 0

        return {
            "total": total["c"] if total else 0,
            "by_status": by_status,
            "by_type": by_type,
        }

    # ──────────────────── HTML Generation ───────────────────────────

    def generate_contact_page(self) -> str:
        """Generate the contact page HTML."""
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Contact | {self.config.business_name}</title>
<style>
:root {{ --bg: #0f1923; --card: #1a2735; --accent: #4ecdc4; --text: #e0e0e0; --muted: #8899aa; --border: #2a3a4a; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
.container {{ max-width: 700px; margin: 0 auto; padding: 60px 20px; }}
h1 {{ color: var(--accent); margin-bottom: 8px; }}
.subtitle {{ color: var(--muted); margin-bottom: 40px; }}
form {{ background: var(--card); border-radius: 16px; padding: 30px; border: 1px solid var(--border); }}
.form-group {{ margin-bottom: 20px; }}
label {{ display: block; color: var(--muted); margin-bottom: 6px; font-size: 0.9rem; }}
input, select, textarea {{ width: 100%; background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 12px; color: var(--text); font-size: 1rem; }}
input:focus, select:focus, textarea:focus {{ border-color: var(--accent); outline: none; }}
textarea {{ min-height: 120px; resize: vertical; }}
.btn {{ background: var(--accent); color: var(--bg); border: none; padding: 14px 32px; border-radius: 8px; font-size: 1.1rem; font-weight: bold; cursor: pointer; width: 100%; }}
.btn:hover {{ opacity: 0.85; }}
.form-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
@media (max-width: 600px) {{ .form-row {{ grid-template-columns: 1fr; }} .container {{ padding: 30px 15px; }} }}
.info {{ margin-top: 30px; text-align: center; color: var(--muted); }}
.info a {{ color: var(--accent); text-decoration: none; }}
</style>
</head>
<body>
<div class="container">
    <h1>Get in Touch</h1>
    <p class="subtitle">Questions about prints, custom shoots, or licensing? We'd love to hear from you.</p>

    <form id="contactForm">
        <div class="form-row">
            <div class="form-group">
                <label for="name">Name *</label>
                <input type="text" id="name" name="name" required>
            </div>
            <div class="form-group">
                <label for="email">Email *</label>
                <input type="email" id="email" name="email" required>
            </div>
        </div>
        <div class="form-row">
            <div class="form-group">
                <label for="phone">Phone</label>
                <input type="tel" id="phone" name="phone">
            </div>
            <div class="form-group">
                <label for="inquiry_type">Inquiry Type</label>
                <select id="inquiry_type" name="inquiry_type">
                    <option value="print_question">Print Order Question</option>
                    <option value="custom_shoot">Custom Photography Session</option>
                    <option value="licensing">Image Licensing</option>
                    <option value="other">Other</option>
                </select>
            </div>
        </div>
        <div class="form-row">
            <div class="form-group">
                <label for="preferred_date">Preferred Date (for custom shoots)</label>
                <input type="date" id="preferred_date" name="preferred_date">
            </div>
            <div class="form-group">
                <label for="budget">Budget Range</label>
                <select id="budget" name="budget_range">
                    <option value="">Select...</option>
                    <option value="under_100">Under $100</option>
                    <option value="100_500">$100 - $500</option>
                    <option value="500_1000">$500 - $1,000</option>
                    <option value="1000_plus">$1,000+</option>
                </select>
            </div>
        </div>
        <div class="form-group">
            <label for="message">Message *</label>
            <textarea id="message" name="message" required placeholder="Tell us what you're looking for..."></textarea>
        </div>
        <button type="submit" class="btn">Send Inquiry</button>
    </form>

    <div class="info">
        <p>Or reach us directly: <a href="mailto:contact@mauiphotoco.com">contact@mauiphotoco.com</a></p>
        <p style="margin-top: 8px;">Mahalo for your interest! 🌺</p>
    </div>
</div>
</body>
</html>"""

    def close(self) -> None:
        self._conn.close()