"""Tests for the SQLite-backed InventoryManager.

WHY: Inventory persistence is the foundation every other module (orders,
attribution, dashboard) builds on, so it gets the most thorough test suite in
the project. We run entirely in mock_mode (in-memory SQLite) so the tests are
hermetic — no filesystem state, no cleanup, and they can run in parallel.

NOTE: Each test creates a fresh InventoryManager via the fixture, so there is
no cross-test contamination. Because the DB is :memory:, it is GC'd the moment
the manager goes out of scope.
"""

import csv
import tempfile
from datetime import datetime, date
from pathlib import Path
from typing import Generator

import pytest

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, InventoryItem, LicenseType
from maui_photo.modules.inventory import InventoryManager


# ───────────────────────────── Fixtures ──────────────────────────────────────

@pytest.fixture
def cfg() -> Config:
    """A mock-mode config — drives the manager to use :memory: SQLite."""
    return Config(mock_mode=True)


@pytest.fixture
def mgr(cfg: Config) -> Generator[InventoryManager, None, None]:
    """A fresh in-memory manager per test. Auto-closes after the test."""
    m = InventoryManager(cfg)
    yield m
    m.close()


def _make_photo(
    pid: str = "p1",
    title: str = "Maui Sunset",
    category: PhotoCategory = PhotoCategory.SUNSET,
    price: float = 45.0,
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
        location="Ka'anapali Beach, Maui",
        exif_data={"camera": "Sony A7IV", "iso": 100, "focal_length": "24mm"},
        status="listed",
        created_at=datetime(2024, 7, 20, 10, 30, 0),
        supplemental_info={"edition": "open"},
    )


def _make_item(
    sku: str = "SKU-001",
    photo_id: str = "p1",
    print_size: str = "8x10",
    stock: int = 10,
    price: float = 45.0,
    low_stock_threshold: int = 3,
) -> InventoryItem:
    """Helper: build an InventoryItem for tests."""
    return InventoryItem(
        photo_id=photo_id,
        sku=sku,
        print_size=print_size,
        stock=stock,
        price=price,
        sold_count=0,
        low_stock_threshold=low_stock_threshold,
    )


# ───────────────────────────── Photos ────────────────────────────────────────

class TestPhotoCRUD:
    """Add / get / update / list photos."""

    def test_add_and_get_photo_roundtrip(self, mgr: InventoryManager):
        # Add a fully-populated photo, then read it back and verify every
        # field survives the SQLite ↔ dataclass roundtrip.
        photo = _make_photo()
        mgr.add_photo(photo)

        fetched = mgr.get_photo("p1")
        assert fetched is not None
        assert fetched.id == "p1"
        assert fetched.title == "Maui Sunset"
        assert fetched.category == PhotoCategory.SUNSET
        assert fetched.tags == ["maui", "sunset"]
        assert fetched.price == 45.0
        assert fetched.license_type == LicenseType.PRINT_ONLY
        assert fetched.date_taken == date(2024, 7, 15)
        assert fetched.location == "Ka'anapali Beach, Maui"
        assert fetched.exif_data == {"camera": "Sony A7IV", "iso": 100, "focal_length": "24mm"}
        assert fetched.status == "listed"
        assert fetched.created_at == datetime(2024, 7, 20, 10, 30, 0)
        assert fetched.supplemental_info == {"edition": "open"}

    def test_get_photo_missing_returns_none(self, mgr: InventoryManager):
        assert mgr.get_photo("does-not-exist") is None

    def test_update_photo_fields(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo())
        # Flip status and price in one call.
        mgr.update_photo("p1", status="active", price=55.0)
        fetched = mgr.get_photo("p1")
        assert fetched is not None
        assert fetched.status == "active"
        assert fetched.price == 55.0

    def test_update_photo_rejects_unknown_field(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo())
        with pytest.raises(ValueError, match="Unknown photo fields"):
            mgr.update_photo("p1", malicious_column="x")

    def test_list_photos_category_filter(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo("p1", "Ocean Wave", PhotoCategory.OCEAN))
        mgr.add_photo(_make_photo("p2", "Sunset Glow", PhotoCategory.SUNSET))
        mgr.add_photo(_make_photo("p3", "Beach Day", PhotoCategory.BEACH))

        ocean = mgr.list_photos(category=PhotoCategory.OCEAN)
        assert len(ocean) == 1
        assert ocean[0].id == "p1"

        sunsets = mgr.list_photos(category=PhotoCategory.SUNSET)
        assert len(sunsets) == 1
        assert sunsets[0].id == "p2"

    def test_list_photos_search(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo("p1", "Maui Sunset", PhotoCategory.SUNSET))
        mgr.add_photo(_make_photo("p2", "Big Wave", PhotoCategory.OCEAN))
        mgr.add_photo(_make_photo("p3", "Evening Sunset", PhotoCategory.SUNSET))

        # Search is case-insensitive and substring-matching.
        results = mgr.list_photos(search="sunset")
        titles = {p.id for p in results}
        assert "p1" in titles
        assert "p3" in titles
        assert "p2" not in titles

    def test_list_photos_category_and_search_combined(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo("p1", "Maui Sunset", PhotoCategory.SUNSET))
        mgr.add_photo(_make_photo("p2", "Evening Sunset", PhotoCategory.SUNSET))
        mgr.add_photo(_make_photo("p3", "Sunset Bay", PhotoCategory.OCEAN))

        results = mgr.list_photos(category=PhotoCategory.SUNSET, search="maui")
        assert len(results) == 1
        assert results[0].id == "p1"

    def test_list_photos_empty_returns_empty_list(self, mgr: InventoryManager):
        assert mgr.list_photos() == []


