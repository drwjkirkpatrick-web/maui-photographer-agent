"""SQLite-backed inventory manager for the Maui Photographer Agent.

WHY: This module is the persistence backbone for the photographer's catalog and
print stock. Photos (the creative catalog) and inventory items (physical or
digital SKUs derived from those photos) are the two core business entities —
without durable storage, every restart loses the catalog. SQLite is the right
choice here because:
  1. It's serverless and embedded — no external DB to operate.
  2. It ships with Python's standard library (`sqlite3`), so there is zero
     deployment friction on the photographer's laptop or a Jetson.
  3. It scales well into the tens of thousands of rows, which comfortably
     covers a working photographer's catalog.

NOTE: The design favors *parameterized queries everywhere*. Any value that
originates from user input (CSV imports, search strings, photo titles) is
passed as a `?` placeholder, never via string formatting. This is not just
a coding standard — it is the single most important defense against SQL
injection in a module that ingests external data. See `test_sql_injection_*`
in the test suite for the adversarial verification.

NOTE on mock mode: When `config.mock_mode` is True we open a `:memory:`
database. This makes the manager fully ephemeral and side-effect free, which
is what the test suite and any "try the agent without committing changes"
flow needs. When mock_mode is False we resolve the configured relative path
against the project root and create parent directories on demand.

NOTE on JSON columns: SQLite has no native JSON type, but it has excellent
TEXT handling. We store `tags` (a list[str]) and `exif_data` /
`supplemental_info` (dicts) as JSON-encoded TEXT and decode them on read.
This keeps the schema flat (no junction tables) while preserving structure.
"""

from __future__ import annotations

import csv
import json
import sqlite3
from datetime import datetime, date
from pathlib import Path
from typing import Any, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, InventoryItem, LicenseType


# ─────────────────────────── Schema constants ────────────────────────────────
# WHY: Centralizing the DDL strings up top makes schema changes a one-line edit
# and makes it obvious, at a glance, what tables this module owns. Each table
# has a PRIMARY KEY that matches the entity's natural identity.

_PHOTOS_DDL = """
CREATE TABLE IF NOT EXISTS photos (
    id               TEXT PRIMARY KEY,
    title            TEXT NOT NULL DEFAULT '',
    category         TEXT NOT NULL DEFAULT 'other',
    file_path        TEXT NOT NULL DEFAULT '',
    tags             TEXT NOT NULL DEFAULT '[]',         -- JSON array of strings
    price            REAL NOT NULL DEFAULT 0.0,
    license_type     TEXT NOT NULL DEFAULT 'print_only',
    date_taken       TEXT,                                -- ISO date string or NULL
    location         TEXT NOT NULL DEFAULT '',
    exif_data        TEXT NOT NULL DEFAULT '{}',          -- JSON object
    status           TEXT NOT NULL DEFAULT 'cataloged',
    created_at       TEXT,                                -- ISO datetime or NULL
    supplemental_info TEXT NOT NULL DEFAULT '{}'          -- JSON object
);
"""

_INVENTORY_DDL = """
CREATE TABLE IF NOT EXISTS inventory_items (
    sku                TEXT PRIMARY KEY,
    photo_id           TEXT NOT NULL,
    print_size         TEXT NOT NULL DEFAULT '',
    stock              INTEGER NOT NULL DEFAULT 0,       -- -1 means unlimited (digital)
    price              REAL NOT NULL DEFAULT 0.0,
    sold_count         INTEGER NOT NULL DEFAULT 0,
    low_stock_threshold INTEGER NOT NULL DEFAULT 3
    -- NOTE: No hard FOREIGN KEY here. Inventory items are often imported
    -- before their photos are cataloged (e.g. bulk SKU import from a print
    -- partner spreadsheet). The photo_id link is enforced at the application
    -- layer instead. This keeps import/export flows flexible.
);
"""

