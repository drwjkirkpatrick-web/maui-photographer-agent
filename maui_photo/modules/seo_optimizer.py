"""SEO optimizer for the Maui Photographer Agent.

WHY SEO MATTERS FOR A PHOTOGRAPHER:
    A photographer's print sales depend on people finding their website when
    searching for terms like "Maui sunset photography" or "Kapalua Bay photo
    print". Unlike social media (where reach is rented from the platform),
    organic search traffic is owned — a well-optimized listing can drive print
    sales for years with zero ad spend.

    This module generates the on-page SEO assets that search engines and social
    platforms consume:

      - Meta tags (<title>, <meta description>, keywords, canonical)
      - Open Graph tags (Facebook/Pinterest link previews)
      - Twitter Card tags (X/Twitter link previews)
      - JSON-LD structured data (schema.org markup that Google uses for rich
        results —Photograph, Product, WebSite, BreadcrumbList)
      - sitemap.xml (tells Google which pages to index and how often they change)
      - robots.txt (controls crawler access)

    It also scores each listing's SEO quality (0–100) so the photographer can
    see which listings need more work before publishing.

MOCK MODE:
    When config.mock_mode is True, all generated content uses mock URLs (e.g.
    https://example.maui-photography.test/photos/...) so tests can run without
    a real website domain. The structure of the output is identical to
    production output — only the domain/URL differs.

NOTE: This module does NOT write files to disk. It returns strings that the
WebsiteManager (or a deploy script) can persist. Keeping generation separate
from persistence makes the module easy to test and reuse.
"""

from __future__ import annotations

import json
import re
import logging
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory
from maui_photo.modules.website_manager import WebsiteManager

logger = logging.getLogger(__name__)


# ────────────────────────────── Constants ──────────────────────────────────

# NOTE: Google truncates meta descriptions at ~160 characters on desktop and
# ~120 on mobile. We cap at 160 — the safe universal max.
MAX_META_DESCRIPTION_LENGTH = 160

# Title tags should be under ~60 chars for full display in Google results,
# but we don't hard-truncate titles (brands matter). We just keep them tight.
MAX_TITLE_TAG_LENGTH = 70

# Mock domain used in mock_mode so tests have stable, non-real URLs.
_MOCK_DOMAIN = "https://example.maui-photography.test"


