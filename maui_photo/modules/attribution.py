"""Attribution tracking for the Maui Photographer Agent.

WHY: The core question every photographer asks: "Which posts actually lead to
sales?" This module answers that by linking social media posts to orders and
calculating return on investment (ROI) per post, per platform, and per photo
category.

ATTRIBUTION MODELS:
    1. Last-touch: 100% of revenue goes to the most recent post before purchase
    2. First-touch: 100% goes to the first post that introduced the customer
    3. Multi-touch: Revenue is distributed across all posts in the attribution
       window, weighted by recency (more recent posts get higher weight)

MATCHING METHODS:
    How do we know a post led to a sale?
    - Promo code: Order includes a promo_code that matches a post's promo code
    - UTM parameter: Click-through from a social post carried a UTM tag
    - Referral URL: Website analytics show the customer came from a social post
    - Timestamp proximity: Customer purchased within N days of engaging with a post

    In practice, promo codes are the most reliable for self-employed photographers.
    The photographer gives each social post a unique promo code (e.g., "SUNSET20")
    and the attribution tracker matches orders to posts automatically.

ATTRIBUTION WINDOW:
    How long after a post do we credit it for a sale? Default is 30 days. If
    a customer buys 45 days after seeing a post, that post doesn't get credit
    (under last-touch model). This is configurable.

NOTE: This module does NOT track clicks or website analytics itself — it
    consumes data from the SocialMediaManager (post engagement) and the
    OrderWorkflow (orders with promo codes). The matching logic lives here.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any

from maui_photo.core.config import Config
from maui_photo.core.types import (
    AttributionLink, EngagementMetrics, Order, OrderStatus,
    SocialPlatform, SocialPost,
)

logger = logging.getLogger(__name__)


class AttributionTracker:
    """Tracks which social posts lead to purchases and calculates ROI.

    SQLite tables:
        - attribution_links: post_id → order_id revenue mappings
        - engagement_history: time-series of post engagement for trend analysis
    """

    def __init__(self, config: Config):
        self.config = config
        self._attribution_window = config.attribution_window_days

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path(config.attribution_db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS attribution_links (
                id TEXT PRIMARY KEY,
                post_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                revenue REAL NOT NULL,
                platform TEXT,
                photo_id TEXT,
                timestamp TEXT,
                attribution_model TEXT DEFAULT 'last_touch',
                weight REAL DEFAULT 1.0
            );

            CREATE TABLE IF NOT EXISTS engagement_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id TEXT NOT NULL,
                platform TEXT,
                likes INTEGER,
                comments INTEGER,
                shares INTEGER,
                saves INTEGER,
                reach INTEGER,
                clicks INTEGER,
                conversions INTEGER,
                recorded_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_attr_post ON attribution_links(post_id);
            CREATE INDEX IF NOT EXISTS idx_attr_order ON attribution_links(order_id);
            CREATE INDEX IF NOT EXISTS idx_attr_platform ON attribution_links(platform);
            CREATE INDEX IF NOT EXISTS idx_eng_post ON engagement_history(post_id);
        """)
        self._conn.commit()

    # ──────────────────── Linking Orders to Posts ───────────────────

    def link_order_to_post(
        self,
        order: Order,
        posts: list[SocialPost],
        model: str = "last_touch",
    ) -> list[AttributionLink]:
        """Match an order to social posts and create attribution links.

        Matching priority:
            1. Promo code match (order.promo_code matches a post's promo code)
            2. Photo ID match (order contains a photo that was posted)
            3. Timestamp proximity (order within attribution window of a post)

        Args:
            order: The completed order
            posts: All social posts to match against
            model: Attribution model — 'last_touch', 'first_touch', or 'multi_touch'

        Returns:
            List of AttributionLink objects created (may be empty if no match)
        """
        matching_posts: list[SocialPost] = []

        # 1. Promo code match (highest confidence)
        if order.promo_code:
            for post in posts:
                # Check if the post's caption or hashtags contain the promo code
                promo_lower = order.promo_code.lower()
                if (promo_lower in post.caption.lower() or
                    any(promo_lower in h.lower() for h in post.hashtags)):
                    matching_posts.append(post)

        # 2. Photo ID match (medium confidence)
        if not matching_posts:
            order_photo_ids = {item.photo_id for item in order.items}
            for post in posts:
                if post.photo_id and post.photo_id in order_photo_ids:
                    matching_posts.append(post)

        # 3. Timestamp proximity (lowest confidence)
        if not matching_posts and order.created_at:
            window_start = order.created_at - timedelta(days=self._attribution_window)
            for post in posts:
                if post.posted_time and window_start <= post.posted_time <= order.created_at:
                    matching_posts.append(post)

        if not matching_posts:
            logger.debug("No matching posts found for order %s", order.id)
            return []

        # Apply attribution model
        links = self._create_attribution_links(order, matching_posts, model)
        return links

    def _create_attribution_links(
        self,
        order: Order,
        posts: list[SocialPost],
        model: str,
    ) -> list[AttributionLink]:
        """Create AttributionLink records using the specified model."""

        if model == "last_touch":
            # Most recent post gets 100% credit
            sorted_posts = sorted(posts, key=lambda p: p.posted_time or datetime.min, reverse=True)
            post = sorted_posts[0]
            link = AttributionLink(
                id=f"attr_{order.id}_{post.id}",
                post_id=post.id,
                order_id=order.id,
                revenue=order.total,
                platform=post.platform,
                photo_id=post.photo_id,
                timestamp=datetime.now(),
                attribution_model="last_touch",
                weight=1.0,
            )
            self._save_link(link)
            return [link]

        elif model == "first_touch":
            # Earliest post gets 100% credit
            sorted_posts = sorted(posts, key=lambda p: p.posted_time or datetime.max)
            post = sorted_posts[0]
            link = AttributionLink(
                id=f"attr_{order.id}_{post.id}",
                post_id=post.id,
                order_id=order.id,
                revenue=order.total,
                platform=post.platform,
                photo_id=post.photo_id,
                timestamp=datetime.now(),
                attribution_model="first_touch",
                weight=1.0,
            )
            self._save_link(link)
            return [link]

        elif model == "multi_touch":
            # Distribute revenue across all matching posts, weighted by recency
            # More recent posts get higher weight (exponential decay)
            now = datetime.now()
            weights = []
            for post in posts:
                if post.posted_time:
                    age_days = (now - post.posted_time).days
                    weight = max(1.0 / (1.0 + age_days * 0.1), 0.01)
                else:
                    weight = 0.1
                weights.append(weight)

            total_weight = sum(weights)
            links = []
            for post, weight in zip(posts, weights):
                revenue_share = order.total * (weight / total_weight)
                link = AttributionLink(
                    id=f"attr_{order.id}_{post.id}",
                    post_id=post.id,
                    order_id=order.id,
                    revenue=revenue_share,
                    platform=post.platform,
                    photo_id=post.photo_id,
                    timestamp=datetime.now(),
                    attribution_model="multi_touch",
                    weight=weight / total_weight,
                )
                self._save_link(link)
                links.append(link)
            return links

        else:
            logger.warning("Unknown attribution model: %s, defaulting to last_touch", model)
            return self._create_attribution_links(order, posts, "last_touch")

    def _save_link(self, link: AttributionLink) -> None:
        """Save an attribution link to the database."""
        self._conn.execute(
            """INSERT OR REPLACE INTO attribution_links
               (id, post_id, order_id, revenue, platform, photo_id, timestamp,
                attribution_model, weight)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (link.id, link.post_id, link.order_id, link.revenue,
             link.platform.value, link.photo_id,
             link.timestamp.isoformat() if link.timestamp else None,
             link.attribution_model, link.weight)
        )
        self._conn.commit()

    # ──────────────────── Revenue Attribution ───────────────────────

    def attribute_revenue(
        self,
        orders: list[Order],
        posts: list[SocialPost],
        model: str = "last_touch",
    ) -> dict[str, float]:
        """Attribute revenue from multiple orders to posts.

        Returns dict: {post_id: attributed_revenue}
        """
        revenue_by_post: dict[str, float] = defaultdict(float)

        for order in orders:
            if order.status in (OrderStatus.CANCELLED, OrderStatus.REFUNDED):
                continue
            links = self.link_order_to_post(order, posts, model)
            for link in links:
                revenue_by_post[link.post_id] += link.revenue

        return dict(revenue_by_post)

    # ──────────────────── ROI Calculations ──────────────────────────

    def post_roi(self, post_id: str, cost: float = 0.0) -> dict:
        """Calculate ROI for a specific post.

        Args:
            post_id: The social post ID
            cost: Cost to produce the post (photo shoot time, editing, ad spend)

        Returns: {post_id, revenue, cost, roi, profit}
        """
        rows = self._conn.execute(
            "SELECT revenue FROM attribution_links WHERE post_id = ?",
            (post_id,)
        ).fetchall()

        revenue = sum(row["revenue"] for row in rows)
        profit = revenue - cost
        roi = (profit / cost * 100) if cost > 0 else float('inf') if profit > 0 else 0.0

        return {
            "post_id": post_id,
            "revenue": revenue,
            "cost": cost,
            "profit": profit,
            "roi": roi,
        }

    def platform_roi(self) -> dict[str, dict]:
        """Calculate ROI by platform.

        Returns: {platform_name: {revenue, order_count, avg_order_value}}
        """
        rows = self._conn.execute(
            """SELECT platform, SUM(revenue) as total_revenue, COUNT(*) as order_count
               FROM attribution_links
               GROUP BY platform"""
        ).fetchall()

        result = {}
        for row in rows:
            platform = row["platform"] or "unknown"
            revenue = row["total_revenue"] or 0
            count = row["order_count"] or 0
            result[platform] = {
                "revenue": revenue,
                "order_count": count,
                "avg_order_value": revenue / count if count > 0 else 0,
            }
        return result

    def category_roi(self) -> dict[str, float]:
        """Calculate revenue by photo category.

        Joins attribution_links with photo metadata to group revenue by category.
        Used by the CurationEngine to learn which categories drive sales.

        Returns: {category_name: total_revenue}
        """
        rows = self._conn.execute(
            """SELECT a.photo_id, a.revenue, a.platform
               FROM attribution_links a"""
        ).fetchall()

        # NOTE: In a full implementation, we'd join with the photos table
        # to get the category. Since attribution_links stores photo_id,
        # we need an external lookup. For now, we store category in the
        # link's photo_id field if available, or return aggregated by photo_id.
        #
        # When the AttributionTracker is connected to an InventoryManager,
        # it can look up photo categories. For standalone use, we return
        # revenue by photo_id as a proxy.
        #
        # The CurationEngine calls this method, and when it has an
        # inventory reference, it maps photo_ids to categories.

        result: dict[str, float] = defaultdict(float)
        for row in rows:
            photo_id = row["photo_id"] or "unknown"
            result[photo_id] += row["revenue"]

        return dict(result)

    def category_roi_with_lookup(
        self,
        photo_category_lookup: dict[str, str],
    ) -> dict[str, float]:
        """Calculate revenue by photo category using an external lookup.

        Args:
            photo_category_lookup: dict mapping photo_id → category string

        Returns: {category_name: total_revenue}
        """
        rows = self._conn.execute(
            "SELECT photo_id, revenue FROM attribution_links"
        ).fetchall()

        result: dict[str, float] = defaultdict(float)
        for row in rows:
            photo_id = row["photo_id"] or "unknown"
            category = photo_category_lookup.get(photo_id, "unknown")
            result[category] += row["revenue"]

        return dict(result)

    def top_converting_posts(self, limit: int = 10) -> list[dict]:
        """Get the posts that generated the most revenue.

        Returns list of dicts sorted by revenue descending.
        """
        rows = self._conn.execute(
            """SELECT post_id, platform, SUM(revenue) as total_revenue,
                      COUNT(*) as order_count
               FROM attribution_links
               GROUP BY post_id
               ORDER BY total_revenue DESC
               LIMIT ?""",
            (limit,)
        ).fetchall()

        return [dict(row) for row in rows]

    def conversion_rate(self, post_id: str) -> float:
        """Calculate conversion rate for a post (conversions / total engagement).

        NOTE: This requires engagement data to be recorded. If no engagement
        history exists, returns 0.0.
        """
        # Get total engagement for this post
        eng_rows = self._conn.execute(
            """SELECT SUM(likes + comments + shares + saves) as total_engagement
               FROM engagement_history WHERE post_id = ?""",
            (post_id,)
        ).fetchone()

        # Get conversions (attributed orders)
        conv_rows = self._conn.execute(
            "SELECT COUNT(*) as conversions FROM attribution_links WHERE post_id = ?",
            (post_id,)
        ).fetchone()

        total_engagement = eng_rows["total_engagement"] or 0 if eng_rows else 0
        conversions = conv_rows["conversions"] or 0 if conv_rows else 0

        if total_engagement == 0:
            return 0.0

        return conversions / total_engagement

    # ──────────────────── Engagement History ────────────────────────

    def record_engagement(
        self,
        post_id: str,
        platform: SocialPlatform,
        metrics: EngagementMetrics,
    ) -> None:
        """Record a snapshot of engagement metrics for trend analysis.

        WHY: A single engagement pull tells you the current state. A time
        series tells you the TREND — is engagement growing or fading?
        The viral scheduler uses trend data to detect viral momentum.
        """
        self._conn.execute(
            """INSERT INTO engagement_history
               (post_id, platform, likes, comments, shares, saves, reach,
                clicks, conversions, recorded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (post_id, platform.value, metrics.likes, metrics.comments,
             metrics.shares, metrics.saves, metrics.reach, metrics.clicks,
             metrics.conversions, datetime.now().isoformat())
        )
        self._conn.commit()

    def get_engagement_trend(self, post_id: str, days: int = 7) -> list[dict]:
        """Get engagement history for a post over the last N days."""
        rows = self._conn.execute(
            """SELECT * FROM engagement_history
               WHERE post_id = ? AND recorded_at >= ?
               ORDER BY recorded_at ASC""",
            (post_id, (datetime.now() - timedelta(days=days)).isoformat())
        ).fetchall()
        return [dict(row) for row in rows]

    # ──────────────────── Reports ───────────────────────────────────

    def export_report(self) -> dict:
        """Export a full attribution report.

        Returns: {
            total_revenue_attributed, by_platform, top_posts,
            total_orders_attributed, avg_attribution_per_post
        }
        """
        # Total revenue
        total_row = self._conn.execute(
            "SELECT SUM(revenue) as total, COUNT(*) as count FROM attribution_links"
        ).fetchone()
        total_revenue = total_row["total"] or 0 if total_row else 0
        total_links = total_row["count"] or 0 if total_row else 0

        # By platform
        platform_data = self.platform_roi()

        # Top posts
        top_posts = self.top_converting_posts(limit=10)

        # Unique orders
        orders_row = self._conn.execute(
            "SELECT COUNT(DISTINCT order_id) as unique_orders FROM attribution_links"
        ).fetchone()
        unique_orders = orders_row["unique_orders"] or 0 if orders_row else 0

        # Unique posts
        posts_row = self._conn.execute(
            "SELECT COUNT(DISTINCT post_id) as unique_posts FROM attribution_links"
        ).fetchone()
        unique_posts = posts_row["unique_posts"] or 0 if posts_row else 0

        return {
            "total_revenue_attributed": total_revenue,
            "total_orders_attributed": unique_orders,
            "total_posts_attributed": unique_posts,
            "by_platform": platform_data,
            "top_posts": top_posts,
            "avg_revenue_per_post": total_revenue / unique_posts if unique_posts > 0 else 0,
        }

    def close(self) -> None:
        """Close the database connection."""
        self._conn.close()