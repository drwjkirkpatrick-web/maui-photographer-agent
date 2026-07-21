# Maui Photographer Agent

> A companion agent for self-employed Maui photographers that markets
> photographs across social media, manages website listings, tracks live
> inventory, handles custom orders, and learns which social content drives
> purchases — all visible through an owner-facing web dashboard.

---

## Why This Exists

Selling Maui photography is harder than shooting it. The ocean, sunset, and
beach photos that visitors love need to be marketed consistently across
Instagram, Facebook, Pinterest, and X — multiple times a day — to build
the audience that buys prints. Meanwhile, inventory, orders, website
listings, and behind-the-scenes content all need managing.

This agent automates the business side so the photographer can focus on
the creative side.

---

## Features

### Social Media Marketing
- **Cross-posting** to Instagram, Facebook, Pinterest, and X with
  platform-specific caption formatting and hashtag optimization
- **Mock mode** for full testing without API credentials
- **Engagement tracking** — pulls likes, comments, shares, saves, and reach
  from all platforms in one call
- **Platform recommendations** — suggests the best platform for each photo
  based on category (ocean → Instagram, beach → Pinterest, etc.)

### Photo Curation
- **Scoring engine** (0-100) that ranks photos by category popularity,
  location appeal, tag richness, seasonality, and historical performance
- **Maui-specific caption templates** for ocean, sunset, and beach photos
- **Smart hashtag generation** with branded, location, category, and
  trending tags — optimized per platform
- **Batch curation** — process a folder of photos into a ready-to-post
  queue with captions, hashtags, and recommended post types

### Website Management
- **Supplemental content** — behind-the-scenes stories, gear used, editing
  notes, and location tips for each listing
- **SEO tag generation** with Maui-specific keywords
- **Themed collections** — group photos into galleries (e.g., "Maui Sunsets")
- **Publish/unpublish** workflow with draft mode

### Inventory & Orders
- **Live inventory** with SQLite — tracks photos, print sizes, stock levels,
  and sold counts
- **Low-stock alerts** with configurable thresholds
- **CSV import/export** for bulk inventory management
- **Custom order workflow** with state-machine lifecycle:
  `DRAFT → PENDING → PAID → PRINTING → SHIPPED → DELIVERED`
- **Status hooks** for notifications and automation
- **Revenue reporting** by date range with status breakdowns

### Attribution & Learning
- **Multi-model attribution** — last-touch, first-touch, and multi-touch
  revenue distribution across contributing posts
- **Promo code matching** — link orders to posts via unique discount codes
- **ROI by platform, post, and category** — know exactly what's working
- **Conversion rate tracking** — engagement-to-purchase funnel analysis
- **Engagement trend history** — time-series data for viral detection

### Viral Scheduler
- **EMA-based time-slot learning** — adapts to which hours and days get
  the most engagement, per platform
- **7-day content calendar** — auto-generates a posting schedule with
  photo, platform, time, caption, and hashtags
- **Viral score** — composite metric combining engagement velocity, share
  rate, and reach growth
- **Strategy adjustments** — actionable recommendations based on
  performance data

### Owner Dashboard
- **Single-page responsive dashboard** with cards for overview, inventory,
  orders, social performance, attribution ROI, upcoming posts, viral score,
  and low-stock alerts
- **JSON API endpoints** for every data section
- **Action buttons** — approve scheduled posts, advance order status
- **Vanilla JS + CSS** — no external frameworks, loads fast on mobile

---

## Architecture

```
maui_photo/
├── core/
│   ├── types.py          # Shared dataclasses + enums (Photo, Order, SocialPost, etc.)
│   └── config.py         # YAML config with mock_mode + env overrides
├── adapters/
│   └── social_adapters.py  # IG/FB/Pinterest/Twitter adapters + factory
├── modules/
│   ├── inventory.py       # SQLite-backed photo + print inventory
│   ├── order_workflow.py  # State-machine order lifecycle
│   ├── website_manager.py # Listings, supplemental info, SEO, collections
│   ├── curation.py        # Photo scoring + Maui captions + hashtags
│   ├── social_media.py    # Cross-posting + engagement tracking
│   ├── attribution.py     # Revenue attribution (3 models) + ROI
│   ├── viral_scheduler.py # EMA learning + content calendar + viral score
│   └── dashboard.py       # Flask web dashboard with JSON APIs
├── main.py               # Orchestrator — wires all modules together
└── __main__.py           # CLI entry point (argparse subcommands)
```