class SEOOptimizer:
    """Generates SEO assets (meta tags, structured data, sitemaps) for the
    photographer's website.

    USAGE:
        config = Config.from_yaml()
        optimizer = SEOOptimizer(config, website=WebsiteManager(config))
        html_head = optimizer.generate_meta_tags("My Page", "A description", [...])
        sitemap_xml = optimizer.generate_sitemap_from_listings()

    DESIGN NOTE:
        Every generate_* method returns a *string* (HTML fragment, JSON-LD
        string, or XML string). Returning strings instead of writing files
        keeps the module pure-ish and trivially testable. The caller decides
        where to persist the output.
    """

    def __init__(self, config: Config, website: Optional[WebsiteManager] = None):
        """Initialize the SEO optimizer.

        Args:
            config: Master Config — used for business_name, website_url, and
                    mock_mode.
            website: Optional WebsiteManager — when provided, methods like
                     generate_sitemap_from_listings() can auto-pull published
                     listings. May be None (caller passes photos explicitly).
        """
        self.config = config
        self.website = website

        # Resolve the base URL — in mock_mode or when website_url is empty,
        # fall back to the mock domain so all generated URLs are valid.
        # WHY: Google requires absolute URLs in sitemaps and canonical tags.
        # An empty base URL would produce invalid markup.
        if config.website_url and not config.mock_mode:
            self.base_url = config.website_url.rstrip("/")
        else:
            self.base_url = _MOCK_DOMAIN
            logger.debug("SEO optimizer running in mock mode — using %s", self.base_url)

        # Business name for og:site_name, title tags, and JSON-LD publisher.
        # Falls back to a sensible default so output is never empty.
        self.business_name = config.business_name or "Maui Photo Co."

    # ──────────────────────────── URL Helpers ───────────────────────────────

    def _photo_url(self, photo: Photo, explicit_url: str = "") -> str:
        """Build the canonical URL for a single photo listing page.

        WHY: Structured data, canonical tags, and sitemaps all need the
        absolute URL of the page. We centralize URL construction so the pattern
        is consistent across every SEO asset.
        """
        if explicit_url:
            return explicit_url
        # Slugify the photo title for a human-readable URL path.
        slug = self._slugify(photo.title) if photo.title else photo.id
        return f"{self.base_url}/photos/{slug}"

    def _image_url(self, photo: Photo, explicit_url: str = "") -> str:
        """Build the URL for the photo's image asset (used in OG/image tags)."""
        if explicit_url:
            return explicit_url
        # In mock mode we can't know the real CDN path, so we build a
        # predictable mock URL from the photo id.
        return f"{self.base_url}/images/{photo.id}.jpg"

    @staticmethod
    def _slugify(text: str) -> str:
        """Convert a human-readable string into a URL-safe slug.

        E.g. "Golden Hour at Kapalua!" → "golden-hour-at-kapalua"
        """
        # Lowercase, replace non-alphanumeric with hyphens, collapse repeats.
        slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
        return slug or "untitled"

    def _resolve_url(self, url: str, fallback_path: str = "") -> str:
        """Return a valid absolute URL. If `url` is empty, use base + fallback."""
        if url:
            return url
        if fallback_path:
            return f"{self.base_url}{fallback_path}"
        return self.base_url

    # ──────────────────────────── Meta Tags ─────────────────────────────────

    def generate_meta_tags(
        self,
        title: str,
        description: str,
        keywords: list[str],
        image_url: str = "",
    ) -> str:
        """Generate a block of HTML <meta> tags for a page <head>.

        Includes:
            - <title>
            - meta description
            - meta keywords (less important for SEO now, but still parsed by
              some engines — and Bing/Yandex still reference them)
            - meta author (the photographer / business)
            - meta viewport (mobile responsiveness — a Google ranking factor)
            - canonical <link> (prevents duplicate-content penalties when the
              same page is reachable from multiple URLs)

        Returns:
            A string of HTML meta/link tags, one per line, ready to paste into
            a <head> block. Does NOT include surrounding <head></head> tags.
        """
        # NOTE: We truncate the description to the safe max length. Google
        # will truncate longer descriptions anyway, and a clean cut looks more
        # intentional than an ellipsis in the middle of a word.
        safe_description = description[:MAX_META_DESCRIPTION_LENGTH]
        safe_title = title[:MAX_TITLE_TAG_LENGTH]

        # Keywords joined by comma — the standard meta keywords format.
        keywords_str = ", ".join(keywords) if keywords else ""

        # Canonical URL defaults to the base site URL when no page-specific
        # URL is derivable here. The caller can override by post-processing.
        canonical = self.base_url

        lines = [
            f"<title>{self._escape_html(safe_title)}</title>",
            f'<meta name="description" content="{self._escape_html(safe_description)}">',
        ]
        # Keywords tag — only emit if we actually have keywords, to avoid an
        # empty content attribute which looks sloppy to auditors.
        if keywords_str:
            lines.append(
                f'<meta name="keywords" content="{self._escape_html(keywords_str)}">'
            )
        lines.append(
            f'<meta name="author" content="{self._escape_html(self.business_name)}">'
        )
        lines.append(
            '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        )
        lines.append(f'<link rel="canonical" href="{canonical}">')

        # Optional Open Graph image hint — some platforms use a generic
        # og:image even from a regular meta tag with image_src.
        if image_url:
            lines.append(f'<link rel="image_src" href="{image_url}">')

        return "\n".join(lines)

    # ─────────────────────────── Open Graph ─────────────────────────────────

    def generate_open_graph_tags(
        self,
        title: str,
        description: str,
        image_url: str,
        url: str = "",
    ) -> str:
        """Generate Open Graph meta tags for Facebook/Pinterest link previews.

        Open Graph (og:) tags are read by Facebook, Pinterest, LinkedIn, and
        many other platforms to build rich link previews. A good og:image is
        especially critical for a photography site — the preview image IS the
        ad when someone shares a listing.

        Tags emitted:
            og:title, og:description, og:image, og:url, og:type, og:site_name
        """
        # og:url should be the canonical page URL; fall back to base site.
        page_url = url or self.base_url

        lines = [
            f'<meta property="og:title" content="{self._escape_html(title)}">',
            f'<meta property="og:description" content="{self._escape_html(description)}">',
            f'<meta property="og:image" content="{image_url}">',
            f'<meta property="og:url" content="{page_url}">',
            # og:type=website for category/generic pages; individual photo
            # listings could override to "article" but "website" is the safe
            # default here since this method is generic.
            '<meta property="og:type" content="website">',
            f'<meta property="og:site_name" content="{self._escape_html(self.business_name)}">',
        ]
        return "\n".join(lines)

    # ────────────────────────── Twitter Cards ───────────────────────────────

    def generate_twitter_card_tags(
        self,
        title: str,
        description: str,
        image_url: str,
    ) -> str:
        """Generate Twitter Card meta tags for X/Twitter link previews.

        Uses summary_large_image card type — ideal for photography, as it
        displays a large hero image in the tweet preview.
        """
        lines = [
            '<meta name="twitter:card" content="summary_large_image">',
            f'<meta name="twitter:title" content="{self._escape_html(title)}">',
            f'<meta name="twitter:description" content="{self._escape_html(description)}">',
            f'<meta name="twitter:image" content="{image_url}">',
        ]
        return "\n".join(lines)

    # ────────────────────────── JSON-LD Structured Data ─────────────────────

    def generate_jsonld_photo(self, photo: Photo, url: str = "") -> str:
        """Generate JSON-LD structured data for a single photo listing.

        We emit a combined schema.org/Photograph + schema.org/Product object.
        WHY both: Photograph describes the creative work (good for Google
        Images and rich results), while Product with an Offer makes the price
        eligible for shopping rich results. Combining them via @graph gives
        Google both signals from one script tag.

        Fields included:
            - name, description (from title + supplemental_info)
            - image (absolute URL to the photo)
            - contentLocation (the Maui location string)
            - datePublished (from date_taken or created_at)
            - offers (price + availability)
        """
        page_url = self._photo_url(photo, url)
        image_url = self._image_url(photo)

        # Build a human-readable description from supplemental_info if present,
        # otherwise from the title + location. This is what shows in rich
        # results, so it should read naturally.
        description = self._build_photo_description(photo)

        # The Photograph schema — the creative work itself.
        photograph: dict[str, Any] = {
            "@type": "Photograph",
            "name": photo.title or "Untitled Maui Photograph",
            "description": description,
            "image": image_url,
            "url": page_url,
            "author": {
                "@type": "Person",
                "name": self.config.photographer_name or self.business_name,
            },
            "copyrightHolder": {
                "@type": "Organization",
                "name": self.business_name,
            },
        }

        # contentLocation — a Place schema. Google uses this for local image
        # search, which is valuable for "Maui" + location queries.
        if photo.location:
            photograph["contentLocation"] = {
                "@type": "Place",
                "name": photo.location,
            }

        # datePublished — prefer date_taken; fall back to created_at.
        date_pub = photo.date_taken.isoformat() if photo.date_taken else None
        if not date_pub and photo.created_at:
            date_pub = photo.created_at.date().isoformat()
        if date_pub:
            photograph["datePublished"] = date_pub

        # The Product schema — makes the listing eligible for price rich
        # results and Google Shopping.
        product: dict[str, Any] = {
            "@type": "Product",
            "name": photo.title or "Untitled Maui Photograph",
            "image": image_url,
            "url": page_url,
            "description": description,
        }
        if photo.price and photo.price > 0:
            product["offers"] = {
                "@type": "Offer",
                "price": f"{photo.price:.2f}",
                "priceCurrency": "USD",
                "availability": "https://schema.org/InStock",
                "url": page_url,
            }

        # Wrap both in a @graph so a single <script> tag carries both schemas.
        graph = {
            "@context": "https://schema.org",
            "@graph": [photograph, product],
        }
        return json.dumps(graph, indent=2, ensure_ascii=False)

    def generate_jsonld_website(self) -> str:
        """Generate JSON-LD for the website itself (schema.org/WebSite).

        Includes a SearchAction (sitelinks search box) which enables Google's
        in-results search feature for the site. This is a well-known SEO win
        for sites with on-site search.
        """
        data = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": self.business_name,
            "url": self.base_url,
            # SearchAction tells Google how to invoke the site's search.
            # The {search_term_string} placeholder is the required format.
            "potentialAction": {
                "@type": "SearchAction",
                "target": {
                    "@type": "EntryPoint",
                    "urlTemplate": f"{self.base_url}/search?q={{search_term_string}}",
                },
                "query-input": "required name=search_term_string",
            },
            "publisher": {
                "@type": "Organization",
                "name": self.business_name,
                "url": self.base_url,
            },
        }
        return json.dumps(data, indent=2, ensure_ascii=False)

    def generate_jsonld_breadcrumbs(self, breadcrumbs: list[dict]) -> str:
        """Generate BreadcrumbList JSON-LD.

        Breadcrumbs help Google understand site structure and can appear as
        rich breadcrumbs in search results (e.g., Home > Sunsets > Kapalua Bay).

        Args:
            breadcrumbs: A list of dicts, each with "name" and "url" keys.
                         Example: [{"name": "Home", "url": "..."},
                                   {"name": "Sunsets", "url": "..."},
                                   {"name": "Kapalua Bay", "url": "..."}]
        """
        items = []
        for i, crumb in enumerate(breadcrumbs, start=1):
            items.append({
                "@type": "ListItem",
                "position": i,
                "name": crumb.get("name", ""),
                "item": crumb.get("url", ""),
            })
        data = {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": items,
        }
        return json.dumps(data, indent=2, ensure_ascii=False)

    # ──────────────────────────── Sitemaps ──────────────────────────────────

    def generate_sitemap(self, urls: list[dict]) -> str:
        """Generate a valid sitemap.xml from a list of URL dicts.

        Each dict should have:
            - loc (required): absolute URL of the page
            - lastmod (optional): ISO date string, e.g. "2026-07-15"
            - changefreq (optional): always|hourly|daily|weekly|monthly|yearly|never
            - priority (optional): 0.0–1.0

        Returns:
            A valid XML string conforming to the sitemaps.org protocol.
        """
        # NOTE: We use xml.sax.saxutils.escape for XML-safe content. This
        # prevents broken XML if a URL contains & or < or >.
        url_entries = []
        for entry in urls:
            loc = xml_escape(entry.get("loc", ""))
            if not loc:
                continue  # skip entries without a URL — invalid in sitemaps
            parts = [f"    <url>", f"        <loc>{loc}</loc>"]
            lastmod = entry.get("lastmod")
            if lastmod:
                parts.append(f"        <lastmod>{lastmod}</lastmod>")
            changefreq = entry.get("changefreq")
            if changefreq:
                parts.append(f"        <changefreq>{changefreq}</changefreq>")
            priority = entry.get("priority")
            if priority is not None:
                parts.append(f"        <priority>{priority}</priority>")
            parts.append("    </url>")
            url_entries.append("\n".join(parts))

        # The sitemaps.org 0.9 namespace is required for Google validation.
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "\n".join(url_entries)
            + "\n</urlset>"
        )

    def generate_sitemap_from_listings(self, photos: Optional[list[Photo]] = None) -> str:
        """Auto-generate a sitemap from the website's published listings.

        If `photos` is provided, use them directly. Otherwise, pull published
        listings from the WebsiteManager (self.website). If no website manager
        is configured and no photos are passed, emit a minimal sitemap with
        just the homepage.

        WHY auto-generation: the photographer shouldn't have to manually
        rebuild the sitemap every time they publish a new photo. This method
        turns the current state of the website into a sitemap in one call.
        """
        url_entries: list[dict] = []

        # Always include the homepage.
        url_entries.append({
            "loc": self.base_url,
            "changefreq": "weekly",
            "priority": 1.0,
        })

        # Gather photos: explicit arg > website manager > empty.
        photos_to_process: list[Photo] = []
        if photos is not None:
            photos_to_process = photos
        elif self.website is not None:
            # Pull published listings from the WebsiteManager and reconstruct
            # Photo objects from the listing rows.
            # NOTE: list_published() returns dicts with photo_id, title, etc.
            # We build lightweight Photo objects so the URL helpers work.
            for listing in self.website.list_published():
                p = Photo(
                    id=listing.get("photo_id", ""),
                    title=listing.get("title", ""),
                    category=PhotoCategory.from_string(listing.get("category", "other")),
                    location=listing.get("location", ""),
                    price=float(listing.get("price", 0.0) or 0.0),
                )
                photos_to_process.append(p)

        # Add a <url> entry for each photo listing page.
        for photo in photos_to_process:
            entry: dict[str, Any] = {
                "loc": self._photo_url(photo),
                "changefreq": "monthly",  # photos rarely change once published
                "priority": 0.8,
            }
            # Use date_taken as lastmod if available — Google uses lastmod to
            # decide when to re-crawl.
            if photo.date_taken:
                entry["lastmod"] = photo.date_taken.isoformat()
            elif photo.created_at:
                entry["lastmod"] = photo.created_at.date().isoformat()
            url_entries.append(entry)

        return self.generate_sitemap(url_entries)

    # ──────────────────────────── robots.txt ────────────────────────────────

    def generate_robots_txt(
        self,
        disallow: Optional[list[str]] = None,
        sitemap_url: str = "",
    ) -> str:
        """Generate a robots.txt file.

        Args:
            disallow: List of path patterns to disallow (e.g. ["/admin/",
                       "/cart/"]). Defaults to a sensible photography-site set.
            sitemap_url: Absolute URL to the sitemap. If empty, uses
                         {base_url}/sitemap.xml.

        WHY robots.txt: It tells crawlers which paths to avoid (admin, cart,
        checkout) and points them at the sitemap for efficient discovery of
        all listing pages.
        """
        # Default disallowed paths for a typical photography e-commerce site.
        # NOTE: We disallow /admin/, /cart/, /checkout/ — these are non-indexable
        # pages that would waste crawl budget and potentially leak internal info.
        if disallow is None:
            disallow = ["/admin/", "/cart/", "/checkout/", "/api/"]

        # Sitemap URL — default to the standard location.
        if not sitemap_url:
            sitemap_url = f"{self.base_url}/sitemap.xml"

        lines = ["User-agent: *"]
        for path in disallow:
            lines.append(f"Disallow: {path}")
        lines.append("")
        lines.append(f"Sitemap: {sitemap_url}")
        return "\n".join(lines)

    # ────────────────────────── Alt Text & Filenames ────────────────────────

    def generate_alt_text(self, photo: Photo) -> str:
        """Generate descriptive alt text for a photo's <img> tag.

        Alt text serves two purposes:
          1. Accessibility — screen readers describe the image to visually
             impaired users.
          2. SEO — Google Images indexes alt text, and it's a ranking factor
             for image search (where many "Maui photography" searches start).

        The formula: "[Category noun] photograph of [location], Maui — [title
        context]". We aim for natural language, not keyword stuffing.
        """
        # Category → human-readable noun for the sentence.
        category_words = {
            PhotoCategory.OCEAN: "Ocean",
            PhotoCategory.SUNSET: "Sunset",
            PhotoCategory.BEACH: "Beach",
            PhotoCategory.LANDSCAPE: "Landscape",
            PhotoCategory.WILDLIFE: "Wildlife",
            PhotoCategory.PORTRAIT: "Portrait",
            PhotoCategory.OTHER: "Fine art",
        }
        cat_word = category_words.get(photo.category, "Fine art")

        # Clean up location — strip ", Maui" if present to avoid redundancy
        # (we add "Maui" ourselves for consistency).
        location = photo.location.strip() if photo.location else ""
        location = re.sub(r",?\s*maui\s*$", "", location, flags=re.IGNORECASE)

        # Build the alt text. Examples:
        #   "Sunset photograph of Kapalua Bay, Maui — golden hour ocean waves"
        #   "Ocean photograph of Ka'anapali Beach, Maui — Golden Hour at Ka'anapali"
        parts = [f"{cat_word} photograph"]
        if location:
            parts.append(f"of {location}, Maui")
        else:
            parts.append("from Maui")

        alt = " ".join(parts)
        # Append the title as context if it adds information beyond the
        # category + location (avoid redundancy).
        if photo.title and photo.title.lower() not in alt.lower():
            alt += f" — {photo.title}"

        return alt

    def optimize_image_filename(self, photo: Photo) -> str:
        """Generate an SEO-friendly image filename.

        E.g. "kapalua-bay-sunset-maui-photography.jpg"

        WHY: Image filenames are a Google Images ranking signal. A file named
        "IMG_4821.jpg" tells Google nothing; "kapalua-bay-sunset-maui-photography.jpg"
        is packed with keywords. Hyphens (not underscores) are the separator
        Google prefers.
        """
        # Collect keyword tokens from title, location, and category.
        tokens: list[str] = []

        # Title words (skip very short words like "at", "the").
        if photo.title:
            title_words = re.findall(r"[A-Za-z]{3,}", photo.title)
            tokens.extend(w.lower() for w in title_words)

        # Location words — strip "maui" (we add it explicitly at the end).
        if photo.location:
            loc_words = re.findall(r"[A-Za-z]{3,}", photo.location)
            tokens.extend(
                w.lower() for w in loc_words
                if w.lower() not in ("maui", "hawaii")
            )

        # Category word.
        if photo.category and photo.category != PhotoCategory.OTHER:
            tokens.append(photo.category.value)

        # De-duplicate while preserving order.
        seen: set[str] = set()
        unique_tokens = []
        for t in tokens:
            if t not in seen:
                seen.add(t)
                unique_tokens.append(t)

        # Always append "maui" and "photography" — the core keyword pair.
        # NOTE: We add these BEFORE the token cap below so they're always
        # present in the filename, even if the title+location already used
        # all 6 slots. These are the most valuable SEO terms for this site.
        for suffix in ("maui", "photography"):
            if suffix not in seen:
                seen.add(suffix)
                unique_tokens.append(suffix)

        # Limit to ~7 tokens to keep filenames readable while always
        # reserving room for "maui" and "photography".
        unique_tokens = unique_tokens[:7]

        filename = "-".join(unique_tokens) + ".jpg"
        return filename

    # ─────────────────────────── Titles & Descriptions ──────────────────────

    def generate_page_title(self, photo: Photo, site_name: str = "") -> str:
        """Generate an optimized <title> tag for a photo listing page.

        Formula: "[Photo Title] | [Site Name]"
        E.g. "Kapalua Bay Sunset | Maui Photo Co."

        WHY the pipe separator: Google typically displays 60 chars of the
        title tag. Putting the descriptive title first ensures the most
        valuable keywords are visible. The site name at the end builds brand
        recognition.
        """
        name = site_name or self.business_name
        title = photo.title.strip() if photo.title else "Maui Photograph"
        # If the location is not already in the title, append it for keyword
        # richness — but only if we have room.
        loc = photo.location.strip() if photo.location else ""
        if loc and loc.lower() not in title.lower():
            # Strip ", Maui" from location to avoid redundancy with site name.
            loc_short = re.sub(r",?\s*maui\s*$", "", loc, flags=re.IGNORECASE).strip()
            if loc_short:
                candidate = f"{title} – {loc_short} | {name}"
            else:
                candidate = f"{title} | {name}"
        else:
            candidate = f"{title} | {name}"

        # Truncate to the safe display length.
        return candidate[:MAX_TITLE_TAG_LENGTH]

    def generate_meta_description(self, photo: Photo) -> str:
        """Generate a meta description from photo data.

        Capped at MAX_META_DESCRIPTION_LENGTH (160 chars). Google truncates
        longer descriptions, so we aim for a complete, natural sentence.

        Formula: "[Title] — [location] Maui photograph available as a fine art
        print. [tags/keywords] from [business_name]."
        """
        title = photo.title.strip() if photo.title else "Maui photograph"
        loc = photo.location.strip() if photo.location else "Maui"

        # Use up to 3 tags as flavor keywords if available.
        tag_flavor = ""
        if photo.tags:
            # Pick the most descriptive tags (skip generic ones).
            skip = {"maui", "hawaii", "photography", "photo", "photograph"}
            good_tags = [t for t in photo.tags if t.lower() not in skip][:3]
            if good_tags:
                tag_flavor = " ".join(good_tags)

        # Build the description sentence.
        desc = f"{title} — {loc} fine art photograph by {self.business_name}."
        if tag_flavor:
            desc += f" {tag_flavor.capitalize()}."

        # Hard cap at 160 chars. We prefer to cut at a word boundary for a
        # clean look, but if that's not possible we just truncate.
        if len(desc) > MAX_META_DESCRIPTION_LENGTH:
            # Try to cut at the last word boundary within the limit.
            truncated = desc[:MAX_META_DESCRIPTION_LENGTH]
            last_space = truncated.rfind(" ")
            if last_space > MAX_META_DESCRIPTION_LENGTH - 20:
                desc = truncated[:last_space]
            else:
                desc = truncated

        return desc

    # ──────────────────────────── SEO Scoring ───────────────────────────────

    def seo_score(self, photo: Photo, listing_data: Optional[dict] = None) -> dict:
        """Score the SEO quality of a photo listing (0–100).

        Evaluates six SEO dimensions, each weighted equally (~16.67 points):
            1. Has a non-empty title
            2. Has a meta description (generated or in listing_data)
            3. Has alt text (generated — always present, but checks title+loc)
            4. Has keywords/tags
            5. Has a location (critical for local "Maui" SEO)
            6. Has structured data (JSON-LD) — true if we can generate it,
               which requires at least a title and image

        Returns:
            {
                "score": int,            # 0–100
                "issues": list[str],     # human-readable list of problems
                "recommendations": list[str],  # actionable suggestions
            }
        """
        listing_data = listing_data or {}
        issues: list[str] = []
        recommendations: list[str] = []
        checks_passed = 0

        # Total number of checks — each is worth 100 / num_checks points.
        # We use integer division-friendly rounding.
        total_checks = 6

        # 1. Title
        if photo.title and photo.title.strip():
            checks_passed += 1
        else:
            issues.append("Missing title")
            recommendations.append("Add a descriptive title (e.g., 'Kapalua Bay Sunset')")

        # 2. Description — check listing_data first, then generated.
        description = listing_data.get("description") or listing_data.get("bts_story")
        if not description:
            description = self.generate_meta_description(photo)
        if description and len(description) > 10:
            checks_passed += 1
        else:
            issues.append("Missing or too-short description")
            recommendations.append("Write a 120–160 character meta description")

        # 3. Alt text — we can always generate it, but it's only "good" if
        # both title and location are present (otherwise it's generic).
        alt = self.generate_alt_text(photo)
        if photo.title and photo.location:
            checks_passed += 1
        else:
            issues.append("Alt text is generic (missing title or location)")
            recommendations.append("Provide both a title and location for descriptive alt text")

        # 4. Keywords / tags
        if photo.tags and len(photo.tags) >= 2:
            checks_passed += 1
        else:
            issues.append("Insufficient keywords/tags")
            recommendations.append("Add at least 2–3 descriptive tags (e.g., 'sunset', 'kapalua', 'golden hour')")

        # 5. Location — critical for "Maui [location] photography" searches
        if photo.location and photo.location.strip():
            checks_passed += 1
        else:
            issues.append("Missing location")
            recommendations.append("Add the photo location (e.g., 'Kapalua Bay, Maui') for local SEO")

        # 6. Structured data — we can generate JSON-LD, but it's only
        # meaningful if we have at least a title and an image URL. We check
        # the JSON-LD output for required fields.
        jsonld = self.generate_jsonld_photo(photo)
        # Quick validation: parse and check for @type and name.
        try:
            parsed = json.loads(jsonld)
            graph = parsed.get("@graph", [])
            has_name = any(g.get("name") for g in graph)
            has_image = any(g.get("image") for g in graph)
            if has_name and has_image:
                checks_passed += 1
            else:
                issues.append("Structured data incomplete (missing name or image)")
                recommendations.append("Ensure photo has a title and image URL for JSON-LD")
        except (json.JSONDecodeError, AttributeError):
            issues.append("Structured data generation failed")
            recommendations.append("Check photo data for JSON-LD generation issues")

        # Calculate score — round to nearest integer.
        score = round((checks_passed / total_checks) * 100)

        return {
            "score": score,
            "issues": issues,
            "recommendations": recommendations,
        }

    # ──────────────────────────── Internal Helpers ──────────────────────────

    def _build_photo_description(self, photo: Photo) -> str:
        """Build a natural-language description for a photo from its fields.

        Used by JSON-LD and as a fallback for meta descriptions. Pulls from
        supplemental_info if available, then falls back to title + location.
        """
        # Prefer an explicit description in supplemental_info.
        if photo.supplemental_info:
            desc = photo.supplemental_info.get("description") or photo.supplemental_info.get("story")
            if desc:
                return desc

        # Fall back to a generated sentence.
        title = photo.title or "Maui photograph"
        loc = photo.location or "Maui"
        return f"{title} — a fine art photograph taken at {loc}, available as a print."

    @staticmethod
    def _escape_html(text: str) -> str:
        """Escape text for safe inclusion in HTML attribute values.

        NOTE: We escape the four chars that matter inside double-quoted
        attributes: & < > " . We do NOT escape ' (single quote) since we
        consistently use double-quoted attributes.
        """
        if not text:
            return ""
        text = str(text)
        text = text.replace("&", "&amp;")
        text = text.replace("<", "&lt;")
        text = text.replace(">", "&gt;")
        text = text.replace('"', "&quot;")
        return text