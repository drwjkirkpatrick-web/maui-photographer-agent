"""Tests for customer CRM — tracking, segments, follow-ups, analytics."""

import pytest
from datetime import datetime, date, timedelta

from maui_photo.core.config import Config
from maui_photo.core.types import Order, OrderItem, OrderStatus
from maui_photo.modules.customer_crm import CustomerCRM, SEGMENT_NEW, SEGMENT_VIP, SEGMENT_INACTIVE


@pytest.fixture
def crm():
    return CustomerCRM(Config(mock_mode=True))

@pytest.fixture
def sample_order():
    return Order(
        id="ord-001",
        customer_name="Jane Doe",
        customer_email="jane@example.com",
        items=[OrderItem(photo_id="ph-001", print_size="8x10", quantity=1, unit_price=125.0)],
        total=125.0,
        created_at=datetime(2026, 7, 20, 14, 0),
        promo_code="SUNSET20",
    )


class TestCustomerManagement:
    def test_add_customer(self, crm):
        result = crm.add_customer("cust-001", "Jane Doe", "jane@example.com")
        assert result["id"] == "cust-001"
        customer = crm.get_customer("cust-001")
        assert customer["name"] == "Jane Doe"

    def test_get_customer_not_found(self, crm):
        assert crm.get_customer("nonexistent") is None

    def test_get_customer_by_email(self, crm):
        crm.add_customer("cust-001", "Jane", "jane@example.com")
        customer = crm.get_customer_by_email("jane@example.com")
        assert customer is not None
        assert customer["name"] == "Jane"

    def test_update_customer(self, crm):
        crm.add_customer("cust-001", "Jane", "jane@example.com")
        updated = crm.update_customer("cust-001", phone="555-1234")
        assert updated is True
        customer = crm.get_customer("cust-001")
        assert customer["phone"] == "555-1234"

    def test_list_customers(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.add_customer("c2", "Bob", "bob@test.com")
        customers = crm.list_customers()
        assert len(customers) == 2

    def test_list_customers_by_segment(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 100.0)
        new_customers = crm.list_customers(segment=SEGMENT_NEW)
        assert len(new_customers) == 1


class TestPurchaseTracking:
    def test_record_purchase(self, crm):
        crm.add_customer("cust-001", "Jane", "jane@example.com")
        crm.record_purchase("cust-001", "ord-001", 125.0)
        customer = crm.get_customer("cust-001")
        assert customer["total_spend"] == 125.0
        assert customer["purchase_count"] == 1

    def test_multiple_purchases(self, crm):
        crm.add_customer("cust-001", "Jane", "jane@test.com")
        crm.record_purchase("cust-001", "ord1", 100.0)
        crm.record_purchase("cust-001", "ord2", 200.0)
        customer = crm.get_customer("cust-001")
        assert customer["total_spend"] == 300.0
        assert customer["purchase_count"] == 2

    def test_purchase_history(self, crm):
        crm.add_customer("cust-001", "Jane", "jane@test.com")
        crm.record_purchase("cust-001", "ord1", 100.0)
        crm.record_purchase("cust-001", "ord2", 200.0)
        history = crm.get_purchase_history("cust-001")
        assert len(history) == 2

    def test_import_from_order_new_customer(self, crm, sample_order):
        result = crm.import_from_order(sample_order)
        assert result is not None
        customer = crm.get_customer_by_email("jane@example.com")
        assert customer is not None
        assert customer["total_spend"] == 125.0

    def test_import_from_order_existing_customer(self, crm, sample_order):
        crm.add_customer("cust-001", "Jane", "jane@example.com")
        crm.record_purchase("cust-001", "ord0", 50.0)
        crm.import_from_order(sample_order)
        customer = crm.get_customer("cust-001")
        assert customer["total_spend"] == 175.0  # 50 + 125
        assert customer["purchase_count"] == 2


class TestSegmentation:
    def test_new_segment(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 100.0)
        customer = crm.get_customer("c1")
        assert customer["segment"] == SEGMENT_NEW

    def test_vip_segment_by_count(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        for i in range(5):
            crm.record_purchase("c1", f"ord{i}", 50.0)
        customer = crm.get_customer("c1")
        assert customer["segment"] == SEGMENT_VIP

    def test_vip_segment_by_spend(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 600.0)
        customer = crm.get_customer("c1")
        assert customer["segment"] == SEGMENT_VIP

    def test_repeat_segment(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 50.0)
        crm.record_purchase("c1", "ord2", 50.0)
        customer = crm.get_customer("c1")
        assert customer["segment"] == "repeat"


class TestFollowUpSuggestions:
    def test_follow_up_empty(self, crm):
        suggestions = crm.follow_up_suggestions()
        assert len(suggestions) == 0

    def test_follow_up_for_new_customer(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 100.0)
        suggestions = crm.follow_up_suggestions()
        thank_yous = [s for s in suggestions if s["type"] == "thank_you"]
        assert len(thank_yous) == 1


class TestCommunicationLog:
    def test_log_communication(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        result = crm.log_communication("c1", "thank_you", "Thank you!", "Thanks for your purchase!")
        assert result["comm_type"] == "thank_you"


class TestAnalytics:
    def test_customer_stats_empty(self, crm):
        stats = crm.customer_stats()
        assert stats["total_customers"] == 0
        assert stats["total_revenue"] == 0

    def test_customer_stats_with_data(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 100.0)
        crm.add_customer("c2", "Bob", "bob@test.com")
        crm.record_purchase("c2", "ord2", 200.0)
        stats = crm.customer_stats()
        assert stats["total_customers"] == 2
        assert stats["total_revenue"] == 300.0

    def test_top_customers(self, crm):
        crm.add_customer("c1", "Alice", "alice@test.com")
        crm.record_purchase("c1", "ord1", 100.0)
        crm.add_customer("c2", "Bob", "bob@test.com")
        crm.record_purchase("c2", "ord2", 300.0)
        top = crm.top_customers(limit=10)
        assert len(top) == 2
        assert top[0]["name"] == "Bob"  # Higher spender first