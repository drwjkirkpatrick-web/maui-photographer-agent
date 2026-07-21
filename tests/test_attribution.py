"""Tests for attribution tracking — linking posts to orders, ROI, reports."""

import pytest
from datetime import datetime, date, timedelta

from maui_photo.core.config import Config
from maui_photo.core.types import (
    AttributionLink, Order, OrderItem, OrderStatus, SocialPost,
    SocialPlatform, EngagementMetrics,
)
from maui_photo.modules.attribution import AttributionTracker


@pytest.fixture
def tracker():
    return AttributionTracker(Config(mock_mode=True, attribution_window_days=30))

@pytest.fixture
def sample_order():
    return Order(
        id="ord-001",
        customer_name="Jane Doe",
        customer_email="jane@example.com",
        items=[OrderItem(photo_id="ph-001", sku="SKU-001", print_size="8x10",
                         quantity=1, unit_price=125.0)],
        status=OrderStatus.PAID,
        total=125.0,
        created_at=datetime(2026, 7, 20, 14, 0),
        promo_code="SUNSET20",
    )

@pytest.fixture
def sample_post():
    return SocialPost(
        id="post-001",
        platform=SocialPlatform.INSTAGRAM,
        photo_id="ph-001",
        caption="Maui sunset! Use code SUNSET20 for 20% off!",
        hashtags=["#maui", "#sunset", "#SUNSET20"],
        posted_time=datetime(2026, 7, 15, 17, 0),
    )

@pytest.fixture
def post_no_match():
    """Post with no promo code, different photo, and outside attribution window."""
    return SocialPost(
        id="post-002",
        platform=SocialPlatform.FACEBOOK,
        photo_id="ph-999",
        caption="Beach day",
        hashtags=["#beach"],
        posted_time=datetime(2026, 6, 1, 10, 0),  # 49 days before order — outside 30-day window
    )


class TestLinkOrderToPost:
    def test_promo_code_match(self, tracker, sample_order, sample_post):
        links = tracker.link_order_to_post(sample_order, [sample_post])
        assert len(links) == 1
        assert links[0].post_id == "post-001"
        assert links[0].order_id == "ord-001"
        assert links[0].revenue == 125.0

    def test_photo_id_match(self, tracker, sample_post):
        """When no promo code, match by photo_id."""
        order = Order(
            id="ord-002",
            items=[OrderItem(photo_id="ph-001", quantity=1, unit_price=75.0)],
            total=75.0,
            created_at=datetime(2026, 7, 20, 14, 0),
        )
        links = tracker.link_order_to_post(order, [sample_post])
        assert len(links) == 1
        assert links[0].post_id == "post-001"

    def test_timestamp_proximity_match(self, tracker, sample_post):
        """When no promo or photo match, match by timestamp."""
        order = Order(
            id="ord-003",
            items=[OrderItem(photo_id="ph-777", quantity=1, unit_price=50.0)],
            total=50.0,
            created_at=datetime(2026, 7, 16, 14, 0),  # 1 day after post
        )
        links = tracker.link_order_to_post(order, [sample_post])
        assert len(links) >= 1

    def test_no_match(self, tracker, sample_order, post_no_match):
        links = tracker.link_order_to_post(sample_order, [post_no_match])
        assert len(links) == 0

    def test_cancelled_order_not_attributed(self, tracker, sample_order, sample_post):
        sample_order.status = OrderStatus.CANCELLED
        # link_order_to_post still creates links, but attribute_revenue skips cancelled
        revenue = tracker.attribute_revenue([sample_order], [sample_post])
        assert len(revenue) == 0

    def test_last_touch_model(self, tracker, sample_order, sample_post, post_no_match):
        """Last-touch: most recent post before purchase gets 100%."""
        links = tracker.link_order_to_post(
            sample_order, [sample_post, post_no_match], model="last_touch"
        )
        assert len(links) == 1
        assert links[0].attribution_model == "last_touch"

    def test_multi_touch_model(self, tracker, sample_post, post_no_match):
        """Multi-touch: revenue distributed across matching posts."""
        # Make both posts match via timestamp proximity only (no promo/photo_id overlap)
        order = Order(
            id="ord-mt",
            items=[OrderItem(photo_id="ph-777", quantity=1, unit_price=100.0)],
            total=100.0,
            created_at=datetime(2026, 7, 16, 14, 0),
        )
        # post1: 1 day before order, different photo_id
        post1 = SocialPost(
            id="post-mt1",
            platform=SocialPlatform.INSTAGRAM,
            photo_id="ph-111",
            caption="Post 1",
            hashtags=["#test"],
            posted_time=datetime(2026, 7, 15, 10, 0),
        )
        # post2: 2 days before order, different photo_id
        post2 = SocialPost(
            id="post-mt2",
            platform=SocialPlatform.FACEBOOK,
            photo_id="ph-222",
            caption="Post 2",
            hashtags=["#test"],
            posted_time=datetime(2026, 7, 14, 10, 0),
        )
        links = tracker.link_order_to_post(order, [post1, post2], model="multi_touch")
        assert len(links) >= 2
        # Weights should sum to ~1.0
        total_weight = sum(l.weight for l in links)
        assert abs(total_weight - 1.0) < 0.1


