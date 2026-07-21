"""Professional photography portfolio gallery generator for the Maui Photographer Agent.

WHY A PROFESSIONAL PORTFOLIO MATTERS FOR SELLING PRINTS:
    A photographer's portfolio is their single most important sales asset. Studies
    in e-commerce visual merchandising consistently show three things:
      1. Buyers decide within ~3 seconds whether to stay on a page. A striking
         dark-themed hero gallery buys that attention.
      2. Print buyers are emotional purchasers — they buy the *feeling* of a
         place. Showing title + location + price on hover connects the image to
         a memory ("I stood at Kapalua Bay at sunset") and to a concrete action
         ("I can own this for $125"). Hiding the price until checkout loses sales.
      3. A lightbox lets the image fill the screen the way a print would fill a
         wall. Small thumbnails cannot convey print quality; full-screen viewing
         is the closest digital proxy and is essential for selling fine-art prints.

DESIGN GOALS:
    - Self-contained: one HTML string, no external JS/CSS frameworks, no CDN
      dependencies. This means the gallery can be served standalone (open the
      file in a browser) OR embedded inside an existing page template. A
      photographer should be able to email a single .html file to a gallery
      curator and have it just work — even offline.
    - Dark theme: photographers universally prefer dark backgrounds because
      bright UI chrome competes with the image and throws off perceived color
      and contrast. #0a0a0a background lets the photo be the hero.
    - Three layouts: "masonry" (Pinterest-style, respects each photo's natural
      aspect ratio — best for portfolios with mixed orientations), "grid"
      (uniform squares, best for a clean catalog look), "slider" (carousel,
      best for a landing-page hero).
    - Responsive: 1 column on mobile, 2 on tablet, 3-4 on desktop. Mobile is
      where most social-media-driven traffic lands, so it must not be an
      afterthought.
    - Lazy loading: `loading="lazy"` on every <img> so off-screen images don't
      burn bandwidth on a portfolio that may hold 50+ photos.
    - Vanilla JS + CSS only: no jQuery, no Bootstrap. The gallery must load
      instantly and never break because a CDN changed. The lightbox keyboard
      nav (←/→/ESC) is ~60 lines of JS.

MOCK MODE:
    When config.mock_mode is True, generate_gallery() returns a simplified HTML
    string using built-in mock photo data (gradient placeholders rendered via
    inline SVG data URIs). This lets the portfolio be demoed and tested without
    any real image files on disk — important for CI and for the photographer
    previewing the layout before uploading real shots.

NOTE: This module generates HTML/CSS/JS *strings*. It does not serve them.
      The website_manager or a static-site generator is responsible for
      actually publishing the HTML. Separation of concerns: this module knows
      about presentation; website_manager knows about persistence and publishing.
"""

from __future__ import annotations

import html
import logging
from datetime import date
from pathlib import Path
from typing import Optional

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, LicenseType

logger = logging.getLogger(__name__)


