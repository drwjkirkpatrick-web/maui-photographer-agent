"""Tests for OrderWorkflow — state machine, CRUD, reporting, and hooks.

WHY: The order workflow is the financial backbone of the photographer's
business. These tests verify:
  1. Orders can be created, stored, and retrieved (roundtrip integrity)
  2. The state machine enforces valid transitions and rejects invalid ones
  3. Line items and totals stay consistent
  4. Reporting (pending actions, revenue) produces correct numbers
  5. Status hooks fire on every transition

All tests run in mock_mode (in-memory SQLite). Each test method gets a
fresh OrderWorkflow instance via the fixture, so there's zero cross-test
contamination and no temp files to clean up.
"""

import pytest
from datetime import date, datetime

from maui_photo.core.config import Config
from maui_photo.core.types import Order, OrderItem, OrderStatus
from maui_photo.modules.order_workflow import OrderWorkflow


# ──────────────────────────── Test Fixtures ──────────────────────────────

@pytest.fixture
def config():
    """A Config with mock_mode=True (in-memory SQLite)."""
    return Config(mock_mode=True)


@pytest.fixture
def workflow(config):
    """A fresh OrderWorkflow with an empty in-memory database."""
    return OrderWorkflow(config)


@pytest.fixture
def sample_order():
    """A minimal Order with no items, ready to be created."""
    return Order(
        customer_name="Jane Doe",
        customer_email="jane@example.com",
        shipping_address="123 Beach Rd, Lahaina, HI 96761",
        print_partner="Bay Photo",
        promo_code="SUNSET20",
    )


@pytest.fixture
def sample_item():
    """A single OrderItem for an 8x10 print."""
    return OrderItem(
        photo_id="ph-001",
        sku="SKU-8x10",
        print_size="8x10",
        quantity=2,
        unit_price=45.0,
    )


def make_item(photo_id="ph-001", sku="SKU-001", size="8x10", qty=1, price=45.0):
    """Helper to create OrderItems with custom values in one line."""
    return OrderItem(
        photo_id=photo_id,
        sku=sku,
        print_size=size,
        quantity=qty,
        unit_price=price,
    )


# ──────────────────────────── Create & Get Tests ─────────────────────────

class TestCreateAndGet:
    """Tests for create_order and get_order roundtrip."""

    def test_create_order_and_get_order(self, workflow, sample_order):
        """Created order should be retrievable via get_order with all fields intact."""
        created = workflow.create_order(sample_order)
        retrieved = workflow.get_order(created.id)

        assert retrieved is not None
        assert retrieved.id == created.id
        assert retrieved.customer_name == "Jane Doe"
        assert retrieved.customer_email == "jane@example.com"
        assert retrieved.shipping_address == "123 Beach Rd, Lahaina, HI 96761"
        assert retrieved.print_partner == "Bay Photo"
        assert retrieved.promo_code == "SUNSET20"

    def test_create_order_generates_id_and_timestamps(self, workflow, sample_order):
        """create_order should assign an ID, created_at, and updated_at."""
        created = workflow.create_order(sample_order)

        # ID should be auto-generated and non-empty.
        assert created.id != ""
        assert created.id.startswith("ord-")

        # Timestamps should be set.
        assert created.created_at is not None
        assert created.updated_at is not None

        # On creation, created_at and updated_at should be equal.
        assert created.created_at == created.updated_at

    def test_create_order_forces_draft_status(self, workflow):
        """Even if caller sets a different status, create_order forces DRAFT."""
        # Sneak in a PAID status — the workflow should override it.
        order = Order(
            customer_name="Hacker",
            customer_email="h@ack.er",
            status=OrderStatus.PAID,  # trying to skip the queue!
        )
        created = workflow.create_order(order)
        assert created.status == OrderStatus.DRAFT

    def test_create_order_computes_total_from_items(self, workflow):
        """create_order should compute total from line items, not trust caller."""
        order = Order(
            customer_name="Jane",
            customer_email="jane@example.com",
            items=[
                make_item(qty=2, price=45.0),   # 90.0
                make_item(sku="SKU-002", size="16x20", qty=1, price=125.0),  # 125.0
            ],
            total=999.0,  # deliberately wrong — should be overwritten
        )
        created = workflow.create_order(order)
        assert created.total == 215.0  # 2*45 + 1*125

    def test_get_order_nonexistent_returns_none(self, workflow):
        """get_order with a bogus ID should return None, not raise."""
        assert workflow.get_order("ord-doesnotexist") is None


