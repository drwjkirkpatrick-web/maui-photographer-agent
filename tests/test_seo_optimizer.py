"""Tests for the SEO optimizer — meta tags, structured data, sitemaps, scoring.

Runs entirely in mock_mode (no real website or API calls). Validates that
generated content is well-formed, contains required fields, and that the SEO
scoring logic correctly identifies issues vs. perfect listings.
"""

import json
import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType
from maui_photo.modules.seo_optimizer import SEOOptimizer
from maui_photo.modules.website_manager import WebsiteManager


# ──────────────────────────── Fixtures ──────────────────────────────────────

@pytest.fixture
def config():
    """Mock-mode Config with realistic business settings."""
    return Config(
        mock_mode=True,
        business_name="Maui Photo Co.",
        website_url="https://www.maui-photo.example",
    )


@pytest.fixture
def optimizer(config):
    """SEOOptimizer with no website manager (pure generation tests)."""
    return SEOOptimizer(config)


@pytest.fixture
def optimizer_with_website(config):
    """SEOOptimizer backed by a WebsiteManager (for listing-based tests)."""
    wm = WebsiteManager(config)
    return SEOOptimizer(config, website=wm), wm


@pytest.fixture
def sample_photo():
    """A well-populated photo that should score high on SEO."""
    return Photo(
        id="ph-001",
        title="Golden Hour at Kapalua Bay",
        category=PhotoCategory.SUNSET,
        file_path="/photos/kapalua_sunset.jpg",
        tags=["sunset", "kapalua", "golden hour", "ocean"],
        price=125.00,
        license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2026, 7, 15),
        location="Kapalua Bay, Maui",
        status="active",
    )


@pytest.fixture
def sparse_photo():
    """A minimal photo missing key SEO fields — should score low."""
    return Photo(
        id="ph-002",
        title="",
        category=PhotoCategory.OTHER,
        tags=[],
        price=0.0,
        location="",
    )


# ──────────────────────── Meta Tags Tests ───────────────────────────────────

class TestMetaTags:
    def test_generate_meta_tags_contains_title_and_description(self, optimizer):
        """Meta tag block must include <title> and meta description."""
        result = optimizer.generate_meta_tags(
            title="Kapalua Bay Sunset",
            description="A stunning sunset photograph of Kapalua Bay, Maui.",
            keywords=["maui", "sunset", "kapalua"],
        )
        assert "<title>" in result
        assert "Kapalua Bay Sunset" in result
        assert 'name="description"' in result
        assert "stunning sunset photograph" in result

    def test_generate_meta_tags_contains_keywords(self, optimizer):
        """Keywords should appear in a meta keywords tag."""
        result = optimizer.generate_meta_tags(
            title="Test",
            description="Desc",
            keywords=["maui", "sunset"],
        )
        assert 'name="keywords"' in result
        assert "maui" in result
        assert "sunset" in result

    def test_generate_meta_tags_contains_canonical(self, optimizer):
        """Canonical link tag must be present."""
        result = optimizer.generate_meta_tags("T", "D", [])
        assert 'rel="canonical"' in result

    def test_generate_meta_tags_contains_author_and_viewport(self, optimizer):
        """Author and viewport meta tags should be included."""
        result = optimizer.generate_meta_tags("T", "D", [])
        assert 'name="author"' in result
        assert 'name="viewport"' in result
        assert "Maui Photo Co." in result  # business name as author


# ─────────────────────── Open Graph Tests ───────────────────────────────────

class TestOpenGraph:
    def test_generate_open_graph_tags_contains_og_title_and_og_image(self, optimizer):
        """OG tags must include og:title and og:image."""
        result = optimizer.generate_open_graph_tags(
            title="Kapalua Sunset",
            description="Golden hour over Kapalua Bay.",
            image_url="https://example.com/img.jpg",
        )
        assert 'property="og:title"' in result
        assert "Kapalua Sunset" in result
        assert 'property="og:image"' in result
        assert "https://example.com/img.jpg" in result

    def test_generate_open_graph_tags_contains_site_name(self, optimizer):
        """og:site_name should reflect the configured business name."""
        result = optimizer.generate_open_graph_tags("T", "D", "https://example.com/i.jpg")
        assert 'property="og:site_name"' in result
        assert "Maui Photo Co." in result

    def test_generate_open_graph_tags_contains_type_and_url(self, optimizer):
        """og:type and og:url should be present."""
        result = optimizer.generate_open_graph_tags(
            "T", "D", "https://example.com/i.jpg", url="https://example.com/page"
        )
        assert 'property="og:type"' in result
        assert 'property="og:url"' in result
        assert "https://example.com/page" in result