# ──────────────────────── Mock Photo Data ────────────────────────────────
# WHY: In mock mode we need realistic-shaped Photo objects so the generated
# HTML exercises every code path (category nav, price formatting, location
# display, lightbox caption). These are hand-curated to cover all categories.
_MOCK_PHOTOS: list[Photo] = [
    Photo(
        id="mock-001",
        title="Golden Hour at Kapalua",
        category=PhotoCategory.SUNSET,
        file_path="mock://sunset-kapalua",
        tags=["sunset", "kapalua", "golden hour"],
        price=125.00,
        license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2026, 6, 15),
        location="Kapalua Bay, Maui",
        status="active",
    ),
    Photo(
        id="mock-002",
        title="Humpback Breach",
        category=PhotoCategory.WILDLIFE,
        file_path="mock://whale-breach",
        tags=["whale", "humpback", "ocean"],
        price=250.00,
        license_type=LicenseType.EXCLUSIVE,
        date_taken=date(2026, 1, 20),
        location="Auau Channel, Maui",
        status="active",
    ),
    Photo(
        id="mock-003",
        title="Black Sand Serenity",
        category=PhotoCategory.BEACH,
        file_path="mock://wainapanapa",
        tags=["beach", "black sand", "wainapanapa"],
        price=95.00,
        license_type=LicenseType.DIGITAL_DOWNLOAD,
        date_taken=date(2026, 3, 10),
        location="Wai'anapanapa, Maui",
        status="active",
    ),
    Photo(
        id="mock-004",
        title="Haleakala Above the Clouds",
        category=PhotoCategory.LANDSCAPE,
        file_path="mock://haleakala",
        tags=["haleakala", "sunrise", "volcano"],
        price=175.00,
        license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2026, 5, 2),
        location="Haleakala Summit, Maui",
        status="active",
    ),
    Photo(
        id="mock-005",
        title="Reef Turtle Glide",
        category=PhotoCategory.OCEAN,
        file_path="mock://turtle-reef",
        tags=["turtle", "reef", "snorkel"],
        price=110.00,
        license_type=LicenseType.PRINT_ONLY,
        date_taken=date(2026, 4, 18),
        location="Molokini Crater, Maui",
        status="active",
    ),
    Photo(
        id="mock-006",
        title="Local Surfer Silhouette",
        category=PhotoCategory.PORTRAIT,
        file_path="mock://surfer-silhouette",
        tags=["surfer", "portrait", "silhouette"],
        price=85.00,
        license_type=LicenseType.DIGITAL_DOWNLOAD,
        date_taken=date(2026, 2, 28),
        location="Hookipa Beach, Maui",
        status="active",
    ),
]


# WHY: A small palette of named SVG gradients keyed by category, so mock-mode
# placeholders are visually distinct per category instead of all-identical gray
# boxes. This makes the demo gallery look intentional, not broken.
_MOCK_GRADIENTS: dict[str, str] = {
    "ocean":    "linear-gradient(135deg,#0077b6,#90e0ef)",
    "sunset":   "linear-gradient(135deg,#ff7b00,#ffd166)",
    "beach":    "linear-gradient(135deg,#f4e4bc,#e76f51)",
    "landscape":"linear-gradient(135deg,#264653,#2a9d8f)",
    "wildlife": "linear-gradient(135deg,#3a5a40,#dad7cd)",
    "portrait": "linear-gradient(135deg,#6a4c93,#c9ada7)",
    "other":    "linear-gradient(135deg,#343a40,#adb5bd)",
}