# ──────────────────────────── Add Item Tests ─────────────────────────────

class TestAddItem:
    """Tests for add_item_to_order."""

    def test_add_item_to_order_updates_total(self, workflow, sample_order, sample_item):
        """Adding an item should recalculate the total."""
        created = workflow.create_order(sample_order)
        assert created.total == 0.0  # no items yet

        # Add an item: 2 × $45 = $90
        updated = workflow.add_item_to_order(created.id, sample_item)
        assert updated.total == 90.0
        assert len(updated.items) == 1
        assert updated.item_count == 2  # quantity=2

    def test_add_multiple_items_accumulates(self, workflow, sample_order):
        """Adding multiple items should accumulate both items and total."""
        created = workflow.create_order(sample_order)

        # Add first item: 2 × $45 = $90
        workflow.add_item_to_order(created.id, make_item(qty=2, price=45.0))
        # Add second item: 1 × $125 = $125
        updated = workflow.add_item_to_order(
            created.id, make_item(sku="SKU-002", size="16x20", qty=1, price=125.0)
        )

        assert len(updated.items) == 2
        assert updated.total == 215.0  # 90 + 125
        assert updated.item_count == 3  # 2 + 1

    def test_add_item_to_nonexistent_raises(self, workflow, sample_item):
        """Adding an item to a non-existent order should raise ValueError."""
        with pytest.raises(ValueError, match="Order not found"):
            workflow.add_item_to_order("ord-bogus", sample_item)


# ──────────────────────────── State Machine Tests ────────────────────────

class TestStateMachine:
    """Tests for advance_status and transition validation."""

    def test_advance_status_full_lifecycle(self, workflow, sample_order, sample_item):
        """Advance an order through the complete forward lifecycle."""
        created = workflow.create_order(sample_order)
        workflow.add_item_to_order(created.id, sample_item)

        # Walk the full forward chain: DRAFT → PENDING → PAID → PRINTING → SHIPPED → DELIVERED
        order = workflow.advance_status(created.id)
        assert order.status == OrderStatus.PENDING

        order = workflow.advance_status(created.id)
        assert order.status == OrderStatus.PAID

        order = workflow.advance_status(created.id)
        assert order.status == OrderStatus.PRINTING

        order = workflow.advance_status(created.id)
        assert order.status == OrderStatus.SHIPPED

        order = workflow.advance_status(created.id)
        assert order.status == OrderStatus.DELIVERED

    def test_advance_status_from_terminal_raises(self, workflow, sample_order):
        """Advancing from DELIVERED (terminal) should raise ValueError."""
        created = workflow.create_order(sample_order)

        # Advance to DELIVERED.
        for _ in range(5):
            workflow.advance_status(created.id)

        # One more advance should fail — DELIVERED is terminal.
        with pytest.raises(ValueError, match="terminal"):
            workflow.advance_status(created.id)

    def test_invalid_transition_direct_draft_to_paid(self, workflow, sample_order):
        """Directly transitioning DRAFT→PAID should raise ValueError."""
        created = workflow.create_order(sample_order)
        assert created.status == OrderStatus.DRAFT

        # DRAFT → PAID is not in _VALID_TRANSITIONS[DRAFT] = {PENDING, CANCELLED}
        with pytest.raises(ValueError, match="Invalid status transition"):
            workflow._transition(created.id, OrderStatus.PAID)

    def test_invalid_transition_draft_to_refunded(self, workflow, sample_order):
        """Refunding a DRAFT order should raise (only PAID → REFUNDED is valid)."""
        created = workflow.create_order(sample_order)
        assert created.status == OrderStatus.DRAFT

        with pytest.raises(ValueError, match="Invalid status transition"):
            workflow.refund_order(created.id, reason="test")

    def test_advance_status_updates_timestamp(self, workflow, sample_order):
        """Each advance_status call should refresh updated_at."""
        created = workflow.create_order(sample_order)
        original_updated = created.updated_at

        # Advance and check that updated_at changed (or is >= original).
        order = workflow.advance_status(created.id)
        assert order.updated_at >= original_updated

    def test_advance_nonexistent_raises(self, workflow):
        """Advancing a non-existent order should raise ValueError."""
        with pytest.raises(ValueError, match="Order not found"):
            workflow.advance_status("ord-bogus")


# ──────────────────────────── Cancel & Refund Tests ──────────────────────