# ──────────────────────── Twitter Card Tests ────────────────────────────────

class TestTwitterCard:
    def test_generate_twitter_card_tags_contains_card_type(self, optimizer):
        """Twitter Card must include twitter:card with summary_large_image."""
        result = optimizer.generate_twitter_card_tags(
            title="Sunset",
            description="A Maui sunset.",
            image_url="https://example.com/img.jpg",
        )
        assert 'name="twitter:card"' in result
        assert "summary_large_image" in result

    def test_generate_twitter_card_tags_contains_title_and_image(self, optimizer):
        """Twitter tags must include twitter:title and twitter:image."""
        result = optimizer.generate_twitter_card_tags(
            title="Kapalua",
            description="Maui photo.",
            image_url="https://example.com/img.jpg",
        )
        assert 'name="twitter:title"' in result
        assert 'name="twitter:image"' in result
        assert "https://example.com/img.jpg" in result


# ──────────────────────── JSON-LD Tests ─────────────────────────────────────

class TestJSONLD:
    def test_generate_jsonld_photo_returns_valid_json_with_type(self, optimizer, sample_photo):
        """Photo JSON-LD must be valid JSON and contain @type Photograph."""
        result = optimizer.generate_jsonld_photo(sample_photo)
        data = json.loads(result)  # should not raise
        assert "@context" in data
        assert "@graph" in data
        types = [item.get("@type") for item in data["@graph"]]
        assert "Photograph" in types
        assert "Product" in types

    def test_generate_jsonld_photo_includes_price_offer(self, optimizer, sample_photo):
        """Product schema should include an Offer with the photo's price."""
        result = optimizer.generate_jsonld_photo(sample_photo)
        data = json.loads(result)
        product = next(g for g in data["@graph"] if g["@type"] == "Product")
        assert "offers" in product
        assert product["offers"]["price"] == "125.00"
        assert product["offers"]["priceCurrency"] == "USD"

    def test_generate_jsonld_photo_includes_location(self, optimizer, sample_photo):
        """Photograph schema should include contentLocation."""
        result = optimizer.generate_jsonld_photo(sample_photo)
        data = json.loads(result)
        photo = next(g for g in data["@graph"] if g["@type"] == "Photograph")
        assert "contentLocation" in photo
        assert "Kapalua Bay" in photo["contentLocation"]["name"]

    def test_generate_jsonld_website_returns_website_schema(self, optimizer):
        """Website JSON-LD must use WebSite schema with a SearchAction."""
        result = optimizer.generate_jsonld_website()
        data = json.loads(result)
        assert data["@type"] == "WebSite"
        assert data["name"] == "Maui Photo Co."
        assert "potentialAction" in data
        assert data["potentialAction"]["@type"] == "SearchAction"
        assert "search_term_string" in str(data["potentialAction"])

    def test_generate_jsonld_breadcrumbs(self, optimizer):
        """BreadcrumbList should have correct positions."""
        crumbs = [
            {"name": "Home", "url": "https://example.com/"},
            {"name": "Sunsets", "url": "https://example.com/sunsets"},
            {"name": "Kapalua", "url": "https://example.com/sunsets/kapalua"},
        ]
        result = optimizer.generate_jsonld_breadcrumbs(crumbs)
        data = json.loads(result)
        assert data["@type"] == "BreadcrumbList"
        assert len(data["itemListElement"]) == 3
        assert data["itemListElement"][0]["position"] == 1
        assert data["itemListElement"][2]["name"] == "Kapalua"


