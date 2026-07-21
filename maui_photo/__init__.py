"""Maui Photographer Agent — market, manage, and sell Maui photography.

A companion agent for self-employed Maui photographers that:
  - Markets photos across social media (Instagram, Facebook, Pinterest, X)
  - Manages website listings with behind-the-scenes content
  - Tracks live inventory with SQLite
  - Handles custom order workflows
  - Learns which social content drives purchases (attribution)
  - Optimizes posting schedule for virality
  - Provides an owner-facing web dashboard
"""

__version__ = "0.1.0"
__all__ = [
    "core",
    "modules",
    "adapters",
]