"""Owner-facing dashboard for the Maui Photographer Agent.

WHY: The photographer needs a single place to see everything: inventory,
orders, social performance, attribution ROI, upcoming scheduled posts, and
viral scores. This dashboard serves a responsive HTML page with vanilla JS
(no external frameworks) and JSON API endpoints for each data section.

DESIGN:
    DashboardServer wraps all the other modules. It reads from:
    - InventoryManager (inventory + stock levels)
    - OrderWorkflow (orders + revenue)
    - SocialMediaManager (post performance + cross-platform metrics)
    - AttributionTracker (ROI by platform/post/category)
    - ViralScheduler (content calendar + viral scores)

    The HTML is served as a single page with cards. Each card fetches its
    data from a JSON API endpoint. This keeps the server simple and lets
    the cards load independently.

MOCK MODE:
    When mock_mode=True, the dashboard serves with mock data. All modules
    are initialized with in-memory SQLite, so the dashboard is fully
    functional for testing without any real data or API connections.

NOTE: The dashboard does NOT auto-post or auto-advance orders. It provides
    action buttons that call API endpoints, but those endpoints require
    explicit confirmation (approved posts, manual status advancement).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, date, timedelta
from typing import Any, TYPE_CHECKING

from flask import Flask, jsonify, request, render_template_string

from maui_photo.core.config import Config
from maui_photo.core.types import (
    DashboardSnapshot, OrderStatus, SocialPlatform,
)

if TYPE_CHECKING:
    from maui_photo.modules.inventory import InventoryManager
    from maui_photo.modules.order_workflow import OrderWorkflow
    from maui_photo.modules.social_media import SocialMediaManager
    from maui_photo.modules.attribution import AttributionTracker
    from maui_photo.modules.viral_scheduler import ViralScheduler
    from maui_photo.modules.curation import CurationEngine
    from maui_photo.modules.website_manager import WebsiteManager

logger = logging.getLogger(__name__)


# ─────────────────────── Dashboard HTML ──────────────────────────────────

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Maui Photo Agent — Dashboard</title>
<style>
:root {
  --bg: #0f1923;
  --card: #1a2735;
  --accent: #4ecdc4;
  --accent2: #ff6b6b;
  --text: #e0e0e0;
  --muted: #8899aa;
  --border: #2a3a4a;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  background: var(--bg);
  color: var(--text);
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
  padding: 20px;
}
h1 { color: var(--accent); margin-bottom: 20px; font-size: 1.8rem; }
.grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
  gap: 20px;
}
.card {
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 20px;
}
.card h2 {
  color: var(--accent);
  font-size: 1.1rem;
  margin-bottom: 12px;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
.stat {
  display: flex;
  justify-content: space-between;
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}
.stat:last-child { border-bottom: none; }
.stat .label { color: var(--muted); }
.stat .value { font-weight: bold; }
.stat .value.green { color: #4ecdc4; }
.stat .value.red { color: var(--accent2); }
.stat .value.yellow { color: #f9ca24; }
table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
th { text-align: left; color: var(--muted); padding: 6px; border-bottom: 1px solid var(--border); }
td { padding: 6px; border-bottom: 1px solid var(--border); }
.btn {
  background: var(--accent);
  color: var(--bg);
  border: none;
  padding: 8px 16px;
  border-radius: 6px;
  cursor: pointer;
  font-weight: bold;
  font-size: 0.85rem;
  margin: 4px 0;
}
.btn:hover { opacity: 0.85; }
.btn.danger { background: var(--accent2); }
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 0.75rem;
  font-weight: bold;
}
.badge.green { background: rgba(78,205,196,0.2); color: var(--accent); }
.badge.yellow { background: rgba(249,202,36,0.2); color: #f9ca24; }
.badge.red { background: rgba(255,107,107,0.2); color: var(--accent2); }
.section { margin-top: 20px; }
.loading { color: var(--muted); font-style: italic; }
@media (max-width: 600px) {
  .grid { grid-template-columns: 1fr; }
  body { padding: 10px; }
}
</style>
</head>
<body>
<h1>📸 Maui Photo Agent Dashboard</h1>
<div class="grid">
  <div class="card" id="overview">
    <h2>Overview</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="inventory">
    <h2>Inventory</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="orders">
    <h2>Orders</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="social">
    <h2>Social Performance</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="attribution">
    <h2>Attribution ROI</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="schedule">
    <h2>Upcoming Posts</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="viral">
    <h2>Viral Score</h2>
    <div class="loading">Loading...</div>
  </div>
  <div class="card" id="lowstock">
    <h2>Low Stock Alerts</h2>
    <div class="loading">Loading...</div>
  </div>
</div>

<script>
async function fetchJSON(url) {
  const res = await fetch(url);
  return res.json();
}

function el(id) { return document.getElementById(id); }

function statRow(label, value, cls) {
  return `<div class="stat"><span class="label">${label}</span><span class="value ${cls||''}">${value}</span></div>`;
}

async function loadOverview() {
  const data = await fetchJSON('/api/overview');
  el('overview').innerHTML = `<h2>Overview</h2>
    ${statRow('Total Inventory', data.total_inventory)}
    ${statRow('Inventory Value', '$' + (data.total_inventory_value||0).toFixed(2))}
    ${statRow('Total Revenue', '$' + (data.total_revenue||0).toFixed(2), 'green')}
    ${statRow('Pending Orders', data.pending_orders, data.pending_orders > 0 ? 'yellow' : '')}
    ${statRow('Viral Score', (data.viral_score||0).toFixed(1) + '/100')}`;
}

async function loadInventory() {
  const data = await fetchJSON('/api/inventory');
  let html = `<h2>Inventory</h2><table><tr><th>SKU</th><th>Photo</th><th>Size</th><th>Stock</th><th>Price</th></tr>`;
  data.items.slice(0, 10).forEach(i => {
    const cls = i.stock <= 3 ? 'red' : 'green';
    html += `<tr><td>${i.sku}</td><td>${i.photo_id}</td><td>${i.print_size}</td><td class="${cls}">${i.stock}</td><td>$${i.price}</td></tr>`;
  });
  html += '</table>';
  if (data.items.length > 10) html += `<p style="color:var(--muted);margin-top:8px;">Showing 10 of ${data.items.length}</p>`;
  el('inventory').innerHTML = html;
}

async function loadOrders() {
  const data = await fetchJSON('/api/orders');
  let html = `<h2>Orders</h2><table><tr><th>ID</th><th>Customer</th><th>Status</th><th>Total</th></tr>`;
  data.orders.slice(0, 10).forEach(o => {
    const badgeCls = o.status === 'delivered' ? 'green' : o.status === 'pending' ? 'yellow' : '';
    html += `<tr><td>${o.id}</td><td>${o.customer_name}</td><td><span class="badge ${badgeCls}">${o.status}</span></td><td>$${o.total}</td></tr>`;
  });
  html += '</table>';
  el('orders').innerHTML = html;
}

async function loadSocial() {
  const data = await fetchJSON('/api/social');
  let html = `<h2>Social Performance</h2>`;
  for (const [platform, metrics] of Object.entries(data.metrics)) {
    html += statRow(platform + ' followers', metrics.followers);
  }
  html += statRow('Recent posts', data.recent_count);
  el('social').innerHTML = html;
}

async function loadAttribution() {
  const data = await fetchJSON('/api/attribution');
  let html = `<h2>Attribution ROI</h2>`;
  html += statRow('Total Attributed Revenue', '$' + (data.total_revenue||0).toFixed(2), 'green');
  for (const [platform, roi] of Object.entries(data.by_platform)) {
    html += statRow(platform + ' revenue', '$' + (roi.revenue||0).toFixed(2));
  }
  el('attribution').innerHTML = html;
}

async function loadSchedule() {
  const data = await fetchJSON('/api/schedule');
  let html = `<h2>Upcoming Posts</h2><table><tr><th>Date</th><th>Time</th><th>Platform</th><th>Photo</th><th>Score</th></tr>`;
  data.entries.slice(0, 10).forEach(e => {
    html += `<tr><td>${e.date}</td><td>${e.time_slot}</td><td>${e.platform}</td><td>${e.photo_title}</td><td>${e.predicted_score}</td></tr>`;
  });
  html += '</table>';
  if (data.entries.length === 0) html = '<h2>Upcoming Posts</h2><p class="loading">No scheduled posts</p>';
  el('schedule').innerHTML = html;
}

async function loadViral() {
  const data = await fetchJSON('/api/viral');
  let html = `<h2>Viral Score</h2>`;
  html += statRow('Current Score', (data.score||0).toFixed(1) + '/100');
  if (data.recommendations && data.recommendations.length > 0) {
    html += '<div style="margin-top:12px;"><strong>Recommendations:</strong><ul style="margin:8px 0;padding-left:20px;color:var(--muted);font-size:0.85rem;">';
    data.recommendations.forEach(r => { html += `<li>${r}</li>`; });
    html += '</ul></div>';
  }
  el('viral').innerHTML = html;
}

async function loadLowStock() {
  const data = await fetchJSON('/api/lowstock');
  let html = `<h2>Low Stock Alerts</h2>`;
  if (data.alerts.length === 0) {
    html += '<p style="color:var(--muted);">All items well stocked ✓</p>';
  } else {
    html += '<table><tr><th>SKU</th><th>Photo</th><th>Size</th><th>Stock</th></tr>';
    data.alerts.forEach(a => {
      html += `<tr><td>${a.sku}</td><td>${a.photo_id}</td><td>${a.print_size}</td><td class="red">${a.stock}</td></tr>`;
    });
    html += '</table>';
  }
  el('lowstock').innerHTML = html;
}

// Load all cards on page load
window.addEventListener('DOMContentLoaded', () => {
  loadOverview();
  loadInventory();
  loadOrders();
  loadSocial();
  loadAttribution();
  loadSchedule();
  loadViral();
  loadLowStock();
});
</script>
</body>
</html>"""