class PortfolioGallery:
    """Generates a self-contained, professional HTML photography portfolio gallery.

    The gallery is a single HTML document string containing:
      - Inline CSS (dark theme, responsive, three layout modes)
      - Inline vanilla JS (lightbox with keyboard nav, category filtering)
      - Photo cards with hover overlays (title, location, price, "View" button)
      - Category filter pills at the top
      - Optional "Best of Maui" featured section

    The output has ZERO external dependencies — no CDN, no frameworks. It can
    be saved to a .html file and opened directly, or embedded in a larger page.

    Usage:
        gallery = PortfolioGallery(config)
        html_str = gallery.generate_gallery(photos, title="Maui Sunsets")
        gallery.export_gallery_html(photos, "output/portfolio.html")
    """

    def __init__(self, config: Config):
        self.config = config
        # NOTE: We stash the business name for the page <title> and footer so
        # every generated gallery is branded consistently without the caller
        # having to pass it each time.
        self.business_name = config.business_name or "Maui Photo Co."

    # ──────────────────────────────────────────────────────────────────
    #  PUBLIC API
    # ──────────────────────────────────────────────────────────────────

    def generate_gallery(
        self,
        photos: list[Photo],
        title: str = "",
        layout: str = "masonry",
    ) -> str:
        """Generate a full, self-contained HTML portfolio gallery page.

        Args:
            photos: List of Photo objects to display.
            title: Optional gallery heading (e.g., "Maui Sunsets"). Falls back
                to the business name if empty.
            layout: One of "masonry", "grid", "slider".

        Returns:
            A complete HTML document string with inline CSS and JS. In mock
            mode, returns a simplified version using mock photo data.

        NOTE: In mock_mode we substitute built-in mock photos so the gallery
              renders something meaningful without real image files. The real
              photos passed in are ignored in mock mode — this is intentional,
              so tests and demos are deterministic regardless of the caller's
              (possibly empty) photo list.
        """
        # In mock mode, swap in curated mock photos so the demo always has
        # content. This is the single hook that makes the whole module testable
        # without filesystem image assets.
        if self.config.mock_mode:
            photos = list(_MOCK_PHOTOS)
            logger.info("[MOCK] Generating gallery with %d mock photos", len(photos))

        # Validate layout; fall back to masonry (the most flexible default).
        if layout not in ("masonry", "grid", "slider"):
            logger.warning("Unknown layout %r — defaulting to masonry", layout)
            layout = "masonry"

        gallery_title = title or f"{self.business_name} — Portfolio"

        css = self.generate_gallery_css(layout)
        js = self.generate_lightbox_js()
        nav_html = self.generate_category_nav(photos)
        featured_html = self.generate_featured_section(photos)
        cards_html = "\n".join(
            self.generate_photo_card(p) for p in photos
        )

        # WHY data-layout attribute on the container: the CSS and JS both branch
        # on layout, and a single data attribute is cleaner than a pile of
        # conditional class names. The slider JS reads this to init the carousel.
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(gallery_title)}</title>
<style>
{css}
</style>
</head>
<body>
<div class="pg-wrapper">
  <header class="pg-header">
    <h1 class="pg-title">{html.escape(gallery_title)}</h1>
    <p class="pg-subtitle">Fine-art photography from {html.escape(self.business_name)}</p>
  </header>

  {featured_html}

  <nav class="pg-filters" aria-label="Category filters">
    {nav_html}
  </nav>

  <main class="pg-gallery" data-layout="{layout}">
{cards_html}
  </main>

  <footer class="pg-footer">
    <p>&copy; {self.business_name}. All images are protected by copyright.
       Prints available for purchase.</p>
  </footer>
</div>

<!-- Lightbox overlay — hidden until a photo card is clicked -->
<div class="pg-lightbox" id="pg-lightbox" aria-hidden="true" role="dialog">
  <button class="pg-lb-close" id="pg-lb-close" aria-label="Close">&times;</button>
  <button class="pg-lb-prev" id="pg-lb-prev" aria-label="Previous">&#10094;</button>
  <img class="pg-lb-img" id="pg-lb-img" src="" alt="">
  <div class="pg-lb-caption" id="pg-lb-caption"></div>
  <button class="pg-lb-next" id="pg-lb-next" aria-label="Next">&#10095;</button>
</div>

<script>
{js}
</script>
</body>
</html>"""

    def generate_lightbox_js(self) -> str:
        """Return the vanilla JS for the lightbox viewer.

        Features:
          - Click any photo card → open full-screen lightbox
          - Prev/Next buttons + arrow-key navigation
          - ESC closes the lightbox
          - Caption shows title, location, price
          - Clicking the dark backdrop closes

        WHY vanilla JS: no external framework means the gallery is fully
        self-contained and will never break due to a CDN outage or version
        bump. The entire lightbox is ~60 lines.
        """
        return """// ─── Portfolio Gallery Lightbox (vanilla JS, no dependencies) ───
