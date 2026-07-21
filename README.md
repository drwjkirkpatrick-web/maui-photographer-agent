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

### v0.1.0 — Core System (13 modules)

**Social Media Marketing**
- Cross-posting to Instagram, Facebook, Pinterest, and X with platform-specific caption formatting and hashtag optimization
- Mock mode for full testing without API credentials
- Engagement tracking — pulls likes, comments, shares, saves, and reach from all platforms
- Platform recommendations — suggests the best platform for each photo based on category

**Photo Curation**
- Scoring engine (0-100) ranking photos by category popularity, location appeal, tag richness, seasonality, and historical performance
- Maui-specific caption templates for ocean, sunset, and beach photos
- Smart hashtag generation — branded, location, category, trending tags optimized per platform
- Batch curation — process a folder of photos into a ready-to-post queue

**Website Management**
- Supplemental content — behind-the-scenes stories, gear used, editing notes, location tips
- SEO tag generation with Maui-specific keywords
- Themed collections — group photos into galleries
- Publish/unpublish workflow with draft mode

**Inventory & Orders**
- Live inventory with SQLite — tracks photos, print sizes, stock levels, sold counts
- Low-stock alerts with configurable thresholds
- CSV import/export for bulk inventory management
- Custom order workflow with state-machine lifecycle: DRAFT → PENDING → PAID → PRINTING → SHIPPED → DELIVERED
- Status hooks for notifications and automation
- Revenue reporting by date range with status breakdowns

**Attribution & Learning**
- Multi-model attribution — last-touch, first-touch, and multi-touch revenue distribution
- Promo code matching — link orders to posts via unique discount codes
- ROI by platform, post, and category
- Conversion rate tracking — engagement-to-purchase funnel
- Engagement trend history — time-series for viral detection

**Viral Scheduler**
- EMA-based time-slot learning — adapts to which hours/days get the most engagement per platform
- 7-day content calendar — auto-generates posting schedule with photo, platform, time, caption, hashtags
- Viral score — composite metric: engagement velocity + share rate + reach growth
- Strategy adjustments — actionable recommendations based on performance data

**Owner Dashboard**
- Single-page responsive dashboard with cards for overview, inventory, orders, social, attribution, schedule, viral score, low-stock alerts
- JSON API endpoints for every data section
- Action buttons — approve posts, advance order status
- Vanilla JS + CSS — no external frameworks

### v0.2.0 — 10 New Improvement Modules

**Image Processor** (`image_processor.py`)
- Resize/crop per platform specs (Instagram square/portrait/landscape, Facebook, Pinterest, Twitter)
- EXIF stripping for privacy on social media
- Copyright watermarking with configurable position and opacity
- Thumbnail generation for website listings
- Batch processing for multiple images

**Live Photo → Video Converter** (`live_photo_converter.py`)
- Detect and extract video from Apple Live Photo pairs (HEIC + MOV)
- Create short clips for Instagram Reels/Stories (9:16, 1080x1920)
- Add motion effects to still photos (Ken Burns zoom, parallax pan, fade)
- Platform-specific video optimization (Reels, Stories, Feed, Pinterest, Twitter)
- Batch conversion of multiple Live Photo pairs

**Photography Advisor** (`photo_advisor.py`)
- Camera settings recommendations per category (aperture, shutter speed, ISO, WB)
- Lens recommendations with budget tiers (budget, mid, pro)
- Composition tips per category
- Maui-specific shooting advice (golden hour timing, trade winds, ocean safety)
- Technical Q&A — answer questions about aperture, shutter speed, ISO, ND filters, RAW vs JPEG
- Gear checklist generator for beach/ocean sessions
- Problem troubleshooter — blurry photos, overexposed skies, noisy images
- Exposure triangle guide

**Security Suite** (`security.py`)
- Encrypted credential vault (Fernet encryption with base64 fallback)
- Upload validation — file type, size, magic bytes header check
- Per-platform API rate limiting (sliding window)
- PII protection — redact emails, phone numbers, credit cards from logs/exports
- Centralized SecuritySuite combining all components

**Upload Pipeline** (`upload_pipeline.py`)
- End-to-end: raw photo → validate → process → inventory → website → social
- One command (`pipeline`) processes a photo through all 7 steps
- Resilient — failures log and continue rather than aborting
- Batch processing for multiple photos

**Customer CRM** (`customer_crm.py`)
- Auto-create customer records from orders
- Purchase history per customer
- Customer segmentation: new, repeat, VIP (5+ purchases or $500+), inactive
- Follow-up suggestions: thank-you notes, win-back campaigns, VIP rewards, anniversary discounts
- Communication log — track all customer interactions
- Customer analytics — total customers, revenue, avg value, segment breakdown

**Price Optimizer** (`price_optimizer.py`)
- Dynamic pricing based on: seasonality, category premium, scarcity, demand, viral momentum
- Maui seasonal multipliers (high season Dec-Mar ×1.2, low season Sep-Nov ×0.9)
- Price capped at +50% from base, floored at -25%
- Revenue projection comparing current vs optimized pricing
- Photographer approves all changes — never automatic

