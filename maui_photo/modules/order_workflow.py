"""Order workflow module — state-machine lifecycle for customer orders, backed by SQLite.

WHY: A photographer's order pipeline has a strict lifecycle:
  DRAFT → PENDING → PAID → PRINTING → SHIPPED → DELIVERED
  with side exits to CANCELLED (from any state) and REFUNDED (from PAID).
  Encoding this as a *state machine* (rather than free-form status updates)
  prevents the most common operational bugs:
    - shipping an unpaid order
    - refunding an order that was never paid
    - "advancing" an already-delivered order
  Each transition is validated against an explicit transition table, so
  invalid moves raise ValueError *before* any data is written.

NOTE: This module is the SQLite persistence layer for Order objects defined in
core/types.py. It serializes line items as JSON inside a TEXT column — this
keeps the schema simple (no join table for items) while still allowing
per-item queries via json_extract() if needed later. The trade-off is that
item-level updates require a read-modify-write cycle, which we do in
add_item_to_order().

NOTE: When config.mock_mode is True, we use an in-memory SQLite database
(":memory:"). This means the database lives only as long as the
OrderWorkflow instance holds its connection — closing the connection or
dropping the instance wipes all data. This is intentional for testing: each
test gets a fresh, isolated database with zero setup or teardown.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import date, datetime
from typing import Callable, Optional

from maui_photo.core.config import Config
from maui_photo.core.types import Order, OrderItem, OrderStatus


# ─────────────────────────── State Machine Definition ──────────────────────
#
# The forward chain defines the happy-path progression. advance_status() uses
# this to figure out the "next" status automatically — callers don't specify
# a target status, they just say "move this order forward."
#
# WHY a separate _FORWARD_NEXT map instead of just _VALID_TRANSITIONS?
#   advance_status() needs to know *which* valid transition is the "forward"
#   one. A PAID order can validly go to PRINTING, REFUNDED, or CANCELLED —
#   but "advance" specifically means PRINTING. This map encodes that intent.

_FORWARD_NEXT: dict[OrderStatus, Optional[OrderStatus]] = {
    OrderStatus.DRAFT: OrderStatus.PENDING,
    OrderStatus.PENDING: OrderStatus.PAID,
    OrderStatus.PAID: OrderStatus.PRINTING,
    OrderStatus.PRINTING: OrderStatus.SHIPPED,
    OrderStatus.SHIPPED: OrderStatus.DELIVERED,
    OrderStatus.DELIVERED: None,    # terminal — no further forward step
    OrderStatus.REFUNDED: None,     # terminal
    OrderStatus.CANCELLED: None,    # terminal
}

# The full transition table: which new statuses are legal from each current
# status. This is the authoritative validation source. _FORWARD_NEXT is a
# subset of this (the "forward" choice when multiple options exist).
#
# Key design decisions:
#   - CANCELLED is reachable from every non-terminal state (per requirements:
#     "any status → CANCELLED"). Terminal states (CANCELLED, REFUNDED) have
#     empty sets — once you're cancelled or refunded, you're done.
#   - REFUNDED is only reachable from PAID (per requirements: "PAID → REFUNDED").
#   - DELIVERED can still be cancelled (e.g., customer refuses delivery),
#     but cannot be refunded through this workflow.

_VALID_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.DRAFT:     {OrderStatus.PENDING, OrderStatus.CANCELLED},
    OrderStatus.PENDING:   {OrderStatus.PAID, OrderStatus.CANCELLED},
    OrderStatus.PAID:      {OrderStatus.PRINTING, OrderStatus.REFUNDED, OrderStatus.CANCELLED},
    OrderStatus.PRINTING:  {OrderStatus.SHIPPED, OrderStatus.CANCELLED},
    OrderStatus.SHIPPED:   {OrderStatus.DELIVERED, OrderStatus.CANCELLED},
    OrderStatus.DELIVERED: {OrderStatus.CANCELLED},
    OrderStatus.REFUNDED:  set(),   # terminal — no transitions allowed
    OrderStatus.CANCELLED: set(),   # terminal — no transitions allowed
}

# Statuses that count toward "revenue" in the revenue_report.
# An order counts as revenue once payment is confirmed (PAID) and through
# fulfillment. DRAFT/PENDING haven't been paid yet; CANCELLED/REFUNDED are
# excluded because the money was returned or never collected.
#
# NOTE: In a real system, REFUNDED orders would subtract from revenue. Here
# we keep it simple: revenue_report sums only orders in these statuses.
_REVENUE_STATUSES: set[OrderStatus] = {
    OrderStatus.PAID,
    OrderStatus.PRINTING,
    OrderStatus.SHIPPED,
    OrderStatus.DELIVERED,
}

# Maps each operational status to the manual action it needs.
# This drives pending_actions() — a human-readable "what needs my attention?"
# list for the photographer. Terminal and pre-action statuses (DRAFT, DELIVERED,
# REFUNDED, CANCELLED) are omitted because they need no manual step.
#
# WHY: The dashboard and CLI both need to show "here's what you need to do
# today." Rather than each consumer figuring out which statuses are actionable,
# we centralize that knowledge here.

_PENDING_ACTIONS: dict[OrderStatus, tuple[str, str]] = {
    # (action_code, human_description)
    OrderStatus.PENDING: (
        "collect_payment",
        "Order is awaiting payment — follow up with customer or mark as paid.",
    ),
    OrderStatus.PAID: (
        "send_to_print_partner",
        "Order is paid and needs to be sent to the print partner for fulfillment.",
    ),
    OrderStatus.PRINTING: (
        "ship_order",
        "Order is at the print partner — ship once prints are ready.",
    ),
    OrderStatus.SHIPPED: (
        "confirm_delivery",
        "Order has shipped — confirm delivery with the customer.",
    ),
}


class OrderWorkflow:
    """Manages the full lifecycle of orders with SQLite-backed persistence.

    Responsibilities:
      - CRUD: create, read (single + list), update (add items, change status)
      - State machine enforcement: validates every status transition
      - Hooks: fires a callback on each status change (for logging, webhooks, etc.)
      - Reporting: pending actions list, revenue report

    Usage:
        config = Config.from_yaml()
        workflow = OrderWorkflow(config)
        order = workflow.create_order(Order(customer_name="Jane", ...))
        order = workflow.add_item_to_order(order.id, OrderItem(...))
        order = workflow.advance_status(order.id)  # DRAFT → PENDING
        ...
    """

    def __init__(self, config: Config):
        """Initialize the workflow with a SQLite connection.

        In mock_mode, uses an in-memory database (":memory:") that lives only
        as long as this instance. In production mode, opens (or creates) the
        file at config.orders_db_path.
        """
        self._config = config
        self._status_hook: Optional[Callable[[Order, OrderStatus, OrderStatus], None]] = None

        # --- Connection setup ---
        #
        # check_same_thread=False allows the connection to be used across
        # threads (e.g., if a web server handles requests in a thread pool).
        # This is safe as long as we don't make concurrent writes — SQLite
        # will serialize access, but may raise "database is locked" under
        # heavy contention. For this project's scale (single photographer),
        # that's not a concern.
        if config.mock_mode:
            # In-memory: data vanishes when the connection closes.
            # Perfect for tests — no temp files to clean up.
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            # Production: resolve the relative path to an absolute path,
            # create parent directories, then open the file.
            db_path = config.resolve_db_path(config.orders_db_path)
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(db_path), check_same_thread=False)

        # Use Row factory so we can access columns by name:
        #   row["customer_name"] instead of row[1]
        # This makes _row_to_order() much more readable and robust to
        # column-order changes in the schema.
        self._conn.row_factory = sqlite3.Row

        # Create the table schema if it doesn't exist.
        self._init_db()

    # ────────────────────────── Schema & Connection ──────────────────────────

    def _init_db(self) -> None:
        """Create the orders table if it doesn't already exist.

        WHY CREATE TABLE IF NOT EXISTS: This is idempotent — safe to call
        on every instantiation. In production, the database file persists
        across restarts, and we don't want to clobber existing data.
        """
        # NOTE: items is stored as a JSON string (TEXT), not a separate
        # table. This is a deliberate trade-off:
        #   + Simpler schema, fewer joins, easier to reason about
        #   + Atomic updates (change items + total in one UPDATE)
        #   − Can't query individual items at the SQL level without json_extract
        #   − No foreign-key enforcement on item.photo_id
        # For a single-photographer shop, the simplicity wins.
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id               TEXT PRIMARY KEY,
                customer_name    TEXT NOT NULL DEFAULT '',
                customer_email   TEXT NOT NULL DEFAULT '',
                items            TEXT NOT NULL DEFAULT '[]',
                status           TEXT NOT NULL DEFAULT 'draft',
                total            REAL NOT NULL DEFAULT 0.0,
                created_at       TEXT NOT NULL,
                updated_at       TEXT NOT NULL,
                notes            TEXT NOT NULL DEFAULT '',
                print_partner    TEXT NOT NULL DEFAULT '',
                promo_code       TEXT NOT NULL DEFAULT '',
                shipping_address TEXT NOT NULL DEFAULT ''
            )
            """
        )
        self._conn.commit()

    def close(self) -> None:
        """Close the database connection.

        In mock_mode, this destroys all data (in-memory DB).
        Call this when the workflow is no longer needed, or use it as
        a context manager exit point.
        """
        self._conn.close()

    # ──────────────────────────── Serialization ──────────────────────────────

    def _row_to_order(self, row: sqlite3.Row) -> Order:
        """Convert a SQLite Row into an Order object.

        This is the inverse of _save_order(). It deserializes:
          - items: JSON string → list[OrderItem]
          - status: string → OrderStatus enum
          - created_at / updated_at: ISO string → datetime

        WHY a dedicated method: Every read method (get_order, list_orders)
        needs this conversion. Centralizing it prevents drift — if we add
        a new column, we only update here and _save_order, not every query.
        """
        # Parse the items JSON back into a list of OrderItem objects.
        # Order.from_dict already handles the filtering of unknown keys
        # (like the computed 'line_total' that to_dict() includes).
        raw_items = json.loads(row["items"]) if row["items"] else []
        items = [
            OrderItem(
                photo_id=item.get("photo_id", ""),
                sku=item.get("sku", ""),
                print_size=item.get("print_size", ""),
                quantity=int(item.get("quantity", 1)),
                unit_price=float(item.get("unit_price", 0.0)),
            )
            for item in raw_items
        ]

        # Build the Order using from_dict for consistency — it handles
        # enum deserialization and datetime parsing via the helpers in
        # core/types.py. We pass the row as a plain dict.
        return Order.from_dict({
            "id": row["id"],
            "customer_name": row["customer_name"],
            "customer_email": row["customer_email"],
            "items": raw_items,  # from_dict will rebuild OrderItem list
            "status": row["status"],
            "total": row["total"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "notes": row["notes"],
            "print_partner": row["print_partner"],
            "promo_code": row["promo_code"],
            "shipping_address": row["shipping_address"],
        })

    def _save_order(self, order: Order) -> None:
        """Insert or update an order in the database (upsert pattern).

        WHY INSERT OR REPLACE instead of separate INSERT/UPDATE:
        This method is called from multiple places (create_order,
        add_item_to_order, _transition). A single upsert simplifies the
        code — callers don't need to know whether the order already exists.
        The trade-off is that INSERT OR REPLACE deletes and re-inserts the
        row, which resets any columns not in the SET clause. Since we always
        write all columns, this is safe.

        NOTE: All values are passed as SQL parameters (?), never string-
        interpolated. This is the #1 defense against SQL injection — even
        though this is a local desktop app, parameterized queries are a
        non-negotiable habit.
        """
        # Serialize items to JSON for storage.
        # We use Order.to_dict() which calls OrderItem.to_dict() for each item.
        items_json = json.dumps([item.to_dict() for item in order.items])

        self._conn.execute(
            """
            INSERT OR REPLACE INTO orders
                (id, customer_name, customer_email, items, status, total,
                 created_at, updated_at, notes, print_partner, promo_code,
                 shipping_address)
            VALUES
                (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order.id,
                order.customer_name,
                order.customer_email,
                items_json,
                order.status.value,          # store enum as its string value
                order.total,
                order.created_at.isoformat() if order.created_at else datetime.now().isoformat(),
                order.updated_at.isoformat() if order.updated_at else datetime.now().isoformat(),
                order.notes,
                order.print_partner,
                order.promo_code,
                order.shipping_address,
            ),
        )
        self._conn.commit()

    # ──────────────────────────── Core Transition Logic ──────────────────────

    def _transition(self, order_id: str, new_status: OrderStatus) -> Order:
        """Validate and apply a status transition.

        This is the single chokepoint for all status changes. The public
        methods (advance_status, cancel_order, refund_order) all delegate
        here, which ensures:
          1. Validation always runs (no bypass path)
          2. The status hook always fires
          3. updated_at is always refreshed

        Raises:
            ValueError: if the order doesn't exist, or the transition is
                        not in _VALID_TRANSITIONS.
        """
        # Fetch the current order — we need its current status to validate.
        order = self.get_order(order_id)
        if order is None:
            raise ValueError(f"Order not found: {order_id}")

        old_status = order.status

        # --- Validate the transition ---
        # Look up what transitions are legal from the current status.
        # If new_status isn't in that set, reject with a clear message.
        allowed = _VALID_TRANSITIONS.get(old_status, set())
        if new_status not in allowed:
            raise ValueError(
                f"Invalid status transition: {old_status.value} → {new_status.value}. "
                f"Valid transitions from {old_status.value}: "
                f"{[s.value for s in sorted(allowed, key=lambda s: s.value)]}"
            )

        # --- Apply the transition ---
        order.status = new_status
        order.updated_at = datetime.now()
        self._save_order(order)

        # --- Fire the status hook (if one is registered) ---
        # The hook is a side-effect channel: logging, webhook notification,
        # analytics event, etc. It receives the order object, old status,
        # and new status. We fire it *after* the DB write succeeds so the
        # hook sees the persisted state.
        #
        # NOTE: We wrap the hook call in a try/except so a buggy hook
        # doesn't corrupt the workflow. The transition has already been
        # saved — failing in the hook shouldn't roll it back.
        if self._status_hook is not None:
            try:
                self._status_hook(order, old_status, new_status)
            except Exception:
                # Swallow hook errors — the transition is already committed.
                # In production you'd log this; here we silently continue.
                pass

        return order

    # ──────────────────────────── Public CRUD Methods ────────────────────────

    def create_order(self, order: Order) -> Order:
        """Create a new order in the database.

        Assigns a UUID-based ID, sets created_at/updated_at timestamps,
        forces the initial status to DRAFT, and computes the total from
        line items. Returns the fully populated Order.

        WHY force DRAFT: Even if the caller sets a different status on the
        input Order, every order starts life as DRAFT. This prevents
        bypassing the state machine — you can't create an order that's
        already "shipped." The only way to change status is through
        advance_status / cancel_order / refund_order.
        """
        # Generate a short, unique, human-readable order ID.
        # Format: "ord-" + first 12 hex chars of a UUID4.
        # WHY not the full UUID? Full UUIDs are 36 chars and hard to read
        # in URLs, emails, and receipts. 12 hex chars gives 48 bits of
        # entropy — collision probability is negligible for a small business.
        if not order.id:
            order.id = f"ord-{uuid.uuid4().hex[:12]}"

        # Force initial state — every order starts as DRAFT.
        order.status = OrderStatus.DRAFT

        # Set timestamps if not already provided.
        now = datetime.now()
        if order.created_at is None:
            order.created_at = now
        if order.updated_at is None:
            order.updated_at = now

        # Compute total from line items — don't trust a caller-supplied total.
        # This ensures the stored total always matches the actual items.
        order.total = order.computed_total

        self._save_order(order)
        return order

    def add_item_to_order(self, order_id: str, item: OrderItem) -> Order:
        """Add a line item to an existing order and recalculate the total.

        This performs a read-modify-write cycle:
          1. Read the order (including its current items from JSON)
          2. Append the new item
          3. Recalculate total from all items
          4. Write back

        WHY read-modify-write instead of a SQL UPDATE with json_insert:
        SQLite's JSON functions vary by version, and the logic for
        recalculating the total is cleaner in Python. The trade-off is a
        tiny race window if two callers add items simultaneously — acceptable
        for a single-user desktop app.

        Raises:
            ValueError: if the order doesn't exist.
        """
        order = self.get_order(order_id)
        if order is None:
            raise ValueError(f"Order not found: {order_id}")

        # Append the new item to the existing list.
        order.items.append(item)

        # Recalculate the total from *all* items (including the new one).
        # Using computed_total ensures consistency — we never store a total
        # that doesn't match the items.
        order.total = order.computed_total

        # Refresh the updated_at timestamp — this is a modification.
        order.updated_at = datetime.now()

        self._save_order(order)
        return order

    def advance_status(self, order_id: str) -> Order:
        """Move an order to the next status in the forward chain.

        The caller doesn't specify a target status — the method looks up
        the next forward step from _FORWARD_NEXT. This enforces the
        happy-path progression: DRAFT→PENDING→PAID→PRINTING→SHIPPED→DELIVERED.

        For side transitions (cancel, refund), use cancel_order() or
        refund_order() instead.

        Raises:
            ValueError: if the order doesn't exist or is already at a
                        terminal state (DELIVERED, CANCELLED, REFUNDED).
        """
        order = self.get_order(order_id)
        if order is None:
            raise ValueError(f"Order not found: {order_id}")

        current = order.status
        next_status = _FORWARD_NEXT.get(current)

        # If there's no forward step (None), the order is at a terminal
        # state in the forward chain. This is either DELIVERED (success!)
        # or a terminal side-state (CANCELLED / REFUNDED).
        if next_status is None:
            raise ValueError(
                f"Cannot advance order {order_id}: {current.value} is a terminal "
                f"status with no forward transition."
            )

        # Delegate to _transition for validation, hook firing, and persistence.
        return self._transition(order_id, next_status)

    def cancel_order(self, order_id: str, reason: str = "") -> Order:
        """Cancel an order from any non-terminal state.

        Cancellation is allowed from every status except CANCELLED and
        REFUNDED (those are terminal — you can't cancel an already-cancelled
        or already-refunded order).

        The reason string is appended to the order's notes field, creating
        an audit trail of *why* the order was cancelled.

        Raises:
            ValueError: if the order doesn't exist or is already in a
                        terminal state (CANCELLED or REFUNDED).
        """
        order = self.get_order(order_id)
        if order is None:
            raise ValueError(f"Order not found: {order_id}")

        # Append the cancellation reason to notes for auditability.
        # We do this *before* calling _transition so the reason is saved
        # as part of the same write cycle.
        if reason:
            timestamp = datetime.now().isoformat()
            note_line = f"[{timestamp}] Cancelled: {reason}"
            order.notes = f"{order.notes}\n{note_line}" if order.notes else note_line
            self._save_order(order)  # persist the note before transition

        # CANCELLED is in the allowed set for every non-terminal status.
        return self._transition(order_id, OrderStatus.CANCELLED)

    def refund_order(self, order_id: str, reason: str = "") -> Order:
        """Refund a paid order.

        Refunds are only allowed from PAID status — you can't refund an
        order that hasn't been paid, and you can't refund an order that's
        already been printed/shipped (those would need a different process,
        potentially involving the print partner).

        The reason string is appended to the order's notes field.

        Raises:
            ValueError: if the order doesn't exist, or the current status
                        is not PAID.
        """
        order = self.get_order(order_id)
        if order is None:
            raise ValueError(f"Order not found: {order_id}")

        # Append the refund reason to notes for auditability.
        if reason:
            timestamp = datetime.now().isoformat()
            note_line = f"[{timestamp}] Refunded: {reason}"
            order.notes = f"{order.notes}\n{note_line}" if order.notes else note_line
            self._save_order(order)  # persist the note before transition

        # REFUNDED is only in the allowed set for PAID. If the current
        # status is anything else, _transition will raise ValueError.
        return self._transition(order_id, OrderStatus.REFUNDED)

    def get_order(self, order_id: str) -> Optional[Order]:
        """Retrieve a single order by ID, or None if not found.

        This is the primary read method — it's used internally by
        _transition, add_item_to_order, etc., and externally for display.
        """
        # Parameterized query — the ? placeholder is filled by sqlite3's
        # escaping logic, not string interpolation.
        row = self._conn.execute(
            "SELECT * FROM orders WHERE id = ?",
            (order_id,),
        ).fetchone()

        if row is None:
            return None
        return self._row_to_order(row)

    def list_orders(self, status: Optional[OrderStatus] = None) -> list[Order]:
        """List all orders, optionally filtered by status.

        When status is provided, only orders matching that status are
        returned. When status is None, all orders are returned.

        Results are ordered by created_at descending (newest first) —
        this is the most useful default for dashboards and lists.
        """
        if status is not None:
            # Filter by status — parameterized.
            rows = self._conn.execute(
                "SELECT * FROM orders WHERE status = ? ORDER BY created_at DESC",
                (status.value,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM orders ORDER BY created_at DESC"
            ).fetchall()

        return [self._row_to_order(row) for row in rows]

    # ──────────────────────────── Reporting Methods ──────────────────────────

    def pending_actions(self) -> list[dict]:
        """Return a list of orders that need manual attention.

        Each entry is a dict with the order's key fields and the action
        that needs to be taken. This powers the "what do I need to do
        today?" view in the dashboard.

        The mapping of status → action is defined in _PENDING_ACTIONS.
        Orders in DRAFT, DELIVERED, REFUNDED, or CANCELLED are excluded
        because they require no manual step.

        Returns:
            list of dicts, each with keys:
              - order_id, customer_name, status, total, action, action_description
        """
        results: list[dict] = []

        # Query all orders whose status is in the pending-actions map.
        # We build a parameterized IN clause with the right number of ?.
        statuses = list(_PENDING_ACTIONS.keys())
        placeholders = ", ".join("?" * len(statuses))
        params = tuple(s.value for s in statuses)

        rows = self._conn.execute(
            f"SELECT * FROM orders WHERE status IN ({placeholders}) "
            f"ORDER BY created_at ASC",  # oldest first — FIFO for ops
            params,
        ).fetchall()

        for row in rows:
            order = self._row_to_order(row)
            action_code, action_desc = _PENDING_ACTIONS[order.status]
            results.append({
                "order_id": order.id,
                "customer_name": order.customer_name,
                "status": order.status.value,
                "total": order.total,
                "action": action_code,
                "action_description": action_desc,
            })

        return results

    def revenue_report(self, start_date: date, end_date: date) -> dict:
        """Generate a revenue report for a date range.

        The report covers all orders created between start_date and end_date
        (inclusive). Revenue is counted only for orders in revenue-eligible
        statuses (PAID, PRINTING, SHIPPED, DELIVERED) — unpaid or cancelled
        orders don't count toward revenue.

        Args:
            start_date: First date of the report range (inclusive).
            end_date: Last date of the report range (inclusive).

        Returns:
            dict with keys:
              - total_revenue: sum of totals for revenue-eligible orders
              - order_count: total number of orders in the range
              - avg_order_value: total_revenue / order_count (0.0 if no orders)
              - by_status: {status_name: {"count": N, "revenue": R}}
        """
        # We use SQLite's date() function to extract the date portion from
        # the ISO datetime string in created_at. This lets us compare
        # against plain date strings (YYYY-MM-DD).
        #
        # NOTE: date() in SQLite operates on the first 10 chars of an ISO
        # string ("2026-07-20"), which is exactly what we want.
        rows = self._conn.execute(
            "SELECT * FROM orders "
            "WHERE date(created_at) >= ? AND date(created_at) <= ? "
            "ORDER BY created_at ASC",
            (start_date.isoformat(), end_date.isoformat()),
        ).fetchall()

        orders = [self._row_to_order(row) for row in rows]

        # --- Aggregate ---
        total_revenue = 0.0
        order_count = len(orders)

        # Build the by-status breakdown.
        # Each status gets a count and a revenue subtotal.
        # Revenue is only counted for _REVENUE_STATUSES; other statuses
        # show count > 0 but revenue = 0.0.
        by_status: dict[str, dict] = {}

        for order in orders:
            status_name = order.status.value

            # Initialize the status bucket if we haven't seen it yet.
            if status_name not in by_status:
                by_status[status_name] = {"count": 0, "revenue": 0.0}

            by_status[status_name]["count"] += 1

            # Only count revenue for eligible statuses.
            if order.status in _REVENUE_STATUSES:
                by_status[status_name]["revenue"] += order.total
                total_revenue += order.total

        # Average order value — guard against division by zero.
        avg_order_value = total_revenue / order_count if order_count > 0 else 0.0

        return {
            "total_revenue": round(total_revenue, 2),
            "order_count": order_count,
            "avg_order_value": round(avg_order_value, 2),
            "by_status": by_status,
        }

    # ──────────────────────────── Hook Management ────────────────────────────

    def set_status_hook(
        self, callback: Callable[[Order, OrderStatus, OrderStatus], None]
    ) -> None:
        """Register a callback fired on every status transition.

        The callback receives three arguments:
          - order: the Order object (with the new status already applied)
          - old_status: the OrderStatus before the transition
          - new_status: the OrderStatus after the transition

        Use cases:
          - Logging status changes to an audit log
          - Sending webhook notifications (e.g., "order shipped" → customer email)
          - Updating a real-time dashboard
          - Triggering downstream workflows (e.g., PAID → send to print partner API)

        Only one hook can be registered at a time. Calling this again
        replaces the previous hook. Pass None to clear the hook.

        NOTE: The hook is called synchronously during _transition(), after
        the DB write but before the method returns. If the hook is slow
        (e.g., an HTTP call), it will block the caller. For production use,
        consider making the hook enqueue an async task instead.
        """
        self._status_hook = callback