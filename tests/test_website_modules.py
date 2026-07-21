"""Tests for v0.3.0 website modules — vercel, testimonials, about, contact, analytics, newsletter, social_proof."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory
from maui_photo.modules.vercel_deploy import VercelDeploy
from maui_photo.modules.testimonials import TestimonialsManager
from maui_photo.modules.about_page import AboutPageGenerator
from maui_photo.modules.contact_form import ContactFormHandler, INQUIRY_CUSTOM_SHOOT
from maui_photo.modules.analytics import AnalyticsTracker
from maui_photo.modules.newsletter import NewsletterManager
from maui_photo.modules.social_proof import SocialProofWidget


@pytest.fixture
def config():
    return Config(mock_mode=True, business_name="Test Co", website_url="https://test.com",
                  photographer_name="Test Photographer")


class TestVercelDeploy:
    def test_generate_vercel_json(self, config):
        vj = VercelDeploy(config).generate_vercel_json()
        assert vj["version"] == 2
        assert "routes" in vj

    def test_generate_static_pages(self, config, tmp_path):
        result = VercelDeploy(config).generate_static_pages(output_dir=str(tmp_path / "vercel"))
        assert "vercel.json" in result["pages"]
        assert "public/index.html" in result["pages"]

    def test_deploy_mock(self, config):
        result = VercelDeploy(config).deploy()
        assert result["mock"] is True

    def test_deploy_status_mock(self, config):
        assert VercelDeploy(config).deploy_status()["status"] == "mock"


class TestTestimonials:
    def test_mock_seeds(self, config):
        assert len(TestimonialsManager(config).get_approved_reviews()) >= 3

    def test_add_review(self, config):
        assert TestimonialsManager(config).add_review("r1", "John", 5, "Great", "Love it")["status"] == "pending"

    def test_approve_review(self, config):
        tm = TestimonialsManager(config)
        tm.add_review("r2", "Jane", 4, "Nice", "Good")
        assert tm.approve_review("r2")["status"] == "approved"

    def test_reject_review(self, config):
        tm = TestimonialsManager(config)
        tm.add_review("r3", "Spam", 1, "x", "y")
        assert tm.reject_review("r3")["status"] == "rejected"

    def test_invalid_rating(self, config):
        with pytest.raises(ValueError):
            TestimonialsManager(config).add_review("r4", "Bad", 6, "x", "y")

    def test_aggregate_rating(self, config):
        stats = TestimonialsManager(config).aggregate_rating()
        assert stats["total"] > 0 and stats["avg_rating"] > 0

    def test_generate_widget(self, config):
        assert "stars" in TestimonialsManager(config).generate_testimonials_widget()


class TestAboutPage:
    def test_generate_about_page(self, config):
        html = AboutPageGenerator(config).generate_about_page()
        assert "<html" in html
        assert config.photographer_name in html

    def test_custom_bio(self, config):
        about = AboutPageGenerator(config)
        about.set_bio("My custom bio")
        assert "My custom bio" in about.generate_about_page()

    def test_custom_achievements(self, config):
        about = AboutPageGenerator(config)
        about.set_achievements(["Custom award"])
        assert "Custom award" in about.generate_about_page()

    def test_generate_summary(self, config):
        s = AboutPageGenerator(config).generate_about_summary()
        assert "bio" in s and "equipment" in s


class TestContactForm:
    def test_submit_inquiry(self, config):
        assert ContactFormHandler(config).submit_inquiry("John", "j@t.com", "msg")["status"] == "new"

    def test_missing_fields(self, config):
        with pytest.raises(ValueError):
            ContactFormHandler(config).submit_inquiry("", "", "msg")

    def test_get_inquiry(self, config):
        cf = ContactFormHandler(config)
        r = cf.submit_inquiry("Jane", "jane@t.com", "Custom shoot", inquiry_type=INQUIRY_CUSTOM_SHOOT)
        assert cf.get_inquiry(r["id"])["name"] == "Jane"

    def test_respond(self, config):
        cf = ContactFormHandler(config)
        r = cf.submit_inquiry("Bob", "b@t.com", "msg")
        assert cf.respond_to_inquiry(r["id"])["status"] == "responded"

    def test_resolve(self, config):
        cf = ContactFormHandler(config)
        r = cf.submit_inquiry("Alice", "a@t.com", "msg")
        cf.respond_to_inquiry(r["id"])
        assert cf.resolve_inquiry(r["id"])["status"] == "resolved"

    def test_auto_response(self, config):
        cf = ContactFormHandler(config)
        r = cf.submit_inquiry("Test", "t@t.com", "msg")
        email = cf.auto_response_template(cf.get_inquiry(r["id"]))
        assert "Hi Test" in email and config.business_name in email

    def test_generate_page(self, config):
        assert "contactForm" in ContactFormHandler(config).generate_contact_page()


class TestAnalytics:
    def test_mock_seeds(self, config):
        assert AnalyticsTracker(config).page_view_stats(30)["total_views"] > 0

    def test_track_page_view(self, config):
        assert AnalyticsTracker(config).track_page_view("s1", "/", "Home", "")["tracked"] is True

    def test_conversion_funnel(self, config):
        f = AnalyticsTracker(config).conversion_funnel(30)
        assert "stages" in f and "overall_conversion" in f

    def test_device_breakdown(self, config):
        d = AnalyticsTracker(config).device_breakdown(30)
        assert len(d) > 0

    def test_analytics_summary(self, config):
        s = AnalyticsTracker(config).analytics_summary()
        assert "page_views" in s and "conversion_funnel" in s


class TestNewsletter:
    def test_mock_seeds(self, config):
        assert NewsletterManager(config).subscriber_count()["total"] > 0

    def test_add_subscriber(self, config):
        assert NewsletterManager(config).add_subscriber("new@t.com", "New")["status"] == "subscribed"

    def test_unsubscribe(self, config):
        nm = NewsletterManager(config)
        nm.add_subscriber("u@t.com", "Test")
        assert nm.unsubscribe("u@t.com")["status"] == "unsubscribed"

    def test_collection_announcement(self, config):
        nm = NewsletterManager(config)
        photos = [Photo(id="p1", title="Sunset", category=PhotoCategory.SUNSET, price=125.0)]
        email = nm.generate_collection_announcement(photos, "Summer")
        assert "Summer" in email["subject"] and email["recipient_count"] > 0

    def test_limited_edition(self, config):
        nm = NewsletterManager(config)
        p = Photo(id="p1", title="Rare Wave", category=PhotoCategory.OCEAN, price=250.0, location="Maui")
        email = nm.generate_limited_edition_announcement(p, edition_size=10)
        assert "Limited Edition" in email["subject"]

    def test_signup_widget(self, config):
        assert "email" in NewsletterManager(config).generate_signup_widget()


class TestSocialProof:
    def test_instagram_widget(self, config):
        assert "followers" in SocialProofWidget(config).generate_instagram_widget()

    def test_rating_badge(self, config):
        assert "stars" in SocialProofWidget(config).generate_rating_badge()

    def test_purchase_notification(self, config):
        html = SocialProofWidget(config).generate_purchase_notification("Sarah", "Oregon", "Sunset")
        assert "Sarah" in html and "Oregon" in html

    def test_combined_widget(self, config):
        assert "social-proof" in SocialProofWidget(config).generate_combined_widget()