class TestCancelAndRefund:
    """Tests for cancel_order and refund_order."""

    def test_cancel_order_from_draft(self, workflow, sample_order):
        """Cancelling from DRAFT should work and set CANCELLED status."""
        created = workflow.create_order(sample_order)
        cancelled = workflow.cancel_order(created.id, reason="Customer changed mind")
        assert cancelled.status == OrderStatus.CANCELLED
        assert "Cancelled: Customer changed mind" in cancelled.notes

    def test_cancel_order_from_paid(self, workflow, sample_order):
        """Cancelling from PAID should work (CANCELLED is valid from any non-terminal state)."""
        created = workflow.create_order(sample_order)
        workflow.advance_status(created.id)  # DRAFT → PENDING
        workflow.advance_status(created.id)  # PENDING → PAID

        cancelled = workflow.cancel_order(created.id, reason="Payment fraud")
        assert cancelled.status == OrderStatus.CANCELLED

    def test_cancel_order_from_delivered(self, workflow, sample_order):
        """Cancelling from DELIVERED should work (customer refuses delivery)."""
        created = workflow.create_order(sample_order)
        for _ in range(5):
            workflow.advance_status(created.id)  # → DELIVERED

        cancelled = workflow.cancel_order(created.id, reason="Refused delivery")
        assert cancelled.status == OrderStatus.CANCELLED

    def test_cancel_already_cancelled_raises(self, workflow, sample_order):
        """Cancelling an already-cancelled order should raise (terminal state)."""
        created = workflow.create_order(sample_order)
        workflow.cancel_order(created.id, reason="First cancel")

        with pytest.raises(ValueError, match="Invalid status transition"):
            workflow.cancel_order(created.id, reason="Double cancel")

    def test_cancel_order_records_reason_in_notes(self, workflow, sample_order):
        """The cancellation reason should be appended to the order's notes."""
        created = workflow.create_order(sample_order)
        cancelled = workflow.cancel_order(created.id, reason="Out of stock")
        assert "Out of stock" in cancelled.notes
        assert "Cancelled" in cancelled.notes

    def test_cancel_order_empty_reason(self, workflow, sample_order):
        """Cancelling without a reason should work (reason is optional)."""
        created = workflow.create_order(sample_order)
        cancelled = workflow.cancel_order(created.id)
        assert cancelled.status == OrderStatus.CANCELLED

    def test_refund_order_from_paid(self, workflow, sample_order):
        """Refunding a PAID order should work and set REFUNDED status."""
        created = workflow.create_order(sample_order)
        workflow.advance_status(created.id)  # DRAFT → PENDING
        workflow.advance_status(created.id)  # PENDING → PAID

        refunded = workflow.refund_order(created.id, reason="Customer requested")
        assert refunded.status == OrderStatus.REFUNDED
        assert "Refunded: Customer requested" in refunded.notes

    def test_refund_from_non_paid_raises(self, workflow, sample_order):
        """Refunding from PENDING (not yet paid) should raise ValueError."""
        created = workflow.create_order(sample_order)
        workflow.advance_status(created.id)  # DRAFT → PENDING

        with pytest.raises(ValueError, match="Invalid status transition"):
            workflow.refund_order(created.id, reason="test")

    def test_refund_from_printing_raises(self, workflow, sample_order):
        """Refunding from PRINTING (already sent to partner) should raise."""
        created = workflow.create_order(sample_order)
        for _ in range(3):
            workflow.advance_status(created.id)  # → PRINTING

        with pytest.raises(ValueError, match="Invalid status transition"):
            workflow.refund_order(created.id, reason="too late")

    def test_refund_already_refunded_raises(self, workflow, sample_order):
        """Double-refunding should raise (REFUNDED is terminal)."""
        created = workflow.create_order(sample_order)
        workflow.advance_status(created.id)  # → PENDING
        workflow.advance_status(created.id)  # → PAID
        workflow.refund_order(created.id, reason="first")

        with pytest.raises(ValueError, match="Invalid status transition"):
            workflow.refund_order(created.id, reason="second")


# ──────────────────────────── List Orders Tests ──────────────────────────

