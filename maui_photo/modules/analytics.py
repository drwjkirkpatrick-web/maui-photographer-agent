"""Analytics module for the Maui Photographer Agent.

WHY: You can't optimize what you don't measure. This module tracks page
views, visitor sessions, conversion funnels, and traffic sources so the
photographer knows which pages and posts drive sales.

FEATURES:
    - Page view tracking (per page, per session)
    - Visitor sessions with referrer tracking
    - Conversion funnel: visit → gallery view → store view → cart → checkout
    - Traffic source tracking (social, direct, search, referral)
    - Time-on-page estimates
    - Popular photos (most viewed)
    - Device breakdown (mobile, desktop, tablet)
    - Periodic analytics reports

NOTE: This is a lightweight, privacy-respecting analytics solution —
    no third-party scripts (Google Analytics, etc.). All data stays in
    the photographer's own SQLite database.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from maui_photo.core.config import Config

logger = logging.getLogger(__name__)


class AnalyticsTracker:
    """Lightweight, self-hosted analytics for the photographer's website.

    SQLite tables:
        - page_views: individual page view events
        - sessions: visitor session records
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/analytics.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

        if config.mock_mode:
            self._seed_mock_data()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS page_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                page_url TEXT NOT NULL,
                page_title TEXT,
                referrer TEXT,
                user_agent TEXT,
                device TEXT,             -- mobile, desktop, tablet
                timestamp TEXT NOT NULL,
                time_on_page INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                ip_hash TEXT,            -- hashed IP for privacy
                first_visit TEXT,
                last_activity TEXT,
                page_count INTEGER DEFAULT 1,
                source TEXT,             -- social, direct, search, referral
                source_detail TEXT,      -- instagram, google, etc.
                device TEXT,
                converted INTEGER DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_pv_page ON page_views(page_url);
            CREATE INDEX IF NOT EXISTS idx_pv_session ON page_views(session_id);
            CREATE INDEX IF NOT EXISTS idx_session_source ON sessions(source);
        """)
        self._conn.commit()

    def _seed_mock_data(self) -> None:
        """Pre-seed mock analytics data for testing."""
        now = datetime.now()
        pages = ["/", "/store", "/about", "/contact"]
        sources = [("social", "instagram"), ("social", "facebook"), ("search", "google"),
                   ("direct", ""), ("referral", "pinterest")]

        for i in range(50):
            ts = now - timedelta(hours=i * 2)
            page = pages[i % len(pages)]
            source, detail = sources[i % len(sources)]
            device = "mobile" if i % 3 == 0 else "desktop" if i % 3 == 1 else "tablet"
            session_id = f"mock_session_{i // 3}"

            self._conn.execute(
                """INSERT INTO page_views (session_id, page_url, referrer, device, timestamp, time_on_page)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (session_id, page, f"https://{detail}.com" if detail else "",
                 device, ts.isoformat(), 30 + i * 5)
            )

            self._conn.execute(
                """INSERT OR REPLACE INTO sessions
                   (session_id, first_visit, last_activity, page_count, source, source_detail, device, converted)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (session_id, ts.isoformat(), ts.isoformat(), (i % 3) + 1,
                 source, detail, device, 1 if i % 10 == 0 else 0)
            )

        self._conn.commit()

    # ──────────────────── Tracking ──────────────────────────────────

    def track_page_view(
        self,
        session_id: str,
        page_url: str,
        page_title: str = "",
        referrer: str = "",
        user_agent: str = "",
        time_on_page: int = 0,
    ) -> dict:
        """Record a page view event."""
        now = datetime.now().isoformat()
        device = self._detect_device(user_agent)
        source, detail = self._parse_referrer(referrer)

        self._conn.execute(
            """INSERT INTO page_views
               (session_id, page_url, page_title, referrer, user_agent, device, timestamp, time_on_page)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (session_id, page_url, page_title, referrer, user_agent, device, now, time_on_page)
        )

        # Update or create session
        existing = self._conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()

        if existing:
            self._conn.execute(
                """UPDATE sessions SET
                   last_activity = ?, page_count = page_count + 1
                   WHERE session_id = ?""",
                (now, session_id)
            )
        else:
            self._conn.execute(
                """INSERT INTO sessions
                   (session_id, first_visit, last_activity, page_count,
                    source, source_detail, device, converted)
                   VALUES (?, ?, ?, 1, ?, ?, ?, 0)""",
                (session_id, now, now, source, detail, device)
            )

        self._conn.commit()
        return {"tracked": True, "page": page_url, "device": device}

    def track_conversion(self, session_id: str) -> dict:
        """Mark a session as converted (completed a purchase)."""
        self._conn.execute(
            "UPDATE sessions SET converted = 1 WHERE session_id = ?",
            (session_id,)
        )
        self._conn.commit()
        return {"session_id": session_id, "converted": True}

    @staticmethod
    def _detect_device(user_agent: str) -> str:
        ua = user_agent.lower()
        if "ipad" in ua or "tablet" in ua:
            return "tablet"
        if "mobile" in ua or "iphone" in ua or "android" in ua:
            return "mobile"
        return "desktop"

    @staticmethod
    def _parse_referrer(referrer: str) -> tuple[str, str]:
        """Parse referrer URL to determine traffic source."""
        if not referrer:
            return "direct", ""
        domain = urlparse(referrer).netloc.lower()
        social_domains = {"instagram.com", "facebook.com", "pinterest.com", "twitter.com", "x.com", "tiktok.com"}
        search_domains = {"google.com", "bing.com", "yahoo.com", "duckduckgo.com"}

        for s in social_domains:
            if s in domain:
                return "social", s.split(".")[0]
        for s in search_domains:
            if s in domain:
                return "search", s.split(".")[0]
        return "referral", domain

    # ──────────────────── Reports ───────────────────────────────────

    def page_view_stats(self, days: int = 30) -> dict:
        """Get page view statistics for the last N days."""
        since = (datetime.now() - timedelta(days=days)).isoformat()
        rows = self._conn.execute(
            "SELECT page_url, COUNT(*) as views FROM page_views WHERE timestamp >= ? GROUP BY page_url ORDER BY views DESC",
            (since,)
        ).fetchall()

        total = self._conn.execute(
            "SELECT COUNT(*) as c FROM page_views WHERE timestamp >= ?", (since,)
        ).fetchone()

        return {
            "total_views": total["c"] if total else 0,
            "by_page": [{"page": r["page_url"], "views": r["views"]} for r in rows],
            "days": days,
        }

    def traffic_sources(self, days: int = 30) -> dict:
        """Get traffic source breakdown."""
        since = (datetime.now() - timedelta(days=days)).isoformat()
        rows = self._conn.execute(
            """SELECT source, source_detail, COUNT(*) as sessions, SUM(converted) as conversions
               FROM sessions WHERE first_visit >= ?
               GROUP BY source, source_detail
               ORDER BY sessions DESC""",
            (since,)
        ).fetchall()

        return {
            "sources": [dict(r) for r in rows],
            "days": days,
        }

    def conversion_funnel(self, days: int = 30) -> dict:
        """Get the conversion funnel: visit → gallery → store → cart → checkout."""
        since = (datetime.now() - timedelta(days=days)).isoformat()

        stages = {
            "visit": 0,
            "gallery_view": 0,
            "store_view": 0,
            "cart_action": 0,
            "checkout": 0,
        }

        # Count unique sessions at each stage
        stages["visit"] = self._conn.execute(
            "SELECT COUNT(DISTINCT session_id) as c FROM page_views WHERE timestamp >= ?", (since,)
        ).fetchone()["c"]

        stages["gallery_view"] = self._conn.execute(
            "SELECT COUNT(DISTINCT session_id) as c FROM page_views WHERE timestamp >= ? AND page_url = '/'",
            (since,)
        ).fetchone()["c"]

        stages["store_view"] = self._conn.execute(
            "SELECT COUNT(DISTINCT session_id) as c FROM page_views WHERE timestamp >= ? AND page_url = '/store'",
            (since,)
        ).fetchone()["c"]

        stages["checkout"] = self._conn.execute(
            "SELECT COUNT(*) as c FROM sessions WHERE converted = 1 AND first_visit >= ?", (since,)
        ).fetchone()["c"]

        stages["cart_action"] = stages["checkout"]  # simplified

        # Calculate conversion rates
        rates = {}
        prev = stages["visit"]
        for stage in ["gallery_view", "store_view", "cart_action", "checkout"]:
            rate = (stages[stage] / prev * 100) if prev > 0 else 0
            rates[stage] = round(rate, 1)
            prev = stages[stage]

        overall = (stages["checkout"] / stages["visit"] * 100) if stages["visit"] > 0 else 0

        return {
            "stages": stages,
            "conversion_rates": rates,
            "overall_conversion": round(overall, 2),
            "days": days,
        }

    def device_breakdown(self, days: int = 30) -> dict:
        """Get visitor device breakdown."""
        since = (datetime.now() - timedelta(days=days)).isoformat()
        rows = self._conn.execute(
            "SELECT device, COUNT(DISTINCT session_id) as sessions FROM page_views WHERE timestamp >= ? GROUP BY device",
            (since,)
        ).fetchall()
        return {r["device"]: r["sessions"] for r in rows}

    def popular_pages(self, limit: int = 10) -> list[dict]:
        """Get most viewed pages."""
        rows = self._conn.execute(
            "SELECT page_url, COUNT(*) as views FROM page_views GROUP BY page_url ORDER BY views DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def analytics_summary(self) -> dict:
        """Get a complete analytics summary for the dashboard."""
        return {
            "page_views": self.page_view_stats(30),
            "traffic_sources": self.traffic_sources(30),
            "conversion_funnel": self.conversion_funnel(30),
            "device_breakdown": self.device_breakdown(30),
            "popular_pages": self.popular_pages(10),
        }

    def close(self) -> None:
        self._conn.close()