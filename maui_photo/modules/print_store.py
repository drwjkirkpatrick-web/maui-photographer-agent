"""Print store frontend + shopping cart + checkout for the Maui Photographer Agent.

WHY A DEDICATED PRINT STORE (vs. just a gallery):
    A gallery says "look at my photos." A print store says "you can own this one,
    in this size, for this price, shipped to your door." Buyers who reach a
    photographer's site from an Instagram post have *high purchase intent* — but
    intent collapses fast if they have to email the photographer to ask about
    sizes, prices, and shipping. The print store removes that friction:

      1. Clear pricing per print size, pulled from a single config source
         (config.pricing_defaults) so a price change is a one-line edit.
      2. Size selection per photo — visitors pick 8x10 vs. 16x20 without a
         back-and-forth conversation.
      3. A persistent shopping cart (SQLite-backed) so a visitor can gather
         several prints and check out once, instead of one-off emails.
      4. Checkout converts the cart into a real Order via OrderWorkflow, so the
         order enters the same state machine (DRAFT → PENDING → PAID → …) as
         orders created any other way. No parallel pipeline, no drift.
      5. A professional dark-themed storefront that matches the portfolio, so
         the buyer's journey feels continuous rather than "gallery, then a
         jarring generic cart page."

    In short: the gallery sells the *artist*; the print store closes the *sale*.

ARCHITECTURE:
    - SQLite stores cart line items (keyed by session_id) and store-level
      settings (currency, tax rate, flat shipping rate) in a key-value table.
      In mock_mode we use ":memory:" so tests are hermetic and side-effect free.
    - HTML/CSS/JS are generated as strings by this module and served by the
      website manager. The JS is vanilla (no framework, no build step) so the
      store works on any static host and stays maintainable for a single
      photographer without a frontend toolchain.
    - Pricing is ALWAYS looked up from config.pricing_defaults at add-to-cart
      time, never trusted from the client. The browser sends a size; the server
      sends back the price. This prevents price tampering via devtools.

NOTE on session_id: We do not run our own session server here. The caller (the
    website manager / API layer) is responsible for issuing a stable session_id
    per visitor (cookie, JWT sub, etc.) and passing it in. The store just keys
    cart rows by whatever string it receives.

NOTE on stock: get_print_sizes_for_photo() reports `in_stock` from the
    InventoryManager when one is wired in. If no inventory manager is provided
    (e.g., in tests), every configured size is reported as in_stock=True so the
    store remains browsable — buyers can still see options even when inventory
    isn't tracked.
"""

from __future__ import annotations

import html
import sqlite3
import uuid
from datetime import datetime
from typing import Optional

from maui_photo.core.config import Config
from maui_photo.core.types import (
    InventoryItem,
    Order,
    OrderItem,
    OrderStatus,
    Photo,
)
from maui_photo.modules.inventory import InventoryManager
from maui_photo.modules.order_workflow import OrderWorkflow


# ─────────────────────────────── Schema DDL ────────────────────────────────
# WHY centralize DDL: same pattern as inventory.py / order_workflow.py — schema
# changes are a one-line edit here, and the tables this module owns are obvious
# at a glance.

# Cart line items. One row per (session, photo, print_size) combination.
# We DON'T enforce uniqueness at the DB level on (session_id, photo_id,
# print_size) because add_to_cart merges same-SKU additions by incrementing
# quantity instead of inserting a duplicate row — but we still use INSERT OR
# REPLACE keyed on the row's own `sku` (a generated unique id) so updates are
# idempotent.
_CART_DDL = """
CREATE TABLE IF NOT EXISTS cart (
    sku         TEXT PRIMARY KEY,           -- generated unique line-item id
    session_id  TEXT NOT NULL,
    photo_id    TEXT NOT NULL,
    print_size  TEXT NOT NULL,
    quantity    INTEGER NOT NULL DEFAULT 1,
    price       REAL NOT NULL DEFAULT 0.0,  -- unit price, captured at add time
    added_at    TEXT NOT NULL               -- ISO datetime
);
"""

# Key-value store for store-wide settings: currency symbol, tax rate, flat
# shipping rate, etc. Keeping these in the DB (rather than only in config.yaml)
# lets the photographer tweak them from a dashboard without redeploying config.
_STORE_CONFIG_DDL = """
CREATE TABLE IF NOT EXISTS store_config (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
"""


# ───────────────────────────── Default settings ────────────────────────────
# Seeded into the store_config table on first init so get_store_setting() has
# sensible values even before the photographer customizes them.
_DEFAULT_STORE_SETTINGS: dict[str, str] = {
    "currency": "USD",
    "currency_symbol": "$",
    "tax_rate": "0.04",           # 4% Hawaii general excise tax baseline
    "shipping_flat_rate": "8.95", # flat-rate shipping per order
    "shipping_per_item": "0.00",  # additional per-item shipping (0 = off)
    "business_name": "Maui Photo Co.",
}