class TestListOrders:
    """Tests for list_orders with and without status filtering."""

    def test_list_orders_all(self, workflow):
        """list_orders with no filter should return all orders."""
        workflow.create_order(Order(customer_name="Alice", customer_email="a@x.com"))
        workflow.create_order(Order(customer_name="Bob", customer_email="b@x.com"))

        orders = workflow.list_orders()
        assert len(orders) == 2
        # All should be DRAFT (the default after create_order).
        for o in orders:
            assert o.status == OrderStatus.DRAFT

    def test_list_orders_filtered_by_status(self, workflow):
        """list_orders with a status filter should return only matching orders."""
        # Create three orders.
        o1 = workflow.create_order(Order(customer_name="A", customer_email="a@x.com"))
        o2 = workflow.create_order(Order(customer_name="B", customer_email="b@x.com"))
        o3 = workflow.create_order(Order(customer_name="C", customer_email="c@x.com"))

        # Advance o2 to PENDING.
        workflow.advance_status(o2.id)
        # Advance o3 to PAID.
        workflow.advance_status(o3.id)
        workflow.advance_status(o3.id)

        # Filter by DRAFT — should get only o1.
        drafts = workflow.list_orders(status=OrderStatus.DRAFT)
        assert len(drafts) == 1
        assert drafts[0].customer_name == "A"

        # Filter by PENDING — should get only o2.
        pending = workflow.list_orders(status=OrderStatus.PENDING)
        assert len(pending) == 1
        assert pending[0].customer_name == "B"

        # Filter by PAID — should get only o3.
        paid = workflow.list_orders(status=OrderStatus.PAID)
        assert len(paid) == 1
        assert paid[0].customer_name == "C"

    def test_list_orders_empty_database(self, workflow):
        """list_orders on an empty database should return an empty list."""
        assert workflow.list_orders() == []


# ──────────────────────────── Pending Actions Tests ──────────────────────

class TestPendingActions:
    """Tests for pending_actions()."""

    def test_pending_actions_paid_order_needs_printing(self, workflow, sample_order, sample_item):
        """A PAID order should appear in pending_actions with 'send_to_print_partner'."""
        created = workflow.create_order(sample_order)
        workflow.add_item_to_order(created.id, sample_item)
        workflow.advance_status(created.id)  # → PENDING
        workflow.advance_status(created.id)  # → PAID

        actions = workflow.pending_actions()
        assert len(actions) == 1
        assert actions[0]["order_id"] == created.id
        assert actions[0]["status"] == "paid"
        assert actions[0]["action"] == "send_to_print_partner"

    def test_pending_actions_printing_order_needs_shipping(self, workflow, sample_order):
        """A PRINTING order should appear with 'ship_order'."""
        created = workflow.create_order(sample_order)
        for _ in range(3):
            workflow.advance_status(created.id)  # → PRINTING

        actions = workflow.pending_actions()
        assert len(actions) == 1
        assert actions[0]["action"] == "ship_order"

    def test_pending_actions_draft_not_included(self, workflow, sample_order):
        """A DRAFT order should NOT appear in pending_actions (no action needed yet)."""
        workflow.create_order(sample_order)
        actions = workflow.pending_actions()
        assert len(actions) == 0

    def test_pending_actions_delivered_not_included(self, workflow, sample_order):
        """A DELIVERED order should NOT appear in pending_actions (complete)."""
        created = workflow.create_order(sample_order)
        for _ in range(5):
            workflow.advance_status(created.id)  # → DELIVERED

        actions = workflow.pending_actions()
        assert len(actions) == 0

    def test_pending_actions_multiple_orders(self, workflow):
        """Multiple orders at different actionable statuses should all appear."""
        # Order 1 → PENDING
        o1 = workflow.create_order(Order(customer_name="A", customer_email="a@x.com"))
        workflow.advance_status(o1.id)

        # Order 2 → PAID
        o2 = workflow.create_order(Order(customer_name="B", customer_email="b@x.com"))
        workflow.advance_status(o2.id)
        workflow.advance_status(o2.id)

        # Order 3 → PRINTING
        o3 = workflow.create_order(Order(customer_name="C", customer_email="c@x.com"))
        for _ in range(3):
            workflow.advance_status(o3.id)

        actions = workflow.pending_actions()
        assert len(actions) == 3
        action_codes = {a["action"] for a in actions}
        assert action_codes == {"collect_payment", "send_to_print_partner", "ship_order"}


# ──────────────────────────── Revenue Report Tests ───────────────────────