(function() {
  "use strict";
  var lb = document.getElementById("pg-lightbox");
  if (!lb) return;  // gallery not present on this page

  var lbImg     = document.getElementById("pg-lb-img");
  var lbCaption = document.getElementById("pg-lb-caption");
  var btnClose  = document.getElementById("pg-lb-close");
  var btnPrev   = document.getElementById("pg-lb-prev");
  var btnNext   = document.getElementById("pg-lb-next");

  // Collect all visible (non-filtered-out) photo cards in DOM order.
  // WHY querySelectorAll on .pg-card:not(.pg-hidden): the category filter
  // toggles a .pg-hidden class, and lightbox nav must only walk currently
  // visible photos — otherwise pressing Next jumps to a filtered-out image.
  function visibleCards() {
    return Array.prototype.slice.call(
      document.querySelectorAll(".pg-card:not(.pg-hidden)")
    );
  }
  var current = -1;

  function open(index) {
    var cards = visibleCards();
    if (index < 0 || index >= cards.length) return;
    current = index;
    var card = cards[index];
    var img = card.querySelector("img");
    lbImg.src = img.getAttribute("data-full") || img.src;
    lbImg.alt = img.alt;
    // SECURITY NOTE: lbCaption.innerHTML is set from the card's .pg-overlay,
    // which is generated server-side by Python from Photo fields (title,
    // location, price) that the photographer controls — NOT from end-user
    // input. The values are already html.escape()'d in generate_photo_card().
    // Using innerHTML (not textContent) preserves the caption's markup
    // (title/location/price spans) for the lightbox styling. No untrusted
    // data flows here; if this ever rendered visitor-submitted captions, we
    // would switch to textContent or sanitize with DOMPurify.
    lbCaption.innerHTML = card.querySelector(".pg-overlay").innerHTML;
    lb.classList.add("pg-lb-open");
    lb.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";  // lock background scroll
  }

  function close() {
    lb.classList.remove("pg-lb-open");
    lb.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    current = -1;
  }

  function step(delta) {
    var cards = visibleCards();
    if (!cards.length) return;
    current = (current + delta + cards.length) % cards.length;  // wrap around
    open(current);
  }

  // Open lightbox when any card image is clicked.
  document.addEventListener("click", function(e) {
    var card = e.target.closest(".pg-card");
    if (!card) return;
    var cards = visibleCards();
    open(cards.indexOf(card));
  });

  btnClose.addEventListener("click", close);
  btnPrev.addEventListener("click", function() { step(-1); });
  btnNext.addEventListener("click", function() { step( 1); });

  // Click on the dark backdrop (not the image/caption) closes.
  lb.addEventListener("click", function(e) {
    if (e.target === lb) close();
  });

  // Keyboard: ESC close, arrows navigate.
  document.addEventListener("keydown", function(e) {
    if (!lb.classList.contains("pg-lb-open")) return;
    if (e.key === "Escape")      close();
    else if (e.key === "ArrowLeft")  step(-1);
    else if (e.key === "ArrowRight") step( 1);
  });

  // ─── Category filter pills ───
  // WHY delegated listener on the nav: works even if pills are re-rendered,
  // and avoids attaching N handlers. Toggling .pg-hidden lets the lightbox's
  // visibleCards() re-query automatically.
  var filterNav = document.querySelector(".pg-filters");
  if (filterNav) {
    filterNav.addEventListener("click", function(e) {
      var btn = e.target.closest(".pg-filter-btn");
      if (!btn) return;
      var cat = btn.getAttribute("data-category");

      // Update active pill styling.
      var pills = filterNav.querySelectorAll(".pg-filter-btn");
      for (var i = 0; i < pills.length; i++) {
        pills[i].classList.remove("pg-active");
      }
      btn.classList.add("pg-active");

      // Show/hide cards.
      var cards = document.querySelectorAll(".pg-card");
      for (var j = 0; j < cards.length; j++) {
        var cardCat = cards[j].getAttribute("data-category");
        if (cat === "all" || cardCat === cat) {
          cards[j].classList.remove("pg-hidden");
        } else {
          cards[j].classList.add("pg-hidden");
        }
      }
    });
  }
})();"""

    def generate_gallery_css(self, layout: str = "masonry") -> str:
        """Return the CSS for the gallery.

        Includes: dark theme, responsive breakpoints (1/2/3-4 columns),
        hover overlay transitions, lightbox styling, and layout-specific
        rules for masonry / grid / slider.

        WHY CSS columns for masonry: `column-count` is the simplest
        pure-CSS masonry technique — no JS measurement needed, and it
        reflows automatically on resize. The trade-off is left-to-right
        then top-to-bottom ordering (rather than strict row order), which
        is visually fine for a portfolio and is what Pinterest originally
        used before their JS implementation.
        """
        # NOTE: All layout-specific selectors are scoped under [data-layout=...]
        # so a single CSS blob can support all three layouts without the caller
        # needing to know which rules apply. The base .pg-* rules are shared.
        return f"""/* ─── Portfolio Gallery base (dark theme) ─── */
