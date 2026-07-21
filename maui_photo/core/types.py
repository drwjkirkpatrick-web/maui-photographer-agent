"""Core data types shared across the Maui Photographer Agent.

WHY: Every module (inventory, orders, social, curation, attribution, dashboard)
needs to pass photo, order, and social-post data around. Defining them here as
frozen-ish dataclasses with to_dict()/from_dict() gives us:
  1. A single source of truth for field names (prevents frontend-backend shape
     mismatch — see the software-development-workflows skill).
  2. JSON serialization for API responses and SQLite storage.
  3. Type safety for the orchestrator.

NOTE: We use plain dataclasses (not frozen=True) because some modules need to
update fields in-place (e.g., engagement metrics after pulling from an API).
Where immutability matters (e.g., PhotoCategory enum), we enforce it at the
type level.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from enum import Enum
from typing import Any, Optional


# ──────────────────────────────── Enums ──────────────────────────────────

class PhotoCategory(Enum):
    """Photo categories, ordered by Maui tourist popularity.

    WHY: Ocean, sunset, and beach photos are the hero content that drives
    engagement and sales on Maui. The order reflects marketing priority.
    """
    OCEAN = "ocean"
    SUNSET = "sunset"
    BEACH = "beach"
    LANDSCAPE = "landscape"
    WILDLIFE = "wildlife"
    PORTRAIT = "portrait"
    OTHER = "other"

    @classmethod
    def from_string(cls, value: str) -> "PhotoCategory":
        """Case-insensitive lookup; returns OTHER if not found."""
        try:
            return cls(value.lower())
        except (ValueError, AttributeError):
            return cls.OTHER


class OrderStatus(Enum):
    """Order lifecycle states. Transitions are enforced by OrderWorkflow."""
    DRAFT = "draft"
    PENDING = "pending"        # submitted, awaiting payment
    PAID = "paid"              # payment confirmed
    PRINTING = "printing"      # sent to print partner
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    REFUNDED = "refunded"
    CANCELLED = "cancelled"

    @classmethod
    def from_string(cls, value: str) -> "OrderStatus":
        try:
            return cls(value.lower())
        except (ValueError, AttributeError):
            raise ValueError(f"Unknown order status: {value}")


class LicenseType(Enum):
    """How a photo can be sold/used."""
    PRINT_ONLY = "print_only"           # physical print
    DIGITAL_DOWNLOAD = "digital_download"
    COMMERICAL_LICENSE = "commercial"   # extended usage rights
    EXCLUSIVE = "exclusive"             # one-time sale, no reprints

    @classmethod
    def from_string(cls, value: str) -> "LicenseType":
        try:
            return cls(value.lower())
        except (ValueError, AttributeError):
            return cls.PRINT_ONLY


class SocialPlatform(Enum):
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    PINTEREST = "pinterest"
    TWITTER = "twitter"

    @classmethod
    def from_string(cls, value: str) -> "SocialPlatform":
        try:
            return cls(value.lower())
        except (ValueError, AttributeError):
            raise ValueError(f"Unknown platform: {value}")


# ─────────────────────────── Helper Functions ────────────────────────────

def _serialize(value: Any) -> Any:
    """Recursively convert enums/datetimes to JSON-safe primitives."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(v) for v in value]
    return value


def _deserialize_enum(data: Any, enum_class: type) -> Any:
    """Convert a string value back to an enum member."""
    if data is None:
        return None
    if isinstance(data, enum_class):
        return data
    if hasattr(enum_class, "from_string"):
        return enum_class.from_string(data)
    try:
        return enum_class(data)
    except (ValueError, TypeError):
        return None


def _parse_datetime(value: Any) -> Optional[datetime]:
    """Parse an ISO datetime string back to a datetime object."""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _parse_date(value: Any) -> Optional[date]:
    """Parse an ISO date string back to a date object."""
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


# ──────────────────────────── Data Classes ───────────────────────────────

@dataclass
class EngagementMetrics:
    """Engagement data for a social media post.

    NOTE: 'saves' is especially important for Instagram — high save rates
    indicate content people want to revisit, which correlates with purchase
    intent for photography.
    """
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    reach: int = 0           # unique accounts that saw the post
    clicks: int = 0          # link clicks (to website)
    conversions: int = 0     # purchases attributed to this post

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "EngagementMetrics":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})

    @property
    def total_engagement(self) -> int:
        """Sum of all engagement actions."""
        return self.likes + self.comments + self.shares + self.saves

    @property
    def engagement_rate(self) -> float:
        """Engagement as a fraction of reach. 0.0 if no reach data."""
        if self.reach <= 0:
            return 0.0
        return self.total_engagement / self.reach