class TestRevenueReport:
    """Tests for revenue_report()."""

    def test_revenue_report_basic(self, workflow):
        """Revenue report should sum totals for paid orders in the date range."""
        # Create a paid order with items.
        o1 = workflow.create_order(Order(
            customer_name="A",
            customer_email="a@x.com",
            items=[make_item(qty=2, price=45.0)],  # total = 90.0
        ))
        workflow.advance_status(o1.id)  # → PENDING
        workflow.advance_status(o1.id)  # → PAID

        # Create another paid order.
        o2 = workflow.create_order(Order(
            customer_name="B",
            customer_email="b@x.com",
            items=[make_item(sku="SKU-002", size="16x20", qty=1, price=125.0)],  # total = 125.0
        ))
        workflow.advance_status(o2.id)  # → PENDING
        workflow.advance_status(o2.id)  # → PAID

        # Report for today (orders were just created).
        today = date.today()
        report = workflow.revenue_report(today, today)

        assert report["total_revenue"] == 215.0  # 90 + 125
        assert report["order_count"] == 2
        assert report["avg_order_value"] == 107.5  # 215 / 2

    def test_revenue_report_excludes_unpaid(self, workflow):
        """DRAFT and PENDING orders should not count toward revenue."""
        # DRAFT order (not advanced).
        workflow.create_order(Order(
            customer_name="D",
            customer_email="d@x.com",
            items=[make_item(qty=1, price=100.0)],
        ))

        # PENDING order (advanced once).
        o2 = workflow.create_order(Order(
            customer_name="P",
            customer_email="p@x.com",
            items=[make_item(qty=1, price=200.0)],
        ))
        workflow.advance_status(o2.id)  # → PENDING

        today = date.today()
        report = workflow.revenue_report(today, today)

        # 2 orders in range, but 0 revenue (neither is paid).
        assert report["total_revenue"] == 0.0
        assert report["order_count"] == 2
        assert report["avg_order_value"] == 0.0

    def test_revenue_report_by_status_breakdown(self, workflow):
        """The by_status breakdown should show counts and revenue per status."""
        # One PAID, one PRINTING.
        o1 = workflow.create_order(Order(
            customer_name="A",
            customer_email="a@x.com",
            items=[make_item(qty=1, price=50.0)],
        ))
        # Advance o1: DRAFT → PENDING → PAID (2 advances).
        workflow.advance_status(o1.id)
        workflow.advance_status(o1.id)  # o1 → PAID

        o2 = workflow.create_order(Order(
            customer_name="B",
            customer_email="b@x.com",
            items=[make_item(qty=1, price=100.0)],
        ))
        # Advance o2: DRAFT → PENDING → PAID → PRINTING (3 advances).
        for _ in range(3):
            workflow.advance_status(o2.id)  # o2 → PRINTING

        today = date.today()
        report = workflow.revenue_report(today, today)

        # Both PAID and PRINTING are revenue-eligible.
        assert "paid" in report["by_status"]
        assert "printing" in report["by_status"]
        assert report["by_status"]["paid"]["count"] == 1
        assert report["by_status"]["paid"]["revenue"] == 50.0
        assert report["by_status"]["printing"]["count"] == 1
        assert report["by_status"]["printing"]["revenue"] == 100.0

    def test_revenue_report_empty_range(self, workflow):
        """Revenue report for a date range with no orders should return zeros."""
        report = workflow.revenue_report(date(2020, 1, 1), date(2020, 1, 31))
        assert report["total_revenue"] == 0.0
        assert report["order_count"] == 0
        assert report["avg_order_value"] == 0.0
        assert report["by_status"] == {}

    def test_revenue_report_date_filtering(self, workflow):
        """Orders outside the date range should be excluded."""
        # Create an order today.
        o1 = workflow.create_order(Order(
            customer_name="A",
            customer_email="a@x.com",
            items=[make_item(qty=1, price=100.0)],
        ))
        workflow.advance_status(o1.id)
        workflow.advance_status(o1.id)  # → PAID

        # Query a range in the past — should find nothing.
        report = workflow.revenue_report(date(2020, 1, 1), date(2020, 1, 31))
        assert report["order_count"] == 0
        assert report["total_revenue"] == 0.0


# ──────────────────────────── Status Hook Tests ──────────────────────────

