"""Main orchestrator for the Maui Photographer Agent.

WHY: This module wires all the individual modules together into a cohesive
agent. It loads config once, initializes all modules with shared connections,
and provides high-level workflows like `run_daily_workflow()` that coordinate
across modules.

DESIGN:
    MauiPhotoAgent is the main class. It:
    1. Loads Config from YAML
    2. Initializes all modules (inventory, orders, website, curation, social,
       attribution, viral scheduler, dashboard)
    3. Wires cross-module dependencies (attribution → curation, scheduler →
       curation + social + attribution, etc.)
    4. Provides high-level methods that span multiple modules

DAILY WORKFLOW:
    The `run_daily_workflow()` method is the core automated loop:
    1. Pull latest engagement from all social platforms
    2. Update attribution (link new orders to posts)
    3. Feed engagement data to viral scheduler for learning
    4. Generate next content calendar
    5. Update the dashboard with fresh data

    This can be run manually via CLI (`maui_photo daily`) or scheduled via
    a cron job.
"""

from __future__ import annotations

import logging
from datetime import datetime, date, timedelta
from typing import Any

from maui_photo.core.config import Config
from maui_photo.core.types import (
    Order, OrderStatus, Photo, SocialPlatform, SocialPost,
    EngagementMetrics,
)

# Module imports
from maui_photo.modules.inventory import InventoryManager
from maui_photo.modules.order_workflow import OrderWorkflow
from maui_photo.modules.website_manager import WebsiteManager
from maui_photo.modules.curation import CurationEngine
from maui_photo.modules.social_media import SocialMediaManager
from maui_photo.modules.attribution import AttributionTracker
from maui_photo.modules.viral_scheduler import ViralScheduler
from maui_photo.modules.dashboard import DashboardServer

logger = logging.getLogger(__name__)


