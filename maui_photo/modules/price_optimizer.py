"""Price optimizer for the Maui Photographer Agent.

WHY: Static pricing leaves money on the table. A sunset photo that goes
viral should command a higher price. An ocean photo in peak tourist season
should cost more than the same photo in off-season. This module adjusts
prices dynamically based on:

  - Demand signals (social engagement, search interest)
  - Seasonality (tourist high season vs low season)
  - Sales velocity (how fast a photo is selling)
  - Inventory scarcity (limited editions should cost more)
  - Historical pricing data

DESIGN:
    PriceOptimizer uses the AttributionTracker for sales data and the
    InventoryManager for stock levels. It applies a set of pricing rules
    and multipliers to a base price, then suggests an optimized price.

    The photographer approves price changes — this module never changes
    prices automatically without explicit confirmation.

PRICING RULES:
    1. Seasonality multiplier: Dec-Mar (high season) ×1.2, Apr-May ×1.0,
       Jun-Aug ×1.15 (summer), Sep-Nov ×0.9 (low season)
    2. Demand multiplier: photos with high social engagement get +10-30%
    3. Scarcity multiplier: low stock (<5) gets +15%, very low (<3) +25%
    4. Sales velocity: photos selling fast get +10%, slow sellers get -5%
    5. Category premium: ocean/sunset/beach (hero content) get +10% base
    6. Viral bonus: photos with viral_score > 70 get +20%

    Multipliers stack multiplicatively, capped at +50% from base.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory

if TYPE_CHECKING:
    from maui_photo.modules.inventory import InventoryManager
    from maui_photo.modules.attribution import AttributionTracker
    from maui_photo.modules.viral_scheduler import ViralScheduler

logger = logging.getLogger(__name__)


# ──────────────────── Seasonal Multipliers ────────────────────────────

# Maui tourist seasons:
# High season: December - March (holiday/winter escape)
# Shoulder: April - May, September - November
# Summer: June - August (family travel)
# Low: September - November (rainy season start)

SEASONAL_MULTIPLIERS: dict[int, float] = {
    12: 1.20,  # December — holiday rush
    1: 1.20,   # January — winter escape
    2: 1.15,   # February — still high
    3: 1.10,   # March — spring break
    4: 1.00,   # April — shoulder
    5: 1.00,   # May — shoulder
    6: 1.15,   # June — summer starts
    7: 1.15,   # July — peak summer
    8: 1.10,   # August — summer ending
    9: 0.90,   # September — low season
    10: 0.90,  # October — low season
    11: 0.95,  # November — picking up
}

# Category base premiums (hero content commands higher base prices)
CATEGORY_PREMIUM: dict[PhotoCategory, float] = {
    PhotoCategory.OCEAN: 1.10,    # 10% premium
    PhotoCategory.SUNSET: 1.10,
    PhotoCategory.BEACH: 1.05,    # 5% premium
    PhotoCategory.LANDSCAPE: 1.00,
    PhotoCategory.WILDLIFE: 0.95,
    PhotoCategory.PORTRAIT: 0.90,
    PhotoCategory.OTHER: 0.85,
}

MAX_PRICE_INCREASE = 1.50   # Cap at +50% from base
MIN_PRICE_DECREASE = 0.75   # Floor at -25% from base


@dataclass
class PriceRecommendation:
    """A price optimization recommendation for a single photo."""
    photo_id: str
    current_price: float
    recommended_price: float
    base_price: float
    multipliers: dict[str, float]
    reasons: list[str]
    change_pct: float

    @property
    def is_increase(self) -> bool:
        return self.recommended_price > self.current_price

    @property
    def is_decrease(self) -> bool:
        return self.recommended_price < self.current_price

    def to_dict(self) -> dict:
        return {
            "photo_id": self.photo_id,
            "current_price": round(self.current_price, 2),
            "recommended_price": round(self.recommended_price, 2),
            "base_price": round(self.base_price, 2),
            "change_pct": round(self.change_pct, 1),
            "direction": "increase" if self.is_increase else "decrease" if self.is_decrease else "stable",
            "multipliers": {k: round(v, 2) for k, v in self.multipliers.items()},
            "reasons": self.reasons,
        }


class PriceOptimizer:
    """Suggests optimized prices based on demand, season, and sales data.

    The optimizer analyzes each photo and produces a PriceRecommendation.
    The photographer reviews and approves changes — prices are never
    changed automatically.
    """

    def __init__(self, config: Config):
        self.config = config
        self._inventory: "InventoryManager | None" = None
        self._attribution: "AttributionTracker | None" = None
        self._scheduler: "ViralScheduler | None" = None

    def set_inventory(self, inv: "InventoryManager") -> None:
        self._inventory = inv

    def set_attribution(self, attr: "AttributionTracker") -> None:
        self._attribution = attr

    def set_scheduler(self, sched: "ViralScheduler") -> None:
        self._scheduler = sched

    # ──────────────────── Multiplier Calculations ───────────────────

    def _seasonal_multiplier(self, target_date: date | None = None) -> tuple[float, str]:
        """Get the seasonal price multiplier for the current/target month."""
        month = (target_date or date.today()).month
        mult = SEASONAL_MULTIPLIERS.get(month, 1.0)
        season_name = {
            12: "high season (holidays)", 1: "high season (winter)", 2: "high season",
            3: "spring break", 6: "summer", 7: "peak summer", 8: "late summer",
            9: "low season", 10: "low season", 11: "shoulder",
        }.get(month, "shoulder season")
        return mult, season_name

    def _category_multiplier(self, photo: Photo) -> tuple[float, str]:
        """Get the category-based price premium."""
        mult = CATEGORY_PREMIUM.get(photo.category, 1.0)
        reason = f"{photo.category.value} category"
        return mult, reason

    def _scarcity_multiplier(self, photo_id: str) -> tuple[float, str]:
        """Get a scarcity multiplier based on stock levels."""
        if not self._inventory:
            return 1.0, "no inventory data"

        items = self._inventory.get_items_for_photo(photo_id)
        if not items:
            return 1.0, "no stock data"

        # Find the lowest stock across all print sizes (excluding digital)
        min_stock = min(
            (item.stock for item in items if not item.is_digital and item.stock >= 0),
            default=999
        )

        if min_stock <= 2:
            return 1.25, f"very low stock ({min_stock} remaining)"
        elif min_stock <= 5:
            return 1.15, f"low stock ({min_stock} remaining)"
        elif min_stock <= 10:
            return 1.05, f"moderate stock ({min_stock} remaining)"
        return 1.0, "well stocked"

    def _demand_multiplier(self, photo_id: str) -> tuple[float, str]:
        """Get a demand multiplier based on attribution/sales data."""
        if not self._attribution:
            return 1.0, "no attribution data"

        try:
            top_posts = self._attribution.top_converting_posts(limit=50)
            photo_posts = [p for p in top_posts if p.get("post_id", "").startswith(photo_id)]
            if photo_posts:
                revenue = sum(p.get("total_revenue", 0) for p in photo_posts)
                if revenue > 500:
                    return 1.30, f"high demand (${revenue:.0f} attributed revenue)"
                elif revenue > 100:
                    return 1.15, f"moderate demand (${revenue:.0f} revenue)"
                elif revenue > 0:
                    return 1.05, f"some sales (${revenue:.0f} revenue)"
            return 1.0, "no sales data yet"
        except Exception:
            return 1.0, "attribution lookup failed"

    def _viral_multiplier(self, photo_id: str) -> tuple[float, str]:
        """Get a viral bonus multiplier if the photo has viral momentum."""
        if not self._scheduler:
            return 1.0, "no scheduler data"
        # The scheduler's viral_score requires a specific post ID
        # For a photo-level score, we approximate using strategy data
        try:
            strategy = self._scheduler.adjust_strategy()
            best_score = 0.0
            if strategy.get("best_times"):
                best_score = max(bt.get("score", 0) for bt in strategy["best_times"])
            if best_score > 70:
                return 1.20, f"viral potential (score: {best_score:.0f})"
            elif best_score > 50:
                return 1.10, f"above-average engagement (score: {best_score:.0f})"
            return 1.0, "normal engagement"
        except Exception:
            return 1.0, "scheduler lookup failed"

    # ──────────────────── Price Optimization ────────────────────────

    def optimize_price(self, photo: Photo) -> PriceRecommendation:
        """Generate a price recommendation for a single photo."""
        base_price = self.config.get_price_for_size("8x10") or 45.0
        current_price = photo.price or base_price

        multipliers: dict[str, float] = {}
        reasons: list[str] = []

        # Seasonal
        season_mult, season_reason = self._seasonal_multiplier()
        multipliers["seasonal"] = season_mult
        reasons.append(f"{season_reason}: ×{season_mult:.2f}")

        # Category
        cat_mult, cat_reason = self._category_multiplier(photo)
        multipliers["category"] = cat_mult
        if cat_mult != 1.0:
            reasons.append(f"{cat_reason} premium: ×{cat_mult:.2f}")

        # Scarcity
        scar_mult, scar_reason = self._scarcity_multiplier(photo.id)
        multipliers["scarcity"] = scar_mult
        if scar_mult != 1.0:
            reasons.append(f"scarcity — {scar_reason}: ×{scar_mult:.2f}")

        # Demand
        demand_mult, demand_reason = self._demand_multiplier(photo.id)
        multipliers["demand"] = demand_mult
        if demand_mult != 1.0:
            reasons.append(f"demand — {demand_reason}: ×{demand_mult:.2f}")

        # Viral
        viral_mult, viral_reason = self._viral_multiplier(photo.id)
        multipliers["viral"] = viral_mult
        if viral_mult != 1.0:
            reasons.append(f"viral — {viral_reason}: ×{viral_mult:.2f}")

        # Calculate recommended price
        combined_mult = 1.0
        for m in multipliers.values():
            combined_mult *= m

        # Apply caps
        combined_mult = max(MIN_PRICE_DECREASE, min(MAX_PRICE_INCREASE, combined_mult))

        recommended = base_price * combined_mult
        change_pct = ((recommended - current_price) / current_price * 100) if current_price > 0 else 0.0

        return PriceRecommendation(
            photo_id=photo.id,
            current_price=current_price,
            recommended_price=recommended,
            base_price=base_price,
            multipliers=multipliers,
            reasons=reasons,
            change_pct=change_pct,
        )

    def optimize_all(self, photos: list[Photo] | None = None) -> list[dict]:
        """Generate price recommendations for all (or specified) photos."""
        if photos is None:
            if self._inventory:
                photos = self._inventory.list_photos()
            else:
                return []

        recommendations = []
        for photo in photos:
            rec = self.optimize_price(photo)
            recommendations.append(rec.to_dict())
        return recommendations

    def revenue_projection(
        self, photos: list[Photo], days: int = 30
    ) -> dict:
        """Project revenue if price recommendations are applied.

        Compares current pricing vs optimized pricing based on
        historical sales velocity.
        """
        current_revenue = 0.0
        optimized_revenue = 0.0

        for photo in photos:
            rec = self.optimize_price(photo)
            current_revenue += rec.current_price
            optimized_revenue += rec.recommended_price

        # Assume 1 sale per photo per 30 days as baseline
        projected_current = current_revenue
        projected_optimized = optimized_revenue
        difference = projected_optimized - projected_current

        return {
            "current_projected": round(projected_current, 2),
            "optimized_projected": round(projected_optimized, 2),
            "potential_difference": round(difference, 2),
            "potential_pct": round((difference / current_revenue * 100) if current_revenue > 0 else 0, 1),
            "days": days,
        }