# ───────────────────────────── Inventory items ───────────────────────────────

class TestInventoryItems:
    """Add / get / stock / value / low-stock reporting."""

    def test_add_and_get_stock(self, mgr: InventoryManager):
        item = _make_item(sku="SKU-100", stock=12, price=45.0)
        mgr.add_inventory_item(item)

        fetched = mgr.get_stock("SKU-100")
        assert fetched is not None
        assert fetched.sku == "SKU-100"
        assert fetched.stock == 12
        assert fetched.price == 45.0

    def test_get_stock_missing_returns_none(self, mgr: InventoryManager):
        assert mgr.get_stock("nope") is None

    def test_get_items_for_photo(self, mgr: InventoryManager):
        # One photo with multiple print-size SKUs.
        mgr.add_inventory_item(_make_item(sku="A", photo_id="p1", print_size="8x10"))
        mgr.add_inventory_item(_make_item(sku="B", photo_id="p1", print_size="16x20"))
        mgr.add_inventory_item(_make_item(sku="C", photo_id="p2", print_size="8x10"))

        items = mgr.get_items_for_photo("p1")
        assert len(items) == 2
        skus = {i.sku for i in items}
        assert skus == {"A", "B"}

    def test_update_stock_logs_to_inventory_log(self, mgr: InventoryManager):
        mgr.add_inventory_item(_make_item(sku="LOG-1", stock=10))
        mgr.update_stock("LOG-1", new_stock=7, reason="restock")

        # The stock should be updated.
        fetched = mgr.get_stock("LOG-1")
        assert fetched is not None
        assert fetched.stock == 7

        # And a log row should exist with the right transition.
        from maui_photo.modules.inventory import InventoryManager as IM  # local import for clarity
        rows = mgr._conn.execute(
            "SELECT * FROM inventory_log WHERE sku = ? ORDER BY id",
            ("LOG-1",),
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["action"] == "restock"
        assert rows[0]["old_stock"] == 10
        assert rows[0]["new_stock"] == 7
        assert rows[0]["timestamp"] is not None and rows[0]["timestamp"] != ""

    def test_update_stock_missing_sku_raises(self, mgr: InventoryManager):
        with pytest.raises(KeyError):
            mgr.update_stock("ghost", new_stock=5)

    def test_low_stock_report(self, mgr: InventoryManager):
        # Two low-stock items, one healthy, one digital (excluded).
        mgr.add_inventory_item(_make_item(sku="LOW-1", stock=2, low_stock_threshold=3))
        mgr.add_inventory_item(_make_item(sku="LOW-2", stock=0, low_stock_threshold=5))
        mgr.add_inventory_item(_make_item(sku="OK-1", stock=20, low_stock_threshold=3))
        mgr.add_inventory_item(
            _make_item(sku="DIG-1", print_size="digital_only", stock=-1, low_stock_threshold=3)
        )

        report = mgr.low_stock_report()
        skus = {i.sku for i in report}
        assert "LOW-1" in skus
        assert "LOW-2" in skus
        assert "OK-1" not in skus
        assert "DIG-1" not in skus  # digital items are never low-stock

    def test_total_inventory_value(self, mgr: InventoryManager):
        # 8x10 @ $45 with stock 10 = $450
        mgr.add_inventory_item(_make_item(sku="V1", stock=10, price=45.0))
        # 16x20 @ $125 with stock 4 = $500
        mgr.add_inventory_item(_make_item(sku="V2", stock=4, price=125.0))
        # Digital — excluded from value calc.
        mgr.add_inventory_item(
            _make_item(sku="D1", print_size="digital_only", stock=-1, price=35.0)
        )

        total = mgr.total_inventory_value()
        assert total == pytest.approx(950.0)  # 450 + 500

    def test_total_inventory_value_empty(self, mgr: InventoryManager):
        assert mgr.total_inventory_value() == 0.0


# ───────────────────────────── mark_sold ─────────────────────────────────────

class TestMarkSold:
    """Selling should decrement stock, increment sold_count, and log."""

    def test_mark_sold_decrements_and_increments(self, mgr: InventoryManager):
        mgr.add_inventory_item(_make_item(sku="S1", stock=10, price=45.0))
        mgr.mark_sold("S1", quantity=3)

        fetched = mgr.get_stock("S1")
        assert fetched is not None
        assert fetched.stock == 7       # 10 - 3
        assert fetched.sold_count == 3  # 0 + 3

    def test_mark_sold_logs(self, mgr: InventoryManager):
        mgr.add_inventory_item(_make_item(sku="S2", stock=5))
        mgr.mark_sold("S2", quantity=2)

        rows = mgr._conn.execute(
            "SELECT * FROM inventory_log WHERE sku = ?", ("S2",)
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["action"] == "sold"
        assert rows[0]["old_stock"] == 5
        assert rows[0]["new_stock"] == 3

    def test_mark_sold_digital_keeps_stock(self, mgr: InventoryManager):
        # Digital items have stock == -1 (unlimited). Selling must not change
        # stock but must still bump sold_count.
        mgr.add_inventory_item(
            _make_item(sku="DIG-S", print_size="digital_only", stock=-1, price=35.0)
        )
        mgr.mark_sold("DIG-S", quantity=5)

        fetched = mgr.get_stock("DIG-S")
        assert fetched is not None
        assert fetched.stock == -1       # unchanged
        assert fetched.sold_count == 5   # still tracked

    def test_mark_sold_oversell_raises(self, mgr: InventoryManager):
        mgr.add_inventory_item(_make_item(sku="S3", stock=2))
        with pytest.raises(ValueError, match="Cannot sell"):
            mgr.mark_sold("S3", quantity=5)

    def test_mark_sold_nonpositive_quantity_raises(self, mgr: InventoryManager):
        mgr.add_inventory_item(_make_item(sku="S4", stock=10))
        with pytest.raises(ValueError):
            mgr.mark_sold("S4", quantity=0)
        with pytest.raises(ValueError):
            mgr.mark_sold("S4", quantity=-1)


# ───────────────────────────── CSV import / export ───────────────────────────

class TestCsvIO:
    """import_from_csv / export_to_csv roundtrip."""

    def test_import_export_roundtrip(self, mgr: InventoryManager, tmp_path: Path):
        # Seed some items directly, export them, then re-import into a fresh
        # manager and confirm the data matches.
        mgr.add_inventory_item(_make_item(sku="C1", photo_id="p1", print_size="8x10", stock=10, price=45.0))
        mgr.add_inventory_item(_make_item(sku="C2", photo_id="p1", print_size="16x20", stock=5, price=125.0))
        mgr.add_inventory_item(_make_item(sku="C3", photo_id="p2", print_size="4x6", stock=20, price=15.0))

        export_path = tmp_path / "export.csv"
        exported = mgr.export_to_csv(str(export_path))
        assert exported == 3
        assert export_path.exists()

        # Import into a fresh manager to verify the file is self-describing.
        fresh = InventoryManager(Config(mock_mode=True))
        imported = fresh.import_from_csv(str(export_path))
        assert imported == 3

        # Spot-check a couple of items.
        c1 = fresh.get_stock("C1")
        assert c1 is not None
        assert c1.photo_id == "p1"
        assert c1.print_size == "8x10"
        assert c1.stock == 10
        assert c1.price == 45.0

        c3 = fresh.get_stock("C3")
        assert c3 is not None
        assert c3.photo_id == "p2"
        assert c3.stock == 20
        fresh.close()

    def test_import_from_csv_returns_count(self, mgr: InventoryManager, tmp_path: Path):
        # Write a CSV by hand with exactly 4 rows + header.
        csv_path = tmp_path / "in.csv"
        with open(csv_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sku", "photo_id", "print_size", "stock", "price", "sold_count", "low_stock_threshold"])
            w.writerow(["X1", "p1", "8x10", 10, 45.0, 0, 3])
            w.writerow(["X2", "p1", "16x20", 5, 125.0, 1, 2])
            w.writerow(["X3", "p2", "4x6", 20, 15.0, 0, 5])
            w.writerow(["X4", "p2", "digital_only", -1, 35.0, 12, 3])

        count = mgr.import_from_csv(str(csv_path))
        assert count == 4
        x4 = mgr.get_stock("X4")
        assert x4 is not None
        assert x4.stock == -1

    def test_export_empty_db(self, mgr: InventoryManager, tmp_path: Path):
        out = tmp_path / "empty.csv"
        count = mgr.export_to_csv(str(out))
        assert count == 0
        # The file should still exist with just the header row.
        assert out.exists()
        with open(out) as f:
            lines = f.readlines()
        assert len(lines) == 1  # header only


# ───────────────────────────── SQL injection ─────────────────────────────────

class TestSqlInjection:
    """Adversarial tests proving parameterized queries block injection."""

    def test_get_photo_injection_attempt(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo("p1", "Real Photo"))
        # A classic injection payload as the id — must not return real data
        # or drop the table.
        injected = "' OR '1'='1"
        result = mgr.get_photo(injected)
        assert result is None  # treated as a literal id, not matched

        # The real photo is untouched.
        assert mgr.get_photo("p1") is not None

    def test_list_photos_search_injection_is_literal(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo("p1", "Maui Sunset"))
        # The search term contains SQL-like syntax. It must be treated as a
        # literal substring of the title, not as SQL.
        results = mgr.list_photos(search="%' OR 1=1 --")
        assert results == []  # no photo has that literal substring in its title

    def test_add_photo_with_quotes_in_title(self, mgr: InventoryManager):
        # A title containing both single and double quotes must roundtrip
        # intact — proving quotes aren't breaking the SQL or JSON.
        tricky = _make_photo("q1", title="It's a \"Maui\" Day")
        mgr.add_photo(tricky)
        fetched = mgr.get_photo("q1")
        assert fetched is not None
        assert fetched.title == "It's a \"Maui\" Day"

    def test_csv_import_injection_is_literal(self, mgr: InventoryManager, tmp_path: Path):
        # A SKU that looks like SQL injection must be stored verbatim.
        csv_path = tmp_path / "evil.csv"
        with open(csv_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["sku", "photo_id", "print_size", "stock", "price", "sold_count", "low_stock_threshold"])
            w.writerow(["'; DROP TABLE photos; --", "p1", "8x10", 5, 45.0, 0, 3])

        mgr.import_from_csv(str(csv_path))
        # The photos table must still exist (not dropped).
        mgr.add_photo(_make_photo("p1", "Survivor"))
        assert mgr.get_photo("p1") is not None
        # And the malicious SKU must be retrievable as a literal.
        item = mgr.get_stock("'; DROP TABLE photos; --")
        assert item is not None
        assert item.stock == 5


# ───────────────────────────── Non-mock mode ─────────────────────────────────

class TestNonMockMode:
    """When mock_mode is False, the manager should persist to a real file."""

    def test_persists_to_disk(self, tmp_path: Path):
        cfg = Config(mock_mode=False)
        # Override the inventory_db_path to a temp location.
        db_file = tmp_path / "data" / "inv.db"
        cfg.inventory_db_path = str(db_file)

        m1 = InventoryManager(cfg)
        m1.add_photo(_make_photo("persist-1", "Persisted Photo"))
        m1.close()

        # The file should exist on disk.
        assert db_file.exists()

        # Reopen and confirm the data survived.
        m2 = InventoryManager(cfg)
        fetched = m2.get_photo("persist-1")
        assert fetched is not None
        assert fetched.title == "Persisted Photo"
        m2.close()

    def test_creates_parent_dirs(self, tmp_path: Path):
        cfg = Config(mock_mode=False)
        cfg.inventory_db_path = str(tmp_path / "nested" / "deep" / "inv.db")

        # Opening the manager should create the nested dirs without error.
        m = InventoryManager(cfg)
        m.add_photo(_make_photo("d1", "Deep Photo"))
        m.close()
        assert (tmp_path / "nested" / "deep" / "inv.db").exists()


# ───────────────────────────── Upsert semantics ──────────────────────────────

class TestUpsertSemantics:
    """Re-adding an existing id should overwrite, not error."""

    def test_re_add_photo_overwrites(self, mgr: InventoryManager):
        mgr.add_photo(_make_photo("p1", "First Title"))
        mgr.add_photo(_make_photo("p1", "Second Title"))
        fetched = mgr.get_photo("p1")
        assert fetched is not None
        assert fetched.title == "Second Title"

    def test_re_add_item_overwrites(self, mgr: InventoryManager):
        mgr.add_inventory_item(_make_item(sku="U1", stock=10))
        mgr.add_inventory_item(_make_item(sku="U1", stock=99))
        fetched = mgr.get_stock("U1")
        assert fetched is not None
        assert fetched.stock == 99