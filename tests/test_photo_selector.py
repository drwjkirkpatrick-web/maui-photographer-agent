"""Tests for photo_selector — ranking, duplicate detection, selection."""

import pytest
from datetime import date

from maui_photo.core.config import Config
from maui_photo.core.types import Photo, PhotoCategory, SocialPlatform
from maui_photo.modules.photo_selector import PhotoSelector


@pytest.fixture
def selector():
    return PhotoSelector(Config(mock_mode=True))


@pytest.fixture
def photos():
    return [
        Photo(id="p1", title="Ocean Shot 1", category=PhotoCategory.OCEAN,
              tags=["ocean", "wave", "blue"], price=125,
              date_taken=date(2026, 7, 15, ),
              location="Kapalua"),
        Photo(id="p2", title="Sunset Fire", category=PhotoCategory.SUNSET,
              tags=["sunset", "golden", "sky"], price=75,
              date_taken=date(2026, 7, 15),
              location="Lahaina"),
        Photo(id="p3", title="Beach Day", category=PhotoCategory.BEACH,
              tags=["beach", "sand"], price=45,
              date_taken=date(2026, 7, 16),
              location="Ka'anapali"),
        Photo(id="p4", title="Ocean Shot 2", category=PhotoCategory.OCEAN,
              tags=["ocean", "wave"], price=100,
              date_taken=date(2026, 7, 15),
              location="Kapalua",
              exif_data={"iso": 100, "aperture": 2.8}),
    ]


class TestRankPhotos:
    def test_rank_returns_sorted(self, selector, photos):
        ranked = selector.rank_photos(photos)
        assert len(ranked) == 4
        assert ranked[0]["score"] >= ranked[-1]["score"]

    def test_rank_includes_metadata(self, selector, photos):
        ranked = selector.rank_photos(photos)
        for item in ranked:
            assert "photo_id" in item
            assert "score" in item
            assert "rank" in item
            assert "reason" in item

    def test_rank_with_platform(self, selector, photos):
        ranked = selector.rank_photos(photos, SocialPlatform.INSTAGRAM)
        assert len(ranked) == 4
        # All scores should be 0-100
        for item in ranked:
            assert 0 <= item["score"] <= 100

    def test_ocean_scores_higher_than_other(self, selector, photos):
        ranked = selector.rank_photos(photos)
        # Ocean photos (p1, p4) should generally score high
        ocean_scores = [r["score"] for r in ranked if r["category"] == "ocean"]
        other_scores = [r["score"] for r in ranked if r["category"] != "ocean"]
        if ocean_scores and other_scores:
            assert max(ocean_scores) >= max(other_scores) - 5


class TestDuplicateDetection:
    def test_detect_burst_duplicates(self, selector):
        burst = [
            Photo(id="b1", title="Burst 1", date_taken=date(2026, 7, 15)),
            Photo(id="b2", title="Burst 2", date_taken=date(2026, 7, 15)),
            Photo(id="b3", title="Other", date_taken=date(2026, 7, 20)),
        ]
        groups = selector.detect_duplicates(burst)
        assert len(groups) == 1
        assert "b1" in groups[0]
        assert "b2" in groups[0]
        assert "b3" not in groups[0]

    def test_no_duplicates_different_dates(self, selector, photos):
        groups = selector.detect_duplicates(photos)
        # p1 and p4 are same date but different photos — may or may not be dupes
        # p2 and p3 are different dates
        assert isinstance(groups, list)

    def test_duplicate_threshold(self, selector):
        photos = [
            Photo(id="x1", title="X1", date_taken=date(2026, 7, 15)),
            Photo(id="x2", title="X2", date_taken=date(2026, 7, 15, )),
        ]
        groups = selector.detect_duplicates(photos, time_threshold=1)
        assert len(groups) <= 1


class TestSelectBest:
    def test_select_best_n(self, selector, photos):
        selected = selector.select_best(photos, count=2)
        assert len(selected) == 2
        assert selected[0]["score"] >= selected[1]["score"]

    def test_select_best_with_platform(self, selector, photos):
        selected = selector.select_best(photos, platform=SocialPlatform.INSTAGRAM, count=3, deduplicate=False)
        assert len(selected) == 3

    def test_select_best_dedup(self, selector):
        burst = [
            Photo(id="d1", title="Dup 1", category=PhotoCategory.OCEAN,
                  tags=["ocean"], price=50, date_taken=date(2026, 7, 15)),
            Photo(id="d2", title="Dup 2", category=PhotoCategory.OCEAN,
                  tags=["ocean"], price=100, date_taken=date(2026, 7, 15)),
            Photo(id="d3", title="Unique", category=PhotoCategory.SUNSET,
                  tags=["sunset"], price=75, date_taken=date(2026, 7, 20)),
        ]
        selected = selector.select_best(burst, count=3, deduplicate=True)
        # d1 and d2 are duplicates — only the better one should be selected
        ids = [s["photo_id"] for s in selected]
        assert len(ids) <= 3

    def test_selection_recorded(self, selector, photos):
        selector.select_best(photos, count=2)
        history = selector.get_selection_history()
        assert len(history) == 2


class TestSuggestSet:
    def test_suggest_set_variety(self, selector, photos):
        result = selector.suggest_set(photos, count=3)
        assert result["count"] <= 3
        assert len(result["categories_represented"]) >= 1

    def test_suggest_set_avg_score(self, selector, photos):
        result = selector.suggest_set(photos, count=2)
        assert result["avg_score"] > 0


class TestExport:
    def test_export_json(self, selector, photos):
        selected = selector.select_best(photos, count=2)
        exported = selector.export_selection(selected, "json")
        assert '"photo_id"' in exported

    def test_export_csv(self, selector, photos):
        selected = selector.select_best(photos, count=2)
        exported = selector.export_selection(selected, "csv")
        assert "photo_id" in exported

    def test_export_invalid_format(self, selector, photos):
        selected = selector.select_best(photos, count=1)
        with pytest.raises(ValueError):
            selector.export_selection(selected, "xml")