**Maui Location Guide** (`location_guide.py`)
- 10 built-in Maui photography locations with detailed info
- Each location: best time, best season, access, parking, hike, tide, wind, safety, gear, tips
- Day-long shooting plan generator (sunrise → midday → sunset)
- Safety check with danger detection
- Filter by region or photo category
- Custom location support

**Batch Import** (`batch_import.py`)
- Scan a folder for images (recursive)
- Auto-detect category from EXIF, filename, and folder name patterns
- Extract EXIF metadata (camera, lens, settings, date)
- Bulk import into inventory with auto-generated Photo objects
- Import report with category distribution

**Backup & Export** (`backup_manager.py`)
- SQLite database backup via VACUUM INTO (clean, non-corrupting)
- Backup rotation with retention policy (daily/weekly/monthly)
- Full catalog JSON export (photos + inventory + orders)
- Inventory CSV export for spreadsheets
- Customer CSV export for email marketing
- One-command full backup: all DBs + all exports + rotation

---

## Architecture

```
maui_photo/
├── core/
│   ├── types.py             # Shared dataclasses + enums
│   └── config.py            # YAML config with mock_mode + env overrides
├── adapters/
│   └── social_adapters.py   # IG/FB/Pinterest/Twitter adapters + factory
├── modules/
│   ├── inventory.py          # SQLite photo + print inventory
│   ├── order_workflow.py     # State-machine order lifecycle
│   ├── website_manager.py    # Listings, supplemental info, SEO, collections
│   ├── curation.py           # Photo scoring + Maui captions + hashtags
│   ├── social_media.py       # Cross-posting + engagement tracking
│   ├── attribution.py        # Revenue attribution (3 models) + ROI
│   ├── viral_scheduler.py    # EMA learning + content calendar + viral score
│   ├── dashboard.py          # Flask web dashboard with JSON APIs
│   ├── image_processor.py    # Resize, EXIF strip, watermark, thumbnails
│   ├── live_photo_converter.py  # Live Photo → video for Reels/Stories
│   ├── photo_advisor.py      # Camera settings, lens, composition, Q&A
│   ├── security.py           # Credential vault, validation, rate limiting, PII
│   ├── upload_pipeline.py    # End-to-end photo processing pipeline
│   ├── customer_crm.py       # Buyer tracking, segmentation, follow-ups
│   ├── price_optimizer.py    # Dynamic pricing with multipliers
│   ├── location_guide.py     # 10 Maui locations with safety + shooting advice
│   ├── batch_import.py       # Folder scan + auto-categorize + bulk import
│   └── backup_manager.py     # DB backup, rotation, CSV/JSON export
├── main.py                   # Orchestrator — wires all modules
└── __main__.py               # CLI (16 subcommands)
```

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

### Upload a Photo (Full Pipeline)

```bash
python -m maui_photo pipeline /photos/sunset.jpg \
  --title "Golden Hour at Kapalua" \
  --category sunset \
  --price 125 \
  --location "Kapalua Bay, Maui" \
  --bts "Hiked down at 5:30am to catch first light"
```

This single command: validates → processes → adds to inventory → creates website listing → cross-posts to all social platforms.

### Batch Import a Folder

```bash
python -m maui_photo import /photos/summer_shoot/
```

Auto-detects categories from filenames/EXIF and imports all images.

### Maui Location Guide

```bash
python -m maui_photo location --list          # List all locations
python -m maui_photo location "Kapalua"       # Details for a location
python -m maui_photo location --plan          # Today's shooting plan
```

### Photography Advice

```bash
python -m maui_photo advise "settings for sunset"
python -m maui_photo advise "best lens for landscape"
python -m maui_photo advise "blurry photos"
```

### Price Optimization

```bash
python -m maui_photo pricing
```

Shows current vs recommended prices with reasons (seasonal, demand, scarcity).

### Customer CRM

```bash
python -m maui_photo crm list        # List all customers
python -m maui_photo crm stats       # Customer statistics
python -m maui_photo crm followups   # Follow-up suggestions
```

### Backup Everything

```bash
python -m maui_photo backup --full
```

Backs up all databases, exports catalog to JSON, exports inventory + customers to CSV, rotates old backups.

### Start the Dashboard

```bash
python -m maui_photo dashboard
```

Web dashboard at `http://localhost:9194`.

### All Commands

```bash
python -m maui_photo --help
```

16 commands: init, inventory, order, curate, social, schedule, dashboard, report, daily, import, backup, pricing, crm, location, pipeline, advise

---

## Testing

```bash
# Run all 460 tests
python -m pytest

# Run a specific module
python -m pytest tests/test_security.py -v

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
- Optional: **Pillow** (image processing), **cryptography** (credential vault), **ffmpeg-python** (video)

No external ML dependencies. The viral scheduler uses pure-Python EMA.

---

## Project Stats

- **23 modules** across core, adapters, and business logic
- **460 tests** — all passing in mock mode
- **0 external API dependencies** for testing
- **16 CLI commands** for full workflow management
- **10 Maui locations** with safety notes and shooting advice

---

## License

MIT