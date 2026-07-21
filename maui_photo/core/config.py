"""Configuration loading, validation, and saving for Maui Photographer Agent.

DESIGN IDEA — "policy as data":
    Everything the agent is *allowed* to do lives in one YAML file.
    Modules read this config; changing behavior is a one-line edit.

SEARCH ORDER:
    1. $MAUI_PHOTO_CONFIG environment variable
    2. <project>/config/config.yaml
    3. Falls back to defaults with mock_mode=True

MOCK MODE:
    When mock_mode=True, all external API calls (social platforms, website)
    are simulated with logged responses. This enables full testing without
    credentials. Override with the MAUI_PHOTO_MOCK_MODE env var.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "config.yaml"
ENV_VAR = "MAUI_PHOTO_CONFIG"
MOCK_ENV_VAR = "MAUI_PHOTO_MOCK_MODE"


class ConfigError(Exception):
    """Raised when the config file is missing, unreadable, or invalid."""


@dataclass
class SocialPlatformConfig:
    """Per-platform social media configuration."""
    enabled: bool = False
    api_key: str = ""
    api_secret: str = ""
    access_token: str = ""
    access_token_secret: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "SocialPlatformConfig":
        return cls(
            enabled=data.get("enabled", False),
            api_key=data.get("api_key", ""),
            api_secret=data.get("api_secret", ""),
            access_token=data.get("access_token", ""),
            access_token_secret=data.get("access_token_secret", ""),
        )


@dataclass
class PrintPartner:
    """A print fulfillment partner."""
    name: str = ""
    api_endpoint: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "PrintPartner":
        return cls(
            name=data.get("name", ""),
            api_endpoint=data.get("api_endpoint", ""),
        )


@dataclass
class PostingSchedule:
    """Posting frequency and timing preferences."""
    posts_per_day: int = 4
    optimal_hours: list[int] = field(default_factory=lambda: [7, 12, 17, 19])

    @classmethod
    def from_dict(cls, data: dict) -> "PostingSchedule":
        return cls(
            posts_per_day=data.get("posts_per_day", 4),
            optimal_hours=data.get("optimal_hours", [7, 12, 17, 19]),
        )


@dataclass
class Config:
    """Master configuration for the Maui Photographer Agent.

    WHY dataclass: Immutable-ish, type-safe, easy to serialize back to YAML.
    The config is loaded once at startup and passed to every module.
    """
    photographer_name: str = "Maui Photographer"
    business_name: str = "Maui Photo Co."
    website_url: str = ""
    website_api_key: str = ""

    # Social platforms
    social_platforms: dict[str, SocialPlatformConfig] = field(default_factory=dict)

    # Database paths (relative to project root)
    inventory_db_path: str = "data/inventory.db"
    orders_db_path: str = "data/orders.db"
    social_db_path: str = "data/social.db"
    attribution_db_path: str = "data/attribution.db"
    website_db_path: str = "data/website.db"

    # Pricing
    pricing_defaults: dict[str, float] = field(default_factory=lambda: {
        "4x6": 15.00, "5x7": 25.00, "8x10": 45.00,
        "11x14": 75.00, "16x20": 125.00, "24x36": 250.00,
        "digital_only": 35.00,
    })

    # Print partners
    print_partners: list[PrintPartner] = field(default_factory=list)

    # Posting
    posting_schedule: PostingSchedule = field(default_factory=PostingSchedule)

    # Attribution
    attribution_window_days: int = 30

    # Dashboard
    dashboard_port: int = 9194

    # Mock mode
    mock_mode: bool = True

    @classmethod
    def from_yaml(cls, path: str | Path | None = None) -> "Config":
        """Load config from a YAML file.

        Search order:
          1. Explicit path argument
          2. $MAUI_PHOTO_CONFIG env var
          3. <project>/config/config.yaml
          4. Defaults (mock_mode=True)
        """
        config_path = cls._resolve_config_path(path)

        if config_path is None or not config_path.exists():
            # Return defaults with mock mode on
            return cls(mock_mode=True)

        try:
            with open(config_path, "r") as f:
                raw = yaml.safe_load(f) or {}
        except yaml.YAMLError as e:
            raise ConfigError(f"Invalid YAML in {config_path}: {e}")
        except OSError as e:
            raise ConfigError(f"Cannot read {config_path}: {e}")

        return cls.from_dict(raw, config_path)

    @staticmethod
    def _resolve_config_path(path: str | Path | None) -> Path | None:
        if path:
            return Path(path)
        env_path = os.environ.get(ENV_VAR)
        if env_path:
            return Path(env_path)
        if DEFAULT_CONFIG_PATH.exists():
            return DEFAULT_CONFIG_PATH
        return None

    @classmethod
    def from_dict(cls, data: dict, config_path: Path | None = None) -> "Config":
        """Build a Config from a raw dict (from YAML or API)."""
        # Parse social platforms
        social_raw = data.get("social_platforms", {})
        social = {
            name: SocialPlatformConfig.from_dict(pdata)
            for name, pdata in social_raw.items()
        }

        # Parse print partners
        partners_raw = data.get("print_partners", [])
        partners = [PrintPartner.from_dict(p) for p in partners_raw]

        # Parse posting schedule
        schedule_raw = data.get("posting_schedule", {})
        schedule = PostingSchedule.from_dict(schedule_raw)

        # Determine mock mode: env override > file value > default
        mock_env = os.environ.get(MOCK_ENV_VAR, "").lower()
        if mock_env in ("true", "1", "yes"):
            mock_mode = True
        elif mock_env in ("false", "0", "no"):
            mock_mode = False
        else:
            mock_mode = data.get("mock_mode", True)

        return cls(
            photographer_name=data.get("photographer_name", "Maui Photographer"),
            business_name=data.get("business_name", "Maui Photo Co."),
            website_url=data.get("website_url", ""),
            website_api_key=data.get("website_api_key", ""),
            social_platforms=social,
            inventory_db_path=data.get("inventory_db_path", "data/inventory.db"),
            orders_db_path=data.get("orders_db_path", "data/orders.db"),
            social_db_path=data.get("social_db_path", "data/social.db"),
            attribution_db_path=data.get("attribution_db_path", "data/attribution.db"),
            website_db_path=data.get("website_db_path", "data/website.db"),
            pricing_defaults=data.get("pricing_defaults", {
                "4x6": 15.00, "5x7": 25.00, "8x10": 45.00,
                "11x14": 75.00, "16x20": 125.00, "24x36": 250.00,
                "digital_only": 35.00,
            }),
            print_partners=partners,
            posting_schedule=schedule,
            attribution_window_days=data.get("attribution_window_days", 30),
            dashboard_port=data.get("dashboard_port", 9194),
            mock_mode=mock_mode,
        )

    def to_dict(self) -> dict:
        """Serialize back to a YAML-safe dict."""
        return {
            "photographer_name": self.photographer_name,
            "business_name": self.business_name,
            "website_url": self.website_url,
            "website_api_key": self.website_api_key,
            "social_platforms": {
                name: {
                    "enabled": p.enabled,
                    "api_key": p.api_key,
                    "api_secret": p.api_secret,
                    "access_token": p.access_token,
                    "access_token_secret": p.access_token_secret,
                }
                for name, p in self.social_platforms.items()
            },
            "inventory_db_path": self.inventory_db_path,
            "orders_db_path": self.orders_db_path,
            "social_db_path": self.social_db_path,
            "attribution_db_path": self.attribution_db_path,
            "website_db_path": self.website_db_path,
            "pricing_defaults": self.pricing_defaults,
            "print_partners": [
                {"name": p.name, "api_endpoint": p.api_endpoint}
                for p in self.print_partners
            ],
            "posting_schedule": {
                "posts_per_day": self.posting_schedule.posts_per_day,
                "optimal_hours": self.posting_schedule.optimal_hours,
            },
            "attribution_window_days": self.attribution_window_days,
            "dashboard_port": self.dashboard_port,
            "mock_mode": self.mock_mode,
        }

    def save(self, path: str | Path | None = None) -> Path:
        """Save config to a YAML file. Returns the path written."""
        out_path = Path(path) if path else DEFAULT_CONFIG_PATH
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as f:
            yaml.safe_dump(self.to_dict(), f, default_flow_style=False, sort_keys=False)
        return out_path

    def resolve_db_path(self, db_path: str) -> Path:
        """Convert a relative DB path to an absolute path under the project root.

        WHY: Modules receive a relative path string from config but need an
        absolute path to open the SQLite file. Centralizing this prevents
        inconsistent path resolution across modules.
        """
        p = Path(db_path)
        if p.is_absolute():
            return p
        return PROJECT_ROOT / p

    def is_platform_enabled(self, platform_name: str) -> bool:
        """Check if a social platform is both configured and enabled."""
        platform = self.social_platforms.get(platform_name)
        return platform is not None and platform.enabled

    def get_platform_config(self, platform_name: str) -> SocialPlatformConfig | None:
        """Get the config for a specific platform, or None."""
        return self.social_platforms.get(platform_name)

    def get_price_for_size(self, print_size: str) -> float:
        """Get the default price for a print size. 0.0 if not found."""
        return self.pricing_defaults.get(print_size, 0.0)

    @property
    def data_dir(self) -> Path:
        """The data directory, created if needed."""
        d = PROJECT_ROOT / "data"
        d.mkdir(parents=True, exist_ok=True)
        return d