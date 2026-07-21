"""Testimonials and reviews module for the Maui Photographer Agent.

WHY: Social proof is the #1 driver of print sales. Visitors who see
authentic reviews from other buyers are 3x more likely to purchase.
This module collects, manages, and displays customer testimonials.

FEATURES:
    - Collect reviews from customers (post-purchase email follow-up)
    - Star ratings (1-5) with optional text
    - Photo-specific reviews (review a specific print purchased)
    - Service reviews (review the overall experience)
    - Moderation: approve/reject before display
    - Display widget: auto-rotating testimonials on the website
    - Aggregate rating calculation
    - Review export for marketing materials

NOTE: Reviews are stored in SQLite. In mock_mode, pre-seeded sample
    reviews are available for testing the display widget.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from maui_photo.core.config import Config

logger = logging.getLogger(__name__)


# ──────────────────── Sample Reviews for Mock Mode ────────────────────

SAMPLE_REVIEWS = [
    {"customer_name": "Sarah K.", "rating": 5, "title": "Stunning sunset print",
     "body": "The Kapalua sunset print is even more beautiful in person. The colors are incredible and the quality is museum-grade. It hangs in our living room and we get compliments every time someone visits.",
     "photo_id": None, "purchase_verified": True},
    {"customer_name": "Mike R.", "rating": 5, "title": "Perfect Maui memory",
     "body": "We bought the ocean wave print after our honeymoon in Maui. Every time I look at it I'm transported back to the beach. Worth every penny.",
     "photo_id": None, "purchase_verified": True},
    {"customer_name": "Jen L.", "rating": 4, "title": "Great quality, fast shipping",
     "body": "The print quality is excellent and shipping was faster than expected. The packaging was very professional. Would definitely buy again.",
     "photo_id": None, "purchase_verified": True},
    {"customer_name": "Tom H.", "rating": 5, "title": "Better than the photos online",
     "body": "I was nervous buying art online but the print exceeded my expectations. The detail and color accuracy are perfect. The behind-the-scenes story that came with it made it even more special.",
     "photo_id": None, "purchase_verified": True},
    {"customer_name": "Aloha Annie", "rating": 5, "title": "Local favorite",
     "body": "As a Maui resident, I'm picky about island photography. This is the real deal — captures the true spirit of Maui. I now own three prints and want more.",
     "photo_id": None, "purchase_verified": True},
]


class TestimonialsManager:
    """Collect, moderate, and display customer testimonials.

    SQLite tables:
        - reviews: customer reviews with ratings
        - review_photos: photos attached to reviews (optional)
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/testimonials.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

        if config.mock_mode:
            self._seed_sample_reviews()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS reviews (
                id TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                customer_email TEXT,
                rating INTEGER NOT NULL CHECK(rating >= 1 AND rating <= 5),
                title TEXT,
                body TEXT,
                photo_id TEXT,
                purchase_verified INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',  -- pending | approved | rejected
                created_at TEXT,
                approved_at TEXT,
                helpful_count INTEGER DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_review_status ON reviews(status);
            CREATE INDEX IF NOT EXISTS idx_review_rating ON reviews(rating);
        """)
        self._conn.commit()

    def _seed_sample_reviews(self) -> None:
        """Pre-seed sample reviews in mock mode for display testing."""
        now = datetime.now().isoformat()
        for i, review in enumerate(SAMPLE_REVIEWS):
            rid = f"review_sample_{i}"
            self._conn.execute(
                """INSERT OR IGNORE INTO reviews
                   (id, customer_name, customer_email, rating, title, body,
                    photo_id, purchase_verified, status, created_at, approved_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'approved', ?, ?)""",
                (rid, review["customer_name"], "", review["rating"],
                 review["title"], review["body"], review["photo_id"],
                 int(review["purchase_verified"]), now, now)
            )
        self._conn.commit()

    # ──────────────────── Review Collection ─────────────────────────

    def add_review(
        self,
        review_id: str,
        customer_name: str,
        rating: int,
        title: str = "",
        body: str = "",
        customer_email: str = "",
        photo_id: str = "",
        purchase_verified: bool = False,
    ) -> dict:
        """Submit a new review. Starts in 'pending' status."""
        if rating < 1 or rating > 5:
            raise ValueError("Rating must be 1-5")

        now = datetime.now().isoformat()
        self._conn.execute(
            """INSERT OR REPLACE INTO reviews
               (id, customer_name, customer_email, rating, title, body,
                photo_id, purchase_verified, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (review_id, customer_name, customer_email, rating,
             title, body, photo_id, int(purchase_verified), now)
        )
        self._conn.commit()

        return {"id": review_id, "status": "pending", "rating": rating}

    def approve_review(self, review_id: str) -> dict:
        """Approve a review for public display."""
        now = datetime.now().isoformat()
        self._conn.execute(
            "UPDATE reviews SET status = 'approved', approved_at = ? WHERE id = ?",
            (now, review_id)
        )
        self._conn.commit()
        return {"id": review_id, "status": "approved"}

    def reject_review(self, review_id: str) -> dict:
        """Reject a review (won't be displayed)."""
        self._conn.execute(
            "UPDATE reviews SET status = 'rejected' WHERE id = ?", (review_id,)
        )
        self._conn.commit()
        return {"id": review_id, "status": "rejected"}

    # ──────────────────── Review Display ────────────────────────────

    def get_approved_reviews(self, limit: int = 20, min_rating: int = 1) -> list[dict]:
        """Get approved reviews for display, highest rating first."""
        rows = self._conn.execute(
            """SELECT * FROM reviews
               WHERE status = 'approved' AND rating >= ?
               ORDER BY rating DESC, helpful_count DESC, created_at DESC
               LIMIT ?""",
            (min_rating, limit)
        ).fetchall()
        return [dict(row) for row in rows]

    def get_pending_reviews(self) -> list[dict]:
        """Get reviews awaiting moderation."""
        rows = self._conn.execute(
            "SELECT * FROM reviews WHERE status = 'pending' ORDER BY created_at DESC"
        ).fetchall()
        return [dict(row) for row in rows]

    def get_reviews_for_photo(self, photo_id: str) -> list[dict]:
        """Get approved reviews for a specific photo."""
        rows = self._conn.execute(
            """SELECT * FROM reviews
               WHERE status = 'approved' AND photo_id = ?
               ORDER BY rating DESC, created_at DESC""",
            (photo_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    # ──────────────────── Aggregate Stats ───────────────────────────

    def aggregate_rating(self) -> dict:
        """Calculate aggregate rating stats."""
        row = self._conn.execute(
            """SELECT
               COUNT(*) as total,
               AVG(rating) as avg_rating,
               SUM(CASE WHEN rating = 5 THEN 1 ELSE 0 END) as five_star,
               SUM(CASE WHEN rating = 4 THEN 1 ELSE 0 END) as four_star,
               SUM(CASE WHEN rating = 3 THEN 1 ELSE 0 END) as three_star,
               SUM(CASE WHEN rating = 2 THEN 1 ELSE 0 END) as two_star,
               SUM(CASE WHEN rating = 1 THEN 1 ELSE 0 END) as one_star
               FROM reviews WHERE status = 'approved'"""
        ).fetchone()

        if not row or row["total"] == 0:
            return {"total": 0, "avg_rating": 0, "distribution": {}}

        return {
            "total": row["total"],
            "avg_rating": round(row["avg_rating"], 1),
            "distribution": {
                "5": row["five_star"],
                "4": row["four_star"],
                "3": row["three_star"],
                "2": row["two_star"],
                "1": row["one_star"],
            },
        }

    # ──────────────────── Display Widget ────────────────────────────

    def generate_testimonials_widget(self, limit: int = 6) -> str:
        """Generate an HTML widget displaying rotating testimonials.

        Features:
        - Auto-rotating carousel
        - Star rating display
        - Customer name and verified purchase badge
        - Dark theme matching the portfolio
        """
        reviews = self.get_approved_reviews(limit=limit)
        if not reviews:
            return '<div class="testimonials"><p>No reviews yet.</p></div>'

        cards = []
        for r in reviews:
            stars = "★" * r["rating"] + "☆" * (5 - r["rating"])
            verified = '<span class="verified">✓ Verified Purchase</span>' if r["purchase_verified"] else ''
            cards.append(f"""
            <div class="testimonial-card">
                <div class="stars">{stars}</div>
                <h4>{r['title']}</h4>
                <p>"{r['body']}"</p>
                <p class="reviewer">— {r['customer_name']} {verified}</p>
            </div>""")

        return f"""
        <div class="testimonials-section">
            <h2>What Customers Say</h2>
            <div class="testimonials-grid">
                {''.join(cards)}
            </div>
            <style>
            .testimonials-section {{ padding: 40px 20px; background: #0f1923; }}
            .testimonials-section h2 {{ color: #4ecdc4; text-align: center; margin-bottom: 30px; }}
            .testimonials-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 20px; max-width: 1200px; margin: 0 auto; }}
            .testimonial-card {{ background: #1a2735; border-radius: 12px; padding: 24px; border: 1px solid #2a3a4a; }}
            .testimonial-card .stars {{ color: #ffd700; font-size: 1.2rem; margin-bottom: 8px; }}
            .testimonial-card h4 {{ color: #e0e0e0; margin: 8px 0; }}
            .testimonial-card p {{ color: #b0c0d0; line-height: 1.6; font-size: 0.9rem; }}
            .testimonial-card .reviewer {{ color: #8899aa; margin-top: 12px; font-size: 0.85rem; }}
            .testimonial-card .verified {{ color: #4ecdc4; font-size: 0.75rem; }}
            </style>
        </div>"""

    def mark_helpful(self, review_id: str) -> dict:
        """Increment the helpful count for a review."""
        self._conn.execute(
            "UPDATE reviews SET helpful_count = helpful_count + 1 WHERE id = ?",
            (review_id,)
        )
        self._conn.commit()
        return {"id": review_id, "helpful": True}

    def close(self) -> None:
        self._conn.close()