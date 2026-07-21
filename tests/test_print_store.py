"""Tests for PrintStore — shopping cart, checkout, store settings, pricing, HTML.

WHY: The print store is the revenue surface of the site. These tests verify:
  1. Cart CRUD: add (incl. merge), update (incl. auto-remove at qty<=0), remove
  2. Cart totals: subtotal, shipping (flat + per-item), tax, grand total
  3. Store settings round-trip (set/get, default fallback)
  4. Print size pricing is sourced from config.pricing_defaults (anti-tamper)
  5. Checkout converts a cart into a DRAFT Order via OrderWorkflow and clears
     the cart afterward
  6. HTML generation produces well-formed storefront + cart fragments

All tests run in mock_mode (in-memory SQLite). Each test method gets a fresh
PrintStore instance via the fixture, so there's zero cross-test contamination
and no temp files to clean up.
"""

from datetime import date, datetime

import pytest

from maui_photo.core.config import Config
from maui_photo.core.types import (
    LicenseType,
    Order,
    OrderStatus,
    Photo,
    PhotoCategory,
)
from maui_photo.modules.inventory import InventoryManager
from maui_photo.modules.order_workflow import OrderWorkflow
from maui_photo.modules.print_store import PrintStore


# ──────────────────────────── Test Fixtures ──────────────────────────────


@pytest.fixture
def config() -> Config:
    """A Config with mock_mode=True (in-memory SQLite)."""
    return Config(mock_mode=True)


@pytest.fixture
def inventory(config: Config):
    """A fresh in-memory InventoryManager (auto-closes)."""
    m = InventoryManager(config)
    yield m
    m.close()


@pytest.fixture
def orders(config: Config):
    """A fresh in-memory OrderWorkflow."""
    wf = OrderWorkflow(config)
    yield wf
    wf.close()


@pytest.fixture
def store(config: Config):
    """A standalone PrintStore (no inventory/orders wired) for cart-only tests."""
    s = PrintStore(config)
    yield s
    s.close()


@pytest.fixture
def full_store(config: Config, inventory: InventoryManager, orders: OrderWorkflow):
    """A PrintStore wired to both inventory + orders for checkout tests."""
    s = PrintStore(config, inventory=inventory, orders=orders)
    yield s
    s.close()


def _make_photo(
    pid: str = "p1",
    title: str = "Maui Sunset",
    category: PhotoCategory = PhotoCategory.SUNSET,
    price: float = 45.0,
    location: str = "Ka'anapali Beach, Maui",
) -> Photo:
    """Helper: build a fully-populated Photo for tests."""
    return Photo(
        id=pid,
        title=title,
        category=category,
        file_path=f"/photos/{pid}.jpg",
        tags=["maui", "sunset"],
        price=price,
        license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2024, 7, 15),
        location=location,
        status="listed",
        created_at=datetime(2024, 7, 20, 10, 30, 0),
    )


# ──────────────────────────── Add to Cart ─────────────────────────────────


