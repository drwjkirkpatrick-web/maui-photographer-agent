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
from maui_photo.modules.security import SecuritySuite
from maui_photo.modules.customer_crm import CustomerCRM
from maui_photo.modules.price_optimizer import PriceOptimizer
from maui_photo.modules.location_guide import ShootingPlanner
from maui_photo.modules.batch_import import BatchImporter
from maui_photo.modules.backup_manager import BackupManager
from maui_photo.modules.upload_pipeline import UploadPipeline
from maui_photo.modules.vercel_deploy import VercelDeploy
from maui_photo.modules.testimonials import TestimonialsManager
from maui_photo.modules.about_page import AboutPageGenerator
from maui_photo.modules.contact_form import ContactFormHandler
from maui_photo.modules.analytics import AnalyticsTracker
from maui_photo.modules.newsletter import NewsletterManager
from maui_photo.modules.social_proof import SocialProofWidget
from maui_photo.modules.portfolio_gallery import PortfolioGallery
from maui_photo.modules.print_store import PrintStore
from maui_photo.modules.seo_optimizer import SEOOptimizer
# Social media workflow modules (v0.4.0)
from maui_photo.modules.photo_selector import PhotoSelector
from maui_photo.modules.caption_studio import CaptionStudio
from maui_photo.modules.hashtag_researcher import HashtagResearcher
from maui_photo.modules.edit_presets import EditPresets
from maui_photo.modules.filter_studio import FilterStudio
from maui_photo.modules.crop_advisor import CropAdvisor
from maui_photo.modules.post_composer import PostComposer
from maui_photo.modules.engagement_predictor import EngagementPredictor
from maui_photo.modules.post_scheduler_pro import PostSchedulerPro
from maui_photo.modules.social_analytics import SocialAnalytics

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
        # New modules (v0.2.0)
        self.security = SecuritySuite(self.config)
        self.crm = CustomerCRM(self.config)
        self.price_optimizer = PriceOptimizer(self.config)
        self.location_guide = ShootingPlanner(self.config)
        self.batch_importer = BatchImporter(self.config)
        self.backup = BackupManager(self.config)
        self.upload_pipeline = UploadPipeline(self.config)
        # Website modules (v0.3.0)
        self.vercel = VercelDeploy(self.config)
        self.testimonials = TestimonialsManager(self.config)
        self.about_page = AboutPageGenerator(self.config)
        self.contact_form = ContactFormHandler(self.config)
        self.analytics = AnalyticsTracker(self.config)
        self.newsletter = NewsletterManager(self.config)
        self.social_proof = SocialProofWidget(self.config)
        self.portfolio_gallery = PortfolioGallery(self.config)
        self.print_store = PrintStore(self.config, self.inventory, self.orders)
        self.seo = SEOOptimizer(self.config, self.website)
        # Social media workflow modules (v0.4.0)
        self.photo_selector = PhotoSelector(self.config)
        self.caption_studio = CaptionStudio(self.config)
        self.hashtag_researcher = HashtagResearcher(self.config)
        self.edit_presets = EditPresets(self.config)
        self.filter_studio = FilterStudio(self.config)
        self.crop_advisor = CropAdvisor(self.config)
        self.post_composer = PostComposer(self.config)
        self.engagement_predictor = EngagementPredictor(self.config)
        self.post_scheduler_pro = PostSchedulerPro(self.config)
        self.social_analytics = SocialAnalytics(self.config)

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

        # New module wiring (v0.2.0)
        # Price optimizer uses inventory + attribution + scheduler
        self.price_optimizer.set_inventory(self.inventory)
        self.price_optimizer.set_attribution(self.attribution)
        self.price_optimizer.set_scheduler(self.scheduler)

        # Batch importer uses inventory
        self.batch_importer.set_inventory(self.inventory)

        # Backup manager uses all data modules
        self.backup.set_inventory(self.inventory)
        self.backup.set_orders(self.orders)
        self.backup.set_crm(self.crm)
        self.backup.set_attribution(self.attribution)

        # Upload pipeline uses everything
        self.upload_pipeline.set_inventory(self.inventory)
        self.upload_pipeline.set_website(self.website)
        self.upload_pipeline.set_curation(self.curation)
        self.upload_pipeline.set_social(self.social)
        self.upload_pipeline.set_security(self.security)

        # v0.4.0 social media workflow wiring
        # Photo selector uses curation for scoring and attribution for history
        self.photo_selector.set_curation_engine(self.curation)
        self.photo_selector.set_attribution_tracker(self.attribution)

        # Caption studio uses attribution for A/B test performance data
        self.caption_studio.set_attribution_tracker(self.attribution)

        # Hashtag researcher uses attribution and social for performance data
        self.hashtag_researcher.set_attribution_tracker(self.attribution)
        self.hashtag_researcher.set_social_manager(self.social)

        # Post composer uses caption studio, hashtag researcher, and crop advisor
        self.post_composer.set_caption_studio(self.caption_studio)
        self.post_composer.set_hashtag_researcher(self.hashtag_researcher)
        self.post_composer.set_crop_advisor(self.crop_advisor)

        # Engagement predictor uses all data sources
        self.engagement_predictor.set_curation_engine(self.curation)
        self.engagement_predictor.set_caption_studio(self.caption_studio)
        self.engagement_predictor.set_hashtag_researcher(self.hashtag_researcher)
        self.engagement_predictor.set_scheduler(self.scheduler)
        self.engagement_predictor.set_attribution_tracker(self.attribution)
        self.engagement_predictor.set_social_manager(self.social)

        # Post scheduler pro uses viral scheduler and social manager
        self.post_scheduler_pro.set_scheduler(self.scheduler)
        self.post_scheduler_pro.set_social_manager(self.social)

        # Social analytics uses social manager and attribution
        self.social_analytics.set_social_manager(self.social)
        self.social_analytics.set_attribution_tracker(self.attribution)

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
        all_modules = [
            self.inventory, self.orders, self.website,
            self.social, self.attribution,
            # v0.4.0 modules with SQLite connections
            self.photo_selector, self.caption_studio,
            self.hashtag_researcher, self.edit_presets,
            self.filter_studio, self.crop_advisor,
            self.post_composer, self.engagement_predictor,
            self.post_scheduler_pro, self.social_analytics,
        ]
        for module in all_modules:
            if hasattr(module, "close"):
                try:
                    module.close()
                except Exception:
                    pass