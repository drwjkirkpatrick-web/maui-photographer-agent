"""Viral scheduler for the Maui Photographer Agent.

WHY: Going viral isn't luck — it's a function of posting the RIGHT content at
the RIGHT time on the RIGHT platform, consistently, and learning from what
works. This module optimizes the posting schedule using engagement and
attribution data.

LEARNING APPROACH:
    We use Exponential Moving Average (EMA) to score time slots — no external
    ML dependencies, works on ARM64/Jetson. EMA adapts quickly to recent
    changes (e.g., a new audience demographic) while still benefiting from
    historical data.

    The scheduler tracks:
    - Which hours of the day get the most engagement (per platform)
    - Which days of the week perform best
    - Which photo categories go viral most often
    - Which platforms are trending up vs. down

VIRAL SCORE:
    A composite metric (0-100) that combines:
    - Engagement velocity (how fast likes/comments are accumulating)
    - Share rate (shares relative to total engagement)
    - Reach growth (is each post reaching more people than the last?)

    A viral score > 70 indicates viral potential. The scheduler prioritizes
    high-scoring content for prime time slots.

DAILY WORKFLOW:
    1. Pull latest engagement data from SocialMediaManager
    2. Update time-slot scores using EMA
    3. Score upcoming photos using CurationEngine
    4. Generate a 7-day content calendar
    5. Auto-schedule approved posts

NOTE: The scheduler does NOT auto-post without approval (unless the
    photographer explicitly enables auto-approve). It generates a calendar
    for the dashboard, where the photographer approves or rejects.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, date, time, timedelta
from typing import Any, Optional, TYPE_CHECKING

from maui_photo.core.config import Config, PostingSchedule
from maui_photo.core.types import (
    EngagementMetrics, Photo, PhotoCategory, SocialPlatform, SocialPost,
)

if TYPE_CHECKING:
    from maui_photo.modules.attribution import AttributionTracker
    from maui_photo.modules.curation import CurationEngine
    from maui_photo.modules.social_media import SocialMediaManager

logger = logging.getLogger(__name__)


# EMA alpha — how quickly the model adapts to new data.
# Higher alpha = more weight on recent data (faster adaptation, less stable)
# Lower alpha = more weight on historical data (slower adaptation, more stable)
# 0.3 is a good balance for social media (adapts within ~1 week)
DEFAULT_EMA_ALPHA = 0.3


@dataclass
class TimeSlotScore:
    """Score for a specific hour-of-week (day + hour) on a platform."""
    day_of_week: int = 0   # 0=Monday, 6=Sunday
    hour: int = 12
    platform: str = "instagram"
    ema_score: float = 50.0   # 0-100, starts neutral
    sample_count: int = 0     # how many data points have been observed

    @property
    def is_prime_time(self) -> bool:
        """Prime time = high-engagement window (5-8pm local)."""
        return 17 <= self.hour <= 20


@dataclass
class ContentCalendarEntry:
    """One entry in the recommended content calendar."""
    date: date
    time_slot: str            # "17:00"
    platform: str
    photo_id: str
    photo_title: str
    category: str
    caption: str
    hashtags: list[str]
    predicted_score: float    # 0-100, predicted engagement
    approved: bool = False


class ViralScheduler:
    """Learns optimal posting times and generates content calendars.

    The scheduler uses EMA to track which time slots perform best on each
    platform, and combines this with the CurationEngine's photo scores to
    produce a 7-day content calendar.
    """

    def __init__(self, config: Config):
        self.config = config
        self._alpha = DEFAULT_EMA_ALPHA

        # Connected modules (set by orchestrator)
        self._attribution: "AttributionTracker | None" = None
        self._curation: "CurationEngine | None" = None
        self._social: "SocialMediaManager | None" = None

        # Time-slot scores: {platform: {(day, hour): TimeSlotScore}}
        self._slot_scores: dict[str, dict[tuple[int, int], TimeSlotScore]] = defaultdict(dict)

        # Initialize with config's optimal hours as starting scores
        self._init_default_scores()

    def _init_default_scores(self) -> None:
        """Initialize time-slot scores with config's optimal hours.

        WHY: Before we have real data, we start with the photographer's
        configured optimal posting hours (default: 7am, noon, 5pm, 7pm HST).
        These get adjusted as real engagement data comes in.
        """
        optimal_hours = self.config.posting_schedule.optimal_hours

        for platform in ["instagram", "facebook", "pinterest", "twitter"]:
            for day in range(7):
                for hour in range(24):
                    score = TimeSlotScore(
                        day_of_week=day,
                        hour=hour,
                        platform=platform,
                        ema_score=70.0 if hour in optimal_hours else 30.0,
                        sample_count=0,
                    )
                    self._slot_scores[platform][(day, hour)] = score

    def set_attribution_tracker(self, tracker: "AttributionTracker") -> None:
        self._attribution = tracker

    def set_curation_engine(self, engine: "CurationEngine") -> None:
        self._curation = engine

    def set_social_manager(self, mgr: "SocialMediaManager") -> None:
        self._social = mgr

    # ──────────────────── Time Slot Scoring ─────────────────────────

    def score_time_slot(self, platform: SocialPlatform, dt: datetime) -> float:
        """Get the current EMA score for a specific time slot.

        Returns a 0-100 score. Higher = better time to post.
        """
        key = (dt.weekday(), dt.hour)
        platform_name = platform.value
        slot = self._slot_scores[platform_name].get(key)
        if slot is None:
            return 50.0  # neutral default
        return slot.ema_score

    def learn_from_post(
        self,
        platform: SocialPlatform,
        post_time: datetime,
        engagement: EngagementMetrics,
    ) -> None:
        """Update the time-slot model after observing a post's engagement.

        This is the core learning loop: each post's engagement updates the
        EMA score for its time slot, making future predictions more accurate.
        """
        key = (post_time.weekday(), post_time.hour)
        platform_name = platform.value

        # Calculate engagement score (0-100)
        eng_score = self._engagement_to_score(engagement)

        slot = self._slot_scores[platform_name].get(key)
        if slot is None:
            slot = TimeSlotScore(
                day_of_week=key[0], hour=key[1],
                platform=platform_name, ema_score=50.0,
            )
            self._slot_scores[platform_name][key] = slot

        # EMA update: new_score = alpha * observation + (1-alpha) * old_score
        slot.ema_score = (self._alpha * eng_score +
                          (1 - self._alpha) * slot.ema_score)
        slot.sample_count += 1

        logger.debug("Updated slot %s %s: score=%.1f (samples=%d)",
                     platform_name, key, slot.ema_score, slot.sample_count)

    def _engagement_to_score(self, engagement: EngagementMetrics) -> float:
        """Convert engagement metrics to a 0-100 score.

        Factors:
        - Engagement rate (engagement / reach) — most important
        - Absolute engagement (likes + comments + shares + saves)
        - Share rate (shares / total engagement) — shares drive virality
        - Save rate (saves / total engagement) — saves indicate purchase intent
        """
        if engagement.reach <= 0:
            return 30.0  # low score for no reach

        # Engagement rate (0-10% typical, capped at 15%)
        eng_rate = min(engagement.engagement_rate, 0.15)
        rate_score = (eng_rate / 0.15) * 40  # 40 points max

        # Absolute engagement (log scale — diminishing returns)
        total_eng = engagement.total_engagement
        if total_eng > 0:
            abs_score = min(math.log10(total_eng + 1) * 15, 30)  # 30 points max
        else:
            abs_score = 0

        # Share rate (shares drive viral spread)
        share_rate = engagement.shares / max(engagement.total_engagement, 1)
        share_score = min(share_rate * 100, 15)  # 15 points max

        # Save rate (saves = purchase intent for photography)
        save_rate = engagement.saves / max(engagement.total_engagement, 1)
        save_score = min(save_rate * 100, 15)  # 15 points max

        return min(rate_score + abs_score + share_score + save_score, 100.0)

    # ──────────────────── Optimal Slots ─────────────────────────────

    def optimal_posting_slots(
        self,
        platform: SocialPlatform,
        target_date: date | None = None,
        top_n: int = 4,
    ) -> list[dict]:
        """Get the top-N best time slots for a platform on a given date.

        Returns list of dicts: [{hour, score, is_prime_time}, ...]
        sorted by score descending.
        """
        target_date = target_date or date.today()
        day_of_week = target_date.weekday()
        platform_name = platform.value

        slots = []
        for hour in range(24):
            key = (day_of_week, hour)
            slot = self._slot_scores[platform_name].get(key)
            if slot:
                slots.append({
                    "hour": hour,
                    "time": f"{hour:02d}:00",
                    "score": round(slot.ema_score, 1),
                    "is_prime_time": slot.is_prime_time,
                    "sample_count": slot.sample_count,
                })

        slots.sort(key=lambda x: x["score"], reverse=True)
        return slots[:top_n]

    # ──────────────────── Viral Score ───────────────────────────────

    def viral_score(
        self,
        platform: SocialPlatform,
        post_id: str,
    ) -> float:
        """Calculate a viral score (0-100) for a post.

        Requires engagement trend data from the attribution tracker.
        If no trend data available, returns 0.
        """
        if self._attribution is None:
            return 0.0

        trend = self._attribution.get_engagement_trend(post_id, days=7)
        if len(trend) < 2:
            return 0.0

        # Calculate engagement velocity (growth rate between snapshots)
        velocities = []
        for i in range(1, len(trend)):
            prev_eng = (trend[i-1]["likes"] + trend[i-1]["comments"] +
                       trend[i-1]["shares"] + trend[i-1]["saves"])
            curr_eng = (trend[i]["likes"] + trend[i]["comments"] +
                       trend[i]["shares"] + trend[i]["saves"])
            if prev_eng > 0:
                velocity = (curr_eng - prev_eng) / prev_eng
                velocities.append(velocity)

        if not velocities:
            return 0.0

        # Average velocity
        avg_velocity = sum(velocities) / len(velocities)

        # Share rate from latest data point
        latest = trend[-1]
        total_eng = (latest["likes"] + latest["comments"] +
                    latest["shares"] + latest["saves"])
        share_rate = latest["shares"] / max(total_eng, 1)

        # Composite score
        # Velocity > 0.5 (50% growth per snapshot) = high viral potential
        velocity_score = min(avg_velocity * 50, 50)  # 50 points max
        share_score = min(share_rate * 200, 30)       # 30 points max
        reach_score = min(latest["reach"] / 100, 20)  # 20 points max

        return min(velocity_score + share_score + reach_score, 100.0)

    # ──────────────────── Content Calendar ──────────────────────────

    def recommend_content_calendar(
        self,
        photos: list[Photo],
        days: int = 7,
        platforms: list[SocialPlatform] | None = None,
    ) -> list[ContentCalendarEntry]:
        """Generate a 7-day content calendar.

        Combines:
        - Best time slots (from EMA model)
        - Best photos (from CurationEngine scoring)
        - Platform diversity (don't post everything to one platform)

        Returns a list of ContentCalendarEntry objects sorted by date+time.
        """
        if self._curation is None:
            logger.warning("No curation engine connected, using basic scoring")
            # Fallback: just pick photos in order
            scored_photos = [(50.0, p) for p in photos]
        else:
            scored_photos = [(self._curation.score_photo(p), p) for p in photos]
            scored_photos.sort(key=lambda x: x[0], reverse=True)

        if platforms is None:
            platforms = [SocialPlatform.INSTAGRAM, SocialPlatform.FACEBOOK,
                         SocialPlatform.PINTEREST]
            # Only include platforms that are configured
            if self._social:
                platforms = list(self._social.adapters.keys())[:3]

        posts_per_day = self.config.posting_schedule.posts_per_day
        entries: list[ContentCalendarEntry] = []
        today = date.today()
        photo_idx = 0

        for day_offset in range(days):
            target_date = today + timedelta(days=day_offset)

            for platform in platforms:
                # Get top time slots for this platform on this day
                slots = self.optimal_posting_slots(platform, target_date, top_n=posts_per_day)

                for slot in slots:
                    if photo_idx >= len(scored_photos):
                        photo_idx = 0  # Cycle through photos if we run out

                    score, photo = scored_photos[photo_idx]
                    photo_idx += 1

                    # Generate caption and hashtags via curation
                    if self._curation:
                        caption = self._curation.suggest_caption(photo, platform)
                        hashtags = self._curation.suggest_hashtags(photo, platform)
                    else:
                        caption = f"Maui photography: {photo.title}"
                        hashtags = ["#maui", "#mauiphotography"]

                    # Predicted score = photo score * time slot score / 100
                    predicted = (score * slot["score"]) / 100

                    entries.append(ContentCalendarEntry(
                        date=target_date,
                        time_slot=slot["time"],
                        platform=platform.value,
                        photo_id=photo.id,
                        photo_title=photo.title,
                        category=photo.category.value,
                        caption=caption,
                        hashtags=hashtags,
                        predicted_score=round(predicted, 1),
                    ))

        # Sort by date and time
        entries.sort(key=lambda e: (e.date, e.time_slot))
        return entries

    # ──────────────────── Strategy Adjustment ───────────────────────

    def adjust_strategy(self) -> dict:
        """Analyze recent performance and recommend strategy adjustments.

        Returns dict with:
        - best_platform: which platform is trending up
        - best_times: top 3 time slots across all platforms
        - best_categories: which photo categories perform best
        - recommendations: list of actionable recommendations
        """
        recommendations: list[str] = []
        best_platform = None
        best_times: list[dict] = []
        best_categories: list[str] = []

        # Find best platform by average slot score
        platform_avgs = {}
        for platform_name, slots in self._slot_scores.items():
            if slots:
                avg = sum(s.ema_score for s in slots.values()) / len(slots)
                platform_avgs[platform_name] = avg

        if platform_avgs:
            best_platform = max(platform_avgs, key=lambda k: platform_avgs[k])
            recommendations.append(
                f"Focus on {best_platform} — highest average engagement scores"
            )

        # Find top time slots across all platforms
        all_slots = []
        for platform_name, slots in self._slot_scores.items():
            for key, slot in slots.items():
                if slot.sample_count > 0:  # Only consider slots with data
                    all_slots.append({
                        "platform": platform_name,
                        "day": key[0],
                        "hour": key[1],
                        "score": slot.ema_score,
                    })

        all_slots.sort(key=lambda x: x["score"], reverse=True)
        best_times = all_slots[:3]

        if best_times:
            days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            for bt in best_times:
                recommendations.append(
                    f"Post on {bt['platform']} at {days[bt['day']]} {bt['hour']:02d}:00 "
                    f"(score: {bt['score']:.1f})"
                )

        # Category performance from attribution
        if self._attribution:
            cat_roi = self._attribution.category_roi()
            if cat_roi:
                # Sort by revenue descending
                sorted_cats = sorted(cat_roi.items(), key=lambda x: x[1], reverse=True)
                best_categories = [c[0] for c in sorted_cats[:3]]
                if best_categories:
                    recommendations.append(
                        f"Top performing categories: {', '.join(best_categories)}"
                    )

        return {
            "best_platform": best_platform,
            "best_times": best_times,
            "best_categories": best_categories,
            "recommendations": recommendations,
        }

    def auto_schedule(
        self,
        photos: list[Photo],
        days: int = 7,
    ) -> list[ContentCalendarEntry]:
        """Generate and return the auto-scheduled content calendar.

        NOTE: Posts are NOT auto-posted. They are returned for approval
        via the dashboard. The photographer approves/rejects each entry.
        """
        calendar = self.recommend_content_calendar(photos, days)
        logger.info("Generated %d-day calendar with %d entries", days, len(calendar))
        return calendar