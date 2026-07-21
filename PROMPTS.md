# Maui Photographer Agent — Testable Build Prompts

> These prompts are designed to build out the system module by module.
> Each prompt is self-contained and testable. Build sequentially — later
> modules depend on earlier interfaces.

---

## Phase 0: Foundation & Contracts

### Prompt 0.1 — Core Data Types
"Create `maui_photo/core/types.py` defining all shared dataclasses used across
the agent: `Photo` (id, title, category, file_path, tags, price, license_type,
date_taken, location, exif_data, status), `PhotoCategory` enum (OCEAN, SUNSET,
BEACH, LANDSCAPE, WILDLIFE, PORTRAIT, OTHER), `InventoryItem` (photo_id, sku,
print_size, stock, price, sold_count), `Order` (id, customer_name, email, items,
status, total, created_at, notes), `OrderStatus` enum (DRAFT, PENDING, PAID,
PRINTING, SHIPPED, DELIVERED, REFUNDED, CANCELLED), `SocialPost` (id, platform,
photo_id, caption, hashtags, scheduled_time, posted_time, engagement, url),
`EngagementMetrics` (likes, comments, shares, saves, reach, clicks, conversions),
`AttributionLink` (post_id, order_id, revenue, platform, timestamp), and
`DashboardSnapshot` (total_inventory, total_revenue, pending_orders, recent_posts,
top_photos, viral_score). Include `to_dict()` and `from_dict()` on every
dataclass for JSON serialization. Write `tests/test_types.py`."

### Prompt 0.2 — Configuration
"Create `maui_photo/core/config.py` with a `Config` dataclass loaded from
`config/config.yaml`. Fields: photographer_name, business_name, website_url,
website_api_key, social_platforms (dict of platform→credentials placeholder),
inventory_db_path, orders_db_path, pricing_defaults (dict of size→price),
print_partners (list of name + api_endpoint), posting_schedule (posts_per_day,
optimal_hours list), attribution_window_days, dashboard_port, mock_mode (bool).
Include `from_yaml(path)` classmethod, `save(path)` method, and a `ConfigError`
exception. Support `MOCK_MODE=true` env override. Write `tests/test_config.py`."

---

## Phase 1: Inventory & Order Management

### Prompt 1.1 — Live Inventory
"Create `maui_photo/modules/inventory.py` with an `InventoryManager` class backed
by SQLite. Tables: `photos` (full photo metadata), `inventory_items` (SKU-level
stock per print size), `inventory_log` (change audit trail). Methods:
`add_photo()`, `update_photo()`, `get_photo()`, `list_photos()` (with category
filter + search), `add_inventory_item()`, `update_stock()` (auto-log changes),
`get_stock()`, `low_stock_report()` (below threshold), `total_inventory_value()`,
`mark_sold()` (decrement stock + increment sold_count), `import_from_csv()`,
`export_to_csv()`. Use parameterized queries (no SQL injection). Support mock_mode
(in-memory DB). Write `tests/test_inventory.py`."

### Prompt 1.2 — Custom Order Workflow
"Create `maui_photo/modules/order_workflow.py` with an `OrderWorkflow` class backed
by SQLite. Table: `orders` (full order data as JSON + structured fields). The
workflow is a state machine: DRAFT→PENDING→PAID→PRINTING→SHIPPED→DELIVERED.
Side transitions: any→CANCELLED, PAID→REFUNDED. Methods: `create_order()`,
`add_item_to_order()`, `advance_status()` (validates transition + fires callback),
`cancel_order()`, `refund_order()`, `get_order()`, `list_orders()` (by status),
`pending_actions()` (orders needing manual steps), `revenue_report()` (date range),
`set_status_hook()` (callback fired on each transition for notifications/automation).
Support configurable print partner routing per order. Write
`tests/test_order_workflow.py`."

---

## Phase 2: Website & Content Management

### Prompt 2.1 — Website Manager
"Create `maui_photo/modules/website_manager.py` with a `WebsiteManager` class that
manages the photographer's website content behind the scenes. It stores
supplemental photo information (behind-the-scenes stories, location details,
camera settings, editing notes) in SQLite. Methods: `upload_photo_listing()`
(photo + supplemental info + pricing), `update_listing()`, `publish_listing()`,
`unpublish_listing()`, `get_listing()`, `list_published()`, `add_supplemental_info()`
(BTS story, gear used, editing process, location access tips), `generate_seo_tags()`
(keyword extraction from title/tags/location), `create_collection()` (group photos
into themed galleries), `list_collections()`. In mock_mode, simulate API calls
with logged responses. Write `tests/test_website_manager.py`."

### Prompt 2.2 — Photo Curation Engine
"Create `maui_photo/modules/curation.py` with a `CurationEngine` class that helps
the photographer curate which photos to post and where. Methods:
`score_photo()` (quality score based on category popularity, tags, seasonality,
historical performance of similar photos), `select_for_posting()` (choose N best
photos for a given platform + time slot), `suggest_caption()` (template-based
captions with location, mood, hashtag suggestions — Maui-specific phrases for
ocean/sunset/beach), `suggest_hashtags()` (mix of branded, location, category,
trending), `batch_curate()` (process a folder of photos → scored + captioned +
ready-to-post queue), `curate_collection()` (pick photos for a themed gallery).
Use the attribution module's historical data to improve scoring over time.
Write `tests/test_curation.py`."

---

## Phase 3: Social Media Marketing