class TestAddToCart:
    def test_add_to_cart_basic(self, store: PrintStore):
        """Adding a valid size should succeed and report the right cart_count + item_total."""
        res = store.add_to_cart("sess-1", "p1", "8x10", quantity=2)
        assert res["success"] is True
        # 2 units of 8x10 at $45 = $90
        assert res["item_total"] == 90.0
        assert res["cart_count"] == 2

    def test_add_to_cart_price_from_config(self, store: PrintStore, config: Config):
        """The price must come from config.pricing_defaults, not the caller."""
        res = store.add_to_cart("sess-1", "p1", "16x20", quantity=1)
        expected = config.pricing_defaults["16x20"]
        assert res["success"] is True
        assert res["item_total"] == expected

    def test_add_to_cart_merges_same_size(self, store: PrintStore):
        """Adding the same photo+size twice should merge into one line, not duplicate."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=1)
        res = store.add_to_cart("sess-1", "p1", "8x10", quantity=2)
        assert res["success"] is True
        # Merged: 1 + 2 = 3 units
        assert res["cart_count"] == 3
        # item_total is the line's new total (3 * $45 = $135)
        assert res["item_total"] == 135.0
        # And the underlying cart has exactly one line.
        cart = store.get_cart("sess-1")
        assert len(cart["items"]) == 1

    def test_add_to_cart_unknown_size_refused(self, store: PrintStore):
        """An unknown print size should be refused (no $0 items)."""
        res = store.add_to_cart("sess-1", "p1", "99x99", quantity=1)
        assert res["success"] is False
        assert res["cart_count"] == 0

    def test_add_to_cart_zero_quantity_refused(self, store: PrintStore):
        """quantity <= 0 should be refused."""
        res = store.add_to_cart("sess-1", "p1", "8x10", quantity=0)
        assert res["success"] is False

    def test_add_multiple_items_to_cart(self, store: PrintStore):
        """Adding several different photos/sizes should all land in the cart."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=1)     # $45 * 1 = $45
        store.add_to_cart("sess-1", "p1", "16x20", quantity=2)    # $125 * 2 = $250
        store.add_to_cart("sess-1", "p2", "4x6", quantity=3)      # $15 * 3 = $45
        cart = store.get_cart("sess-1")
        assert len(cart["items"]) == 3
        assert cart["item_count"] == 6
        # 45 + 250 + 45 = 340
        assert cart["subtotal"] == 340.0


# ──────────────────────────── Remove / Update ─────────────────────────────


