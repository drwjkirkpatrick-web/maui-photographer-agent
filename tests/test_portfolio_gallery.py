"""Tests for the portfolio gallery generator — HTML output, filters, layouts, export.

WHY: The portfolio gallery is the photographer's primary sales surface. These
tests guard the contract that generate_gallery() returns a self-contained HTML
document, that filter_photos() correctly narrows and sorts the catalog, and that
export_gallery_html() actually writes a file to disk. All tests run in mock_mode
so no real image files are required — the gallery uses inline SVG gradient
placeholders, which makes the suite hermetic and fast.
"""

import os
import tempfile
from datetime import date
from pathlib import Path

import pytest

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType
from maui_photo.modules.portfolio_gallery import PortfolioGallery, _MOCK_PHOTOS


# ─────────────────────────────── Fixtures ────────────────────────────────

@pytest.fixture
def gallery():
    """PortfolioGallery backed by a mock config (no real images needed)."""
    return PortfolioGallery(Config(mock_mode=True))


@pytest.fixture
def sample_photos():
    """A small mixed catalog exercising several categories and price points.

    NOTE: We import _MOCK_PHOTOS rather than redefine, so the tests stay in
    sync with the module's curated demo set. The dates are chosen so that
    date-sort ordering is deterministic and distinct from price ordering.
    """
    return list(_MOCK_PHOTOS)


@pytest.fixture
def custom_photos():
    """A hand-built set with known values for precise filter/sort assertions."""
    return [
        Photo(
            id="c-001",
            title="Alpha Wave",
            category=PhotoCategory.OCEAN,
            file_path="/photos/alpha.jpg",
            tags=["wave"],
            price=100.00,
            license_type=LicenseType.PRINT_ONLY,
            date_taken=date(2026, 1, 1),
            location="Makena, Maui",
            status="active",
        ),
        Photo(
            id="c-002",
            title="Bravo Sunset",
            category=PhotoCategory.SUNSET,
            file_path="/photos/bravo.jpg",
            tags=["sunset"],
            price=200.00,
            license_type=LicenseType.PRINT_ONLY,
            date_taken=date(2026, 3, 1),
            location="Lahaina, Maui",
            status="active",
        ),
        Photo(
            id="c-003",
            title="Charlie Reef",
            category=PhotoCategory.OCEAN,
            file_path="/photos/charlie.jpg",
            tags=["reef"],
            price=50.00,
            license_type=LicenseType.DIGITAL_DOWNLOAD,
            date_taken=date(2026, 2, 1),
            location="Molokini, Maui",
            status="active",
        ),
    ]


# ─────────────────────── generate_gallery / HTML shape ───────────────────

class TestGenerateGallery:
    def test_generate_gallery_returns_html_string(self, gallery, sample_photos):
        """generate_gallery must return a non-empty HTML document string."""
        out = gallery.generate_gallery(sample_photos, title="Maui Portfolio")
        assert isinstance(out, str)
        assert len(out) > 0
        # A real HTML document starts with <!DOCTYPE html>
        assert out.lstrip().lower().startswith("<!doctype html>")
        assert "</html>" in out.lower()

    def test_html_contains_masonry_layout_css(self, gallery, sample_photos):
        """Default masonry layout must emit the masonry CSS rules + data-layout."""
        out = gallery.generate_gallery(sample_photos, layout="masonry")
        assert 'data-layout="masonry"' in out
        # The CSS for masonry uses CSS columns.
        assert "column-count" in out

    def test_html_contains_lightbox_js(self, gallery, sample_photos):
        """The generated page must include the lightbox JS (keyboard nav, etc.)."""
        out = gallery.generate_gallery(sample_photos)
        # Lightbox container + JS hooks
        assert "pg-lightbox" in out
        assert "Escape" in out          # ESC-to-close handler
        assert "ArrowLeft" in out       # arrow nav
        assert "ArrowRight" in out

    def test_grid_layout_option(self, gallery, sample_photos):
        """layout='grid' must switch the data-layout attr and grid CSS."""
        out = gallery.generate_gallery(sample_photos, layout="grid")
        assert 'data-layout="grid"' in out
        assert "grid-template-columns" in out
        # Grid should NOT carry the masonry column-count rule for the grid
        # selector (masonry uses [data-layout="masonry"]).
        assert '[data-layout="grid"]' in out

    def test_slider_layout_option(self, gallery, sample_photos):
        """layout='slider' must produce a carousel container with scroll-snap."""
        out = gallery.generate_gallery(sample_photos, layout="slider")
        assert 'data-layout="slider"' in out
        assert "scroll-snap" in out
        assert "overflow-x" in out

    def test_mock_mode_uses_mock_photos(self, gallery):
        """In mock mode an empty photo list still yields a populated gallery."""
        out = gallery.generate_gallery([], title="Demo")
        # Every mock photo title should appear in the output.
        for p in _MOCK_PHOTOS:
            assert p.title in out, f"mock photo {p.title!r} missing from mock gallery"

    def test_gallery_has_lazy_loading(self, gallery, sample_photos):
        """Every card image must carry loading='lazy' for bandwidth efficiency."""
        out = gallery.generate_gallery(sample_photos)
        assert 'loading="lazy"' in out

    def test_gallery_has_category_filters(self, gallery, sample_photos):
        """The gallery must include category filter pills."""
        out = gallery.generate_gallery(sample_photos)
        assert "pg-filter-btn" in out
        assert 'data-category="all"' in out


# ─────────────────────────── filter_photos ───────────────────────────────

