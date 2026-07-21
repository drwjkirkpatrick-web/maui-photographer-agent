"""CLI entry point for the Maui Photographer Agent.

Usage:
    python -m maui_photo <command> [options]

Commands:
    init          — Create config + initialize databases
    inventory     — Inventory management (add/list/search)
    order         — Order management (create/list/advance)
    curate        — Curation tools (batch curate a folder)
    social        — Social media (post/cross-post/metrics)
    schedule      — Content calendar (generate/approve)
    dashboard     — Start the web dashboard
    report        — Revenue and attribution reports
    daily         — Run the daily automated workflow
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from maui_photo.core.config import Config, PROJECT_ROOT
from maui_photo.core.types import (
    Order, OrderItem, OrderStatus, Photo, SocialPlatform, PhotoCategory, LicenseType,
)
from maui_photo.main import MauiPhotoAgent

logger = logging.getLogger(__name__)


def cmd_init(args: argparse.Namespace) -> None:
    """Create config file and initialize databases."""
    config_path = PROJECT_ROOT / "config" / "config.yaml"

    if config_path.exists() and not args.force:
        print(f"Config already exists at {config_path}")
        print("Use --force to overwrite.")
        return

    # Copy example config
    import shutil
    example = PROJECT_ROOT / "config" / "config.example.yaml"
    if example.exists():
        shutil.copy(example, config_path)
        print(f"Config created at {config_path}")
    else:
        # Create default config
        cfg = Config()
        cfg.save(config_path)
        print(f"Default config created at {config_path}")

    # Initialize databases
    config = Config.from_yaml(config_path)
    agent = MauiPhotoAgent(config)
    print(f"Agent initialized (mock_mode={config.mock_mode})")
    print(f"Dashboard will run on port {config.dashboard_port}")
    agent.close()


def cmd_inventory(args: argparse.Namespace) -> None:
    """Inventory management."""
    agent = MauiPhotoAgent()

    if args.action == "list":
        photos = agent.inventory.list_photos()
        if not photos:
            print("No photos in inventory.")
            return
        print(f"{'ID':<15} {'Title':<30} {'Category':<10} {'Price':>8} {'Status':<10}")
        print("-" * 75)
        for p in photos:
            print(f"{p.id:<15} {p.title[:30]:<30} {p.category.value:<10} ${p.price:>7.2f} {p.status:<10}")
        print(f"\nTotal: {len(photos)} photos")

    elif args.action == "search":
        photos = agent.inventory.list_photos(search=args.query)
        if not photos:
            print(f"No photos matching '{args.query}'")
            return
        for p in photos:
            print(f"  {p.id}: {p.title} ({p.category.value}) — ${p.price}")

    elif args.action == "add":
        photo = Photo(
            id=args.id or f"ph-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            title=args.title,
            category=PhotoCategory.from_string(args.category or "other"),
            file_path=args.file or "",
            price=float(args.price or 0),
            location=args.location or "",
        )
        agent.inventory.add_photo(photo)
        print(f"Added photo: {photo.id} — {photo.title}")

    agent.close()


def cmd_order(args: argparse.Namespace) -> None:
    """Order management."""
    agent = MauiPhotoAgent()

    if args.action == "list":
        orders = agent.orders.list_orders()
        if not orders:
            print("No orders found.")
            return
        print(f"{'ID':<15} {'Customer':<20} {'Status':<12} {'Total':>8}")
        print("-" * 57)
        for o in orders:
            print(f"{o.id:<15} {o.customer_name[:20]:<20} {o.status.value:<12} ${o.total:>7.2f}")

    elif args.action == "advance":
        order = agent.orders.advance_status(args.order_id)
        print(f"Order {args.order_id} advanced to: {order.status.value}")

    agent.close()


def cmd_curate(args: argparse.Namespace) -> None:
    """Curation tools."""
    agent = MauiPhotoAgent()
    photos = agent.inventory.list_photos()

    if not photos:
        print("No photos to curate. Add photos first with 'inventory add'.")
        return

    results = agent.curation.batch_curate(photos)
    print(f"{'Score':>5} {'Photo ID':<15} {'Title':<30} {'Type':<8} {'Caption Preview'}")
    print("-" * 90)
    for r in results:
        print(f"{r['score']:>5.1f} {r['photo_id']:<15} {r['title'][:30]:<30} {r['post_type']:<8} {r['caption'][:40]}...")

    agent.close()


def cmd_social(args: argparse.Namespace) -> None:
    """Social media tools."""
    agent = MauiPhotoAgent()

    if args.action == "metrics":
        metrics = agent.social.get_cross_platform_metrics()
        for platform, data in metrics.items():
            print(f"\n{platform.upper()}")
            print(f"  Followers: {data.get('followers', 0):,}")
            print(f"  Total reach: {data.get('total_reach', 0):,}")
            print(f"  Engagement rate: {data.get('engagement_rate', 0):.1%}")

    elif args.action == "post":
        photos = agent.inventory.list_photos()
        if not photos:
            print("No photos available to post.")
            return
        photo = photos[0]
        caption = agent.curation.suggest_caption(photo)
        hashtags = agent.curation.suggest_hashtags(photo)
        post = agent.social.post_to_platform(
            SocialPlatform.__getitem__(args.platform.upper()),
            photo, caption, hashtags,
        )
        print(f"Posted to {post.platform.value}: {post.url}")

    agent.close()


def cmd_schedule(args: argparse.Namespace) -> None:
    """Content calendar tools."""
    agent = MauiPhotoAgent()
    photos = agent.inventory.list_photos()

    if not photos:
        print("No photos available for scheduling.")
        return

    if args.action == "generate":
        calendar = agent.scheduler.auto_schedule(photos, days=7)
        print(f"\n7-Day Content Calendar ({len(calendar)} entries)\n")
        current_date = None
        for entry in calendar:
            if entry.date != current_date:
                current_date = entry.date
                print(f"\n📅 {entry.date.strftime('%A, %B %d')}")
            print(f"  {entry.time_slot} — {entry.platform:10} — {entry.photo_title[:25]:25} (score: {entry.predicted_score})")

    agent.close()


def cmd_dashboard(args: argparse.Namespace) -> None:
    """Start the web dashboard."""
    agent = MauiPhotoAgent()
    print(f"\n🖥️  Dashboard starting at http://localhost:{agent.config.dashboard_port}")
    print("Press Ctrl+C to stop.\n")
    agent.dashboard.run()


def cmd_report(args: argparse.Namespace) -> None:
    """Revenue and attribution reports."""
    agent = MauiPhotoAgent()

    if args.type == "revenue":
        report = agent.revenue_report(days=args.days)
        print(f"\nRevenue Report ({report['period']})")
        print("=" * 50)
        print(f"Order Revenue:        ${report['order_revenue']:,.2f}")
        print(f"Attributed Revenue:   ${report['attributed_revenue']:,.2f}")
        print(f"Order Count:          {report['order_count']}")
        print(f"Avg Order Value:      ${report['avg_order_value']:,.2f}")
        if report['by_platform']:
            print("\nBy Platform:")
            for platform, data in report['by_platform'].items():
                print(f"  {platform:12} ${data.get('revenue', 0):,.2f} ({data.get('order_count', 0)} orders)")

    elif args.type == "attribution":
        report = agent.attribution.export_report()
        print(f"\nAttribution Report")
        print("=" * 50)
        print(f"Total Attributed Revenue: ${report['total_revenue_attributed']:,.2f}")
        print(f"Orders Attributed:        {report['total_orders_attributed']}")
        print(f"Posts Attributed:         {report['total_posts_attributed']}")
        print(f"Avg Revenue/Post:         ${report['avg_revenue_per_post']:,.2f}")
        if report['top_posts']:
            print("\nTop Converting Posts:")
            for p in report['top_posts'][:5]:
                print(f"  {p['post_id'][:20]:20} ${p['total_revenue']:,.2f} ({p['order_count']} orders)")

    agent.close()


def cmd_daily(args: argparse.Namespace) -> None:
    """Run the daily automated workflow."""
    agent = MauiPhotoAgent()
    results = agent.run_daily_workflow()
    print(f"\n{results['summary']}")
    agent.close()


def main() -> None:
    """Parse CLI arguments and dispatch to the appropriate command."""
    parser = argparse.ArgumentParser(
        prog="maui_photo",
        description="Maui Photographer Agent — market, manage, and sell photography.",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # init
    p_init = subparsers.add_parser("init", help="Create config + initialize databases")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing config")

    # inventory
    p_inv = subparsers.add_parser("inventory", help="Inventory management")
    p_inv_sub = p_inv.add_subparsers(dest="action")
    p_inv_sub.add_parser("list", help="List all photos")
    p_inv_search = p_inv_sub.add_parser("search", help="Search photos")
    p_inv_search.add_argument("query", help="Search query")
    p_inv_add = p_inv_sub.add_parser("add", help="Add a photo")
    p_inv_add.add_argument("--title", required=True)
    p_inv_add.add_argument("--category", default="other")
    p_inv_add.add_argument("--price", type=float, default=0)
    p_inv_add.add_argument("--location", default="")
    p_inv_add.add_argument("--file", default="")
    p_inv_add.add_argument("--id", default=None)

    # order
    p_order = subparsers.add_parser("order", help="Order management")
    p_order_sub = p_order.add_subparsers(dest="action")
    p_order_sub.add_parser("list", help="List orders")
    p_order_adv = p_order_sub.add_parser("advance", help="Advance order status")
    p_order_adv.add_argument("order_id", help="Order ID to advance")

    # curate
    p_curate = subparsers.add_parser("curate", help="Curation tools")
    p_curate_sub = p_curate.add_subparsers(dest="action")
    p_curate_sub.add_parser("batch", help="Batch curate all photos")

    # social
    p_social = subparsers.add_parser("social", help="Social media tools")
    p_social_sub = p_social.add_subparsers(dest="action")
    p_social_sub.add_parser("metrics", help="Show account metrics")
    p_social_post = p_social_sub.add_parser("post", help="Post a photo")
    p_social_post.add_argument("--platform", default="instagram")

    # schedule
    p_sched = subparsers.add_parser("schedule", help="Content calendar")
    p_sched_sub = p_sched.add_subparsers(dest="action")
    p_sched_sub.add_parser("generate", help="Generate 7-day calendar")

    # dashboard
    subparsers.add_parser("dashboard", help="Start the web dashboard")

    # report
    p_report = subparsers.add_parser("report", help="Revenue and attribution reports")
    p_report.add_argument("type", choices=["revenue", "attribution"])
    p_report.add_argument("--days", type=int, default=30)

    # daily
    subparsers.add_parser("daily", help="Run the daily automated workflow")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    # Set up logging
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    # Dispatch
    cmd_map = {
        "init": cmd_init,
        "inventory": cmd_inventory,
        "order": cmd_order,
        "curate": cmd_curate,
        "social": cmd_social,
        "schedule": cmd_schedule,
        "dashboard": cmd_dashboard,
        "report": cmd_report,
        "daily": cmd_daily,
    }

    handler = cmd_map.get(args.command)
    if handler:
        handler(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()