class MauiPhotoAgent:
    """Orchestrates all modules of the Maui Photographer Agent.

    This is the main entry point. Load it once, then call high-level methods
    or access individual modules via the `.inventory`, `.orders`, etc. attributes.
    """

    def __init__(self, config: Config | None = None):
        # Load config if not provided
        self.config = config or Config.from_yaml()

        # ── Initialize all modules ──
        self.inventory = InventoryManager(self.config)
        self.orders = OrderWorkflow(self.config)
        self.website = WebsiteManager(self.config)
        self.curation = CurationEngine(self.config)
        self.social = SocialMediaManager(self.config)
        self.attribution = AttributionTracker(self.config)
        self.scheduler = ViralScheduler(self.config)
        self.dashboard = DashboardServer(self.config)

        # ── Wire cross-module dependencies ──
        # Curation learns from attribution data
        self.curation.set_attribution_tracker(self.attribution)
        self.curation.set_inventory_manager(self.inventory)

        # Scheduler uses curation for scoring + social for adapters + attribution for trends
        self.scheduler.set_curation_engine(self.curation)
        self.scheduler.set_social_manager(self.social)
        self.scheduler.set_attribution_tracker(self.attribution)

        # Dashboard displays data from all modules
        self.dashboard.set_inventory(self.inventory)
        self.dashboard.set_orders(self.orders)
        self.dashboard.set_social(self.social)
        self.dashboard.set_attribution(self.attribution)
        self.dashboard.set_scheduler(self.scheduler)
        self.dashboard.set_curation(self.curation)
        self.dashboard.set_website(self.website)

        logger.info("MauiPhotoAgent initialized (mock_mode=%s)", self.config.mock_mode)

    # ──────────────────── High-Level Workflows ──────────────────────

    def run_daily_workflow(self, photos: list[Photo] | None = None) -> dict:
        """Run the daily automated workflow.

        Steps:
        1. Pull latest engagement from all social platforms
        2. Update attribution (link recent orders to posts)
        3. Feed engagement data to viral scheduler for learning
        4. Generate next 7-day content calendar
        5. Return a summary report

        Args:
            photos: Pool of photos to use for the content calendar.
                    If None, pulls from inventory.

        Returns:
            Dict with workflow results and summary.
        """
        results: dict[str, Any] = {
            "timestamp": datetime.now().isoformat(),
            "engagement_pulled": 0,
            "orders_attributed": 0,
            "slots_learned": 0,
            "calendar_entries": 0,
            "summary": "",
        }

        # Step 1: Pull engagement
        posts: list = []
        try:
            engagement = self.social.pull_all_engagement(days=7)
            results["engagement_pulled"] = len(engagement)
            logger.info("Pulled engagement for %d posts", len(engagement))

            # Step 3: Feed engagement to scheduler for learning
            posts = self.social.list_posts(limit=100)
            for post in posts:
                if post.is_posted and post.posted_time:
                    eng = engagement.get(post.id)
                    if eng:
                        self.scheduler.learn_from_post(post.platform, post.posted_time, eng)
                        results["slots_learned"] += 1
        except Exception as e:
            logger.warning("Engagement pull failed: %s", e)

        # Step 2: Attribute recent orders
        try:
            recent_orders = self.orders.list_orders()
            new_orders = [o for o in recent_orders if o.status == OrderStatus.PAID]
            if new_orders and posts:
                for order in new_orders:
                    self.attribution.link_order_to_post(order, posts)
                    results["orders_attributed"] += 1
        except Exception as e:
            logger.warning("Attribution update failed: %s", e)

        # Step 4: Generate content calendar
        try:
            if photos is None:
                photos = self.inventory.list_photos()
            if photos:
                calendar = self.scheduler.auto_schedule(photos, days=7)
                results["calendar_entries"] = len(calendar)
        except Exception as e:
            logger.warning("Calendar generation failed: %s", e)

        # Build summary
        results["summary"] = (
            f"Daily workflow complete: {results['engagement_pulled']} posts tracked, "
            f"{results['orders_attributed']} orders attributed, "
            f"{results['slots_learned']} time slots updated, "
            f"{results['calendar_entries']} calendar entries generated."
        )

        logger.info(results["summary"])
        return results

    def add_photo_and_market(
        self,
        photo: Photo,
        bts_story: str = "",
        gear_used: str = "",
        cross_post: bool = True,
    ) -> dict:
        """Add a photo to inventory, list it on website, and post to social.

        This is the photographer's one-command workflow for a new photo:
        1. Add to inventory
        2. Create website listing with supplemental info
        3. Cross-post to all enabled social platforms
        4. Return a summary of what was done
        """
        results: dict[str, Any] = {"photo_id": photo.id, "steps": []}

        # Step 1: Add to inventory
        self.inventory.add_photo(photo)
        results["steps"].append({"step": "inventory", "status": "added"})

        # Step 2: Website listing
        listing = self.website.upload_photo_listing(
            photo, bts_story=bts_story, gear_used=gear_used,
        )
        results["steps"].append({"step": "website", "status": "listed", "seo_tags": listing["seo_tags"]})

        # Step 3: Cross-post to social
        if cross_post:
            caption = self.curation.suggest_caption(photo)
            hashtags = self.curation.suggest_hashtags(photo)
            posts = self.social.cross_post(photo, caption, hashtags)
            results["steps"].append({
                "step": "social",
                "status": "posted",
                "platforms": [p.platform.value for p in posts],
                "post_count": len(posts),
            })
        else:
            results["steps"].append({"step": "social", "status": "skipped"})

        return results

    def revenue_report(self, days: int = 30) -> dict:
        """Generate a comprehensive revenue report.

        Combines order revenue with attribution data to show:
        - Total revenue
        - Revenue by platform
        - Top converting posts
        - Best performing categories
        """
        today = date.today()
        start = today - timedelta(days=days)

        # Order revenue
        order_report = self.orders.revenue_report(start_date=start, end_date=today)

        # Attribution data
        attr_report = self.attribution.export_report()

        return {
            "period": f"{start.isoformat()} to {today.isoformat()}",
            "order_revenue": order_report.get("total_revenue", 0.0),
            "attributed_revenue": attr_report["total_revenue_attributed"],
            "by_platform": attr_report["by_platform"],
            "top_posts": attr_report["top_posts"][:5],
            "order_count": order_report.get("order_count", 0),
            "avg_order_value": order_report.get("avg_order_value", 0.0),
        }

    def serve_dashboard(self) -> None:
        """Start the dashboard server (blocking)."""
        self.dashboard.run()

    def close(self) -> None:
        """Clean up resources."""
        for module in [self.inventory, self.orders, self.website,
                       self.social, self.attribution]:
            if hasattr(module, "close"):
                try:
                    module.close()
                except Exception:
                    pass