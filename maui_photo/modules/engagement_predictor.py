"""Pre-post engagement predictor for the Maui Photographer Agent.

WHY: Wouldn\'t it be valuable to know roughly how well a post will perform
before you publish it? This module predicts expected engagement using
historical data, photo characteristics, caption quality, and timing factors.
It\'s not a crystal ball — but it gives the photographer a data-driven
confidence level before posting, so they can iterate on caption, timing,
or hashtags before committing.

PREDICTION FACTORS:
    - Photo score (from PhotoSelector or CurationEngine)
    - Caption hook strength (from CaptionStudio)
    - Hashtag mix quality (from HashtagResearcher)
    - Platform and posting time (from ViralScheduler)
    - Category historical performance (from AttributionTracker)
    - Recency penalty (if similar content was posted recently)

CONFIDENCE SCORING:
    Predictions include a confidence score (0-100) that reflects how much
    historical data backs the prediction. A photo in a category with 50 past
    posts gets high confidence; a brand-new category gets low confidence.

DESIGN:
    EngagementPredictor is pure-Python with SQLite for prediction history.
    It connects to other modules (curation, caption_studio, hashtag_researcher,
    viral_scheduler, attribution) for input data but works standalone with
    reduced accuracy.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, date, timedelta
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config
from maui_photo.core.types import (
    Photo, PhotoCategory, SocialPlatform, SocialPost, EngagementMetrics,
)

if TYPE_CHECKING:
    from maui_photo.modules.curation import CurationEngine
    from maui_photo.modules.caption_studio import CaptionStudio
    from maui_photo.modules.hashtag_researcher import HashtagResearcher
    from maui_photo.modules.viral_scheduler import ViralScheduler
    from maui_photo.modules.attribution import AttributionTracker
    from maui_photo.modules.social_media import SocialMediaManager

logger = logging.getLogger(__name__)


class EngagementPredictor:
    """Predicts expected engagement for a post before it\'s published.

    SQLite table: predictions (tracks predictions and actual outcomes)
    """

    # Weight factors for each prediction component
    WEIGHTS = {
        "photo_score": 0.25,
        "caption_quality": 0.20,
        "hashtag_quality": 0.15,
        "timing_score": 0.20,
        "category_history": 0.15,
        "recency_penalty": 0.05,
    }

    def __init__(self, config: Config):
        self.config = config
        self._curation: Optional["CurationEngine"] = None
        self._caption_studio: Optional["CaptionStudio"] = None
        self._hashtag_researcher: Optional["HashtagResearcher"] = None
        self._scheduler: Optional["ViralScheduler"] = None
        self._attribution: Optional["AttributionTracker"] = None
        self._social: Optional["SocialMediaManager"] = None

        if config.mock_mode:
            self._db_path = ":memory:"
        else:
            db_path = config.resolve_db_path("data/predictions.db")
            db_path.parent.mkdir(parents=True, exist_ok=True)
            self._db_path = str(db_path)

        self._conn = sqlite3.connect(self._db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_tables()

    def _init_tables(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS predictions (
                id TEXT PRIMARY KEY,
                photo_id TEXT,
                platform TEXT,
                predicted_score REAL,
                predicted_engagement INTEGER,
                confidence REAL,
                factors_json TEXT,
                actual_engagement INTEGER,
                created_at TEXT,
                resolved_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_pred_photo ON predictions(photo_id);
            CREATE INDEX IF NOT EXISTS idx_pred_platform ON predictions(platform);
        """)
        self._conn.commit()

    def set_curation_engine(self, engine: "CurationEngine") -> None:
        self._curation = engine

    def set_caption_studio(self, studio: "CaptionStudio") -> None:
        self._caption_studio = studio

    def set_hashtag_researcher(self, researcher: "HashtagResearcher") -> None:
        self._hashtag_researcher = researcher

    def set_scheduler(self, scheduler: "ViralScheduler") -> None:
        self._scheduler = scheduler

    def set_attribution_tracker(self, tracker: "AttributionTracker") -> None:
        self._attribution = tracker

    def set_social_manager(self, mgr: "SocialMediaManager") -> None:
        self._social = mgr

    # ──────────────────── Prediction ──────────────────────────────

    def predict(
        self,
        photo: Photo,
        platform: SocialPlatform,
        caption: str = "",
        hashtags: list[str] | None = None,
        post_time: datetime | None = None,
    ) -> dict:
        """Predict engagement for a post before publishing.

        Returns a dict with predicted_score (0-100), predicted_engagement
        (estimated total interactions), confidence (0-100), and factor breakdown.
        """
        factors: dict[str, float] = {}
        confidence_factors: dict[str, float] = {}

        # Factor 1: Photo score
        photo_score = self._score_photo(photo, platform)
        factors["photo_score"] = photo_score
        confidence_factors["photo_score"] = 70  # heuristic-based, moderate confidence

        # Factor 2: Caption quality
        caption_score = self._score_caption(caption, photo)
        factors["caption_quality"] = caption_score
        confidence_factors["caption_quality"] = 60

        # Factor 3: Hashtag quality
        hashtag_score = self._score_hashtags(hashtags, photo, platform)
        factors["hashtag_quality"] = hashtag_score
        confidence_factors["hashtag_quality"] = 50

        # Factor 4: Timing
        timing_score = self._score_timing(platform, post_time)
        factors["timing_score"] = timing_score
        confidence_factors["timing_score"] = 80 if self._scheduler else 40

        # Factor 5: Category historical performance
        cat_score, cat_confidence = self._score_category_history(photo.category, platform)
        factors["category_history"] = cat_score
        confidence_factors["category_history"] = cat_confidence

        # Factor 6: Recency penalty
        recency_score = self._score_recency(photo, platform)
        factors["recency_penalty"] = recency_score
        confidence_factors["recency_penalty"] = 65

        # Weighted prediction
        predicted_score = sum(
            factors.get(k, 50) * weight
            for k, weight in self.WEIGHTS.items()
        )
        predicted_score = max(0, min(100, predicted_score))

        # Confidence = average of factor confidence scores
        confidence = sum(confidence_factors.values()) / len(confidence_factors)

        # Estimate engagement numbers
        predicted_engagement = self._estimate_engagement(predicted_score, platform)

        # Generate recommendation
        recommendation = self._generate_recommendation(
            predicted_score, confidence, factors,
        )

        result = {
            "prediction_id": f"pred-{photo.id}-{platform.value}-{int(datetime.now().timestamp())}",
            "photo_id": photo.id,
            "platform": platform.value,
            "predicted_score": round(predicted_score, 1),
            "predicted_engagement": predicted_engagement,
            "confidence": round(confidence, 1),
            "factors": {k: round(v, 1) for k, v in factors.items()},
            "recommendation": recommendation,
            "predicted_at": datetime.now().isoformat(),
        }

        # Save prediction
        self._save_prediction(result)

        return result

    def _score_photo(self, photo: Photo, platform: SocialPlatform) -> float:
        """Score the photo quality (0-100)."""
        if self._curation:
            try:
                return self._curation.score_photo(photo, platform)
            except Exception:
                pass

        # Fallback: basic heuristics
        score = 50.0
        category_boosts = {
            PhotoCategory.OCEAN: 15, PhotoCategory.SUNSET: 14,
            PhotoCategory.BEACH: 12, PhotoCategory.LANDSCAPE: 8,
        }
        score += category_boosts.get(photo.category, 0)
        score += min(len(photo.tags), 10) * 1.5
        if photo.price > 50:
            score += 5
        return min(100, score)

    def _score_caption(self, caption: str, photo: Photo) -> float:
        """Score caption quality (0-100)."""
        if not caption:
            return 30  # Empty caption is bad

        score = 50.0

        # Length check — too short or too long is suboptimal
        length = len(caption)
        if 50 <= length <= 300:
            score += 15
        elif 300 < length <= 1000:
            score += 10
        elif length < 30:
            score -= 10

        # Hook strength
        first_line = caption.split("\n")[0]
        if len(first_line) <= 80:
            score += 10
        if "?" in first_line:
            score += 8
        if any(c.isdigit() for c in first_line[:50]):
            score += 5

        # Emotional words
        emotional = ["love", "paradise", "magic", "breathtaking", "grateful", "aloha"]
        if any(w in caption.lower() for w in emotional):
            score += 8

        # CTA presence
        cta_words = ["link in bio", "dm", "shop", "follow", "save", "tag", "comment"]
        if any(w in caption.lower() for w in cta_words):
            score += 7

        return max(0, min(100, score))

    def _score_hashtags(
        self,
        hashtags: list[str] | None,
        photo: Photo,
        platform: SocialPlatform,
    ) -> float:
        """Score hashtag mix quality (0-100)."""
        if not hashtags:
            return 25

        score = 50.0

        # Count check
        optimal_counts = {
            SocialPlatform.INSTAGRAM: 15,
            SocialPlatform.PINTEREST: 10,
            SocialPlatform.FACEBOOK: 5,
            SocialPlatform.TWITTER: 3,
        }
        optimal = optimal_counts.get(platform, 10)
        actual = len(hashtags)

        if actual == optimal:
            score += 15
        elif abs(actual - optimal) <= 3:
            score += 10
        elif actual > optimal + 5:
            score -= 10  # too many = spam penalty
        elif actual < 2:
            score -= 15  # too few

        # Variety check — are all hashtags unique?
        unique = set(h.lower().lstrip("#") for h in hashtags)
        if len(unique) < len(hashtags):
            score -= 5  # duplicates

        # Category relevance
        relevant_words = {
            PhotoCategory.OCEAN: ["ocean", "wave", "sea", "water", "pacific"],
            PhotoCategory.SUNSET: ["sunset", "golden", "sky", "dusk"],
            PhotoCategory.BEACH: ["beach", "sand", "shore", "coast"],
        }
        keywords = relevant_words.get(photo.category, [])
        if keywords:
            tag_text = " ".join(hashtags).lower()
            if any(kw in tag_text for kw in keywords):
                score += 10

        return max(0, min(100, score))

    def _score_timing(
        self,
        platform: SocialPlatform,
        post_time: datetime | None = None,
    ) -> float:
        """Score the timing of the post (0-100)."""
        if post_time is None:
            post_time = datetime.now()

        hour = post_time.hour
        day_of_week = post_time.weekday()  # 0=Monday, 6=Sunday

        # General optimal hours by platform
        optimal_hours = {
            SocialPlatform.INSTAGRAM: [7, 12, 17, 19, 21],
            SocialPlatform.FACEBOOK: [9, 12, 15, 17],
            SocialPlatform.PINTEREST: [14, 17, 20, 21],
            SocialPlatform.TWITTER: [8, 12, 17, 18],
        }
        platform_hours = optimal_hours.get(platform, [12, 17, 19])

        # Score based on how close to an optimal hour
        min_distance = min(abs(hour - h) for h in platform_hours)
        if min_distance == 0:
            score = 90
        elif min_distance <= 1:
            score = 80
        elif min_distance <= 2:
            score = 65
        elif min_distance <= 3:
            score = 50
        else:
            score = 35

        # Weekend boost for visual platforms
        if day_of_week >= 5:  # Saturday/Sunday
            if platform in (SocialPlatform.INSTAGRAM, SocialPlatform.PINTEREST):
                score += 5
        else:
            # Mid-week is good for Twitter/Facebook
            if platform in (SocialPlatform.TWITTER, SocialPlatform.FACEBOOK) and 1 <= day_of_week <= 3:
                score += 5

        # Use scheduler data if available
        if self._scheduler:
            try:
                # Check if scheduler has better data for this slot
                slot_score = self._scheduler.get_slot_score(platform, post_time)
                if slot_score and slot_score > 0:
                    # Blend scheduler data with heuristics
                    score = score * 0.5 + min(100, slot_score * 20) * 0.5
            except Exception:
                pass

        return min(100, score)

    def _score_category_history(
        self,
        category: PhotoCategory,
        platform: SocialPlatform,
    ) -> tuple[float, float]:
        """Score based on historical performance of this category.

        Returns (score 0-100, confidence 0-100).
        """
        if not self._attribution:
            # No historical data — neutral score, low confidence
            return (50.0, 20.0)

        try:
            report = self._attribution.export_report()
            by_category = report.get("by_category", {})

            if category.value in by_category:
                cat_data = by_category[category.value]
                revenue = cat_data.get("revenue", 0)
                conversions = cat_data.get("conversions", 0)

                if conversions > 0:
                    # Has real data
                    score = min(100, 40 + conversions * 10)
                    confidence = min(90, 30 + conversions * 5)
                    return (score, confidence)
        except Exception:
            pass

        return (50.0, 25.0)

    def _score_recency(self, photo: Photo, platform: SocialPlatform) -> float:
        """Check if similar content was posted recently (penalty if so)."""
        if not self._social:
            return 80  # No data, assume fine

        try:
            posts = self._social.list_posts(limit=50)
            recent_similar = 0
            now = datetime.now()

            for post in posts:
                if post.platform != platform:
                    continue
                if not post.posted_time:
                    continue
                days_ago = (now - post.posted_time).days
                if days_ago > 7:
                    continue
                # Check if it\'s the same photo or category
                if post.photo_id == photo.id:
                    recent_similar += 2  # Same photo posted recently = big penalty
                elif post.photo_id:
                    # Check category match (would need inventory lookup)
                    pass

            if recent_similar == 0:
                return 90
            elif recent_similar <= 2:
                return 60
            else:
                return 30
        except Exception:
            return 80

    def _estimate_engagement(self, score: float, platform: SocialPlatform) -> int:
        """Convert a prediction score to estimated engagement count."""
        # Base engagement by platform (mock estimates)
        base_engagement = {
            SocialPlatform.INSTAGRAM: 150,
            SocialPlatform.FACEBOOK: 80,
            SocialPlatform.PINTEREST: 50,
            SocialPlatform.TWITTER: 30,
        }
        base = base_engagement.get(platform, 100)
        return int(base * (score / 50.0))  # 50 = neutral, scales up/down

    def _generate_recommendation(
        self,
        score: float,
        confidence: float,
        factors: dict[str, float],
    ) -> str:
        """Generate a human-readable recommendation."""
        if score >= 75:
            action = "Post with confidence — this is a strong candidate."
        elif score >= 60:
            action = "Good candidate. Consider the suggestions below to boost further."
        elif score >= 45:
            action = "Moderate candidate. Review the weak factors before posting."
        else:
            action = "Weak candidate. Address the issues below before posting."

        # Find weakest factor
        weakest = min(factors.items(), key=lambda x: x[1])
        suggestions = []
        if weakest[1] < 50:
            suggestion_map = {
                "photo_score": "Try a different photo or adjust the crop.",
                "caption_quality": "Rewrite the caption with a stronger hook.",
                "hashtag_quality": "Research better hashtags with more variety.",
                "timing_score": "Schedule for a better time slot.",
                "category_history": "This category hasn\'t performed well — try a different angle.",
                "recency_penalty": "You posted similar content recently — wait a day or two.",
            }
            suggestion = suggestion_map.get(weakest[0], "Review the weakest factor.")
            suggestions.append(suggestion)

        if confidence < 40:
            suggestions.append("Low confidence — not enough historical data for this prediction.")

        result = action
        if suggestions:
            result += " " + " ".join(suggestions)
        return result

    # ──────────────────── Prediction Tracking ─────────────────────

    def _save_prediction(self, prediction: dict) -> None:
        # Ensure unique ID — add a counter in case of same-second predictions
        self._pred_counter = getattr(self, "_pred_counter", 0) + 1
        pred_id = f"{prediction['prediction_id']}-{self._pred_counter}"
        prediction["prediction_id"] = pred_id  # update so caller has the real ID
        self._conn.execute(
            """INSERT OR REPLACE INTO predictions
               (id, photo_id, platform, predicted_score, predicted_engagement,
                confidence, factors_json, actual_engagement, created_at, resolved_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)""",
            (
                pred_id,
                prediction["photo_id"],
                prediction["platform"],
                prediction["predicted_score"],
                prediction["predicted_engagement"],
                prediction["confidence"],
                json.dumps(prediction["factors"]),
                prediction["predicted_at"],
            ),
        )
        self._conn.commit()

    def resolve_prediction(
        self,
        prediction_id: str,
        actual_engagement: int,
    ) -> bool:
        """Record the actual engagement outcome for a prediction."""
        cursor = self._conn.execute(
            "UPDATE predictions SET actual_engagement = ?, resolved_at = ? WHERE id = ?",
            (actual_engagement, datetime.now().isoformat(), prediction_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def get_prediction_accuracy(self) -> dict:
        """Calculate prediction accuracy from resolved predictions."""
        rows = self._conn.execute(
            """SELECT predicted_engagement, actual_engagement, confidence
               FROM predictions
               WHERE actual_engagement IS NOT NULL""",
        ).fetchall()

        if not rows:
            return {"count": 0, "avg_error_pct": 0, "high_confidence_accuracy": 0}

        errors = []
        high_conf_errors = []
        for row in rows:
            predicted = row["predicted_engagement"]
            actual = row["actual_engagement"]
            if actual > 0:
                error = abs(predicted - actual) / actual
                errors.append(error)
                if row["confidence"] >= 60:
                    high_conf_errors.append(error)

        avg_error = sum(errors) / len(errors) if errors else 0
        hc_accuracy = (1 - sum(high_conf_errors) / len(high_conf_errors)) if high_conf_errors else 0

        return {
            "count": len(rows),
            "avg_error_pct": round(avg_error * 100, 1),
            "high_confidence_accuracy": round(hc_accuracy * 100, 1),
        }

    def get_prediction_history(self, limit: int = 20) -> list[dict]:
        """Get recent predictions."""
        rows = self._conn.execute(
            "SELECT * FROM predictions ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            d["factors"] = json.loads(d.get("factors_json", "{}"))
            del d["factors_json"]
            results.append(d)
        return results

    def close(self) -> None:
        self._conn.close()