class TestStatusHook:
    """Tests for set_status_hook and hook invocation."""

    def test_status_hook_called_on_advance(self, workflow, sample_order):
        """The hook should fire with (order, old_status, new_status) on advance_status."""
        calls = []

        def hook(order, old_status, new_status):
            calls.append({
                "order_id": order.id,
                "old": old_status,
                "new": new_status,
            })

        workflow.set_status_hook(hook)
        created = workflow.create_order(sample_order)

        workflow.advance_status(created.id)  # DRAFT → PENDING

        assert len(calls) == 1
        assert calls[0]["old"] == OrderStatus.DRAFT
        assert calls[0]["new"] == OrderStatus.PENDING
        assert calls[0]["order_id"] == created.id

    def test_status_hook_called_on_cancel(self, workflow, sample_order):
        """The hook should fire on cancel_order."""
        calls = []
        workflow.set_status_hook(lambda order, old, new: calls.append((old, new)))

        created = workflow.create_order(sample_order)
        workflow.cancel_order(created.id, reason="test")

        assert len(calls) == 1
        assert calls[0] == (OrderStatus.DRAFT, OrderStatus.CANCELLED)

    def test_status_hook_called_on_refund(self, workflow, sample_order):
        """The hook should fire on refund_order."""
        calls = []
        workflow.set_status_hook(lambda order, old, new: calls.append((old, new)))

        created = workflow.create_order(sample_order)
        workflow.advance_status(created.id)  # → PENDING
        workflow.advance_status(created.id)  # → PAID
        workflow.refund_order(created.id, reason="test")

        # The hook should have fired 3 times: DRAFT→PENDING, PENDING→PAID, PAID→REFUNDED
        assert len(calls) == 3
        assert calls[2] == (OrderStatus.PAID, OrderStatus.REFUNDED)

    def test_status_hook_not_called_on_create(self, workflow, sample_order):
        """The hook should NOT fire on create_order (no status transition)."""
        calls = []
        workflow.set_status_hook(lambda order, old, new: calls.append((old, new)))

        workflow.create_order(sample_order)
        assert len(calls) == 0  # creation is not a transition

    def test_status_hook_not_called_on_add_item(self, workflow, sample_order, sample_item):
        """The hook should NOT fire on add_item_to_order (no status change)."""
        calls = []
        workflow.set_status_hook(lambda order, old, new: calls.append((old, new)))

        created = workflow.create_order(sample_order)
        workflow.add_item_to_order(created.id, sample_item)
        assert len(calls) == 0

    def test_status_hook_multiple_transitions(self, workflow, sample_order):
        """The hook should fire once per transition through the full lifecycle."""
        calls = []
        workflow.set_status_hook(lambda order, old, new: calls.append((old, new)))

        created = workflow.create_order(sample_order)
        for _ in range(5):
            workflow.advance_status(created.id)

        # 5 transitions: DRAFT→PENDING, PENDING→PAID, PAID→PRINTING,
        # PRINTING→SHIPPED, SHIPPED→DELIVERED
        assert len(calls) == 5
        assert calls[0] == (OrderStatus.DRAFT, OrderStatus.PENDING)
        assert calls[4] == (OrderStatus.SHIPPED, OrderStatus.DELIVERED)

    def test_hook_error_does_not_break_transition(self, workflow, sample_order):
        """If the hook raises, the transition should still persist."""
        def bad_hook(order, old, new):
            raise RuntimeError("Hook exploded!")

        workflow.set_status_hook(bad_hook)
        created = workflow.create_order(sample_order)

        # The advance should succeed despite the hook error.
        order = workflow.advance_status(created.id)
        assert order.status == OrderStatus.PENDING

        # Verify the transition was actually persisted.
        retrieved = workflow.get_order(created.id)
        assert retrieved.status == OrderStatus.PENDING


# ──────────────────────────── Mock Mode / DB Tests ───────────────────────

class TestMockMode:
    """Tests for mock_mode behavior (in-memory SQLite)."""

    def test_mock_mode_uses_in_memory(self):
        """In mock_mode, the database should be in-memory (fast, isolated)."""
        config = Config(mock_mode=True)
        wf = OrderWorkflow(config)

        # Create an order, then verify it exists.
        order = wf.create_order(Order(customer_name="Test", customer_email="t@x.com"))
        assert wf.get_order(order.id) is not None

        # Close the connection — in-memory data should vanish.
        wf.close()
        # Opening a new workflow gives a fresh empty database.
        wf2 = OrderWorkflow(config)
        assert wf2.get_order(order.id) is None
        assert wf2.list_orders() == []

    def test_two_workflows_isolated(self):
        """Two in-memory workflows should have completely isolated databases."""
        config = Config(mock_mode=True)
        wf1 = OrderWorkflow(config)
        wf2 = OrderWorkflow(config)

        o1 = wf1.create_order(Order(customer_name="A", customer_email="a@x.com"))
        o2 = wf2.create_order(Order(customer_name="B", customer_email="b@x.com"))

        # wf1 should only see its own order.
        assert len(wf1.list_orders()) == 1
        assert wf1.list_orders()[0].customer_name == "A"

        # wf2 should only see its own order.
        assert len(wf2.list_orders()) == 1
        assert wf2.list_orders()[0].customer_name == "B"