# ──────────────────────── Sitemap Tests ─────────────────────────────────────

class TestSitemap:
    def test_generate_sitemap_returns_valid_xml_with_urlset(self, optimizer):
        """Sitemap must be valid XML with a <urlset> root element."""
        urls = [
            {"loc": "https://example.com/", "lastmod": "2026-07-15", "changefreq": "weekly", "priority": 1.0},
            {"loc": "https://example.com/photos/kapalua", "lastmod": "2026-07-14", "changefreq": "monthly", "priority": 0.8},
        ]
        result = optimizer.generate_sitemap(urls)
        assert "<?xml" in result
        assert "<urlset" in result
        assert "</urlset>" in result
        assert "<url>" in result
        assert "<loc>https://example.com/</loc>" in result
        assert "<priority>1.0</priority>" in result

    def test_generate_sitemap_escapes_special_chars(self, optimizer):
        """URLs with ampersands must be XML-escaped."""
        urls = [{"loc": "https://example.com/search?q=maui&cat=sunset"}]
        result = optimizer.generate_sitemap(urls)
        assert "&amp;" in result
        assert "&q=maui&cat" not in result  # raw & should not appear in loc

    def test_generate_sitemap_from_listings_with_photos(self, optimizer, sample_photo):
        """Sitemap from listings should include homepage + photo URLs."""
        result = optimizer.generate_sitemap_from_listings(photos=[sample_photo])
        assert "<urlset" in result
        assert "</urlset>" in result
        # Homepage is always included
        assert optimizer.base_url in result
        # Photo URL should appear
        assert "/photos/" in result
        assert "golden-hour-at-kapalua-bay" in result  # slugified title

    def test_generate_sitemap_from_listings_via_website(self, optimizer_with_website, sample_photo):
        """Sitemap should auto-pull published listings from WebsiteManager."""
        optimizer, wm = optimizer_with_website
        wm.upload_photo_listing(sample_photo)
        wm.publish_listing("ph-001")
        result = optimizer.generate_sitemap_from_listings()
        assert "<urlset" in result
        assert optimizer.base_url in result  # homepage
        assert "golden-hour-at-kapalua-bay" in result  # photo listing URL

    def test_generate_sitemap_from_listings_empty(self, optimizer):
        """With no photos and no website, sitemap should still have homepage."""
        result = optimizer.generate_sitemap_from_listings()
        assert "<urlset" in result
        assert optimizer.base_url in result


# ──────────────────────── robots.txt Tests ──────────────────────────────────

class TestRobotsTxt:
    def test_generate_robots_txt_contains_user_agent(self, optimizer):
        """robots.txt must start with User-agent directive."""
        result = optimizer.generate_robots_txt()
        assert "User-agent: *" in result

    def test_generate_robots_txt_contains_sitemap(self, optimizer):
        """robots.txt must reference the sitemap URL."""
        result = optimizer.generate_robots_txt()
        assert "Sitemap:" in result
        assert "/sitemap.xml" in result

    def test_generate_robots_txt_custom_disallow(self, optimizer):
        """Custom disallow paths should appear in output."""
        result = optimizer.generate_robots_txt(disallow=["/private/", "/tmp/"])
        assert "Disallow: /private/" in result
        assert "Disallow: /tmp/" in result


# ──────────────────────── Alt Text & Filenames ──────────────────────────────

class TestAltTextAndFilenames:
    def test_generate_alt_text_includes_title_and_location(self, optimizer, sample_photo):
        """Alt text must contain both the title and location words."""
        result = optimizer.generate_alt_text(sample_photo)
        assert "Kapalua" in result
        assert "Maui" in result
        # Should be descriptive, not just a filename
        assert len(result) > 10

    def test_generate_alt_text_includes_category(self, optimizer, sample_photo):
        """Alt text should reflect the photo category (sunset)."""
        result = optimizer.generate_alt_text(sample_photo)
        assert "sunset" in result.lower() or "Sunset" in result

    def test_optimize_image_filename_returns_seo_friendly_name(self, optimizer, sample_photo):
        """Filename should be hyphenated, lowercase, end in .jpg."""
        result = optimizer.optimize_image_filename(sample_photo)
        assert result.endswith(".jpg")
        assert result == result.lower()
        assert "-" in result  # hyphens, not underscores or spaces
        assert "maui" in result
        assert "photography" in result
        # Should NOT contain spaces or uppercase
        assert " " not in result

    def test_optimize_image_filename_includes_location(self, optimizer, sample_photo):
        """Filename should include location words (kapalua)."""
        result = optimizer.optimize_image_filename(sample_photo)
        assert "kapalua" in result


