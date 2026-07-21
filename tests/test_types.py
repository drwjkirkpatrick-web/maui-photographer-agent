"""Tests for core types — serialization roundtrips and computed properties."""

import pytest
from datetime import datetime, date

from maui_photo.core.types import (
    Photo, PhotoCategory, InventoryItem, Order, OrderStatus, OrderItem,
    SocialPost, SocialPlatform, EngagementMetrics, AttributionLink,
    LicenseType, DashboardSnapshot,
)


class TestPhotoCategory:
    def test_from_string_valid(self):
        assert PhotoCategory.from_string("ocean") == PhotoCategory.OCEAN
        assert PhotoCategory.from_string("SUNSET") == PhotoCategory.SUNSET

    def test_from_string_invalid_returns_other(self):
        assert PhotoCategory.from_string("underwater") == PhotoCategory.OTHER
        assert PhotoCategory.from_string("") == PhotoCategory.OTHER


class TestOrderStatus:
    def test_from_string_valid(self):
        assert OrderStatus.from_string("draft") == OrderStatus.DRAFT
        assert OrderStatus.from_string("PAID") == OrderStatus.PAID

    def test_from_string_invalid_raises(self):
        with pytest.raises(ValueError):
            OrderStatus.from_string("nonexistent")


class TestPhoto:
    def test_default_photo(self):
        p = Photo()
        assert p.category == PhotoCategory.OTHER
        assert p.status == "cataloged"
        assert p.tags == []
        assert p.exif_data == {}

    def test_to_dict_from_dict_roundtrip(self):
        p = Photo(
            id="ph-001",
            title="Maui Sunset",
            category=PhotoCategory.SUNSET,
            file_path="/photos/sunset01.jpg",
            tags=["sunset", "maui", "ocean"],
            price=45.00,
            license_type=LicenseType.PRINT_ONLY,
            date_taken=date(2026, 7, 15),
            location="Kapalua Bay, Maui",
            exif_data={"camera": "Sony A7IV", "lens": "24-70mm"},
            status="active",
            created_at=datetime(2026, 7, 16, 10, 30),
        )
        d = p.to_dict()
        assert d["category"] == "sunset"
        assert d["license_type"] == "print_only"
        assert d["date_taken"] == "2026-07-15"

        p2 = Photo.from_dict(d)
        assert p2.id == p.id
        assert p2.category == PhotoCategory.SUNSET
        assert p2.license_type == LicenseType.PRINT_ONLY
        assert p2.date_taken == date(2026, 7, 15)
        assert p2.tags == p.tags
        assert p2.exif_data == p.exif_data

    def test_from_dict_with_invalid_category(self):
        d = {"id": "x", "category": "invalid_cat", "title": "Test"}
        p = Photo.from_dict(d)
        assert p.category == PhotoCategory.OTHER


class TestInventoryItem:
    def test_default_item(self):
        item = InventoryItem()
        assert item.stock == 0
        assert item.is_low_stock is True  # 0 <= 3

    def test_digital_item_not_low_stock(self):
        item = InventoryItem(print_size="digital_only", stock=-1)
        assert item.is_digital is True
        assert item.is_low_stock is False

    def test_unlimited_stock(self):
        item = InventoryItem(stock=-1)
        assert item.is_digital is True
        assert item.is_low_stock is False

    def test_to_dict_from_dict_roundtrip(self):
        item = InventoryItem(
            photo_id="ph-001", sku="SKU-001",
            print_size="8x10", stock=5, price=45.0, sold_count=12,
        )
        d = item.to_dict()
        item2 = InventoryItem.from_dict(d)
        assert item2.photo_id == item.photo_id
        assert item2.stock == item.stock
        assert item2.price == item.price


