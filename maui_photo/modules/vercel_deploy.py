"""Vercel deployment module for the Maui Photographer Agent.

WHY: Vercel is the fastest way to deploy a static portfolio site or the
Flask dashboard to the web. This module generates the deploy artifacts
(vercel.json, static HTML, API routes) and provides a one-command deploy
via the Vercel CLI.

WHAT IT DEPLOYS:
    1. A static portfolio gallery page (from portfolio_gallery module)
    2. A print store page (from print_store module)
    3. The Flask dashboard as a serverless function
    4. An about/story page
    5. A contact page with booking form

VERCEL CONFIG:
    Generates vercel.json with:
    - Build settings (framework: null, static assets)
    - Routes for each page
    - Serverless functions for API endpoints
    - Environment variables (mock_mode, etc.)

NOTE: Requires the Vercel CLI (`npm i -g vercel`) for actual deployment.
    In mock_mode, generates all files but does not run `vercel deploy`.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, TYPE_CHECKING

from maui_photo.core.config import Config

if TYPE_CHECKING:
    from maui_photo.modules.portfolio_gallery import PortfolioGallery
    from maui_photo.modules.print_store import PrintStore
    from maui_photo.modules.about_page import AboutPageGenerator
    from maui_photo.modules.contact_form import ContactFormHandler

logger = logging.getLogger(__name__)


class VercelDeploy:
    """Generates Vercel deployment artifacts and optionally deploys.

    Usage:
        deploy = VercelDeploy(config)
        deploy.generate_deploy_files(output_dir="vercel_out")
        deploy.deploy()  # runs `vercel --prod` (requires CLI)
    """

    def __init__(self, config: Config):
        self.config = config
        self._gallery: "PortfolioGallery | None" = None
        self._store: "PrintStore | None" = None
        self._about: "AboutPageGenerator | None" = None
        self._contact: "ContactFormHandler | None" = None

    def set_gallery(self, g: "PortfolioGallery") -> None:
        self._gallery = g

    def set_store(self, s: "PrintStore") -> None:
        self._store = s

    def set_about(self, a: "AboutPageGenerator") -> None:
        self._about = a

    def set_contact(self, c: "ContactFormHandler") -> None:
        self._contact = c

    # ──────────────────── vercel.json Generation ────────────────────

    def generate_vercel_json(self) -> dict:
        """Generate the vercel.json configuration.

        NOTE: Vercel routes:
          / → portfolio gallery (static HTML)
          /store → print store (static HTML)
          /about → about page (static HTML)
          /contact → contact page (static HTML)
          /api/* → serverless API functions
        """
        config: dict[str, Any] = {
            "version": 2,
            "name": "maui-photographer-agent",
            "builds": [
                {"src": "public/index.html", "use": "@vercel/static"},
                {"src": "public/store.html", "use": "@vercel/static"},
                {"src": "public/about.html", "use": "@vercel/static"},
                {"src": "public/contact.html", "use": "@vercel/static"},
                {"src": "api/*.py", "use": "@vercel/python"},
            ],
            "routes": [
                {"src": "/", "dest": "public/index.html"},
                {"src": "/store", "dest": "public/store.html"},
                {"src": "/about", "dest": "public/about.html"},
                {"src": "/contact", "dest": "public/contact.html"},
                {"src": "/api/(.*)", "dest": "api/$1"},
                {"src": "/robots.txt", "dest": "public/robots.txt"},
                {"src": "/sitemap.xml", "dest": "public/sitemap.xml"},
            ],
            "env": {
                "MAUI_PHOTO_MOCK_MODE": str(self.config.mock_mode),
            },
            "github": {
                "enabled": True,
                "autoAlias": True,
            },
        }

        return config

    # ──────────────────── Static Pages ──────────────────────────────

    def generate_static_pages(
        self,
        output_dir: str = "vercel_out",
        photos: list | None = None,
    ) -> dict:
        """Generate all static HTML pages for deployment.

        Returns: {pages: list[str], output_dir: str}
        """
        out = Path(output_dir)
        public = out / "public"
        api = out / "api"
        public.mkdir(parents=True, exist_ok=True)
        api.mkdir(parents=True, exist_ok=True)

        pages_generated: list[str] = []

        # vercel.json
        vercel_config = self.generate_vercel_json()
        with open(out / "vercel.json", "w") as f:
            json.dump(vercel_config, f, indent=2)
        pages_generated.append("vercel.json")

        # Index page (portfolio gallery)
        if self._gallery:
            html = self._gallery.generate_gallery(photos or [], title=f"{self.config.business_name} — Portfolio")
            with open(public / "index.html", "w") as f:
                f.write(html)
            pages_generated.append("public/index.html")
        else:
            # Fallback basic page
            with open(public / "index.html", "w") as f:
                f.write(self._basic_page("Portfolio", "Gallery coming soon."))
            pages_generated.append("public/index.html")

        # Store page
        if self._store:
            html = self._store.generate_store_page(photos)
            with open(public / "store.html", "w") as f:
                f.write(html)
            pages_generated.append("public/store.html")
        else:
            with open(public / "store.html", "w") as f:
                f.write(self._basic_page("Print Store", "Store coming soon."))
            pages_generated.append("public/store.html")

        # About page
        if self._about:
            html = self._about.generate_about_page()
            with open(public / "about.html", "w") as f:
                f.write(html)
            pages_generated.append("public/about.html")
        else:
            with open(public / "about.html", "w") as f:
                f.write(self._basic_page("About", f"{self.config.photographer_name} — Maui Photographer"))
            pages_generated.append("public/about.html")

        # Contact page
        if self._contact:
            html = self._contact.generate_contact_page()
            with open(public / "contact.html", "w") as f:
                f.write(html)
            pages_generated.append("public/contact.html")
        else:
            with open(public / "contact.html", "w") as f:
                f.write(self._basic_page("Contact", "Contact form coming soon."))
            pages_generated.append("public/contact.html")

        # robots.txt
        with open(public / "robots.txt", "w") as f:
            f.write("User-agent: *\nAllow: /\n")
        pages_generated.append("public/robots.txt")

        # sitemap.xml (basic)
        sitemap = self._generate_basic_sitemap()
        with open(public / "sitemap.xml", "w") as f:
            f.write(sitemap)
        pages_generated.append("public/sitemap.xml")

        # API serverless function for health check
        self._generate_api_health(api)
        pages_generated.append("api/health.py")

        logger.info("Generated %d files in %s", len(pages_generated), output_dir)
        return {"pages": pages_generated, "output_dir": str(out)}

    def _basic_page(self, title: str, body: str) -> str:
        """Generate a minimal HTML page."""
        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} | {self.config.business_name}</title>
<style>
body {{ background: #0f1923; color: #e0e0e0; font-family: sans-serif; padding: 40px; text-align: center; }}
h1 {{ color: #4ecdc4; }}
</style>
</head>
<body>
<h1>{title}</h1>
<p>{body}</p>
</body>
</html>"""

    def _generate_basic_sitemap(self) -> str:
        """Generate a basic sitemap.xml."""
        base = self.config.website_url or "https://maui-photo.vercel.app"
        urls = ["", "/store", "/about", "/contact"]
        entries = []
        for url in urls:
            entries.append(f"""  <url>
    <loc>{base}{url}</loc>
    <changefreq>weekly</changefreq>
    <priority>{0.9 if url == "" else 0.7}</priority>
  </url>""")
        return f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{chr(10).join(entries)}
</urlset>"""

    def _generate_api_health(self, api_dir: Path) -> None:
        """Generate a health check serverless function."""
        health_code = '''"""Health check endpoint for Vercel."""
from http.server import BaseHTTPRequestHandler
import json

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "status": "ok",
            "service": "maui-photographer-agent",
            "timestamp": "2026-07-20",
        }).encode())
'''
        with open(api_dir / "health.py", "w") as f:
            f.write(health_code)

    # ──────────────────── Deployment ────────────────────────────────

    def deploy(self, output_dir: str = "vercel_out", prod: bool = False) -> dict:
        """Deploy to Vercel using the Vercel CLI.

        Requires `vercel` CLI to be installed (`npm i -g vercel`).
        In mock_mode, returns a simulated response.
        """
        if self.config.mock_mode:
            logger.info("[MOCK] Would deploy to Vercel: %s", output_dir)
            return {
                "success": True,
                "url": "https://maui-photo-mock.vercel.app",
                "mock": True,
                "message": "Mock deployment — set mock_mode=false and install vercel CLI for real deploy",
            }

        try:
            cmd = ["vercel", "--yes"]
            if prod:
                cmd.append("--prod")

            result = subprocess.run(
                cmd,
                cwd=output_dir,
                capture_output=True,
                text=True,
                timeout=120,
            )

            if result.returncode == 0:
                url = result.stdout.strip().split("\n")[-1]
                logger.info("Deployed to Vercel: %s", url)
                return {"success": True, "url": url, "output": result.stdout}
            else:
                return {"success": False, "error": result.stderr}
        except FileNotFoundError:
            return {
                "success": False,
                "error": "Vercel CLI not found. Install with: npm i -g vercel",
            }
        except subprocess.TimeoutExpired:
            return {"success": False, "error": "Deployment timed out"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def deploy_status(self) -> dict:
        """Check deployment status. In mock mode, returns simulated status."""
        if self.config.mock_mode:
            return {
                "status": "mock",
                "url": "https://maui-photo-mock.vercel.app",
                "last_deploy": datetime.now().isoformat(),
            }

        try:
            result = subprocess.run(
                ["vercel", "ls"], capture_output=True, text=True, timeout=30
            )
            if result.returncode == 0:
                return {"status": "deployed", "output": result.stdout}
            return {"status": "error", "error": result.stderr}
        except FileNotFoundError:
            return {"status": "unknown", "error": "Vercel CLI not installed"}
        except Exception as e:
            return {"status": "error", "error": str(e)}