# ─────────────────────── Dashboard Server ────────────────────────────────

class DashboardServer:
    """Flask-based owner dashboard with JSON API endpoints.

    All modules are injected via the constructor or setters. In mock_mode,
    the server works with in-memory data.
    """

    def __init__(self, config: Config):
        self.config = config
        self.app = Flask(__name__)

        # Module references (set by orchestrator)
        self._inventory: "InventoryManager | None" = None
        self._orders: "OrderWorkflow | None" = None
        self._social: "SocialMediaManager | None" = None
        self._attribution: "AttributionTracker | None" = None
        self._scheduler: "ViralScheduler | None" = None
        self._curation: "CurationEngine | None" = None
        self._website: "WebsiteManager | None" = None

        self._setup_routes()

    def set_inventory(self, inv: "InventoryManager") -> None:
        self._inventory = inv

    def set_orders(self, orders: "OrderWorkflow") -> None:
        self._orders = orders

    def set_social(self, social: "SocialMediaManager") -> None:
        self._social = social

    def set_attribution(self, attr: "AttributionTracker") -> None:
        self._attribution = attr

    def set_scheduler(self, sched: "ViralScheduler") -> None:
        self._scheduler = sched

    def set_curation(self, cur: "CurationEngine") -> None:
        self._curation = cur

    def set_website(self, web: "WebsiteManager") -> None:
        self._website = web

    def _setup_routes(self) -> None:
        """Register all Flask routes."""

        @self.app.route("/")
        def dashboard():
            return render_template_string(DASHBOARD_HTML)

        @self.app.route("/api/overview")
        def api_overview():
            return jsonify(self._get_overview())

        @self.app.route("/api/inventory")
        def api_inventory():
            return jsonify(self._get_inventory())

        @self.app.route("/api/orders")
        def api_orders():
            return jsonify(self._get_orders())

        @self.app.route("/api/social")
        def api_social():
            return jsonify(self._get_social())

        @self.app.route("/api/attribution")
        def api_attribution():
            return jsonify(self._get_attribution())

        @self.app.route("/api/schedule")
        def api_schedule():
            return jsonify(self._get_schedule())

        @self.app.route("/api/viral")
        def api_viral():
            return jsonify(self._get_viral())

        @self.app.route("/api/lowstock")
        def api_lowstock():
            return jsonify(self._get_lowstock())

        @self.app.route("/api/schedule/approve", methods=["POST"])
        def api_approve():
            data = request.get_json(force=True)
            # NOTE: In a real implementation, this would mark the post as approved
            # in the social media manager. For now, return acknowledgment.
            return jsonify({
                "status": "approved",
                "entry_id": data.get("entry_id", ""),
            })

        @self.app.route("/api/order/advance", methods=["POST"])
        def api_advance_order():
            data = request.get_json(force=True)
            order_id = data.get("order_id", "")
            if self._orders and order_id:
                try:
                    order = self._orders.advance_status(order_id)
                    return jsonify({
                        "status": "ok",
                        "order_id": order_id,
                        "new_status": order.status.value,
                    })
                except (ValueError, Exception) as e:
                    return jsonify({"status": "error", "message": str(e)}), 400
            return jsonify({"status": "error", "message": "Order not found"}), 404

    # ──────────────────── Data Gathering ────────────────────────────

    def _get_overview(self) -> dict:
        """Overview card: top-level stats."""
        total_inv = 0
        inv_value = 0.0
        if self._inventory:
            photos = self._inventory.list_photos()
            total_inv = len(photos)
            inv_value = self._inventory.total_inventory_value()

        total_revenue = 0.0
        pending = 0
        if self._orders:
            pending_orders = self._orders.list_orders(status=OrderStatus.PENDING)
            pending = len(pending_orders)
            # Calculate revenue from delivered/paid orders
            today = date.today()
            report = self._orders.revenue_report(
                start_date=today - timedelta(days=365),
                end_date=today,
            )
            total_revenue = report.get("total_revenue", 0.0)

        viral_score = 0.0
        if self._scheduler:
            strategy = self._scheduler.adjust_strategy()
            # Use best time slot score as proxy for viral score
            if strategy.get("best_times"):
                viral_score = strategy["best_times"][0].get("score", 0.0)

        return {
            "total_inventory": total_inv,
            "total_inventory_value": inv_value,
            "total_revenue": total_revenue,
            "pending_orders": pending,
            "viral_score": viral_score,
        }

    def _get_inventory(self) -> dict:
        """Inventory card: stock levels."""
        items = []
        if self._inventory:
            # Get all photos and their items
            photos = self._inventory.list_photos()
            for photo in photos:
                photo_items = self._inventory.get_items_for_photo(photo.id)
                for item in photo_items:
                    items.append(item.to_dict())

        return {"items": items, "count": len(items)}

    def _get_orders(self) -> dict:
        """Orders card: recent orders."""
        orders = []
        if self._orders:
            all_orders = self._orders.list_orders()
            orders = [o.to_dict() for o in all_orders[:20]]

        return {"orders": orders, "count": len(orders)}

    def _get_social(self) -> dict:
        """Social performance card."""
        metrics = {}
        recent_count = 0
        if self._social:
            metrics = self._social.get_cross_platform_metrics()
            posts = self._social.list_posts(limit=100)
            recent_count = len(posts)

        return {"metrics": metrics, "recent_count": recent_count}

    def _get_attribution(self) -> dict:
        """Attribution ROI card."""
        if self._attribution:
            report = self._attribution.export_report()
            return {
                "total_revenue": report["total_revenue_attributed"],
                "by_platform": report["by_platform"],
                "top_posts": report["top_posts"][:5],
            }
        return {"total_revenue": 0, "by_platform": {}, "top_posts": []}

    def _get_schedule(self) -> dict:
        """Upcoming scheduled posts card."""
        if self._scheduler and self._curation:
            # Get some photos from inventory for the calendar
            if self._inventory:
                photos = self._inventory.list_photos()
                if photos:
                    entries = self._scheduler.recommend_content_calendar(photos, days=7)
                    return {
                        "entries": [
                            {
                                "date": e.date.isoformat(),
                                "time_slot": e.time_slot,
                                "platform": e.platform,
                                "photo_title": e.photo_title,
                                "predicted_score": e.predicted_score,
                            }
                            for e in entries[:20]
                        ]
                    }
        return {"entries": []}

    def _get_viral(self) -> dict:
        """Viral score card."""
        if self._scheduler:
            strategy = self._scheduler.adjust_strategy()
            score = 0.0
            if strategy.get("best_times"):
                score = strategy["best_times"][0].get("score", 0.0)
            return {
                "score": score,
                "recommendations": strategy.get("recommendations", []),
            }
        return {"score": 0, "recommendations": []}

    def _get_lowstock(self) -> dict:
        """Low stock alerts card."""
        alerts = []
        if self._inventory:
            low = self._inventory.low_stock_report()
            alerts = [item.to_dict() for item in low]

        return {"alerts": alerts}

    # ──────────────────── Server Lifecycle ──────────────────────────

    def run(self, host: str = "0.0.0.0", port: int | None = None) -> None:
        """Start the Flask server."""
        actual_port = port or self.config.dashboard_port
        logger.info("Starting dashboard on http://%s:%d", host, actual_port)
        self.app.run(host=host, port=actual_port, debug=self.config.mock_mode)