**Key design decisions:**
- **SQLite everywhere** — lightweight, no server needed, works on ARM64/Jetson
- **Mock mode** — all external APIs simulated; full testing without credentials
- **Adapter pattern** — social platforms are pluggable; add new ones without
  touching business logic
- **EMA learning** — no ML dependencies; the viral scheduler adapts with
  exponential moving average, runs on any CPU
- **Module-per-file** — each concern is isolated; tests target one module

---

## Quick Start

### Install

```bash
git clone https://github.com/drwjkirkpatrick-web/maui-photographer-agent.git
cd maui-photographer-agent
pip install -r requirements.txt
```

### Initialize

```bash
python -m maui_photo init
```

This creates `config/config.yaml` (from the example template) and
initializes all databases.

### Add a Photo

```bash
python -m maui_photo inventory add \
  --title "Golden Hour at Kapalua" \
  --category sunset \
  --price 125.00 \
  --location "Kapalua Bay, Maui"
```

### Curate All Photos

```bash
python -m maui_photo curate batch
```

Shows each photo with a score, recommended post type, and caption preview.

### Generate a 7-Day Content Calendar

```bash
python -m maui_photo schedule generate
```

Outputs a day-by-day calendar with times, platforms, photos, and predicted
engagement scores.

### Start the Dashboard

```bash
python -m maui_photo dashboard
```

Opens a web dashboard at `http://localhost:9194` with inventory, orders,
social performance, attribution ROI, and upcoming posts.

### Run the Daily Workflow

```bash
python -m maui_photo daily
```

Pulls engagement, updates attribution, learns from recent posts, and
generates the next content calendar.

### View Revenue Report

```bash
python -m maui_photo report revenue --days 30
python -m maui_photo report attribution
```

---

## Configuration

Edit `config/config.yaml` to customize:

| Setting | Description | Default |
|---|---|---|
| `photographer_name` | Your name | "Maui Photographer" |
| `business_name` | Business name for captions | "Maui Photo Co." |
| `website_url` | Your website (used in CTAs) | "" |
| `mock_mode` | Simulate all API calls (no credentials needed) | `true` |
| `dashboard_port` | Dashboard web server port | 9194 |
| `posting_schedule.posts_per_day` | Target posts per day | 4 |
| `posting_schedule.optimal_hours` | Default best posting hours (HST) | [7, 12, 17, 19] |
| `attribution_window_days` | How long a post gets credit for a sale | 30 |
| `pricing_defaults` | Default prices per print size | See config |
| `social_platforms` | Per-platform enable + credentials | See config |

---

## Testing

```bash
# Run all 249 tests
python -m pytest

# Run a specific module's tests
python -m pytest tests/test_curation.py -v

# Run with coverage
python -m pytest --cov=maui_photo
```

All tests run in mock mode — no API credentials or network access required.

---

## Tech Stack

- **Python 3.10+** — runs on Jetson ARM64, macOS, Linux
- **SQLite** — built-in, no external database
- **Flask** — lightweight dashboard server
- **PyYAML** — config loading
- **pytest** — test suite

No external ML dependencies. The viral scheduler uses pure-Python EMA.

---

## Project Stats

- **13 modules** across core, adapters, and business logic
- **249 tests** — all passing in mock mode
- **0 external API dependencies** for testing (mock mode)
- **9 CLI subcommands** for full workflow management

---

## License

MIT

---

## Build Prompts

See `PROMPTS.md` for the 13 testable prompts used to build this project,
organized by phase. Each prompt is self-contained and can be used to
rebuild or extend any module.