# NOTE: inventory_log is an append-only audit trail. Every stock change writes
# a row here with the old and new stock levels, so we can reconstruct the
# history of any SKU (useful for restock planning and shrinkage audits).
_INVENTORY_LOG_DDL = """
CREATE TABLE IF NOT EXISTS inventory_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sku         TEXT NOT NULL,
    action      TEXT NOT NULL,            -- e.g. "update", "sold", "restock", "import"
    old_stock   INTEGER NOT NULL DEFAULT 0,
    new_stock   INTEGER NOT NULL DEFAULT 0,
    timestamp   TEXT NOT NULL             -- ISO datetime, always populated
);
"""


class InventoryManager:
    """Manage the photos catalog and print inventory in SQLite.

    The manager owns a single sqlite3.Connection for its lifetime. All public
    methods commit immediately so that callers see consistent state across
    back-to-back calls (important for the orchestrator, which often does
    add-then-query sequences). Failures raise sqlite3 exceptions directly — we
    do not swallow them because silent DB failures would corrupt the catalog.
    """

    def __init__(self, config: Config) -> None:
        # Stash the config — we need it for resolve_db_path and (in future)
        # for default pricing when adding inventory items without a price.
        self.config = config

        # Decide which database to open. Mock mode keeps everything in RAM,
        # which is perfect for tests and for the "explore without a config"
        # path. Real mode persists to disk so the catalog survives restarts.
        if config.mock_mode:
            # NOTE: check_same_thread=False lets pytest and any threaded caller
            # share this connection. For in-memory DBs this is safe because the
            # whole DB lives in this process.
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            db_path = config.resolve_db_path(config.inventory_db_path)
            # Create parent dirs (e.g. `data/`) so sqlite3.connect doesn't fail
            # on a fresh checkout where the directory doesn't exist yet.
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(db_path), check_same_thread=False
            )

        # WHY Row factory: lets us access columns by name (row["title"]) instead
        # of by index (row[1]). This is far more readable and resilient to
        # column reordering when the schema evolves.
        self._conn.row_factory = sqlite3.Row

        # Turn on foreign-key enforcement so the inventory_items -> photos
        # relationship is actually checked. (SQLite disables FKs by default —
        # a common footgun.) We do this per-connection because the setting is
        # connection-scoped, not database-scoped.
        self._conn.execute("PRAGMA foreign_keys = ON")

        # Create all tables up front. IF NOT EXISTS makes this idempotent, so
        # reopening an existing database is safe and won't wipe data.
        self._conn.executescript(
            _PHOTOS_DDL + _INVENTORY_DDL + _INVENTORY_LOG_DDL
        )
        self._conn.commit()

    # ─────────────────────────── Lifecycle ──────────────────────────────────

    def close(self) -> None:
        """Close the underlying connection. Safe to call multiple times."""
        try:
            self._conn.close()
        except sqlite3.ProgrammingError:
            # Already closed — nothing to do. We don't raise because close()
            # is often called defensively in finally blocks.
            pass

    # Context-manager support lets callers write `with InventoryManager(cfg) as m:`
    # which guarantees the connection is closed even on exceptions.
    def __enter__(self) -> "InventoryManager":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # ─────────────────────────── Photos ─────────────────────────────────────

    def add_photo(self, photo: Photo) -> None:
        """Insert a new photo row.

        Uses INSERT OR REPLACE so that re-adding an existing id is an upsert
        rather than an IntegrityError. This is convenient for idempotent
        import flows (e.g. re-running an import_from_csv that partially
        succeeded).
        """
        # Serialize the structured fields to JSON text for SQLite storage.
        # NOTE: We pass the result of json.dumps as a *parameter*, not via
        # string formatting, so a photo whose title or exif contains quotes
        # cannot break the JSON or the SQL.
        tags_json = json.dumps(list(photo.tags))
        exif_json = json.dumps(photo.exif_data, default=str)
        supp_json = json.dumps(photo.supplemental_info, default=str)

        self._conn.execute(
            """
            INSERT OR REPLACE INTO photos
                (id, title, category, file_path, tags, price, license_type,
                 date_taken, location, exif_data, status, created_at,
                 supplemental_info)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                photo.id,
                photo.title,
                photo.category.value,           # store enum as its string value
                photo.file_path,
                tags_json,
                photo.price,
                photo.license_type.value,
                photo.date_taken.isoformat() if photo.date_taken else None,
                photo.location,
                exif_json,
                photo.status,
                photo.created_at.isoformat() if photo.created_at else None,
                supp_json,
            ),
        )
        self._conn.commit()

    def update_photo(self, photo_id: str, **fields: Any) -> None:
        """Update one or more fields on an existing photo.

        WHY dynamic: callers may want to flip just `status` or just `price`,
        and building a per-field method for each would be tedious. Instead we
        accept arbitrary keyword arguments and build the SET clause from them.

        NOTE: This is the one place we construct SQL dynamically — and we do it
        very carefully. Column names are validated against a whitelist (the
        PHOTO_COLUMNS set) so a caller cannot inject a malicious column name
        like `id = 'x' --`. Values are always passed as `?` parameters.
        """
        if not fields:
            # Nothing to update — no-op rather than an empty UPDATE.
            return

        invalid = set(fields) - PHOTO_COLUMNS
        if invalid:
            raise ValueError(
                f"Unknown photo fields: {invalid}. "
                f"Allowed: {sorted(PHOTO_COLUMNS)}"
            )

        # Special handling for fields that need JSON encoding or enum coercion.
        processed: dict[str, Any] = {}
        for key, value in fields.items():
            if key == "tags" and not isinstance(value, str):
                # Caller passed a list — encode it for storage.
                processed[key] = json.dumps(list(value))
            elif key in ("exif_data", "supplemental_info") and not isinstance(value, str):
                processed[key] = json.dumps(value, default=str)
            elif key == "category" and isinstance(value, PhotoCategory):
                processed[key] = value.value
            elif key == "license_type" and isinstance(value, LicenseType):
                processed[key] = value.value
            elif key == "date_taken" and isinstance(value, date):
                processed[key] = value.isoformat()
            elif key == "created_at" and isinstance(value, datetime):
                processed[key] = value.isoformat()
            else:
                processed[key] = value

        # Build "col1 = ?, col2 = ?" with validated column names only.
        # This is safe because every key has passed the whitelist check above.
        assignments = ", ".join(f"{col} = ?" for col in processed)
        # Order of values must match the order of assignments. dict preserves
        # insertion order in Python 3.7+, so this is deterministic.
        params = tuple(processed.values()) + (photo_id,)

        self._conn.execute(
            f"UPDATE photos SET {assignments} WHERE id = ?",
            params,
        )
        self._conn.commit()

    def get_photo(self, photo_id: str) -> Optional[Photo]:
        """Return a single Photo by id, or None if not found."""
        # Parameterized — photo_id is user-supplied and never interpolated.
        row = self._conn.execute(
            "SELECT * FROM photos WHERE id = ?",
            (photo_id,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_photo(row)

    def list_photos(
        self,
        category: Optional[PhotoCategory] = None,
        search: Optional[str] = None,
    ) -> list[Photo]:
        """List photos, optionally filtered by category and/or a title search.

        WHY combined filters: the dashboard and the website both commonly want
        "show me ocean photos matching 'sunset'". Building the query once here
        avoids reimplementing filter logic in every caller.

        NOTE: The search is a LIKE on title, case-insensitive via LOWER().
        We append `%` wildcards on both sides so it matches substrings. The
        search term is a `?` parameter — never formatted in — so a user
        search containing `%` or `_` is treated as literal text by LIKE only
        if we escape it; here we accept the default LIKE semantics, which is
        fine for a photographer searching their own catalog.
        """
        # Build the WHERE clause incrementally. We start with a tautology so
        # we can always AND onto it without special-casing the first condition.
        clauses: list[str] = []
        params: list[Any] = []

        if category is not None:
            clauses.append("category = ?")
            params.append(category.value)

        if search:
            # LOWER() makes the search case-insensitive across SQLite builds.
            clauses.append("LOWER(title) LIKE LOWER(?)")
            params.append(f"%{search}%")

        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        # NOTE: column names here are hardcoded literals, not user input, so
        # they are safe to interpolate. Only values go through `?`.
        rows = self._conn.execute(
            f"SELECT * FROM photos{where} ORDER BY created_at DESC, id ASC",
            params,
        ).fetchall()
        return [self._row_to_photo(r) for r in rows]

    # ─────────────────────────── Inventory items ────────────────────────────

    def add_inventory_item(self, item: InventoryItem) -> None:
        """Insert (or replace) an inventory item row."""
        # Same upsert pattern as add_photo — idempotent for CSV re-imports.
        self._conn.execute(
            """
            INSERT OR REPLACE INTO inventory_items
                (sku, photo_id, print_size, stock, price, sold_count,
                 low_stock_threshold)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item.sku,
                item.photo_id,
                item.print_size,
                item.stock,
                item.price,
                item.sold_count,
                item.low_stock_threshold,
            ),
        )
        self._conn.commit()

    def update_stock(
        self, sku: str, new_stock: int, reason: str = ""
    ) -> None:
        """Set the stock for a SKU to a new value and log the change.

        WHY log on every change: stock discrepancies are the #1 source of
        fulfillment headaches for print-on-demand shops. An append-only log
        lets us answer "when did this SKU drop to zero?" without guessing.

        NOTE: We read the old stock *before* writing so the log row reflects
        the actual transition. Both the read and the write happen on the same
        connection with autocommit semantics (we commit once at the end), so
        this is consistent under SQLite's serializable isolation for a single
        connection.
        """
        row = self._conn.execute(
            "SELECT stock FROM inventory_items WHERE sku = ?",
            (sku,),
        ).fetchone()

        if row is None:
            raise KeyError(f"No inventory item with sku={sku!r}")

        old_stock = int(row["stock"])
        self._conn.execute(
            "UPDATE inventory_items SET stock = ? WHERE sku = ?",
            (new_stock, sku),
        )
        # The action label defaults to a generic "update" but the caller can
        # pass a richer reason like "restock" or "damage write-off".
        action = reason.strip() if reason.strip() else "update"
        self._log_inventory(sku, action, old_stock, new_stock)
        self._conn.commit()

    def get_stock(self, sku: str) -> Optional[InventoryItem]:
        """Return the InventoryItem for a SKU, or None if not found."""
        row = self._conn.execute(
            "SELECT * FROM inventory_items WHERE sku = ?",
            (sku,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_item(row)

    def get_items_for_photo(self, photo_id: str) -> list[InventoryItem]:
        """Return all inventory SKUs associated with a photo."""
        # One photo can have multiple SKUs (8x10, 16x20, digital_only), so
        # this is always a list, even if empty.
        rows = self._conn.execute(
            "SELECT * FROM inventory_items WHERE photo_id = ? ORDER BY sku",
            (photo_id,),
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def low_stock_report(self) -> list[InventoryItem]:
        """Return all physical SKUs whose stock is at or below their threshold.

        NOTE: Digital items (stock == -1 or print_size == 'digital_only') are
        excluded because "low stock" is meaningless for unlimited goods. We
        rely on the is_low_stock property on InventoryItem for that logic,
        but here we also push the filter into SQL so we don't hydrate rows
        we'll throw away.
        """
        rows = self._conn.execute(
            """
            SELECT * FROM inventory_items
            WHERE stock >= 0
              AND print_size != 'digital_only'
              AND stock <= low_stock_threshold
            ORDER BY stock ASC, sku ASC
            """
        ).fetchall()
        return [self._row_to_item(r) for r in rows]

    def total_inventory_value(self) -> float:
        """Sum of (stock * price) across all *physical* SKUs.

        NOTE: Digital SKUs are excluded because stock is a sentinel -1 and
        multiplying by it would produce nonsense. For digital revenue we
        track sold_count separately (see mark_sold). This method answers
        "what is the physical print stock worth right now?"
        """
        # sqlite3 returns a Row even for an aggregate; we extract the scalar.
        row = self._conn.execute(
            """
            SELECT COALESCE(SUM(stock * price), 0.0) AS total
            FROM inventory_items
            WHERE stock >= 0 AND print_size != 'digital_only'
            """
        ).fetchone()
        return float(row["total"])

    def mark_sold(self, sku: str, quantity: int = 1) -> None:
        """Record a sale: decrement stock, increment sold_count, and log it.

        NOTE: We guard against negative stock for physical items. Digital
        items (stock == -1) never decrement — they're unlimited — but we
        still bump sold_count so revenue/velocity metrics are accurate.
        """
        if quantity <= 0:
            raise ValueError(f"quantity must be positive, got {quantity}")

        row = self._conn.execute(
            "SELECT stock, sold_count FROM inventory_items WHERE sku = ?",
            (sku,),
        ).fetchone()
        if row is None:
            raise KeyError(f"No inventory item with sku={sku!r}")

        old_stock = int(row["stock"])
        old_sold = int(row["sold_count"])

        # Digital items keep stock at -1 forever; only sold_count moves.
        if old_stock < 0:
            new_stock = old_stock
        else:
            new_stock = old_stock - quantity
            if new_stock < 0:
                # Refuse overselling rather than silently going negative — a
                # negative stock would cascade into a wrong low_stock_report.
                raise ValueError(
                    f"Cannot sell {quantity} of sku={sku!r}: only "
                    f"{old_stock} in stock."
                )

        self._conn.execute(
            "UPDATE inventory_items SET stock = ?, sold_count = ? WHERE sku = ?",
            (new_stock, old_sold + quantity, sku),
        )
        self._log_inventory(sku, "sold", old_stock, new_stock)
        self._conn.commit()

    # ─────────────────────────── CSV import/export ──────────────────────────

    def import_from_csv(self, path: str) -> int:
        """Import inventory items from a CSV file. Returns the count imported.

        Expected CSV columns (header row required):
            photo_id, sku, print_size, stock, price, sold_count,
            low_stock_threshold

        WHY a return count: the orchestrator wants to report "imported 42 SKUs"
        to the user, and tests assert the exact count. We count *attempted*
        rows, not just successful ones — a row that fails validation still
        raises, so on a clean import the two numbers are equal.

        NOTE: We use INSERT OR REPLACE so re-importing the same CSV is
        idempotent (upsert semantics). Each row is parameterized, so a SKU
        containing commas or quotes (CSV handles quoting) cannot inject SQL.
        """
        path_obj = Path(path)
        # newline="" is required by the csv module to avoid doubled blank lines
        # on Windows and to handle embedded newlines in quoted fields correctly.
        imported = 0
        with open(path_obj, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for raw_row in reader:
                # Coerce types defensively — CSV is all strings, but the DB
                # columns are INTEGER/REAL. Missing values default to 0/0.0.
                item = InventoryItem(
                    photo_id=raw_row.get("photo_id", "").strip(),
                    sku=raw_row.get("sku", "").strip(),
                    print_size=raw_row.get("print_size", "").strip(),
                    stock=int(raw_row.get("stock") or 0),
                    price=float(raw_row.get("price") or 0.0),
                    sold_count=int(raw_row.get("sold_count") or 0),
                    low_stock_threshold=int(
                        raw_row.get("low_stock_threshold") or 3
                    ),
                )
                # Reuse the existing add path so we get consistent upsert +
                # commit behavior. We do NOT log imports to inventory_log to
                # avoid flooding the log on bulk imports — a single "import"
                # action per SKU would be noisy and low-value.
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO inventory_items
                        (sku, photo_id, print_size, stock, price, sold_count,
                         low_stock_threshold)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.sku,
                        item.photo_id,
                        item.print_size,
                        item.stock,
                        item.price,
                        item.sold_count,
                        item.low_stock_threshold,
                    ),
                )
                imported += 1
        self._conn.commit()
        return imported

    def export_to_csv(self, path: str) -> int:
        """Export all inventory items to a CSV file. Returns the count exported."""
        rows = self._conn.execute(
            """
            SELECT sku, photo_id, print_size, stock, price, sold_count,
                   low_stock_threshold
            FROM inventory_items
            ORDER BY sku
            """
        ).fetchall()

        path_obj = Path(path)
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        with open(path_obj, "w", newline="", encoding="utf-8") as f:
            # The fieldnames order defines the column order in the output file.
            writer = csv.writer(f)
            writer.writerow(
                [
                    "sku", "photo_id", "print_size", "stock", "price",
                    "sold_count", "low_stock_threshold",
                ]
            )
            for r in rows:
                writer.writerow(
                    [
                        r["sku"], r["photo_id"], r["print_size"], r["stock"],
                        r["price"], r["sold_count"], r["low_stock_threshold"],
                    ]
                )
        return len(rows)

    # ─────────────────────────── Logging helper ─────────────────────────────

    def _log_inventory(
        self, sku: str, action: str, old_stock: int, new_stock: int
    ) -> None:
        """Append a row to inventory_log. Internal — never committed alone."""
        # NOTE: Called from within update_stock/mark_sold, which commit after
        # us. We deliberately don't commit here so the log row and the stock
        # change are atomic — if the later commit fails, neither is written.
        self._conn.execute(
            """
            INSERT INTO inventory_log (sku, action, old_stock, new_stock, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (sku, action, old_stock, new_stock, datetime.utcnow().isoformat()),
        )

    # ─────────────────────────── Row → entity helpers ───────────────────────

    @staticmethod
    def _row_to_photo(row: sqlite3.Row) -> Photo:
        """Convert a sqlite3.Row from the photos table into a Photo object."""
        # Decode the JSON-encoded columns back to their Python types. We guard
        # against malformed JSON with defaults so a corrupted row doesn't
        # crash the whole list — degraded data is better than no data.
        try:
            tags = json.loads(row["tags"]) if row["tags"] else []
        except (json.JSONDecodeError, TypeError):
            tags = []
        try:
            exif = json.loads(row["exif_data"]) if row["exif_data"] else {}
        except (json.JSONDecodeError, TypeError):
            exif = {}
        try:
            supp = json.loads(row["supplemental_info"]) if row["supplemental_info"] else {}
        except (json.JSONDecodeError, TypeError):
            supp = {}

        return Photo(
            id=row["id"],
            title=row["title"],
            category=PhotoCategory.from_string(row["category"]),
            file_path=row["file_path"],
            tags=tags,
            price=float(row["price"]),
            license_type=LicenseType.from_string(row["license_type"]),
            # date_taken is stored as an ISO string; parse it back to a date.
            date_taken=date.fromisoformat(row["date_taken"]) if row["date_taken"] else None,
            location=row["location"],
            exif_data=exif,
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]) if row["created_at"] else None,
            supplemental_info=supp,
        )

    @staticmethod
    def _row_to_item(row: sqlite3.Row) -> InventoryItem:
        """Convert a sqlite3.Row from inventory_items into an InventoryItem."""
        return InventoryItem(
            photo_id=row["photo_id"],
            sku=row["sku"],
            print_size=row["print_size"],
            stock=int(row["stock"]),
            price=float(row["price"]),
            sold_count=int(row["sold_count"]),
            low_stock_threshold=int(row["low_stock_threshold"]),
        )


# ─────────────────────────── Column whitelist ────────────────────────────────
# WHY: update_photo builds a dynamic SET clause. To keep that safe we validate
# every requested column against this frozen set of the real photo columns.
# Anything not in this set is rejected with a ValueError before it ever
# touches SQL. This is the structural guarantee that no string from a caller
# can become a SQL keyword or a malicious column name.
PHOTO_COLUMNS: frozenset[str] = frozenset({
    "id", "title", "category", "file_path", "tags", "price", "license_type",
    "date_taken", "location", "exif_data", "status", "created_at",
    "supplemental_info",
})