class TestRemoveAndUpdate:
    def test_remove_from_cart(self, store: PrintStore):
        """Removing a line by SKU should drop it from the cart."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=1)
        cart = store.get_cart("sess-1")
        sku = cart["items"][0]["sku"]

        res = store.remove_from_cart("sess-1", sku)
        assert res["success"] is True
        assert res["cart_count"] == 0
        assert len(store.get_cart("sess-1")["items"]) == 0

    def test_remove_from_cart_wrong_session_noop(self, store: PrintStore):
        """A SKU scoped to one session must not be removable from another."""
        store.add_to_cart("sess-A", "p1", "8x10", quantity=1)
        sku = store.get_cart("sess-A")["items"][0]["sku"]

        # Try to remove it from a different session — should fail safely.
        res = store.remove_from_cart("sess-B", sku)
        assert res["success"] is False
        # Original cart untouched.
        assert store.get_cart("sess-A")["item_count"] == 1

    def test_update_cart_quantity(self, store: PrintStore):
        """Updating quantity should change the line's quantity and totals."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=1)
        sku = store.get_cart("sess-1")["items"][0]["sku"]

        res = store.update_cart_quantity("sess-1", sku, 4)
        assert res["success"] is True
        assert res["cart_count"] == 4
        # 4 * $45 = $180
        assert res["item_total"] == 180.0

        cart = store.get_cart("sess-1")
        assert cart["items"][0]["quantity"] == 4

    def test_update_cart_quantity_zero_removes(self, store: PrintStore):
        """Setting quantity to 0 should remove the line entirely."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=2)
        sku = store.get_cart("sess-1")["items"][0]["sku"]

        res = store.update_cart_quantity("sess-1", sku, 0)
        assert res["success"] is True
        assert res["cart_count"] == 0
        assert len(store.get_cart("sess-1")["items"]) == 0


# ──────────────────────────── Get Cart / Totals ───────────────────────────


class TestGetCart:
    def test_get_cart_empty(self, store: PrintStore):
        """An empty cart should return zero totals and an empty item list."""
        cart = store.get_cart("sess-empty")
        assert cart["items"] == []
        assert cart["subtotal"] == 0.0
        assert cart["shipping"] == 0.0
        assert cart["tax"] == 0.0
        assert cart["total"] == 0.0
        assert cart["item_count"] == 0

    def test_get_cart_returns_correct_totals(self, store: PrintStore):
        """Totals should reflect subtotal + flat shipping + configured tax rate."""
        # 2 × 8x10 @ $45 = $90 subtotal
        store.add_to_cart("sess-1", "p1", "8x10", quantity=2)
        cart = store.get_cart("sess-1")

        assert cart["subtotal"] == 90.0
        # Default flat shipping from _DEFAULT_STORE_SETTINGS = $8.95
        assert cart["shipping"] == 8.95
        # Default tax_rate = 4% → 90 * 0.04 = 3.6
        assert cart["tax"] == pytest.approx(3.6, abs=0.01)
        # total = subtotal + shipping + tax
        assert cart["total"] == pytest.approx(90.0 + 8.95 + 3.6, abs=0.01)
        assert cart["item_count"] == 2


# ──────────────────────────── Store Settings ──────────────────────────────


class TestStoreSettings:
    def test_set_and_get_store_setting(self, store: PrintStore):
        """A set value should be retrievable, and overwrite a prior value."""
        store.set_store_setting("currency_symbol", "€")
        assert store.get_store_setting("currency_symbol") == "€"

        store.set_store_setting("currency_symbol", "$")
        assert store.get_store_setting("currency_symbol") == "$"

    def test_get_store_setting_default(self, store: PrintStore):
        """A missing key should return the provided default, not raise."""
        assert store.get_store_setting("nonexistent_key", "fallback") == "fallback"
        # And empty default
        assert store.get_store_setting("nonexistent_key") == ""

    def test_default_settings_seeded(self, store: PrintStore):
        """The default store settings should be present right after init."""
        assert store.get_store_setting("currency") == "USD"
        assert store.get_store_setting("tax_rate") == "0.04"
        assert store.get_store_setting("shipping_flat_rate") == "8.95"


# ──────────────────────────── Shipping & Tax ──────────────────────────────


class TestShippingAndTax:
    def test_calculate_shipping_empty(self, store: PrintStore):
        """No items → no shipping."""
        assert store.calculate_shipping([]) == 0.0

    def test_calculate_shipping_flat_rate(self, store: PrintStore):
        """With items, shipping = flat rate (+ per-item * qty)."""
        items = [{"quantity": 1}, {"quantity": 2}]
        # Default flat = $8.95, per_item = $0.00 → 8.95 + 0 = 8.95
        assert store.calculate_shipping(items) == 8.95

    def test_calculate_shipping_with_per_item(self, store: PrintStore):
        """When per-item shipping is configured, it should be added."""
        store.set_store_setting("shipping_per_item", "1.50")
        items = [{"quantity": 1}, {"quantity": 2}]  # total_qty = 3
        # 8.95 + 1.50 * 3 = 13.45
        assert store.calculate_shipping(items) == 13.45

    def test_calculate_tax_zero_subtotal(self, store: PrintStore):
        """Tax on a zero subtotal should be zero."""
        assert store.calculate_tax(0.0) == 0.0

    def test_calculate_tax_default_rate(self, store: PrintStore):
        """Default tax_rate (4%) applied to subtotal."""
        # 100 * 0.04 = 4.0
        assert store.calculate_tax(100.0) == 4.0

    def test_calculate_tax_custom_rate(self, store: PrintStore):
        """A custom tax_rate setting should be honored."""
        store.set_store_setting("tax_rate", "0.06")
        # 100 * 0.06 = 6.0
        assert store.calculate_tax(100.0) == 6.0


# ──────────────────────────── Print Sizes ─────────────────────────────────


class TestPrintSizes:
    def test_get_print_sizes_for_photo_returns_all_configured(
        self, store: PrintStore, config: Config
    ):
        """Every size in config.pricing_defaults should appear, with its price."""
        photo = _make_photo()
        sizes = store.get_print_sizes_for_photo(photo)

        # Same count as pricing_defaults.
        assert len(sizes) == len(config.pricing_defaults)
        # Each entry has the expected shape and the right price.
        size_map = {s["size"]: s for s in sizes}
        for size_name, price in config.pricing_defaults.items():
            assert size_name in size_map
            assert size_map[size_name]["price"] == price
            assert "in_stock" in size_map[size_name]

    def test_get_print_sizes_default_in_stock_without_inventory(
        self, store: PrintStore
    ):
        """With no InventoryManager wired in, all sizes should report in_stock=True."""
        photo = _make_photo()
        sizes = store.get_print_sizes_for_photo(photo)
        assert all(s["in_stock"] for s in sizes)


# ──────────────────────────── Checkout ────────────────────────────────────


class TestCheckout:
    def test_checkout_creates_order(self, full_store: PrintStore, orders: OrderWorkflow):
        """Checkout should convert a cart into a DRAFT Order with correct totals."""
        full_store.add_to_cart("sess-1", "p1", "8x10", quantity=2)

        res = full_store.checkout(
            "sess-1",
            customer_name="Jane Doe",
            customer_email="jane@example.com",
            shipping_address="123 Beach Rd, Lahaina, HI 96761",
        )

        # Order was created.
        assert res["order_id"].startswith("ord-")
        assert res["status"] == OrderStatus.DRAFT.value
        # 2 × $45 = $90 items total.
        assert res["total"] == 90.0
        assert res["subtotal"] == 90.0
        # grand_total = subtotal + shipping + tax
        assert res["grand_total"] == pytest.approx(90.0 + 8.95 + 3.6, abs=0.01)
        assert res["item_count"] == 2

        # The order is retrievable from OrderWorkflow.
        order = orders.get_order(res["order_id"])
        assert order is not None
        assert order.customer_name == "Jane Doe"
        assert order.customer_email == "jane@example.com"
        assert order.shipping_address == "123 Beach Rd, Lahaina, HI 96761"
        assert len(order.items) == 1  # one line (same photo+size merged)
        assert order.items[0].quantity == 2

    def test_checkout_clears_cart(self, full_store: PrintStore):
        """After checkout, the session's cart should be empty."""
        full_store.add_to_cart("sess-1", "p1", "8x10", quantity=1)
        full_store.checkout("sess-1", "Jane", "jane@example.com")
        cart = full_store.get_cart("sess-1")
        assert cart["items"] == []
        assert cart["item_count"] == 0

    def test_checkout_with_multiple_items(self, full_store: PrintStore, orders: OrderWorkflow):
        """Checkout with multiple distinct lines should create one order with all of them."""
        full_store.add_to_cart("sess-1", "p1", "8x10", quantity=2)     # $45 * 2 = $90
        full_store.add_to_cart("sess-1", "p2", "16x20", quantity=1)    # $125
        full_store.add_to_cart("sess-1", "p3", "4x6", quantity=5)      # $15 * 5 = $75

        res = full_store.checkout("sess-1", "John", "john@example.com")

        # 90 + 125 + 75 = 290
        assert res["subtotal"] == 290.0
        assert res["total"] == 290.0
        assert res["item_count"] == 8  # 2 + 1 + 5

        order = orders.get_order(res["order_id"])
        assert order is not None
        assert len(order.items) == 3
        # Verify the per-line items survived with correct quantities.
        qty_by_size = {item.print_size: item.quantity for item in order.items}
        assert qty_by_size == {"8x10": 2, "16x20": 1, "4x6": 5}

    def test_checkout_empty_cart_raises(self, full_store: PrintStore):
        """Checkout on an empty cart should raise ValueError."""
        with pytest.raises(ValueError, match="empty"):
            full_store.checkout("sess-empty", "Jane", "jane@example.com")

    def test_checkout_without_orders_raises(self, store: PrintStore):
        """Checkout on a store with no OrderWorkflow should raise a clear error."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=1)
        with pytest.raises(ValueError, match="OrderWorkflow"):
            store.checkout("sess-1", "Jane", "jane@example.com")


# ──────────────────────────── HTML Generation ─────────────────────────────


class TestHTMLGeneration:
    def test_generate_store_page_returns_html(self, store: PrintStore):
        """generate_store_page should return a complete HTML document."""
        html_str = store.generate_store_page()
        assert html_str.startswith("<!DOCTYPE html>")
        assert "<html" in html_str
        assert "</html>" in html_str
        # Should contain the key structural elements.
        assert 'id="product-grid"' in html_str
        assert 'id="cart-drawer"' in html_str
        assert 'id="cart-toggle"' in html_str
        assert "add-to-cart-btn" in html_str
        # Should include the CSS and JS inline.
        assert "<style>" in html_str
        assert "<script>" in html_str

    def test_generate_store_page_with_mock_products(self, store: PrintStore):
        """With no inventory/photos, mock products should be rendered."""
        html_str = store.generate_store_page()
        # The mock photo titles should appear. html.escape() turns the
        # apostrophe in "Ka'anapali" into &#x27;, so check for the escaped form
        # — and verify the raw, unescaped form does NOT appear (proves escaping
        # ran, not just that the string is somewhere in the page).
        assert "Ka&#x27;anapali Sunset" in html_str
        assert "Hana Coastline" in html_str
        assert "Haleakala Crater Dawn" in html_str
        assert "Ka'anapali Sunset" not in html_str  # raw form escaped away

    def test_generate_store_page_with_provided_photos(self, store: PrintStore):
        """When photos are passed in, they should be used instead of mocks."""
        photos = [_make_photo(pid="custom-1", title="My Custom Print")]
        html_str = store.generate_store_page(photos=photos)
        assert "My Custom Print" in html_str
        # Mocks should NOT appear.
        assert "Ka'anapali Sunset" not in html_str

    def test_generate_store_page_escapes_titles(self, store: PrintStore):
        """Photo titles with HTML metacharacters should be escaped."""
        evil = _make_photo(pid="x", title='<script>alert("xss")</script>')
        html_str = store.generate_store_page(photos=[evil])
        # The raw script tag must NOT appear; the escaped form should.
        assert "<script>alert(" not in html_str
        assert "&lt;script&gt;" in html_str

    def test_generate_cart_html_returns_html(self, store: PrintStore):
        """generate_cart_html should return HTML for the cart contents."""
        store.add_to_cart("sess-1", "p1", "8x10", quantity=1)
        cart_html = store.generate_cart_html("sess-1")
        assert "cart-line" in cart_html
        assert "Subtotal" in cart_html
        assert "Total" in cart_html
        assert "Checkout" in cart_html

    def test_generate_cart_html_empty(self, store: PrintStore):
        """An empty cart should render an empty-state message."""
        cart_html = store.generate_cart_html("sess-empty")
        assert "empty" in cart_html.lower()

    def test_generate_store_css_returns_css(self, store: PrintStore):
        """generate_store_css should return a non-empty CSS string."""
        css = store.generate_store_css()
        assert len(css) > 100
        assert ".product-card" in css
        assert ".cart-drawer" in css

    def test_generate_store_js_returns_js(self, store: PrintStore):
        """generate_store_js should return a non-empty JS string."""
        js = store.generate_store_js()
        assert len(js) > 100
        assert "addEventListener" in js
        assert "/store/cart" in js


# ──────────────────────────── Inventory Integration ───────────────────────


class TestInventoryIntegration:
    def test_print_sizes_reflect_inventory_stock(
        self, config: Config, inventory: InventoryManager
    ):
        """When an InventoryManager reports a size out of stock, in_stock=False."""
        from maui_photo.core.types import InventoryItem

        # Add a photo to inventory.
        photo = _make_photo(pid="p1")
        inventory.add_photo(photo)

        # Add an 8x10 SKU with stock=0 (out of stock) and a 16x20 with stock=5.
        inventory.add_inventory_item(
            InventoryItem(
                photo_id="p1", sku="SKU-8x10", print_size="8x10",
                stock=0, price=45.0,
            )
        )
        inventory.add_inventory_item(
            InventoryItem(
                photo_id="p1", sku="SKU-16x20", print_size="16x20",
                stock=5, price=125.0,
            )
        )

        store = PrintStore(config, inventory=inventory)
        try:
            sizes = store.get_print_sizes_for_photo(photo)
            size_map = {s["size"]: s for s in sizes}
            assert size_map["8x10"]["in_stock"] is False
            assert size_map["16x20"]["in_stock"] is True
            # Sizes with no inventory row at all default to in_stock=True.
            assert size_map["4x6"]["in_stock"] is True
        finally:
            store.close()