@dataclass
class Photo:
    """A photograph in the photographer's catalog.

    NOTE: `exif_data` is a flexible dict for camera/lens/settings info.
    `status` tracks where the photo is in the sales pipeline:
      "cataloged" — imported, not yet listed
      "listed" — published on website
      "active" — listed + being marketed on social
      "archived" — no longer actively sold
    """
    id: str = ""
    title: str = ""
    category: PhotoCategory = PhotoCategory.OTHER
    file_path: str = ""
    tags: list[str] = field(default_factory=list)
    price: float = 0.0
    license_type: LicenseType = LicenseType.PRINT_ONLY
    date_taken: Optional[date] = None
    location: str = ""          # e.g., "Ka'anapali Beach, Maui"
    exif_data: dict[str, Any] = field(default_factory=dict)
    status: str = "cataloged"   # cataloged | listed | active | archived
    created_at: Optional[datetime] = None
    supplemental_info: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {
            "id": self.id,
            "title": self.title,
            "category": self.category.value,
            "file_path": self.file_path,
            "tags": self.tags,
            "price": self.price,
            "license_type": self.license_type.value,
            "date_taken": self.date_taken.isoformat() if self.date_taken else None,
            "location": self.location,
            "exif_data": _serialize(self.exif_data),
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "supplemental_info": self.supplemental_info,
        }
        return d

    @classmethod
    def from_dict(cls, data: dict) -> "Photo":
        return cls(
            id=data.get("id", ""),
            title=data.get("title", ""),
            category=_deserialize_enum(data.get("category"), PhotoCategory),
            file_path=data.get("file_path", ""),
            tags=data.get("tags", []),
            price=float(data.get("price", 0.0)),
            license_type=_deserialize_enum(data.get("license_type"), LicenseType),
            date_taken=_parse_date(data.get("date_taken")),
            location=data.get("location", ""),
            exif_data=data.get("exif_data", {}),
            status=data.get("status", "cataloged"),
            created_at=_parse_datetime(data.get("created_at")),
            supplemental_info=data.get("supplemental_info", {}),
        )


