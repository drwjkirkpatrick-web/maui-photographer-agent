# Maui Photographer Agent

**Version 0.4.0**

> A companion agent for self-employed Maui photographers that markets
> photographs across social media, manages website listings, tracks live
> inventory, handles custom orders, and learns which social content drives
> purchases — all visible through an owner-facing web dashboard.

**Repository:** [github.com/drwjkirkpatrick-web/maui-photographer-agent](https://github.com/drwjkirkpatrick-web/maui-photographer-agent)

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

### v0.2.0 — 10 Improvement Modules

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

**Shooting Planner** (`location_guide.py`)
- Day-long shooting plan generator organized around light conditions (blue hour, golden hour, midday, sunset)
- Hawaii-specific sun timing by month (sunrise/sunset/golden hour windows)
- Custom location support — photographers add their own spots
- General outdoor safety reminders for Maui conditions
- Pre-shoot safety briefing generator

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

### v0.3.0 — 10 Website Improvement Modules

**Vercel Deploy** (`vercel_deploy.py`)
- Generate vercel.json config with routes for all pages
- Generate static HTML pages (portfolio, store, about, contact)
- Generate sitemap.xml, robots.txt, and health check API
- One-command deploy via Vercel CLI (mock mode for testing)

**Portfolio Gallery** (`portfolio_gallery.py`)
- Professional dark-theme gallery with masonry, grid, and slider layouts
- Full-screen lightbox viewer with keyboard navigation (prev/next/ESC)
- Category filter pills and hover overlays (title, location, price)
- Responsive: 1 column mobile, 2 tablet, 3-4 desktop
- Lazy loading and smooth CSS transitions

**Print Store Frontend** (`print_store.py`)
- Complete storefront with product grid, print size selection, and pricing
- SQLite-backed shopping cart (add, remove, update quantity)
- Checkout converts cart to an Order via OrderWorkflow
- Shipping and tax calculation
- Professional dark-theme HTML matching the portfolio

**Testimonials & Reviews** (`testimonials.py`)
- Collect customer reviews with 1-5 star ratings
- Moderation workflow: pending → approved/rejected
- Aggregate rating calculation with distribution breakdown
- Auto-rotating testimonials widget HTML
- Verified purchase badges
- Mock-seeded sample reviews for testing

**About/Story Page** (`about_page.py`)
- Auto-generate photographer bio and brand narrative
- Customizable bio, achievements, process, and Maui connection text
- Equipment list from EXIF data
- Professional dark-theme HTML page with CTAs
- Structured summary for API use

**Contact/Booking Form** (`contact_form.py`)
- Contact form with inquiry types (print, custom shoot, licensing, other)
- Preferred date and budget range fields for custom shoots
- Inquiry management: submit, respond, resolve
- Auto-response email template generator
- Inquiry analytics (by status, by type)

**SEO Optimizer** (`seo_optimizer.py`)
- Meta tags, Open Graph tags, and Twitter Card tags
- JSON-LD structured data (Photograph/Product, WebSite, Breadcrumbs)
- Sitemap.xml generation from website listings
- Robots.txt generation
- SEO-friendly alt text and image filename generation
- SEO quality scoring (0-100) with recommendations

**Analytics** (`analytics.py`)
- Lightweight self-hosted analytics (no third-party scripts)
- Page view tracking with session management
- Traffic source detection (social, search, direct, referral)
- Conversion funnel: visit → gallery → store → checkout
- Device breakdown (mobile, desktop, tablet)
- Popular pages and analytics summary

**Newsletter/Email Capture** (`newsletter.py`)
- Email signup widget HTML
- Subscriber management with buyer/browser segmentation
- Collection announcement email generator
- Limited edition announcement generator
- Double opt-in and unsubscribe handling
- CSV export for external email tools

**Social Proof Widget** (`social_proof.py`)
- Instagram recent posts grid with follower count
- Star rating badge from testimonials
- Recent purchase notification popups
- Combined social proof section for the website

### v0.4.0 — 10 Social Media Workflow Modules

The v0.4.0 wave focuses on the complete select → edit → post → analyze workflow
that a photographer uses to create engaging social media content day after day.

**Photo Selector** (`photo_selector.py`)
- Best-of-shoot ranking — scores photos on a 0-100 scale using category popularity, tag richness, pricing, EXIF quality proxies, and platform-specific adjustments
- Near-duplicate detection — identifies burst-mode shots using EXIF timestamp and file size proximity, keeps only the highest-scoring from each duplicate group
- Curated set builder — ensures category variety so a selection isn't all sunsets or all ocean shots
- Platform-specific selection — adjusts scoring weights per platform (e.g., portraits score higher on Instagram, landscapes on Pinterest)
- Selection history tracking with SQLite
- JSON/CSV export of selections

**Caption Studio** (`caption_studio.py`)
- Six caption tones: inspirational, informative, promotional, storytelling, community, minimal
- Multi-tone A/B variant generation — produce 2+ caption variants per photo with hook strength scoring
- Scroll-stopping hook line generation per category
- Call-to-action (CTA) suggestions: sell, engage, follow
- Platform-aware caption length truncation (Twitter 280 chars, Instagram 2200, etc.)
- A/B test performance tracking by tone with SQLite
- Best-tone-per-platform recommendations from historical data

**Hashtag Researcher** (`hashtag_researcher.py`)
- Four-tier hashtag pyramid: high-reach (1M+), mid-reach, niche, hyper-niche
- Optimized hashtag sets using a 20/30/30/20 pyramid mix strategy per platform
- Seasonal trending hashtags by month (whale season Jan-Feb, Lei Day May, etc.)
- Branded hashtag generation from business name
- Competition analysis — scores each hashtag by reach tier
- Hashtag performance tracking with SQLite (top performing, underperforming)
- Platform-specific optimal counts (IG 15, Pinterest 10, FB 5, Twitter 3)
- Copy-paste export format

**Edit Presets** (`edit_presets.py`)
- Eight one-click presets tuned for Maui photography: ocean_vibrant, sunset_warm, beach_crisp, landscape_drama, wildlife_natural, portrait_glow, moody_cloudy, bw_classic
- Platform-specific adjustments — Instagram gets +contrast/+saturation, Pinterest gets +exposure/+whites, Twitter gets +contrast for small-screen visibility
- Intensity scaling — apply a preset at 50% strength for a subtle look
- Auto-recommendation per photo category
- Batch application across multiple photos
- Parameter export as JSON for external editors (Lightroom, Darktable)
- Preset application history tracking

**Filter Studio** (`filter_studio.py`)
- Gradient filters — linear top-to-bottom or bottom-to-top for sky darkening / foreground brightening
- Radial filters — circular spotlighting with adjustable center, radius, and invert mode
- Split toning — five cinematic presets: teal_orange, matte_film, maui_golden, pacific_blue, vintage_warm, plus custom split tones
- Vignette — adjustable amount, midpoint, feather, and shape (round/elliptical)
- Selective filters — rectangular region adjustments
- Filter stacking — chain multiple filters on one photo
- Filter application history tracking

**Crop Advisor** (`crop_advisor.py`)
- Platform-specific crop recommendations for all 7 social media formats (IG square/portrait/landscape/story, FB feed, Pinterest pin, Twitter card)
- Intelligent center-crop algorithm preserving maximum image area
- Composition advice per category (e.g., "Place horizon on the lower third for more sky impact")
- Three composition grid overlays: rule of thirds, golden ratio, center cross
- Safe zone calculation — the center region that won't be cropped on any platform
- Crop quality score — how well the original aspect ratio matches the target
- All-platform recommendations in one call
- Crop history tracking

**Post Composer** (`post_composer.py`)
- Multi-platform post composition — single posts, carousels (2-10 photos), stories, reels
- Auto-generates captions via CaptionStudio and hashtags via HashtagResearcher when connected
- Accessibility alt text generation from photo category, tags, and location
- Location tag and mention management
- Instagram first-comment hashtag strategy (keeps caption clean, puts hashtags in first comment)
- Cross-platform adaptation — same photos, platform-optimized packages for all 4 platforms
- Carousel narrative flow with per-slide captions
- Draft management: save, list, approve, reject
- Post validation against platform limits (caption length, hashtag count, carousel size)

**Engagement Predictor** (`engagement_predictor.py`)
- Pre-post engagement prediction on a 0-100 scale using six weighted factors
- Factor breakdown: photo score, caption quality, hashtag quality, timing score, category history, recency penalty
- Confidence scoring — reflects how much historical data backs the prediction
- Estimated engagement count per platform
- Actionable recommendations ("Rewrite the caption with a stronger hook", "Schedule for a better time slot")
- Prediction tracking — records predictions and resolves with actual outcomes
- Prediction accuracy metrics over time (average error %, high-confidence accuracy)
- Integrates with CurationEngine, CaptionStudio, HashtagResearcher, ViralScheduler, AttributionTracker, and SocialMediaManager

**Post Scheduler Pro** (`post_scheduler_pro.py`)
- Advanced queue management — add, remove, reorder, pause, resume scheduled posts
- Best-slot finder — uses ViralScheduler data with fallback heuristics, avoids taken slots
- Auto-schedule a full week of content with category rotation and platform spreading
- Content rotation — prevents the same category on consecutive posts per platform
- Conflict detection — flags posts scheduled too close together
- Queue statistics by status and platform
- JSON/CSV schedule export for external scheduling tools
- Priority-based scheduling

**Social Analytics** (`social_analytics.py`)
- Cross-platform comparison — side-by-side metrics for Instagram, Facebook, Pinterest, Twitter/X
- Content pillar analysis — performance by photo category across platforms
- Engagement trends — 7-day rolling averages with up/down/stable trend detection
- Best/worst performing posts per platform with caption previews
- Content gap analysis — identifies underrepresented categories vs an ideal mix
- Actionable recommendations based on analytics (platform focus, trend alerts, content gaps)
- Analytics snapshot recording for historical tracking
- Hashtag-based category inference when photo metadata isn't available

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
│   ├── location_guide.py     # Shooting planner: sun times, custom locations, safety
│   ├── batch_import.py       # Folder scan + auto-categorize + bulk import
│   ├── backup_manager.py     # DB backup, rotation, CSV/JSON export
│   ├── vercel_deploy.py      # Vercel deployment artifact generation
│   ├── portfolio_gallery.py  # Pro gallery: masonry/grid/slider + lightbox
│   ├── print_store.py        # Print storefront with cart + checkout
│   ├── testimonials.py       # Customer reviews + rating widget
│   ├── about_page.py         # Photographer bio + brand story generator
│   ├── contact_form.py       # Contact/booking form + inquiry management
│   ├── seo_optimizer.py      # Meta tags, sitemap, JSON-LD, SEO scoring
│   ├── analytics.py          # Self-hosted page view + conversion tracking
│   ├── newsletter.py         # Email capture + announcement generation
│   ├── social_proof.py       # IG feed widget + rating badge + notifications
│   ├── photo_selector.py     # Best-of-shoot ranking + duplicate detection + set builder
│   ├── caption_studio.py     # 6-tone caption generation + A/B testing + hooks + CTAs
│   ├── hashtag_researcher.py # 4-tier pyramid optimization + trending + competition analysis
│   ├── edit_presets.py       # 8 one-click social presets + platform tuning + batch apply
│   ├── filter_studio.py      # Gradient/radial/split-tone/vignette/selective filters + stacking
│   ├── crop_advisor.py       # Platform crop recommendations + grid overlays + safe zones
│   ├── post_composer.py      # Multi-platform composer: carousels, alt text, drafts, validation
│   ├── engagement_predictor.py # Pre-post prediction + 6-factor scoring + accuracy tracking
│   ├── post_scheduler_pro.py # Queue management + auto-schedule week + rotation + conflicts
│   └── social_analytics.py   # Cross-platform comparison + trends + content gap analysis
├── main.py                   # Orchestrator — wires all 43 modules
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

### Shooting Planner

```bash
python -m maui_photo location --plan          # Today's shooting plan with sun times
python -m maui_photo location --list          # List your custom locations
python -m maui_photo location "My Spot"       # Look up a saved location
```

Add your own locations:
```bash
python -m maui_photo location --add "My Secret Beach" --time sunset --notes "Park at the end of the road"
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

### Deploy to Vercel

```bash
python -m maui_photo deploy
```

Generates vercel.json, static HTML pages (portfolio, store, about, contact), sitemap, and robots.txt — then deploys via Vercel CLI.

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
# Run all 761 tests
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

- **43 modules** across core, adapters, and business logic
- **761 tests** — all passing in mock mode
- **0 external API dependencies** for testing
- **16 CLI commands** for full workflow management
- **4 release versions** — v0.1.0 (core), v0.2.0 (improvements), v0.3.0 (website), v0.4.0 (social workflow)

---

## Changelog

### v0.4.0
- 10 social media workflow modules: photo selector, caption studio, hashtag researcher, edit presets, filter studio, crop advisor, post composer, engagement predictor, post scheduler pro, social analytics
- Complete select → edit → post → analyze workflow for engaging social media content
- 761 tests, 43 modules total
- Full cross-module wiring: predictor integrates with 6 modules, post composer with 3, analytics with 2

### v0.3.0
- 10 website improvement modules: Vercel deploy, portfolio gallery, print store, testimonials, about page, contact form, SEO optimizer, analytics, newsletter, social proof
- Location guide refactored: removed hardcoded locations, now a generic shooting planner with custom locations
- 606 tests, 33 modules total

### v0.2.0
- 10 improvement modules: image processor, live photo converter, photo advisor, security suite, upload pipeline, customer CRM, price optimizer, shooting planner, batch import, backup manager
- 460 tests, 23 modules total

### v0.1.0
- Core system: social media marketing, photo curation, website management, inventory & orders, attribution & learning, viral scheduler, owner dashboard
- 249 tests, 13 modules total

---

## License

MIT

---

## Author

**drwjkirkpatrick-web** — [github.com/drwjkirkpatrick-web](https://github.com/drwjkirkpatrick-web)