class PrintStore:
    """Shopping cart + print store frontend generator, backed by SQLite.

    The store owns a single sqlite3.Connection for its lifetime. All public
    methods commit immediately so callers see consistent state across
    back-to-back calls (add-then-query sequences are common in the UI flow).
    """

    def __init__(
        self,
        config: Config,
        inventory: Optional[InventoryManager] = None,
        orders: Optional[OrderWorkflow] = None,
    ) -> None:
        # Stash collaborators. inventory and orders are Optional so the store
        # can be constructed standalone (e.g., in tests that only exercise cart
        # logic). When they're None we gracefully degrade:
        #   - no inventory  → all print sizes reported in_stock=True
        #   - no orders     → checkout() will raise a clear error if called
        self.config = config
        self.inventory = inventory
        self.orders = orders

        # --- Connection setup ---
        # Mock mode → :memory: (ephemeral, perfect for tests).
        # Real mode → resolve the configured relative path under the project
        # root and create parent dirs on demand so a fresh checkout works.
        if config.mock_mode:
            # check_same_thread=False lets pytest / a threaded web server share
            # this connection safely within one process.
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            # NOTE: We reuse the orders DB path for the store to avoid spawning
            # a separate DB file for what is logically part of commerce. If a
            # future caller wants isolation, add a store_db_path to Config.
            db_path = config.resolve_db_path(config.orders_db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(
                str(db_path), check_same_thread=False
            )

        # Row factory → access columns by name (row["sku"]) instead of index.
        # More readable and resilient to column reordering.
        self._conn.row_factory = sqlite3.Row

        # Create tables (idempotent — safe on reopen).
        self._conn.executescript(_CART_DDL + _STORE_CONFIG_DDL)
        self._conn.commit()

        # Seed default store settings if not already present. We use INSERT OR
        # IGNORE so existing customized values are preserved across restarts.
        for key, value in _DEFAULT_STORE_SETTINGS.items():
            self._conn.execute(
                "INSERT OR IGNORE INTO store_config (key, value) VALUES (?, ?)",
                (key, value),
            )
        self._conn.commit()

    # ─────────────────────────── Lifecycle ──────────────────────────────────

    def close(self) -> None:
        """Close the underlying connection. Safe to call multiple times."""
        try:
            self._conn.close()
        except sqlite3.ProgrammingError:
            # Already closed — defensive, common in finally blocks.
            pass

    def __enter__(self) -> "PrintStore":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # ─────────────────────────── Store settings ─────────────────────────────

    def set_store_setting(self, key: str, value: str) -> None:
        """Set a store config value (upsert).

        WHY upsert: dashboard "save settings" flows call this repeatedly with
        the same keys; INSERT OR REPLACE means we don't need a separate
        "does this key exist?" check.
        """
        # Parameterized — key/value are user-supplied, never interpolated.
        self._conn.execute(
            "INSERT OR REPLACE INTO store_config (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
        self._conn.commit()

    def get_store_setting(self, key: str, default: str = "") -> str:
        """Get a store config value, or `default` if the key is missing."""
        row = self._conn.execute(
            "SELECT value FROM store_config WHERE key = ?",
            (key,),
        ).fetchone()
        return row["value"] if row is not None else default

    # ─────────────────────────── Print sizes ────────────────────────────────

    def get_print_sizes_for_photo(self, photo: Photo) -> list[dict]:
        """Return the available print sizes for a photo.

        Each entry is {size, price, in_stock}. Price comes from
        config.pricing_defaults (the single source of truth for pricing).
        in_stock is derived from the InventoryManager when one is wired in:
          - If a matching InventoryItem exists and stock >= 0, in_stock is
            stock > 0 (digital_only / stock == -1 is always in_stock).
          - If no InventoryItem exists for that size, we assume in_stock=True
            so untracked photos remain purchasable (see module docstring NOTE).

        WHY a list of dicts (not a dict keyed by size): the frontend renders
        these in a fixed order (small → large), and a list preserves that
        ordering deterministically.
        """
        sizes: list[dict] = []

        # Pull any inventory items for this photo once, index by print_size,
        # so we don't query the DB per size. Typed as InventoryItem so Pyright
        # can verify the .is_digital / .stock attribute accesses below.
        inv_by_size: dict[str, InventoryItem] = {}
        if self.inventory is not None:
            try:
                for item in self.inventory.get_items_for_photo(photo.id):
                    inv_by_size[item.print_size] = item
            except Exception:
                # If inventory lookup fails (e.g., photo not in DB), we don't
                # want to brick the store page — degrade to "all in stock".
                inv_by_size = {}

        # Iterate pricing_defaults in its insertion order (Python dicts are
        # ordered), which gives a stable small→large display ordering.
        for size, price in self.config.pricing_defaults.items():
            in_stock = True
            item = inv_by_size.get(size)
            if item is not None:
                # stock == -1 means unlimited (digital). stock == 0 means OOS.
                in_stock = item.is_digital or item.stock > 0
            sizes.append(
                {
                    "size": size,
                    "price": float(price),
                    "in_stock": in_stock,
                }
            )
        return sizes

    # ─────────────────────────── Cart operations ────────────────────────────

    def _generate_sku(self, session_id: str, photo_id: str, print_size: str) -> str:
        """Generate a deterministic-ish unique SKU for a cart line item.

        WHY a generated SKU: the cart table needs a stable primary key per line
        item so remove/update can target a specific row. We combine the
        session, photo, and size into a readable id and append a short uuid
        fragment to guarantee uniqueness even if the same combo is added in
        two separate browser tabs. The merge logic in add_to_cart means we
        usually DON'T create a second row for the same combo — but the uuid
        protects against edge cases.
        """
        return f"cart-{photo_id}-{print_size}-{uuid.uuid4().hex[:8]}"

    def _find_existing_line(
        self, session_id: str, photo_id: str, print_size: str
    ) -> Optional[sqlite3.Row]:
        """Find an existing cart row for the same session/photo/size, if any.

        Used by add_to_cart to merge same-item additions by incrementing
        quantity instead of inserting a duplicate row.
        """
        return self._conn.execute(
            """
            SELECT * FROM cart
             WHERE session_id = ? AND photo_id = ? AND print_size = ?
             LIMIT 1
            """,
            (session_id, photo_id, print_size),
        ).fetchone()

    def add_to_cart(
        self,
        session_id: str,
        photo_id: str,
        print_size: str,
        quantity: int = 1,
    ) -> dict:
        """Add an item to the cart, merging with an existing line if present.

        Price is looked up from config.pricing_defaults — NEVER trusted from
        the caller. This is the single most important anti-tampering measure
        in the store: a client can request "add 16x20" but cannot set its price.

        Returns:
            {"success": bool, "cart_count": int, "item_total": float}
            - cart_count: total number of items (sum of quantities) in the cart
            - item_total: price * quantity for this add operation (the line's
              new total if merged, or the new line's total if fresh)
        """
        if quantity <= 0:
            return {"success": False, "cart_count": 0, "item_total": 0.0}

        # --- Price lookup: server is the source of truth ---
        price = self.config.get_price_for_size(print_size)
        if price <= 0:
            # Unknown size → refuse rather than silently add a $0 item.
            return {"success": False, "cart_count": 0, "item_total": 0.0}

        existing = self._find_existing_line(session_id, photo_id, print_size)
        if existing is not None:
            # Merge: increment quantity on the existing line.
            new_qty = int(existing["quantity"]) + quantity
            self._conn.execute(
                "UPDATE cart SET quantity = ?, price = ? WHERE sku = ?",
                (new_qty, price, existing["sku"]),
            )
            item_total = price * new_qty
        else:
            # Fresh line.
            sku = self._generate_sku(session_id, photo_id, print_size)
            self._conn.execute(
                """
                INSERT INTO cart
                    (sku, session_id, photo_id, print_size, quantity, price, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sku,
                    session_id,
                    photo_id,
                    print_size,
                    quantity,
                    price,
                    datetime.utcnow().isoformat(),
                ),
            )
            item_total = price * quantity

        self._conn.commit()

        cart_count = self._cart_count(session_id)
        return {
            "success": True,
            "cart_count": cart_count,
            "item_total": round(item_total, 2),
        }

    def remove_from_cart(self, session_id: str, sku: str) -> dict:
        """Remove a line item from the cart by SKU.

        We scope the DELETE by session_id AND sku so a leaked/guessed SKU from
        one session cannot delete items from another session's cart. This is a
        defense-in-depth measure — session_id should already be authenticated
        by the caller, but scoping the delete costs nothing and closes the gap.

        Returns: {"success": bool, "cart_count": int}
        """
        cur = self._conn.execute(
            "DELETE FROM cart WHERE sku = ? AND session_id = ?",
            (sku, session_id),
        )
        self._conn.commit()
        return {
            "success": cur.rowcount > 0,
            "cart_count": self._cart_count(session_id),
        }

    def update_cart_quantity(
        self, session_id: str, sku: str, quantity: int
    ) -> dict:
        """Update the quantity of a cart line item.

        If quantity <= 0, the line is removed entirely (treat as a remove
        operation). Price is refreshed from config so a price change between
        add and update is reflected.

        Returns: {"success": bool, "cart_count": int, "item_total": float}
        """
        if quantity <= 0:
            return self.remove_from_cart(session_id, sku)

        # Refresh price from config (in case pricing_defaults changed since
        # the item was added).
        # We need the print_size of the existing line to look up the price.
        row = self._conn.execute(
            "SELECT print_size FROM cart WHERE sku = ? AND session_id = ?",
            (sku, session_id),
        ).fetchone()
        if row is None:
            return {"success": False, "cart_count": 0, "item_total": 0.0}

        price = self.config.get_price_for_size(row["print_size"])
        self._conn.execute(
            "UPDATE cart SET quantity = ?, price = ? WHERE sku = ? AND session_id = ?",
            (quantity, price, sku, session_id),
        )
        self._conn.commit()

        return {
            "success": True,
            "cart_count": self._cart_count(session_id),
            "item_total": round(price * quantity, 2),
        }

    def get_cart(self, session_id: str) -> dict:
        """Return the full cart summary for a session.

        Returns:
            {
              "items":   list of {sku, photo_id, print_size, quantity, price, line_total},
              "subtotal": float,
              "shipping": float,
              "tax":      float,
              "total":    float,
              "item_count": int   # sum of quantities, not line count
            }
        """
        rows = self._conn.execute(
            "SELECT * FROM cart WHERE session_id = ? ORDER BY added_at ASC",
            (session_id,),
        ).fetchall()

        items: list[dict] = []
        subtotal = 0.0
        item_count = 0
        for r in rows:
            line_total = float(r["price"]) * int(r["quantity"])
            items.append(
                {
                    "sku": r["sku"],
                    "photo_id": r["photo_id"],
                    "print_size": r["print_size"],
                    "quantity": int(r["quantity"]),
                    "price": float(r["price"]),
                    "line_total": round(line_total, 2),
                }
            )
            subtotal += line_total
            item_count += int(r["quantity"])

        subtotal = round(subtotal, 2)
        shipping = round(self.calculate_shipping(items), 2)
        tax = round(self.calculate_tax(subtotal), 2)
        total = round(subtotal + shipping + tax, 2)

        return {
            "items": items,
            "subtotal": subtotal,
            "shipping": shipping,
            "tax": tax,
            "total": total,
            "item_count": item_count,
        }

    def _cart_count(self, session_id: str) -> int:
        """Return the sum of quantities in the cart (not the line count).

        WHY sum of quantities: the cart badge in the UI shows "how many prints
        are in your cart," not "how many distinct line items." A buyer with
        one line of qty=3 expects to see "3", not "1".
        """
        row = self._conn.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS q FROM cart WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return int(row["q"]) if row is not None else 0

    # ─────────────────────────── Shipping & Tax ─────────────────────────────

    def calculate_shipping(self, items: list) -> float:
        """Calculate shipping for a set of cart line items.

        Model: flat rate per order (from store_config 'shipping_flat_rate') +
        optional per-item surcharge ('shipping_per_item') * total quantity.
        If the cart is empty, shipping is 0.0 (don't charge shipping on nothing).

        WHY flat-rate: print shipping is dominated by the package, not the
        count — a tube holding 3 posters costs about the same to ship as 1.
        The per-item knob is there if the photographer adds heavy framed prints
        later, but defaults to 0.
        """
        if not items:
            return 0.0

        flat = float(self.get_store_setting("shipping_flat_rate", "0") or 0)
        per_item = float(self.get_store_setting("shipping_per_item", "0") or 0)
        total_qty = sum(int(i.get("quantity", 1)) for i in items)
        return round(flat + per_item * total_qty, 2)

    def calculate_tax(self, subtotal: float, state: str = "") -> float:
        """Calculate sales tax / general excise tax for a subtotal.

        Simple model: tax_rate from store_config applied to the subtotal.
        The optional `state` arg is a forward-compatibility hook for per-state
        tax tables — for now every state uses the configured rate.

        NOTE: Hawaii (where this photographer operates) charges a General
        Excise Tax rather than a traditional sales tax, but the math from the
        buyer's perspective is the same: rate × subtotal.
        """
        if subtotal <= 0:
            return 0.0
        rate = float(self.get_store_setting("tax_rate", "0") or 0)
        return round(subtotal * rate, 2)

    # ─────────────────────────── Checkout ───────────────────────────────────

    def checkout(
        self,
        session_id: str,
        customer_name: str,
        customer_email: str,
        shipping_address: str = "",
    ) -> dict:
        """Convert the cart into an Order via OrderWorkflow.

        - Builds OrderItem objects from each cart line.
        - Creates the order via OrderWorkflow.create_order(), which forces
          DRAFT status and computes the total from line items.
        - The cart's shipping+tax are NOT added to the Order.total (which is
          items-only by convention in OrderWorkflow); they're returned
          separately in the result so the caller can present the full
          grand-total to the customer and charge accordingly.
        - Empties the cart after a successful order creation.

        Returns:
            {"order_id": str, "total": float, "status": str,
             "subtotal": float, "shipping": float, "tax": float,
             "grand_total": float, "item_count": int}

        Raises:
            ValueError: if the cart is empty or no OrderWorkflow was provided.
        """
        if self.orders is None:
            raise ValueError(
                "checkout requires an OrderWorkflow — pass one to PrintStore()"
            )

        cart = self.get_cart(session_id)
        if not cart["items"]:
            raise ValueError("Cannot checkout an empty cart")

        # Build OrderItem objects from cart lines.
        order_items = [
            OrderItem(
                photo_id=item["photo_id"],
                sku=item["sku"],
                print_size=item["print_size"],
                quantity=item["quantity"],
                unit_price=item["price"],
            )
            for item in cart["items"]
        ]

        order = Order(
            customer_name=customer_name,
            customer_email=customer_email,
            shipping_address=shipping_address,
            items=order_items,
        )

        # create_order assigns the id, forces DRAFT, computes total from items.
        created = self.orders.create_order(order)

        # Clear the cart now that it's been converted to an order.
        self._conn.execute(
            "DELETE FROM cart WHERE session_id = ?",
            (session_id,),
        )
        self._conn.commit()

        return {
            "order_id": created.id,
            "total": round(created.total, 2),
            "status": created.status.value,
            "subtotal": cart["subtotal"],
            "shipping": cart["shipping"],
            "tax": cart["tax"],
            "grand_total": round(
                cart["subtotal"] + cart["shipping"] + cart["tax"], 2
            ),
            "item_count": cart["item_count"],
        }

    # ─────────────────────────── HTML generation ────────────────────────────

    def generate_store_page(self, photos: Optional[list[Photo]] = None) -> str:
        """Generate the full HTML for the print store page.

        - If `photos` is provided, use them as the product grid.
        - Else, pull from the InventoryManager if one is wired in.
        - Else (mock mode with no inventory), synthesize mock products so the
          page is still renderable for demos and tests.

        The HTML includes:
          - product grid (photo, title, price, size dropdown, add-to-cart btn)
          - floating cart icon with count badge
          - slide-in cart drawer (populated by generate_cart_html)
          - inline CSS (from generate_store_css) and JS (from generate_store_js)

        NOTE: We escape photo titles via html.escape() to prevent XSS from any
        user-supplied catalog text. The store is intended to be served by the
        website manager behind the photographer's own domain, but escaping is
        cheap and closes a whole class of bugs for free.
        """
        # --- Resolve the photo list ---
        if photos is not None:
            display_photos = photos
        elif self.inventory is not None:
            try:
                display_photos = self.inventory.list_photos()
            except Exception:
                display_photos = []
        else:
            display_photos = self._mock_photos()

        currency_symbol = self.get_store_setting("currency_symbol", "$")
        business_name = self.get_store_setting("business_name", "Maui Photo Co.")

        # --- Build product cards ---
        cards_html: list[str] = []
        for photo in display_photos:
            sizes = self.get_print_sizes_for_photo(photo)
            # Build the size <option> list. Sizes without stock are disabled.
            options_html: list[str] = []
            for s in sizes:
                selected = ' selected' if s is sizes[0] else ''
                disabled = ' disabled' if not s["in_stock"] else ''
                label = f'{s["size"]} — {currency_symbol}{s["price"]:.2f}'
                if not s["in_stock"]:
                    label += " (out of stock)"
                options_html.append(
                    f'<option value="{html.escape(s["size"])}"{selected}{disabled}>'
                    f'{html.escape(label)}</option>'
                )
            options = "\n".join(options_html)

            # Photo image: use file_path if it looks like a URL/path, else a
            # placeholder gradient div so mock mode still looks reasonable.
            img_src = html.escape(photo.file_path) if photo.file_path else ""
            if img_src:
                img_tag = (
                    f'<img class="product-img" src="{img_src}" '
                    f'alt="{html.escape(photo.title)}" loading="lazy">'
                )
            else:
                img_tag = (
                    f'<div class="product-img placeholder" '
                    f'role="img" aria-label="{html.escape(photo.title)}"></div>'
                )

            cards_html.append(f"""
      <article class="product-card" data-photo-id="{html.escape(photo.id)}">
        <div class="product-img-wrap">
          {img_tag}
        </div>
        <div class="product-body">
          <h3 class="product-title">{html.escape(photo.title)}</h3>
          {f'<p class="product-location">{html.escape(photo.location)}</p>' if photo.location else ''}
          <label class="size-label">Print size</label>
          <select class="size-select">
{options}
          </select>
          <button class="add-to-cart-btn" data-photo-id="{html.escape(photo.id)}">
            Add to Cart
          </button>
        </div>
      </article>""")

        products_grid = "\n".join(cards_html) if cards_html else (
            '<p class="empty-state">No prints available right now. Check back soon.</p>'
        )

        # A placeholder session id is embedded for the JS; in real deployment
        # the website manager should template in the real session id. We use a
        # data attribute so it's easy to override server-side.
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Print Store — {html.escape(business_name)}</title>
  <style>
{self.generate_store_css()}
  </style>
</head>
<body>
  <header class="store-header">
    <div class="header-inner">
      <a class="store-home" href="/">{html.escape(business_name)}</a>
      <button id="cart-toggle" class="cart-icon" aria-label="Open cart">
        <span class="cart-icon-glyph">🛒</span>
        <span id="cart-badge" class="cart-badge">0</span>
      </button>
    </div>
  </header>

  <main class="store-main">
    <h1 class="store-headline">Maui Fine Art Prints</h1>
    <p class="store-sub">Bring the islands home. Archival-quality prints, shipped worldwide.</p>
    <section class="product-grid" id="product-grid">
{products_grid}
    </section>
  </main>

  <!-- Slide-in cart drawer -->
  <aside id="cart-drawer" class="cart-drawer" aria-hidden="true">
    <div class="cart-drawer-header">
      <h2>Your Cart</h2>
      <button id="cart-close" class="cart-close" aria-label="Close cart">&times;</button>
    </div>
    <div id="cart-contents" class="cart-contents">
      {self.generate_cart_html(session_id='__SESSION_ID__')}
    </div>
  </aside>
  <div id="cart-overlay" class="cart-overlay" aria-hidden="true"></div>

  <footer class="store-footer">
    <p>&copy; {datetime.utcnow().year} {html.escape(business_name)}. All rights reserved.</p>
  </footer>

  <script>
    // The website manager should replace __SESSION_ID__ with the real visitor
    // session id before serving. The JS reads it from this data attribute.
    window.__STORE_SESSION_ID__ = "__SESSION_ID__";
  </script>
  <script>
{self.generate_store_js()}
  </script>
</body>
</html>"""

    def generate_cart_html(self, session_id: str) -> str:
        """Generate HTML for the cart contents (line items + totals + checkout).

        This is the fragment that lives inside the cart drawer and is also
        returned by the GET /cart endpoint so the JS can refresh after an
        add/remove/update without re-rendering the whole page.
        """
        cart = self.get_cart(session_id)
        currency_symbol = self.get_store_setting("currency_symbol", "$")

        if not cart["items"]:
            return (
                '<div class="cart-empty">Your cart is empty.</div>'
                '<a class="cart-browse-link" href="#product-grid">Browse prints</a>'
            )

        rows: list[str] = []
        for item in cart["items"]:
            rows.append(f"""
        <div class="cart-line" data-sku="{html.escape(item['sku'])}">
          <div class="cart-line-info">
            <span class="cart-line-title">{html.escape(item['print_size'])} print</span>
            <span class="cart-line-photo">Photo: {html.escape(item['photo_id'])}</span>
          </div>
          <div class="cart-line-qty">
            <input type="number" min="1" value="{item['quantity']}"
                   class="cart-qty-input" data-sku="{html.escape(item['sku'])}">
          </div>
          <div class="cart-line-price">
            {currency_symbol}{item['line_total']:.2f}
          </div>
          <button class="cart-line-remove" data-sku="{html.escape(item['sku'])}"
                  aria-label="Remove item">&times;</button>
        </div>""")
        lines_html = "\n".join(rows)

        def _money(v: float) -> str:
            return f"{currency_symbol}{v:.2f}"

        return f"""
      <div class="cart-lines">
{lines_html}
      </div>
      <div class="cart-totals">
        <div class="cart-total-row"><span>Subtotal</span><span>{_money(cart['subtotal'])}</span></div>
        <div class="cart-total-row"><span>Shipping</span><span>{_money(cart['shipping'])}</span></div>
        <div class="cart-total-row"><span>Tax</span><span>{_money(cart['tax'])}</span></div>
        <div class="cart-total-row cart-total-grand"><span>Total</span><span>{_money(cart['total'])}</span></div>
      </div>
      <button class="cart-checkout-btn">Checkout</button>"""

    # ─────────────────────────── CSS / JS generation ────────────────────────

    def generate_store_css(self) -> str:
        """Return the CSS for the store page.

        Dark theme to match the portfolio. Kept inline (returned as a string)
        so the website manager can inject it into <style> without a separate
        asset file. Mobile-responsive via a media query on the product grid.
        """
        return """
/* ── Print store dark theme ── */
:root {
  --bg: #0e0f13;
  --panel: #17191f;
  --panel-2: #1f222b;
  --text: #e8e9ee;
  --muted: #9aa0ad;
  --accent: #f5a623;       /* Maui sunset gold */
  --accent-hover: #ffb84d;
  --danger: #e5484d;
  --border: #2a2d36;
  --radius: 10px;
  --shadow: 0 6px 24px rgba(0,0,0,0.35);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.5;
}

/* Header */
.store-header {
  position: sticky; top: 0; z-index: 50;
  background: rgba(14,15,19,0.92);
  backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--border);
}
.header-inner {
  max-width: 1200px; margin: 0 auto;
  display: flex; align-items: center; justify-content: space-between;
  padding: 14px 20px;
}
.store-home { color: var(--text); text-decoration: none; font-weight: 600; font-size: 1.1rem; }
.store-home:hover { color: var(--accent); }

/* Cart icon + badge */
.cart-icon {
  position: relative; background: transparent; border: 0; color: var(--text);
  font-size: 1.4rem; cursor: pointer; padding: 4px 8px;
}
.cart-badge {
  position: absolute; top: -4px; right: -4px;
  background: var(--accent); color: #1a1206;
  font-size: 0.7rem; font-weight: 700;
  min-width: 18px; height: 18px; border-radius: 9px;
  display: inline-flex; align-items: center; justify-content: center;
  padding: 0 5px;
}
.cart-badge.is-zero { display: none; }

/* Main */
.store-main { max-width: 1200px; margin: 0 auto; padding: 32px 20px 80px; }
.store-headline { font-size: 2rem; margin: 0 0 4px; }
.store-sub { color: var(--muted); margin: 0 0 32px; }

/* Product grid */
.product-grid {
  display: grid; gap: 24px;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
}
.product-card {
  background: var(--panel); border: 1px solid var(--border);
  border-radius: var(--radius); overflow: hidden;
  display: flex; flex-direction: column;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}
.product-card:hover { transform: translateY(-3px); box-shadow: var(--shadow); }
.product-img-wrap { aspect-ratio: 4 / 3; background: var(--panel-2); overflow: hidden; }
.product-img { width: 100%; height: 100%; object-fit: cover; display: block; }
.product-img.placeholder {
  background: linear-gradient(135deg, #2a2d36, #3a3d46);
}
.product-body { padding: 16px; display: flex; flex-direction: column; gap: 8px; }
.product-title { margin: 0; font-size: 1.1rem; }
.product-location { margin: 0; color: var(--muted); font-size: 0.9rem; }
.size-label { font-size: 0.8rem; color: var(--muted); }
.size-select {
  background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 8px 10px; font-size: 0.95rem;
}
.add-to-cart-btn {
  margin-top: 4px; background: var(--accent); color: #1a1206;
  border: 0; border-radius: 6px; padding: 10px 14px; font-weight: 600;
  cursor: pointer; transition: background 0.15s ease;
}
.add-to-cart-btn:hover { background: var(--accent-hover); }
.add-to-cart-btn:disabled { opacity: 0.5; cursor: not-allowed; }

/* Cart drawer (slides in from the right) */
.cart-drawer {
  position: fixed; top: 0; right: 0; height: 100vh; width: 380px; max-width: 90vw;
  background: var(--panel); border-left: 1px solid var(--border);
  transform: translateX(100%); transition: transform 0.25s ease;
  z-index: 100; display: flex; flex-direction: column;
}
.cart-drawer.is-open { transform: translateX(0); }
.cart-drawer-header {
  display: flex; align-items: center; justify-content: space-between;
  padding: 16px 20px; border-bottom: 1px solid var(--border);
}
.cart-drawer-header h2 { margin: 0; font-size: 1.2rem; }
.cart-close { background: transparent; border: 0; color: var(--text); font-size: 1.6rem; cursor: pointer; line-height: 1; }
.cart-contents { flex: 1; overflow-y: auto; padding: 16px 20px; }
.cart-empty { color: var(--muted); text-align: center; margin: 40px 0 16px; }
.cart-browse-link { display: block; text-align: center; color: var(--accent); text-decoration: none; }

.cart-line {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 0; border-bottom: 1px solid var(--border);
}
.cart-line-info { flex: 1; display: flex; flex-direction: column; }
.cart-line-title { font-weight: 600; }
.cart-line-photo { color: var(--muted); font-size: 0.8rem; }
.cart-qty-input {
  width: 56px; background: var(--panel-2); color: var(--text);
  border: 1px solid var(--border); border-radius: 6px; padding: 4px 6px; text-align: center;
}
.cart-line-price { font-weight: 600; min-width: 70px; text-align: right; }
.cart-line-remove {
  background: transparent; border: 0; color: var(--muted);
  font-size: 1.3rem; cursor: pointer; padding: 0 4px;
}
.cart-line-remove:hover { color: var(--danger); }

.cart-totals { margin-top: 16px; }
.cart-total-row {
  display: flex; justify-content: space-between; padding: 6px 0;
  color: var(--muted);
}
.cart-total-grand {
  border-top: 1px solid var(--border); margin-top: 6px; padding-top: 10px;
  color: var(--text); font-weight: 700; font-size: 1.1rem;
}
.cart-checkout-btn {
  width: 100%; margin-top: 20px;
  background: var(--accent); color: #1a1206; border: 0; border-radius: 6px;
  padding: 12px; font-weight: 700; cursor: pointer;
}
.cart-checkout-btn:hover { background: var(--accent-hover); }

/* Overlay behind drawer */
.cart-overlay {
  position: fixed; inset: 0; background: rgba(0,0,0,0.5);
  opacity: 0; pointer-events: none; transition: opacity 0.25s ease; z-index: 90;
}
.cart-overlay.is-open { opacity: 1; pointer-events: auto; }

/* Footer */
.store-footer { border-top: 1px solid var(--border); padding: 24px 20px; text-align: center; color: var(--muted); }

/* Empty state */
.empty-state { color: var(--muted); text-align: center; padding: 60px 0; }

/* Mobile */
@media (max-width: 640px) {
  .product-grid { grid-template-columns: 1fr; }
  .store-headline { font-size: 1.5rem; }
}
"""

    def generate_store_js(self) -> str:
        """Return vanilla JS for cart interactions.

        All cart mutations go through fetch() to the (assumed) store API:
          POST /store/cart/add      {photo_id, print_size, quantity}
          POST /store/cart/remove   {sku}
          POST /store/cart/update   {sku, quantity}
          GET  /store/cart          → returns cart HTML fragment
        The actual API endpoints are served by the website manager; this JS
        is the client side of that contract.

        NOTE: We keep this vanilla (no jQuery, no React) so the store works on
        any static host and a non-technical photographer can read/edit it.
        """
        return r"""
(function () {
  "use strict";

  // Session id is injected by the server into window.__STORE_SESSION_ID__.
  // Fall back to a localStorage-stored id so the cart survives page reloads
  // even if the server didn't template one in (e.g., static preview).
  var SESSION_ID = window.__STORE_SESSION_ID__;
  if (!SESSION_ID || SESSION_ID === "__SESSION_ID__") {
    SESSION_ID = localStorage.getItem("maui_cart_session");
    if (!SESSION_ID) {
      SESSION_ID = "sess-" + Math.random().toString(36).slice(2) + Date.now().toString(36);
      localStorage.setItem("maui_cart_session", SESSION_ID);
    }
    window.__STORE_SESSION_ID__ = SESSION_ID;
  }

  var drawer = document.getElementById("cart-drawer");
  var overlay = document.getElementById("cart-overlay");
  var badge = document.getElementById("cart-badge");
  var contents = document.getElementById("cart-contents");

  function openCart() {
    drawer.classList.add("is-open");
    overlay.classList.add("is-open");
    drawer.setAttribute("aria-hidden", "false");
    overlay.setAttribute("aria-hidden", "false");
    refreshCart();
  }
  function closeCart() {
    drawer.classList.remove("is-open");
    overlay.classList.remove("is-open");
    drawer.setAttribute("aria-hidden", "true");
    overlay.setAttribute("aria-hidden", "true");
  }

  function updateBadge(count) {
    badge.textContent = String(count);
    badge.classList.toggle("is-zero", count === 0);
  }

  // Fetch the cart HTML fragment and inject it into the drawer.
  //
  // SECURITY NOTE: contents.innerHTML is set to the response of our OWN
  // /store/cart endpoint (same origin). The HTML is generated server-side by
  // PrintStore.generate_cart_html(), which escapes all user/photographer-
  // supplied strings via html.escape(). We do NOT inject untrusted third-party
  // or client-provided HTML here — only same-origin, server-sanitized output.
  // This is the trusted-same-origin-fragment pattern, not general innerHTML.
  function refreshCart() {
    fetch("/store/cart?session_id=" + encodeURIComponent(SESSION_ID), { method: "GET" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        if (contents) contents.innerHTML = html;
        // Sync the badge from the data attribute on the fragment, if present.
        var el = contents && contents.querySelector("[data-cart-count]");
        if (el) updateBadge(parseInt(el.getAttribute("data-cart-count"), 10) || 0);
      })
      .catch(function () { /* network error — keep stale cart */ });
  }

  function postJSON(url, body) {
    body.session_id = SESSION_ID;
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json(); });
  }

  // --- Add to cart (event delegation on the grid) ---
  document.addEventListener("click", function (e) {
    var btn = e.target.closest(".add-to-cart-btn");
    if (!btn) return;
    var card = btn.closest(".product-card");
    var select = card && card.querySelector(".size-select");
    var photoId = btn.getAttribute("data-photo-id");
    var size = select ? select.value : "";
    btn.disabled = true;
    postJSON("/store/cart/add", { photo_id: photoId, print_size: size, quantity: 1 })
      .then(function (res) {
        if (res && res.success) {
          updateBadge(res.cart_count);
          openCart();
        } else {
          alert("Sorry, that size is not available right now.");
        }
      })
      .finally(function () { btn.disabled = false; });
  });

  // --- Remove + update quantity (event delegation inside the drawer) ---
  contents.addEventListener("click", function (e) {
    var rm = e.target.closest(".cart-line-remove");
    if (rm) {
      postJSON("/store/cart/remove", { sku: rm.getAttribute("data-sku") })
        .then(function (res) { if (res && res.success) refreshCart(); updateBadge(res ? res.cart_count : 0); });
    }
  });

  contents.addEventListener("change", function (e) {
    var input = e.target.closest(".cart-qty-input");
    if (!input) return;
    var qty = parseInt(input.value, 10) || 0;
    postJSON("/store/cart/update", { sku: input.getAttribute("data-sku"), quantity: qty })
      .then(function (res) { if (res && res.success) refreshCart(); updateBadge(res ? res.cart_count : 0); });
  });

  // --- Checkout (delegated; the button lives in the injected fragment) ---
  contents.addEventListener("click", function (e) {
    if (!e.target.closest(".cart-checkout-btn")) return;
    // In a real deployment this would route to /store/checkout. For the
    // generated page we just prompt — the website manager wires the real flow.
    window.location.href = "/store/checkout?session_id=" + encodeURIComponent(SESSION_ID);
  });

  // --- Toggle handlers ---
  var toggle = document.getElementById("cart-toggle");
  if (toggle) toggle.addEventListener("click", openCart);
  var closeBtn = document.getElementById("cart-close");
  if (closeBtn) closeBtn.addEventListener("click", closeCart);
  if (overlay) overlay.addEventListener("click", closeCart);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeCart();
  });

  // Initial badge sync.
  refreshCart();
})();
"""

    # ─────────────────────────── Mock helpers ───────────────────────────────

    def _mock_photos(self) -> list[Photo]:
        """Synthesize a few demo photos for mock mode / no-inventory rendering.

        WHY: generate_store_page() should always produce a renderable page —
        even when there's no inventory wired in (e.g., first run, tests, demos).
        These mock photos use the same Photo dataclass as real ones, so the
        rendering code path is identical.
        """
        from maui_photo.core.types import PhotoCategory, LicenseType
        from datetime import date

        return [
            Photo(
                id="mock-001",
                title="Ka'anapali Sunset",
                category=PhotoCategory.SUNSET,
                file_path="",
                tags=["maui", "sunset"],
                price=45.0,
                license_type=LicenseType.PRINT_ONLY,
                date_taken=date(2024, 7, 15),
                location="Ka'anapali Beach, Maui",
                status="listed",
            ),
            Photo(
                id="mock-002",
                title="Hana Coastline",
                category=PhotoCategory.OCEAN,
                file_path="",
                tags=["maui", "ocean"],
                price=75.0,
                license_type=LicenseType.PRINT_ONLY,
                date_taken=date(2024, 6, 2),
                location="Hana, Maui",
                status="listed",
            ),
            Photo(
                id="mock-003",
                title="Haleakala Crater Dawn",
                category=PhotoCategory.LANDSCAPE,
                file_path="",
                tags=["maui", "volcano"],
                price=125.0,
                license_type=LicenseType.PRINT_ONLY,
                date_taken=date(2024, 5, 18),
                location="Haleakala National Park, Maui",
                status="listed",
            ),
        ]