class TestFilterPhotos:
    def test_filter_by_category(self, gallery, custom_photos):
        """Filtering by OCEAN keeps only ocean photos."""
        ocean = gallery.filter_photos(custom_photos, category=PhotoCategory.OCEAN)
        assert len(ocean) == 2
        assert all(p.category is PhotoCategory.OCEAN for p in ocean)

    def test_filter_by_price_range(self, gallery, custom_photos):
        """Price range [60, 150] keeps the $100 and $50... wait, 50<60, so only $100."""
        mid = gallery.filter_photos(custom_photos, min_price=60, max_price=150)
        prices = [p.price for p in mid]
        assert prices == [100.00]
        # Inclusive bounds: a photo priced exactly at the boundary survives.
        exact = gallery.filter_photos(custom_photos, min_price=50, max_price=50)
        assert len(exact) == 1
        assert exact[0].price == 50.00

    def test_filter_sort_by_price(self, gallery, custom_photos):
        """sort_by='price' returns low-to-high ordering."""
        result = gallery.filter_photos(custom_photos, sort_by="price")
        prices = [p.price for p in result]
        assert prices == sorted(prices)
        assert prices[0] == 50.00
        assert prices[-1] == 200.00

    def test_filter_sort_by_title(self, gallery, custom_photos):
        """sort_by='title' returns alphabetical (case-insensitive) ordering."""
        result = gallery.filter_photos(custom_photos, sort_by="title")
        titles = [p.title for p in result]
        assert titles == sorted(titles, key=str.casefold)
        assert titles[0] == "Alpha Wave"

    def test_filter_sort_by_date_newest_first(self, gallery, custom_photos):
        """sort_by='date' returns newest photo first (reverse chronological)."""
        result = gallery.filter_photos(custom_photos, sort_by="date")
        dates = [p.date_taken for p in result]
        assert dates == sorted(dates, reverse=True)
        assert result[0].title == "Bravo Sunset"  # 2026-03-01, the newest

    def test_filter_does_not_mutate_input(self, gallery, custom_photos):
        """filter_photos must return a new list and leave the input untouched."""
        original_order = [p.id for p in custom_photos]
        _ = gallery.filter_photos(custom_photos, sort_by="price")
        assert [p.id for p in custom_photos] == original_order, "input was mutated"

    def test_filter_combined_category_and_price(self, gallery, custom_photos):
        """Category + price filters compose."""
        result = gallery.filter_photos(
            custom_photos,
            category=PhotoCategory.OCEAN,
            min_price=60,
        )
        assert len(result) == 1
        assert result[0].id == "c-001"  # $100 ocean, not the $50 ocean


# ─────────────────────── nav, cards, featured, export ────────────────────

class TestComponents:
    def test_generate_category_nav_has_all_categories(self, gallery, sample_photos):
        """Category nav must include an 'All' pill plus one pill per present category."""
        nav = gallery.generate_category_nav(sample_photos)
        assert 'data-category="all"' in nav
        present = {p.category.value for p in sample_photos}
        for cat in present:
            assert f'data-category="{cat}"' in nav, f"missing nav pill for {cat}"

    def test_generate_category_nav_omits_empty_categories(self, gallery):
        """Categories with zero photos must NOT get a pill (no dead filters)."""
        single = [Photo(id="x", title="X", category=PhotoCategory.OCEAN)]
        nav = gallery.generate_category_nav(single)
        assert 'data-category="sunset"' not in nav
        assert 'data-category="ocean"' in nav

    def test_generate_photo_card_contains_title(self, gallery, sample_photos):
        """A photo card must embed the photo's title (escaped)."""
        photo = sample_photos[0]
        card = gallery.generate_photo_card(photo)
        assert photo.title in card
        assert 'class="pg-card"' in card
        assert 'loading="lazy"' in card
        # data-category must match the photo's category for JS filtering.
        assert f'data-category="{photo.category.value}"' in card

    def test_generate_photo_card_escapes_html(self, gallery):
        """Titles with HTML special chars must be escaped to prevent breakage/XSS."""
        sneaky = Photo(
            id="x", title='<script>alert(1)</script>', category=PhotoCategory.OTHER
        )
        card = gallery.generate_photo_card(sneaky)
        assert "<script>" not in card  # raw tag must not survive
        assert "&lt;script&gt;" in card  # escaped form present

    def test_generate_featured_section_returns_html(self, gallery, sample_photos):
        """Featured section must render a 'Best of Maui' strip with tiles."""
        feat = gallery.generate_featured_section(sample_photos, count=3)
        assert "Best of Maui" in feat
        assert "pg-featured" in feat
        # count=3 → 3 tiles
        assert feat.count("pg-tile") == 3

    def test_generate_featured_section_empty_photos(self, gallery):
        """No photos → no featured section (empty string), keeping page clean."""
        assert gallery.generate_featured_section([]) == ""


# ─────────────────────────── export to file ──────────────────────────────

class TestExport:
    def test_export_gallery_html_writes_file(self, gallery, sample_photos, tmp_path):
        """export_gallery_html must write a valid HTML file and return its path."""
        out_file = tmp_path / "subdir" / "portfolio.html"  # nested dir → must be created
        returned = gallery.export_gallery_html(
            sample_photos, str(out_file), title="Exported"
        )
        assert returned == str(out_file)
        assert out_file.exists()
        content = out_file.read_text(encoding="utf-8")
        assert "<!doctype html>" in content.lower()
        assert "Exported" in content

    def test_export_gallery_html_creates_parent_dirs(self, gallery, sample_photos, tmp_path):
        """Parent directories that don't exist yet must be auto-created."""
        deep = tmp_path / "a" / "b" / "c" / "gallery.html"
        gallery.export_gallery_html(sample_photos, str(deep))
        assert deep.exists()