### Prompt 3.1 — Social Media Connectors
"Create `maui_photo/adapters/social_adapters.py` with adapter classes for each
platform: `InstagramAdapter`, `FacebookAdapter`, `PinterestAdapter`,
`TwitterAdapter`. Each implements the interface: `authenticate()`,
`post_image()` (photo + caption + hashtags), `post_story()`, `get_engagement()`
(likes/comments/shares/saves for a post), `get_account_metrics()` (followers,
reach, profile visits), `schedule_post()` (native scheduling where supported).
All adapters extend `BaseSocialAdapter` which defines the interface + handles
mock_mode (logs instead of calling APIs). Credentials loaded from config, never
hardcoded. Write `tests/test_social_adapters.py`."

### Prompt 3.2 — Social Media Manager
"Create `maui_photo/modules/social_media.py` with a `SocialMediaManager` class
that coordinates across all platforms. Methods: `post_to_platform()` (delegates
to adapter), `cross_post()` (post to multiple platforms with platform-specific
caption formatting), `get_cross_platform_metrics()`, `pull_all_engagement()`
(fetch latest engagement for recent posts), `best_platform_for_photo()` (based
on historical engagement per category), `format_caption_for_platform()`
(character limits, hashtag conventions per platform). Maintains a `social_posts`
SQLite table tracking every post across platforms. Write
`tests/test_social_media.py`."

---

## Phase 4: Attribution & Learning

### Prompt 4.1 — Attribution Tracking
"Create `maui_photo/modules/attribution.py` with an `AttributionTracker` class
backed by SQLite. Tables: `attribution_links` (post_id → order_id revenue
mapping), `engagement_history` (time-series of post engagement for trend
analysis). Methods: `link_order_to_post()` (match by promo code / UTM / referral /
timestamp proximity), `attribute_revenue()` (distribute revenue across
contributing posts using last-touch + multi-touch models), `post_roi()`
(revenue attributed to a post / cost to produce), `platform_roi()`,
`category_roi()`, `top_converting_posts()`, `conversion_rate()` (engagement→purchase),
`export_report()`. The attribution window is configurable (default 30 days).
Write `tests/test_attribution.py`."

### Prompt 4.2 — Viral Scheduler (Learning Loop)
"Create `maui_photo/modules/viral_scheduler.py` with a `ViralScheduler` class that
learns the best times and content to post for maximum virality. It uses
attribution + engagement data to optimize. Methods: `optimal_posting_slots()`
(predicted best times based on historical engagement), `score_time_slot()`
(historical engagement at that hour/day), `recommend_content_calendar()` (next 7
days of posts: which photo, which platform, what time), `viral_score()` (composite
metric: engagement velocity + share rate + reach growth), `learn_from_post()`
(update internal model after a post's engagement data comes in), `adjust_strategy()`
(shift posting times, content mix, platform priority based on what's working),
`auto_schedule()` (generate + schedule the next batch of posts). Uses a simple
exponential moving average for time-slot scoring — no external ML deps. Write
`tests/test_viral_scheduler.py`."

---

## Phase 5: Owner Dashboard

### Prompt 5.1 — Owner Dashboard
"Create `maui_photo/modules/dashboard.py` with a `DashboardServer` class that
serves an owner-facing web dashboard via Flask. Routes: `GET /` (overview:
revenue, inventory summary, pending orders, recent posts, top photos), `GET /api/
inventory` (inventory table JSON), `GET /api/orders` (orders JSON), `GET /api/
social` (social performance JSON), `GET /api/attribution` (ROI by platform +
content), `GET /api/schedule` (upcoming scheduled posts), `GET /api/viral` (viral
score trending), `POST /api/schedule/approve` (approve/reject AI-suggested posts),
`POST /api/order/advance` (advance order status from dashboard). The HTML
dashboard is a single responsive page with cards for each section. In mock_mode,
serves with mock data. No external JS frameworks — vanilla JS + CSS. Write
`tests/test_dashboard.py`."

---

## Phase 6: Orchestration

### Prompt 6.1 — Main Orchestrator + CLI
"Create `maui_photo/main.py` with a `MauiPhotoAgent` class that wires all modules
together, and `maui_photo/__main__.py` with a CLI (argparse) exposing subcommands:
`init` (create config + DBs), `inventory add/list/search`, `order create/list/
advance`, `curate batch` (curate a folder), `social post/cross-post/metrics`,
`schedule generate/approve`, `dashboard serve`, `report revenue/attribution`. The
agent loads config once, initializes all modules with shared DB connections, and
provides a `run_daily_workflow()` method that: pulls engagement → updates
attribution → adjusts viral scheduler → generates next content calendar → posts
to dashboard for approval. Write `tests/test_main.py`."

---

## Build Order Summary

| # | Module | File | Depends On |
|---|--------|------|------------|
| 0.1 | Core Types | `core/types.py` | — |
| 0.2 | Config | `core/config.py` | types |
| 1.1 | Inventory | `modules/inventory.py` | types, config |
| 1.2 | Order Workflow | `modules/order_workflow.py` | types, config |
| 2.1 | Website Manager | `modules/website_manager.py` | types, config |
| 2.2 | Curation Engine | `modules/curation.py` | types, config, inventory |
| 3.1 | Social Adapters | `adapters/social_adapters.py` | types, config |
| 3.2 | Social Media Mgr | `modules/social_media.py` | adapters, types, config |
| 4.1 | Attribution | `modules/attribution.py` | types, config |
| 4.2 | Vira Scheduler | `modules/viral_scheduler.py` | attribution, curation, types |
| 5.1 | Dashboard | `modules/dashboard.py` | all modules |
| 6.1 | Orchestrator | `main.py` + `__main__.py` | all modules |

---

## Testing Strategy

- Every module ships with its own `tests/test_*.py`
- All tests run in mock_mode (no real API calls, in-memory SQLite)
- Tests verify: data creation, queries, state transitions, edge cases, error
  handling
- Integration test in `tests/test_integration.py` wires all modules and runs a
  simulated daily workflow end-to-end
- Target: 100+ tests across the suite