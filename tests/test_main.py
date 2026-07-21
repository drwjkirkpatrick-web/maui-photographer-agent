"""Tests for the main orchestrator — module wiring and daily workflow."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import (
    Photo, PhotoCategory, LicenseType, Order, OrderItem, OrderStatus,
)
from maui_photo.main import MauiPhotoAgent


@pytest.fixture
def agent():
    return MauiPhotoAgent(Config(mock_mode=True, business_name="Test Co", website_url="https://test.com"))

@pytest.fixture
def sample_photo():
    return Photo(
        id="ph-001", title="Test Sunset",
        category=PhotoCategory.SUNSET, file_path="/photos/sunset.jpg",
        tags=["sunset", "maui"], price=125.0,
        date_taken=date(2026, 7, 15), location="Kapalua, Maui",
    )


class TestAgentInitialization:
    def test_all_modules_loaded(self, agent):
        assert agent.inventory is not None
        assert agent.orders is not None
        assert agent.website is not None
        assert agent.curation is not None
        assert agent.social is not None
        assert agent.attribution is not None
        assert agent.scheduler is not None
        assert agent.dashboard is not None

    def test_cross_module_wiring(self, agent):
        """Verify modules are wired together correctly."""
        assert agent.curation._attribution is agent.attribution
        assert agent.curation._inventory is agent.inventory
        assert agent.scheduler._curation is agent.curation
        assert agent.scheduler._social is agent.social
        assert agent.scheduler._attribution is agent.attribution

    def test_dashboard_wiring(self, agent):
        assert agent.dashboard._inventory is agent.inventory
        assert agent.dashboard._orders is agent.orders
        assert agent.dashboard._social is agent.social


class TestAddPhotoAndMarket:
    def test_add_photo_and_market(self, agent, sample_photo):
        results = agent.add_photo_and_market(
            sample_photo,
            bts_story="Beautiful evening at Kapalua",
            gear_used="Sony A7IV",
        )
        assert results["photo_id"] == "ph-001"
        assert len(results["steps"]) == 3

        # Check inventory
        photo = agent.inventory.get_photo("ph-001")
        assert photo is not None
        assert photo.title == "Test Sunset"

        # Check website listing
        listing = agent.website.get_listing("ph-001")
        assert listing is not None
        assert listing["bts_story"] == "Beautiful evening at Kapalua"

        # Check social posts (cross-posted to all platforms in mock mode)
        social_step = next(s for s in results["steps"] if s["step"] == "social")
        assert social_step["status"] == "posted"
        assert social_step["post_count"] > 0

    def test_add_photo_without_cross_post(self, agent, sample_photo):
        results = agent.add_photo_and_market(sample_photo, cross_post=False)
        social_step = next(s for s in results["steps"] if s["step"] == "social")
        assert social_step["status"] == "skipped"


class TestRunDailyWorkflow:
    def test_daily_workflow_empty(self, agent):
        """Run daily workflow with no data — should not crash."""
        results = agent.run_daily_workflow()
        assert "summary" in results
        assert "timestamp" in results

    def test_daily_workflow_with_data(self, agent, sample_photo):
        """Add a photo, post it, then run daily workflow."""
        agent.add_photo_and_market(sample_photo)
        results = agent.run_daily_workflow()
        assert results["engagement_pulled"] >= 0
        assert results["calendar_entries"] >= 0
        assert len(results["summary"]) > 0


class TestRevenueReport:
    def test_revenue_report_empty(self, agent):
        report = agent.revenue_report(days=30)
        assert "period" in report
        assert report["order_revenue"] == 0
        assert report["attributed_revenue"] == 0

    def test_revenue_report_with_order(self, agent, sample_photo):
        # Add photo + create an order and advance it to PAID
        agent.inventory.add_photo(sample_photo)
        order = Order(
            id="ord-001",
            customer_name="Test Customer",
            customer_email="test@example.com",
            items=[OrderItem(photo_id="ph-001", print_size="8x10", quantity=1, unit_price=125.0)],
            total=125.0,
        )
        agent.orders.create_order(order)
        # Advance DRAFT -> PENDING -> PAID
        agent.orders.advance_status("ord-001")  # DRAFT -> PENDING
        agent.orders.advance_status("ord-001")  # PENDING -> PAID

        report = agent.revenue_report(days=30)
        assert report["order_revenue"] > 0


class TestDashboard:
    def test_dashboard_overview_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/overview")
            assert response.status_code == 200
            data = response.get_json()
            assert "total_inventory" in data
            assert "viral_score" in data

    def test_dashboard_inventory_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/inventory")
            assert response.status_code == 200
            data = response.get_json()
            assert "items" in data
            assert isinstance(data["items"], list)

    def test_dashboard_orders_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/orders")
            assert response.status_code == 200
            data = response.get_json()
            assert "orders" in data

    def test_dashboard_social_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/social")
            assert response.status_code == 200
            data = response.get_json()
            assert "metrics" in data

    def test_dashboard_attribution_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/attribution")
            assert response.status_code == 200
            data = response.get_json()
            assert "total_revenue" in data
            assert "by_platform" in data

    def test_dashboard_schedule_api(self, agent, sample_photo):
        agent.inventory.add_photo(sample_photo)
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/schedule")
            assert response.status_code == 200
            data = response.get_json()
            assert "entries" in data

    def test_dashboard_viral_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/viral")
            assert response.status_code == 200
            data = response.get_json()
            assert "score" in data
            assert "recommendations" in data

    def test_dashboard_lowstock_api(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/api/lowstock")
            assert response.status_code == 200
            data = response.get_json()
            assert "alerts" in data

    def test_dashboard_html_page(self, agent):
        with agent.dashboard.app.test_client() as client:
            response = client.get("/")
            assert response.status_code == 200
            html = response.get_data(as_text=True)
            assert "Maui Photo Agent" in html

    def test_dashboard_order_advance_api(self, agent, sample_photo):
        """Test advancing an order from the dashboard."""
        agent.inventory.add_photo(sample_photo)
        order = Order(
            id="ord-dash-1",
            customer_name="Dash Test",
            items=[OrderItem(photo_id="ph-001", quantity=1, unit_price=50.0)],
            total=50.0,
        )
        agent.orders.create_order(order)

        with agent.dashboard.app.test_client() as client:
            response = client.post("/api/order/advance",
                                   json={"order_id": "ord-dash-1"})
            assert response.status_code == 200
            data = response.get_json()
            assert data["status"] == "ok"
            assert data["new_status"] == "pending"