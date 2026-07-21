"""Customer CRM module for the Maui Photographer Agent.

WHY: Repeat customers are the lifeblood of a self-employed photographer.
This module tracks every buyer, their purchase history, communication
preferences, and suggests follow-up actions to drive repeat sales.

DESIGN:
    CustomerCRM is backed by SQLite. It integrates with OrderWorkflow
    (to auto-import order data) and AttributionTracker (to know which
    social content converted each customer).

    Key features:
    - Auto-create customer records from orders
    - Purchase history per customer
    - Customer segmentation (new, repeat, VIP based on spend)
    - Follow-up suggestions (thank you notes, new collection alerts,
      anniversary discounts)
    - Communication log (track emails/messages sent)

NOTE: PII handling: customer emails and addresses are stored in the DB
    but should be redacted in exports/logs using SecuritySuite.pii.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import defaultdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Order, OrderStatus

if TYPE_CHECKING:
    from maui_photo.modules.order_workflow import OrderWorkflow
    from maui_photo.modules.attribution import AttributionTracker

logger = logging.getLogger(__name__)


# ──────────────────── Customer Segments ─────────────────────────────

SEGMENT_NEW = "new"            # 1 purchase
SEGMENT_REPEAT = "repeat"      # 2-4 purchases
SEGMENT_VIP = "vip"            # 5+ purchases OR total spend > $500
SEGMENT_INACTIVE = "inactive"  # No purchase in 180+ days


class CustomerCRM:
    """Tracks customers, purchase history, and follow-up suggestions.

    SQLite tables:
        - customers: customer profile data
        - purchases: purchase history (one row per order)
        - communications: log of emails/messages sent to customer
    """

    def __init__(self, config: Config):
        self.config = config

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/crm.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS customers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT UNIQUE,
                phone TEXT,
                shipping_address TEXT,
                first_purchase_date TEXT,
                last_purchase_date TEXT,
                total_spend REAL DEFAULT 0,
                purchase_count INTEGER DEFAULT 0,
                segment TEXT DEFAULT 'new',
                notes TEXT,
                created_at TEXT,
                updated_at TEXT
            );

            CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                amount REAL NOT NULL,
                purchase_date TEXT NOT NULL,
                items_summary TEXT,
                photo_ids TEXT,
                promo_code TEXT,
                platform TEXT,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE TABLE IF NOT EXISTS communications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id TEXT NOT NULL,
                comm_type TEXT,          -- email, text, call, note
                subject TEXT,
                body TEXT,
                sent_at TEXT NOT NULL,
                FOREIGN KEY (customer_id) REFERENCES customers(id)
            );

            CREATE INDEX IF NOT EXISTS idx_cust_email ON customers(email);
            CREATE INDEX IF NOT EXISTS idx_purch_cust ON purchases(customer_id);
        """)
        self._conn.commit()

    # ──────────────────── Customer Management ───────────────────────

    def add_customer(
        self,
        customer_id: str,
        name: str,
        email: str = "",
        phone: str = "",
        shipping_address: str = "",
        notes: str = "",
    ) -> dict:
        """Add a new customer or update an existing one."""
        now = datetime.now().isoformat()

        self._conn.execute(
            """INSERT OR IGNORE INTO customers
               (id, name, email, phone, shipping_address, notes, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (customer_id, name, email, phone, shipping_address, notes, now, now)
        )
        self._conn.commit()

        return {"id": customer_id, "name": name, "email": email, "created": True}

    def get_customer(self, customer_id: str) -> dict | None:
        """Get customer profile by ID."""
        row = self._conn.execute(
            "SELECT * FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        return dict(row) if row else None

    def get_customer_by_email(self, email: str) -> dict | None:
        """Find a customer by email address."""
        row = self._conn.execute(
            "SELECT * FROM customers WHERE email = ?", (email,)
        ).fetchone()
        return dict(row) if row else None

    def update_customer(self, customer_id: str, **fields) -> bool:
        """Update customer fields. Returns True if customer existed."""
        allowed = {"name", "email", "phone", "shipping_address", "notes", "segment"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return False

        updates["updated_at"] = datetime.now().isoformat()
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [customer_id]

        cursor = self._conn.execute(
            f"UPDATE customers SET {set_clause} WHERE id = ?", values
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def list_customers(self, segment: str | None = None) -> list[dict]:
        """List all customers, optionally filtered by segment."""
        if segment:
            rows = self._conn.execute(
                "SELECT * FROM customers WHERE segment = ? ORDER BY total_spend DESC",
                (segment,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM customers ORDER BY total_spend DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    # ──────────────────── Purchase Tracking ─────────────────────────

    def record_purchase(
        self,
        customer_id: str,
        order_id: str,
        amount: float,
        purchase_date: datetime | None = None,
        items_summary: str = "",
        photo_ids: list[str] | None = None,
        promo_code: str = "",
        platform: str = "",
    ) -> dict:
        """Record a purchase for a customer and update their stats."""
        pdate = (purchase_date or datetime.now()).isoformat()

        # Record the purchase
        self._conn.execute(
            """INSERT INTO purchases
               (customer_id, order_id, amount, purchase_date, items_summary,
                photo_ids, promo_code, platform)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (customer_id, order_id, amount, pdate, items_summary,
             json.dumps(photo_ids or []), promo_code, platform)
        )

        # Update customer aggregate stats
        self._conn.execute(
            """UPDATE customers SET
               total_spend = total_spend + ?,
               purchase_count = purchase_count + 1,
               last_purchase_date = ?,
               segment = ?,
               updated_at = ?
               WHERE id = ?""",
            (amount, pdate, pdate,
             datetime.now().isoformat(), customer_id)
        )

        # Update segment based on new stats
        self._update_segment(customer_id)
        self._conn.commit()

        return {"customer_id": customer_id, "order_id": order_id, "amount": amount}

    def _update_segment(self, customer_id: str) -> None:
        """Recalculate customer segment based on purchase history."""
        cust = self.get_customer(customer_id)
        if not cust:
            return

        count = cust["purchase_count"] or 0
        spend = cust["total_spend"] or 0
        last_date = cust["last_purchase_date"]

        # Check for inactivity
        if last_date:
            last = datetime.fromisoformat(last_date)
            if datetime.now() - last > timedelta(days=180):
                segment = SEGMENT_INACTIVE
            elif count >= 5 or spend >= 500:
                segment = SEGMENT_VIP
            elif count >= 2:
                segment = SEGMENT_REPEAT
            else:
                segment = SEGMENT_NEW
        else:
            segment = SEGMENT_NEW

        self._conn.execute(
            "UPDATE customers SET segment = ? WHERE id = ?",
            (segment, customer_id)
        )
        self._conn.commit()

    def import_from_order(self, order: Order) -> dict | None:
        """Auto-create/update a customer from an order.

        This is called by the orchestrator when a new order is created.
        """
        if not order.customer_email and not order.customer_name:
            return None

        # Try to find existing customer by email
        customer = None
        if order.customer_email:
            customer = self.get_customer_by_email(order.customer_email)

        if customer:
            # Update existing customer
            customer_id = customer["id"]
            self.record_purchase(
                customer_id=customer_id,
                order_id=order.id,
                amount=order.total,
                purchase_date=order.created_at,
                items_summary=f"{order.item_count} items",
                promo_code=order.promo_code,
            )
        else:
            # Create new customer
            customer_id = f"cust_{int(datetime.now().timestamp())}"
            self.add_customer(
                customer_id=customer_id,
                name=order.customer_name,
                email=order.customer_email,
                shipping_address=order.shipping_address,
            )
            self.record_purchase(
                customer_id=customer_id,
                order_id=order.id,
                amount=order.total,
                purchase_date=order.created_at,
                items_summary=f"{order.item_count} items",
                promo_code=order.promo_code,
            )

        return {"customer_id": customer_id, "order_id": order.id}

    # ──────────────────── Purchase History ──────────────────────────

    def get_purchase_history(self, customer_id: str) -> list[dict]:
        """Get all purchases for a customer, most recent first."""
        rows = self._conn.execute(
            "SELECT * FROM purchases WHERE customer_id = ? ORDER BY purchase_date DESC",
            (customer_id,)
        ).fetchall()
        results = []
        for row in rows:
            d = dict(row)
            d["photo_ids"] = json.loads(d["photo_ids"]) if d["photo_ids"] else []
            results.append(d)
        return results

    # ──────────────────── Follow-up Suggestions ─────────────────────

    def follow_up_suggestions(self) -> list[dict]:
        """Generate follow-up suggestions for the photographer.

        Types of suggestions:
        - Thank new customers (purchased within last 7 days, no thank-you logged)
        - Win back inactive customers (no purchase in 90+ days)
        - VIP rewards (customers who hit VIP threshold)
        - Anniversary follow-ups (customers who purchased ~1 year ago)
        """
        suggestions: list[dict] = []
        now = datetime.now()

        # New customers who need a thank-you
        new_custs = self.list_customers(segment=SEGMENT_NEW)
        for cust in new_custs:
            if cust["last_purchase_date"]:
                last = datetime.fromisoformat(cust["last_purchase_date"])
                if (now - last).days <= 7:
                    # Check if we already sent a thank-you
                    comms = self._get_communications(cust["id"])
                    if not any(c["comm_type"] == "thank_you" for c in comms):
                        suggestions.append({
                            "type": "thank_you",
                            "customer_id": cust["id"],
                            "customer_name": cust["name"],
                            "message": f"Send a thank-you note to {cust['name']} for their first purchase",
                            "priority": "high",
                        })

        # Inactive customers to win back
        inactive = self.list_customers(segment=SEGMENT_INACTIVE)
        for cust in inactive:
            suggestions.append({
                "type": "win_back",
                "customer_id": cust["id"],
                "customer_name": cust["name"],
                "message": f"Win back {cust['name']} — inactive for 180+ days. Send a discount code.",
                "priority": "medium",
            })

        # VIP customers
        vips = self.list_customers(segment=SEGMENT_VIP)
        for cust in vips:
            suggestions.append({
                "type": "vip_reward",
                "customer_id": cust["id"],
                "customer_name": cust["name"],
                "message": f"VIP customer {cust['name']} (${cust['total_spend']:.0f} lifetime). Send exclusive preview.",
                "priority": "medium",
            })

        # Anniversary follow-ups (purchased ~1 year ago)
        all_customers = self.list_customers()
        for cust in all_customers:
            if cust["first_purchase_date"]:
                first = datetime.fromisoformat(cust["first_purchase_date"])
                years = (now - first).days
                if 350 <= years <= 380:  # ~1 year anniversary
                    suggestions.append({
                        "type": "anniversary",
                        "customer_id": cust["id"],
                        "customer_name": cust["name"],
                        "message": f"Send {cust['name']} an anniversary discount (1 year since first purchase)",
                        "priority": "low",
                    })

        # Sort by priority
        priority_order = {"high": 0, "medium": 1, "low": 2}
        suggestions.sort(key=lambda s: priority_order.get(s["priority"], 3))

        return suggestions

    # ──────────────────── Communication Log ─────────────────────────

    def log_communication(
        self,
        customer_id: str,
        comm_type: str,
        subject: str = "",
        body: str = "",
    ) -> dict:
        """Log a communication with a customer."""
        now = datetime.now().isoformat()
        self._conn.execute(
            """INSERT INTO communications
               (customer_id, comm_type, subject, body, sent_at)
               VALUES (?, ?, ?, ?, ?)""",
            (customer_id, comm_type, subject, body, now)
        )
        self._conn.commit()

        return {"customer_id": customer_id, "comm_type": comm_type, "sent_at": now}

    def _get_communications(self, customer_id: str) -> list[dict]:
        """Get all communications for a customer."""
        rows = self._conn.execute(
            "SELECT * FROM communications WHERE customer_id = ? ORDER BY sent_at DESC",
            (customer_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    # ──────────────────── Analytics ─────────────────────────────────

    def customer_stats(self) -> dict:
        """Get aggregate customer statistics."""
        total = self._conn.execute("SELECT COUNT(*) as c FROM customers").fetchone()
        total_spend = self._conn.execute("SELECT SUM(total_spend) as s FROM customers").fetchone()

        segment_counts = {}
        for segment in [SEGMENT_NEW, SEGMENT_REPEAT, SEGMENT_VIP, SEGMENT_INACTIVE]:
            row = self._conn.execute(
                "SELECT COUNT(*) as c FROM customers WHERE segment = ?", (segment,)
            ).fetchone()
            segment_counts[segment] = row["c"] if row else 0

        avg_spend = 0.0
        if total and total["c"] > 0 and total_spend and total_spend["s"]:
            avg_spend = total_spend["s"] / total["c"]

        return {
            "total_customers": total["c"] if total else 0,
            "total_revenue": total_spend["s"] if total_spend and total_spend["s"] else 0,
            "avg_customer_value": round(avg_spend, 2),
            "segments": segment_counts,
        }

    def top_customers(self, limit: int = 10) -> list[dict]:
        """Get top customers by total spend."""
        rows = self._conn.execute(
            "SELECT * FROM customers ORDER BY total_spend DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    def close(self) -> None:
        self._conn.close()