class TestPostROI:
    def test_post_roi_no_data(self, tracker):
        roi = tracker.post_roi("nonexistent")
        assert roi["revenue"] == 0.0
        assert roi["profit"] == 0.0

    def test_post_roi_with_data(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        roi = tracker.post_roi("post-001", cost=10.0)
        assert roi["revenue"] == 125.0
        assert roi["cost"] == 10.0
        assert roi["profit"] == 115.0
        assert roi["roi"] > 0


class TestPlatformROI:
    def test_platform_roi(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        roi = tracker.platform_roi()
        assert "instagram" in roi
        assert roi["instagram"]["revenue"] == 125.0
        assert roi["instagram"]["order_count"] == 1


class TestCategoryROI:
    def test_category_roi_returns_dict(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        roi = tracker.category_roi()
        assert isinstance(roi, dict)

    def test_category_roi_with_lookup(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        lookup = {"ph-001": "sunset"}
        roi = tracker.category_roi_with_lookup(lookup)
        assert "sunset" in roi
        assert roi["sunset"] == 125.0


class TestTopConvertingPosts:
    def test_top_converting_posts(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        top = tracker.top_converting_posts()
        assert len(top) >= 1
        assert top[0]["post_id"] == "post-001"
        assert top[0]["total_revenue"] == 125.0


class TestConversionRate:
    def test_conversion_rate_no_data(self, tracker):
        rate = tracker.conversion_rate("nonexistent")
        assert rate == 0.0

    def test_conversion_rate_with_data(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        # Record some engagement
        tracker.record_engagement(
            "post-001", SocialPlatform.INSTAGRAM,
            EngagementMetrics(likes=100, comments=20, shares=10, saves=5, reach=500),
        )
        rate = tracker.conversion_rate("post-001")
        # 1 conversion / (100+20+10+5) total engagement
        assert rate > 0


class TestEngagementHistory:
    def test_record_engagement(self, tracker):
        metrics = EngagementMetrics(likes=50, reach=1000)
        tracker.record_engagement("post-x", SocialPlatform.INSTAGRAM, metrics)
        trend = tracker.get_engagement_trend("post-x", days=7)
        assert len(trend) == 1
        assert trend[0]["likes"] == 50


class TestExportReport:
    def test_report_empty(self, tracker):
        report = tracker.export_report()
        assert report["total_revenue_attributed"] == 0
        assert report["total_orders_attributed"] == 0

    def test_report_with_data(self, tracker, sample_order, sample_post):
        tracker.link_order_to_post(sample_order, [sample_post])
        report = tracker.export_report()
        assert report["total_revenue_attributed"] == 125.0
        assert report["total_orders_attributed"] == 1
        assert "instagram" in report["by_platform"]
        assert len(report["top_posts"]) >= 1