class TestOrder:
    def test_order_with_items(self):
        order = Order(
            id="ord-001",
            customer_name="Jane Doe",
            customer_email="jane@example.com",
            items=[
                OrderItem(photo_id="ph-001", sku="SKU-001", print_size="8x10",
                          quantity=2, unit_price=45.0),
                OrderItem(photo_id="ph-002", sku="SKU-002", print_size="16x20",
                          quantity=1, unit_price=125.0),
            ],
            status=OrderStatus.PAID,
        )
        assert order.item_count == 3
        assert order.computed_total == 215.0  # 2*45 + 1*125

    def test_to_dict_from_dict_roundtrip(self):
        order = Order(
            id="ord-001",
            customer_name="Jane Doe",
            customer_email="jane@example.com",
            items=[OrderItem(photo_id="ph-001", print_size="8x10",
                             quantity=1, unit_price=45.0)],
            status=OrderStatus.PENDING,
            created_at=datetime(2026, 7, 20, 14, 0),
            promo_code="SUNSET20",
        )
        d = order.to_dict()
        assert d["status"] == "pending"
        assert d["promo_code"] == "SUNSET20"
        assert len(d["items"]) == 1

        order2 = Order.from_dict(d)
        assert order2.status == OrderStatus.PENDING
        assert order2.customer_name == order.customer_name
        assert len(order2.items) == 1
        assert order2.items[0].photo_id == "ph-001"


class TestEngagementMetrics:
    def test_defaults(self):
        m = EngagementMetrics()
        assert m.total_engagement == 0
        assert m.engagement_rate == 0.0

    def test_engagement_rate(self):
        m = EngagementMetrics(likes=50, comments=10, shares=5, saves=15, reach=1000)
        assert m.total_engagement == 80
        assert m.engagement_rate == pytest.approx(0.08)

    def test_engagement_rate_zero_reach(self):
        m = EngagementMetrics(likes=10, reach=0)
        assert m.engagement_rate == 0.0

    def test_from_dict_ignores_unknown_keys(self):
        m = EngagementMetrics.from_dict({"likes": 5, "unknown_field": "x"})
        assert m.likes == 5


class TestSocialPost:
    def test_posted_properties(self):
        post = SocialPost(
            id="post-001",
            platform=SocialPlatform.INSTAGRAM,
            photo_id="ph-001",
            posted_time=datetime(2026, 7, 20, 10, 0),
        )
        assert post.is_posted is True
        assert post.is_scheduled is False

    def test_scheduled_not_posted(self):
        post = SocialPost(
            scheduled_time=datetime(2026, 7, 21, 10, 0),
        )
        assert post.is_scheduled is True
        assert post.is_posted is False

    def test_to_dict_from_dict_roundtrip(self):
        post = SocialPost(
            id="post-001",
            platform=SocialPlatform.PINTEREST,
            photo_id="ph-001",
            caption="Golden hour at Ka'anapali 🌅",
            hashtags=["maui", "sunset", "goldenhour"],
            engagement=EngagementMetrics(likes=200, reach=5000),
            approved=True,
        )
        d = post.to_dict()
        assert d["platform"] == "pinterest"
        assert d["engagement"]["likes"] == 200

        post2 = SocialPost.from_dict(d)
        assert post2.platform == SocialPlatform.PINTEREST
        assert post2.engagement.likes == 200
        assert post2.approved is True


class TestAttributionLink:
    def test_to_dict_from_dict_roundtrip(self):
        link = AttributionLink(
            id="attr-001",
            post_id="post-001",
            order_id="ord-001",
            revenue=125.0,
            platform=SocialPlatform.FACEBOOK,
            photo_id="ph-001",
            timestamp=datetime(2026, 7, 20, 15, 0),
            attribution_model="multi_touch",
            weight=0.5,
        )
        d = link.to_dict()
        link2 = AttributionLink.from_dict(d)
        assert link2.platform == SocialPlatform.FACEBOOK
        assert link2.revenue == 125.0
        assert link2.weight == 0.5


class TestDashboardSnapshot:
    def test_to_dict(self):
        snap = DashboardSnapshot(
            total_inventory=50,
            total_revenue=2500.0,
            pending_orders=3,
            viral_score=7.5,
        )
        d = snap.to_dict()
        assert d["total_inventory"] == 50
        assert d["viral_score"] == 7.5