@dataclass
class InventoryItem:
    """A specific print size/SKU in inventory, linked to a Photo."""
    photo_id: str = ""
    sku: str = ""
    print_size: str = ""       # e.g., "8x10", "16x20", "digital_only"
    stock: int = 0             # -1 = unlimited (digital)
    price: float = 0.0
    sold_count: int = 0
    low_stock_threshold: int = 3

    def to_dict(self) -> dict:
        return {
            "photo_id": self.photo_id,
            "sku": self.sku,
            "print_size": self.print_size,
            "stock": self.stock,
            "price": self.price,
            "sold_count": self.sold_count,
            "low_stock_threshold": self.low_stock_threshold,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "InventoryItem":
        return cls(
            photo_id=data.get("photo_id", ""),
            sku=data.get("sku", ""),
            print_size=data.get("print_size", ""),
            stock=int(data.get("stock", 0)),
            price=float(data.get("price", 0.0)),
            sold_count=int(data.get("sold_count", 0)),
            low_stock_threshold=int(data.get("low_stock_threshold", 3)),
        )

    @property
    def is_digital(self) -> bool:
        return self.print_size == "digital_only" or self.stock == -1

    @property
    def is_low_stock(self) -> bool:
        """True if stock is at or below the threshold (and not unlimited)."""
        if self.is_digital:
            return False
        return self.stock <= self.low_stock_threshold


@dataclass
class OrderItem:
    """A line item in an order."""
    photo_id: str = ""
    sku: str = ""
    print_size: str = ""
    quantity: int = 1
    unit_price: float = 0.0

    @property
    def line_total(self) -> float:
        return self.quantity * self.unit_price

    def to_dict(self) -> dict:
        return {
            "photo_id": self.photo_id,
            "sku": self.sku,
            "print_size": self.print_size,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "line_total": self.line_total,
        }


@dataclass
class Order:
    """A customer order with a state-machine lifecycle."""
    id: str = ""
    customer_name: str = ""
    customer_email: str = ""
    items: list[OrderItem] = field(default_factory=list)
    status: OrderStatus = OrderStatus.DRAFT
    total: float = 0.0
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    notes: str = ""
    print_partner: str = ""    # which print partner to route to
    promo_code: str = ""       # for social attribution
    shipping_address: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "customer_name": self.customer_name,
            "customer_email": self.customer_email,
            "items": [item.to_dict() for item in self.items],
            "status": self.status.value,
            "total": self.total,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "notes": self.notes,
            "print_partner": self.print_partner,
            "promo_code": self.promo_code,
            "shipping_address": self.shipping_address,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Order":
        # NOTE: OrderItem.to_dict() includes the computed 'line_total' property,
        # which is NOT a constructor parameter. We filter to known fields only.
        item_fields = {f for f in OrderItem.__dataclass_fields__}
        items_data = data.get("items", [])
        items = [
            OrderItem(**{k: v for k, v in item.items() if k in item_fields})
            for item in items_data
        ]
        return cls(
            id=data.get("id", ""),
            customer_name=data.get("customer_name", ""),
            customer_email=data.get("customer_email", ""),
            items=items,
            status=_deserialize_enum(data.get("status"), OrderStatus),
            total=float(data.get("total", 0.0)),
            created_at=_parse_datetime(data.get("created_at")),
            updated_at=_parse_datetime(data.get("updated_at")),
            notes=data.get("notes", ""),
            print_partner=data.get("print_partner", ""),
            promo_code=data.get("promo_code", ""),
            shipping_address=data.get("shipping_address", ""),
        )

    @property
    def item_count(self) -> int:
        return sum(item.quantity for item in self.items)

    @property
    def computed_total(self) -> float:
        """Recalculate total from line items. Useful for validation."""
        return sum(item.line_total for item in self.items)


@dataclass
class SocialPost:
    """A social media post (one per platform per photo)."""
    id: str = ""
    platform: SocialPlatform = SocialPlatform.INSTAGRAM
    photo_id: str = ""
    caption: str = ""
    hashtags: list[str] = field(default_factory=list)
    scheduled_time: Optional[datetime] = None
    posted_time: Optional[datetime] = None
    engagement: EngagementMetrics = field(default_factory=EngagementMetrics)
    url: str = ""
    post_type: str = "feed"    # feed | story | reel
    approved: bool = False     # has the photographer approved this post?

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "platform": self.platform.value,
            "photo_id": self.photo_id,
            "caption": self.caption,
            "hashtags": self.hashtags,
            "scheduled_time": self.scheduled_time.isoformat() if self.scheduled_time else None,
            "posted_time": self.posted_time.isoformat() if self.posted_time else None,
            "engagement": self.engagement.to_dict(),
            "url": self.url,
            "post_type": self.post_type,
            "approved": self.approved,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SocialPost":
        eng_data = data.get("engagement", {})
        return cls(
            id=data.get("id", ""),
            platform=_deserialize_enum(data.get("platform"), SocialPlatform),
            photo_id=data.get("photo_id", ""),
            caption=data.get("caption", ""),
            hashtags=data.get("hashtags", []),
            scheduled_time=_parse_datetime(data.get("scheduled_time")),
            posted_time=_parse_datetime(data.get("posted_time")),
            engagement=EngagementMetrics.from_dict(eng_data) if eng_data else EngagementMetrics(),
            url=data.get("url", ""),
            post_type=data.get("post_type", "feed"),
            approved=data.get("approved", False),
        )

    @property
    def is_posted(self) -> bool:
        return self.posted_time is not None

    @property
    def is_scheduled(self) -> bool:
        return self.scheduled_time is not None and not self.is_posted


@dataclass
class AttributionLink:
    """Links a social post to a purchase (revenue attribution)."""
    id: str = ""
    post_id: str = ""
    order_id: str = ""
    revenue: float = 0.0
    platform: SocialPlatform = SocialPlatform.INSTAGRAM
    photo_id: str = ""
    timestamp: Optional[datetime] = None
    attribution_model: str = "last_touch"  # last_touch | multi_touch | first_touch
    weight: float = 1.0   # for multi-touch: fractional attribution weight

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "post_id": self.post_id,
            "order_id": self.order_id,
            "revenue": self.revenue,
            "platform": self.platform.value,
            "photo_id": self.photo_id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "attribution_model": self.attribution_model,
            "weight": self.weight,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AttributionLink":
        return cls(
            id=data.get("id", ""),
            post_id=data.get("post_id", ""),
            order_id=data.get("order_id", ""),
            revenue=float(data.get("revenue", 0.0)),
            platform=_deserialize_enum(data.get("platform"), SocialPlatform),
            photo_id=data.get("photo_id", ""),
            timestamp=_parse_datetime(data.get("timestamp")),
            attribution_model=data.get("attribution_model", "last_touch"),
            weight=float(data.get("weight", 1.0)),
        )


@dataclass
class DashboardSnapshot:
    """A point-in-time snapshot for the owner dashboard."""
    total_inventory: int = 0
    total_inventory_value: float = 0.0
    total_revenue: float = 0.0
    pending_orders: int = 0
    recent_posts: list[dict] = field(default_factory=list)
    top_photos: list[dict] = field(default_factory=list)
    viral_score: float = 0.0
    platform_metrics: dict[str, dict] = field(default_factory=dict)
    upcoming_scheduled: list[dict] = field(default_factory=list)
    low_stock_alerts: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)