* {{ box-sizing: border-box; }}
.pg-wrapper {{
  max-width: 1400px;
  margin: 0 auto;
  padding: 24px 16px 64px;
  background: #0a0a0a;
  color: #e8e8e8;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  min-height: 100vh;
}}
.pg-header {{ text-align: center; padding: 40px 0 24px; }}
.pg-title {{ font-size: 2.4rem; font-weight: 300; letter-spacing: 1px; margin: 0; color: #fff; }}
.pg-subtitle {{ color: #888; margin: 8px 0 0; font-size: 0.95rem; }}

/* ─── Featured "Best of Maui" strip ─── */
.pg-featured {{
  display: flex; flex-wrap: wrap; gap: 8px;
  margin: 0 0 32px; padding: 16px;
  background: #111; border-radius: 8px;
  border: 1px solid #222;
}}
.pg-featured-title {{
  width: 100%; text-align: center; color: #ccc;
  font-size: 1.1rem; letter-spacing: 2px; text-transform: uppercase;
  margin: 0 0 12px;
}}
.pg-featured .pg-tile {{
  flex: 1 1 120px; height: 120px; border-radius: 6px; overflow: hidden;
  background-size: cover; background-position: center;
  transition: transform .3s ease, opacity .3s ease; opacity: .85;
}}
.pg-featured .pg-tile:hover {{ transform: scale(1.04); opacity: 1; }}

/* ─── Category filter pills ─── */
.pg-filters {{ text-align: center; margin-bottom: 28px; }}
.pg-filter-btn {{
  background: #1a1a1a; color: #aaa; border: 1px solid #333;
  padding: 8px 18px; margin: 4px; border-radius: 999px;
  font-size: 0.85rem; cursor: pointer; transition: all .25s ease;
}}
.pg-filter-btn:hover {{ border-color: #555; color: #fff; }}
.pg-filter-btn.pg-active {{ background: #e8e8e8; color: #0a0a0a; border-color: #e8e8e8; }}

/* ─── Photo cards (shared) ─── */
.pg-card {{
  position: relative; overflow: hidden; border-radius: 6px;
  background: #111; cursor: pointer; break-inside: avoid;
  margin-bottom: 16px; transition: transform .3s ease;
}}
.pg-card:hover {{ transform: translateY(-3px); }}
.pg-card img {{ display: block; width: 100%; height: auto; }}
.pg-card.pg-hidden {{ display: none; }}

/* Hover overlay: title + location + price + View button */
.pg-overlay {{
  position: absolute; inset: 0;
  background: linear-gradient(to top, rgba(0,0,0,0.85) 0%, rgba(0,0,0,0.25) 60%, transparent 100%);
  display: flex; flex-direction: column; justify-content: flex-end;
  padding: 16px; opacity: 0; transition: opacity .3s ease;
}}
.pg-card:hover .pg-overlay {{ opacity: 1; }}
.pg-overlay .pg-o-title   {{ color: #fff; font-size: 1.05rem; font-weight: 600; margin: 0; }}
.pg-overlay .pg-o-loc     {{ color: #ccc; font-size: 0.82rem; margin: 2px 0 6px; }}
.pg-overlay .pg-o-price   {{ color: #ffd166; font-size: 0.95rem; font-weight: 700; }}
.pg-overlay .pg-o-view {{
  align-self: flex-start; margin-top: 8px;
  background: rgba(255,255,255,0.15); color: #fff;
  border: 1px solid rgba(255,255,255,0.4);
  padding: 5px 14px; border-radius: 4px; font-size: 0.8rem;
}}

/* ─── Layout: masonry (CSS columns) ─── */
.pg-gallery[data-layout="masonry"] {{
  column-count: 4; column-gap: 16px;
}}
.pg-gallery[data-layout="masonry"] .pg-card {{ width: 100%; }}

/* ─── Layout: grid (uniform) ─── */
.pg-gallery[data-layout="grid"] {{
  display: grid; gap: 16px;
  grid-template-columns: repeat(4, 1fr);
}}
.pg-gallery[data-layout="grid"] .pg-card img {{ height: 240px; object-fit: cover; }}

/* ─── Layout: slider (carousel) ─── */
.pg-gallery[data-layout="slider"] {{
  display: flex; gap: 16px; overflow-x: auto; scroll-snap-type: x mandatory;
  padding-bottom: 12px;
}}
.pg-gallery[data-layout="slider"] .pg-card {{
  flex: 0 0 80%; scroll-snap-align: center;
}}
.pg-gallery[data-layout="slider"] .pg-card img {{ height: 420px; object-fit: cover; }}

/* ─── Responsive breakpoints ─── */
@media (max-width: 1024px) {{
  .pg-gallery[data-layout="masonry"] {{ column-count: 3; }}
  .pg-gallery[data-layout="grid"]    {{ grid-template-columns: repeat(3, 1fr); }}
}}
@media (max-width: 768px) {{
  .pg-gallery[data-layout="masonry"] {{ column-count: 2; }}
  .pg-gallery[data-layout="grid"]    {{ grid-template-columns: repeat(2, 1fr); }}
  .pg-title {{ font-size: 1.8rem; }}
}}
@media (max-width: 480px) {{
  .pg-gallery[data-layout="masonry"] {{ column-count: 1; }}
  .pg-gallery[data-layout="grid"]    {{ grid-template-columns: 1fr; }}
  .pg-gallery[data-layout="slider"] .pg-card {{ flex-basis: 90%; }}
}}

/* ─── Lightbox ─── */
.pg-lightbox {{
  display: none; position: fixed; inset: 0; z-index: 9999;
  background: rgba(0,0,0,0.95); justify-content: center; align-items: center;
  flex-direction: column;
}}
.pg-lightbox.pg-lb-open {{ display: flex; }}
.pg-lb-img {{ max-width: 90vw; max-height: 80vh; object-fit: contain; border-radius: 4px; }}
.pg-lb-caption {{ color: #ddd; text-align: center; margin-top: 14px; max-width: 80vw; }}
.pg-lb-caption .pg-o-title  {{ font-size: 1.2rem; font-weight: 600; display: block; }}
.pg-lb-caption .pg-o-loc    {{ font-size: 0.9rem; color: #aaa; display: block; }}
.pg-lb-caption .pg-o-price  {{ color: #ffd166; font-weight: 700; display: block; margin-top: 4px; }}
.pg-lb-close, .pg-lb-prev, .pg-lb-next {{
  position: absolute; top: 50%; transform: translateY(-50%);
  background: transparent; color: #fff; border: none;
  font-size: 2rem; cursor: pointer; padding: 12px; opacity: .7;
  transition: opacity .2s;
}}
.pg-lb-close:hover, .pg-lb-prev:hover, .pg-lb-next:hover {{ opacity: 1; }}
.pg-lb-close {{ top: 20px; right: 24px; transform: none; font-size: 2.4rem; }}
.pg-lb-prev  {{ left: 16px; }}
.pg-lb-next  {{ right: 16px; }}

/* ─── Footer ─── */
.pg-footer {{ text-align: center; color: #666; font-size: 0.8rem; margin-top: 48px; padding-top: 24px; border-top: 1px solid #1a1a1a; }}"""

    def filter_photos(
        self,
        photos: list[Photo],
        category: Optional[PhotoCategory] = None,
        min_price: float = 0,
        max_price: float = float("inf"),
        sort_by: str = "date",
    ) -> list[Photo]:
        """Filter and sort a list of photos.

        Args:
            category: If given, keep only photos in this category.
            min_price: Inclusive lower price bound.
            max_price: Inclusive upper price bound.
            sort_by: "date" (newest first), "price" (low→high), "title"
                (alphabetical), "category" (enum order).

        Returns:
            A new filtered + sorted list. The input list is not mutated.

        WHY a pure function returning a new list: callers may want the
        filtered set for the gallery AND the original full set for something
        else (e.g., counts). Mutating in place would be surprising.
        """
        result = list(photos)

        # Category filter — compare enum values directly (handles both enum
        # and string comparisons robustly via .value).
        if category is not None:
            cat_val = category.value if isinstance(category, PhotoCategory) else str(category)
            result = [p for p in result if p.category.value == cat_val]

        # Price range filter — inclusive on both ends so a $0 digital download
        # and an exactly-$125 print both survive a 0–125 query.
        result = [p for p in result if min_price <= p.price <= max_price]

        # Sort. NOTE: date sorts newest-first (photographers want recent work
        # on top); price sorts low→high (default browsing); title is a stable
        # alphabetical sort; category uses enum definition order.
        if sort_by == "date":
            # Use date_taken if present, else fall back to created_at, else
            # treat missing dates as epoch so they sort to the bottom.
            result.sort(
                key=lambda p: p.date_taken or p.created_at or date.min,
                reverse=True,
            )
        elif sort_by == "price":
            result.sort(key=lambda p: p.price)
        elif sort_by == "title":
            # casefold for case-insensitive alphabetical ordering
            result.sort(key=lambda p: p.title.casefold())
        elif sort_by == "category":
            result.sort(key=lambda p: (p.category.value, p.title.casefold()))
        else:
            logger.warning("Unknown sort_by %r — leaving unsorted", sort_by)

        return result

    def generate_category_nav(self, photos: list[Photo]) -> str:
        """Return HTML for category filter navigation buttons (pills).

        Generates an "All" pill plus one pill per distinct category present in
        the photo list, in PhotoCategory enum order. Categories with zero
        photos are omitted to avoid dead filters.

        WHY omit empty categories: a filter button that filters to nothing is
        worse than no button — it frustrates the user. We only show what's
        actually available.
        """
        # Collect the set of categories actually present, preserving enum order.
        present = {p.category for p in photos}
        # Build ordered list: only categories that appear, in enum definition order.
        ordered = [c for c in PhotoCategory if c in present]

        pills = [self._filter_pill("All", "all", active=True)]
        for cat in ordered:
            label = cat.value.capitalize()
            pills.append(self._filter_pill(label, cat.value, active=False))

        return "\n    ".join(pills)

    def generate_photo_card(self, photo: Photo) -> str:
        """Return HTML for a single photo card in the gallery.

        The card contains:
          - An <img> with loading="lazy", the photo's file_path as src (or a
            mock gradient data-URI in mock mode), and data-full for the
            lightbox full-size source.
          - A hover overlay with title, location, price, and a "View" button.
          - data-category attribute for JS filtering.

        WHY data-full separate from src: in a real deployment src would be a
        thumbnail and data-full the full-resolution print-preview image, so
        the gallery loads fast but the lightbox shows print-quality detail.
        In mock mode both point at the same gradient.
        """
        img_src = self._photo_img_src(photo)
        title = html.escape(photo.title or "Untitled")
        location = html.escape(photo.location or "Maui")
        price_str = self._format_price(photo.price)
        cat_val = photo.category.value

        return (
            f'    <div class="pg-card" data-category="{cat_val}">\n'
            f'      <img src="{img_src}" data-full="{img_src}" '
            f'alt="{title}" loading="lazy">\n'
            f'      <div class="pg-overlay">\n'
            f'        <p class="pg-o-title">{title}</p>\n'
            f'        <p class="pg-o-loc">{location}</p>\n'
            f'        <p class="pg-o-price">{price_str}</p>\n'
            f'        <span class="pg-o-view">View</span>\n'
            f'      </div>\n'
            f'    </div>'
        )

    def generate_featured_section(self, photos: list[Photo], count: int = 6) -> str:
        """Return HTML for a featured "Best of Maui" strip at the top.

        Picks up to `count` photos (first N after sorting by price descending,
        so the most valuable/hero shots are featured) and renders them as a
        compact horizontal strip of background-image tiles above the main gallery.

        WHY price-descending for featured selection: the highest-priced photos
        are the photographer's hero/exclusive shots — exactly what should lead
        the portfolio. This is a simple, defensible heuristic without needing
        a separate "featured" flag on Photo.
        """
        if not photos:
            return ""  # no photos → no featured section (keeps page clean)

        # Select top-N by price (descending). copy so we don't mutate input.
        featured = sorted(photos, key=lambda p: p.price, reverse=True)[:count]

        tiles = []
        for p in featured:
            src = self._photo_img_src(p)
            # background-image style — tiles use CSS background, not <img>, so
            # the strip looks uniform regardless of aspect ratio.
            tiles.append(
                f'      <div class="pg-tile" style="background-image:url(\'{src}\')" '
                f'title="{html.escape(p.title)}"></div>'
            )

        tiles_html = "\n".join(tiles)
        return f"""<section class="pg-featured" aria-label="Best of Maui">
    <h2 class="pg-featured-title">Best of Maui</h2>
{tiles_html}
  </section>"""

    def export_gallery_html(
        self,
        photos: list[Photo],
        output_path: str,
        title: str = "",
    ) -> str:
        """Write the full gallery HTML to a file and return the path.

        Creates parent directories if needed. In mock mode the photos argument
        is ignored (mock photos are used), matching generate_gallery().

        Returns:
            The output path as a string (same as input for convenience).
        """
        html_str = self.generate_gallery(photos, title=title)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_str, encoding="utf-8")
        logger.info("Gallery HTML exported to %s (%d bytes)", out, len(html_str))
        return str(out)

    # ──────────────────────────────────────────────────────────────────
    #  PRIVATE HELPERS
    # ──────────────────────────────────────────────────────────────────

    def _filter_pill(self, label: str, category: str, active: bool) -> str:
        """Build a single category filter pill <button>."""
        cls = "pg-filter-btn pg-active" if active else "pg-filter-btn"
        return (
            f'<button class="{cls}" data-category="{category}">{html.escape(label)}</button>'
        )

    def _format_price(self, price: float) -> str:
        """Format a price for display. $0 → 'Inquire', else '$XXX'.

        WHY "Inquire" for $0: a $0 price usually means the photo is not yet
        priced or is a commission-only piece. Showing "$0" looks like a bug
        or a freebie; "Inquire" reads as intentional and premium.
        """
        if price <= 0:
            return "Inquire"
        return f"${price:,.0f}"

    def _photo_img_src(self, photo: Photo) -> str:
        """Resolve the <img> src for a photo.

        In mock mode, return an inline SVG data-URI with a category-specific
        gradient so the gallery renders colored placeholders without any real
        image files. Otherwise return the photo's file_path.

        WHY SVG data-URI instead of a broken/empty src: a broken image icon
        makes the demo look broken. A gradient tile looks intentional and
        even attractive, and costs ~200 bytes per image — no network request.
        """
        if self.config.mock_mode or not photo.file_path or photo.file_path.startswith("mock://"):
            gradient = _MOCK_GRADIENTS.get(photo.category.value, _MOCK_GRADIENTS["other"])
            label = html.escape((photo.title or photo.category.value)[:24])
            # Minimal SVG: a filled rect with the category gradient + a label.
            svg = (
                f'<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300">'
                f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
                f'<stop offset="0" stop-color="{self._grad_stop(gradient, 0)}"/>'
                f'<stop offset="1" stop-color="{self._grad_stop(gradient, 1)}"/>'
                f'</linearGradient></defs>'
                f'<rect width="400" height="300" fill="url(#g)"/>'
                f'<text x="200" y="160" font-family="sans-serif" font-size="18" '
                f'fill="rgba(255,255,255,0.85)" text-anchor="middle">{label}</text>'
                f'</svg>'
            )
            # URL-encode the SVG for safe embedding in an <img src> / CSS url().
            import urllib.parse
            return "data:image/svg+xml," + urllib.parse.quote(svg)

        return html.escape(photo.file_path, quote=True)

    @staticmethod
    def _grad_stop(gradient_str: str, idx: int) -> str:
        """Extract one hex color stop from a 'linear-gradient(...,#a,#b)' string.

        WHY: the _MOCK_GRADIENTS map stores CSS gradient strings for readability,
        but the SVG <stop> needs individual hex colors. This tiny parser splits
        the gradient into its two color stops without pulling in a regex.
        """
        # Strip "linear-gradient(135deg," prefix and trailing ")".
        inner = gradient_str.split(",", 1)[1].rstrip(")")
        colors = [c.strip() for c in inner.split(",")]
        return colors[idx] if idx < len(colors) else "#333333"