# ──────────────────────── Titles & Descriptions ─────────────────────────────

class TestTitlesAndDescriptions:
    def test_generate_page_title_includes_site_name(self, optimizer, sample_photo):
        """Page title should include the business/site name."""
        result = optimizer.generate_page_title(sample_photo)
        assert "Maui Photo Co." in result

    def test_generate_page_title_includes_photo_title(self, optimizer, sample_photo):
        """Page title should include the photo's title."""
        result = optimizer.generate_page_title(sample_photo)
        assert "Golden Hour at Kapalua Bay" in result

    def test_generate_page_title_custom_site_name(self, optimizer, sample_photo):
        """Custom site_name should override config business name."""
        result = optimizer.generate_page_title(sample_photo, site_name="My Studio")
        assert "My Studio" in result

    def test_generate_meta_description_max_160_chars(self, optimizer, sample_photo):
        """Meta description must not exceed 160 characters."""
        result = optimizer.generate_meta_description(sample_photo)
        assert len(result) <= 160
        assert len(result) > 0

    def test_generate_meta_description_long_title_truncates_cleanly(self, optimizer):
        """A very long description should still respect the 160-char limit."""
        long_photo = Photo(
            id="ph-long",
            title="A" * 100,  # very long title
            category=PhotoCategory.SUNSET,
            tags=["sunset", "golden hour", "ocean waves", "tropical", "paradise"],
            location="Ka'anapali Beach, Maui",
        )
        result = optimizer.generate_meta_description(long_photo)
        assert len(result) <= 160


# ──────────────────────────── SEO Scoring ───────────────────────────────────

class TestSEOScoring:
    def test_seo_score_returns_0_to_100_with_issues(self, optimizer, sparse_photo):
        """A sparse photo should score low and list specific issues."""
        result = optimizer.seo_score(sparse_photo)
        assert "score" in result
        assert "issues" in result
        assert "recommendations" in result
        assert 0 <= result["score"] <= 100
        # A photo with no title, no tags, no location should have multiple issues
        assert len(result["issues"]) > 0
        assert len(result["recommendations"]) > 0

    def test_seo_score_perfect_score_with_all_fields(self, optimizer, sample_photo):
        """A well-populated photo should score 100 with no issues."""
        result = optimizer.seo_score(sample_photo)
        assert result["score"] == 100
        assert result["issues"] == []
        assert result["recommendations"] == []

    def test_seo_score_partial_when_missing_location(self, optimizer, sample_photo):
        """Removing location should drop the score below 100."""
        sample_photo.location = ""
        result = optimizer.seo_score(sample_photo)
        assert result["score"] < 100
        assert any("location" in issue.lower() for issue in result["issues"])

    def test_seo_score_partial_when_missing_tags(self, optimizer, sample_photo):
        """Removing tags should drop the score below 100."""
        sample_photo.tags = []
        result = optimizer.seo_score(sample_photo)
        assert result["score"] < 100
        assert any("keyword" in issue.lower() or "tag" in issue.lower() for issue in result["issues"])

    def test_seo_score_with_listing_data_description(self, optimizer, sample_photo):
        """Passing listing_data with a description should satisfy that check."""
        # Photo without title to trigger issues, but with listing description
        sample_photo.title = ""
        result = optimizer.seo_score(
            sample_photo,
            listing_data={"description": "A beautiful sunset over Kapalua Bay, Maui."},
        )
        # Still not perfect (no title), but description check should pass
        assert result["score"] < 100
        # The description issue should NOT be in the issues list
        assert not any("description" in issue.lower() for issue in result["issues"])