"""Tests for the PhotoAdvisor technical-advisor module.

WHY: The advisor is a pure-knowledge-base object (no external calls), so every
method should return deterministic, well-structured data. These tests lock in:
  - The shape of returned dicts/lists (so downstream callers don't break).
  - Condition-driven refinement (golden hour changes ISO/WB, fast motion
    changes shutter speed, etc.).
  - Budget filtering on lens recommendations.
  - Keyword-matching behavior in answer_question() and troubleshoot().
  - Maui-specific safety notes are always present in shooting advice.
  - The exposure triangle guide returns all three elements.

NOTE: Tests run in mock_mode=True per project convention. Mock mode does not
change PhotoAdvisor behavior (the knowledge base is static), but we pass it
for interface consistency with the rest of the test suite.
"""

import pytest

from maui_photo.core.config import Config
from maui_photo.core.types import PhotoCategory
from maui_photo.modules.photo_advisor import PhotoAdvisor


# ─────────────────────────── Fixtures ─────────────────────────────────────

@pytest.fixture
def advisor():
    """A PhotoAdvisor backed by a mock-mode config."""
    return PhotoAdvisor(Config(mock_mode=True, photographer_name="Test Photographer"))


# ─────────────────────── recommend_settings ───────────────────────────────

class TestRecommendSettings:
    """Camera-settings recommendations per category + conditions."""

    def test_ocean_category_returns_settings(self, advisor):
        """Ocean category should return a full settings dict with expected keys."""
        settings = advisor.recommend_settings(PhotoCategory.OCEAN)
        assert settings["aperture"] is not None
        assert settings["shutter_speed"] is not None
        assert settings["iso"] is not None

    def test_sunset_golden_hour_conditions(self, advisor):
        """Golden hour conditions should override ISO and white balance for sunset."""
        settings = advisor.recommend_settings(
            PhotoCategory.SUNSET, conditions={"light": "golden_hour"}
        )
        # Golden hour override sets ISO 100 and a warm white balance
        assert settings["iso"] == 100
        assert "cloudy" in settings["white_balance"].lower()
        # The notes should mention golden hour context (appended suffix)
        assert "golden hour" in settings["notes"].lower()

    def test_returns_required_keys(self, advisor):
        """recommend_settings must always return the six required keys."""
        settings = advisor.recommend_settings(PhotoCategory.BEACH)
        required_keys = {"aperture", "shutter_speed", "iso", "white_balance",
                         "shooting_mode", "notes"}
        assert required_keys.issubset(settings.keys()), (
            f"Missing keys: {required_keys - set(settings.keys())}"
        )

    def test_fast_motion_overrides_shutter(self, advisor):
        """Fast-motion condition should set a fast shutter speed."""
        settings = advisor.recommend_settings(
            PhotoCategory.WILDLIFE, conditions={"motion": "fast"}
        )
        # Fast motion override sets 1/2000; parse the numeric fraction to verify.
        shutter = settings["shutter_speed"]
        assert "2000" in shutter, f"Expected fast shutter, got {shutter}"

    def test_far_distance_widens_aperture_number(self, advisor):
        """Far subject distance should stop down (higher f-number) for deep DOF."""
        settings = advisor.recommend_settings(
            PhotoCategory.LANDSCAPE, conditions={"subject_distance": "far"}
        )
        # Far override sets f/11
        assert "11" in settings["aperture"], f"Expected f/11 for far subjects, got {settings['aperture']}"

    def test_unknown_category_falls_back_to_other(self, advisor):
        """An uncategorized enum should fall back to OTHER's baseline."""
        settings = advisor.recommend_settings(PhotoCategory.OTHER)
        assert settings["shooting_mode"] is not None
        assert "notes" in settings


# ───────────────────────── recommend_lens ─────────────────────────────────

class TestRecommendLens:
    """Lens recommendations with and without budget filtering."""

    def test_landscape_returns_multiple_lenses(self, advisor):
        """Landscape category should return a non-empty list of lens dicts."""
        lenses = advisor.recommend_lens(PhotoCategory.LANDSCAPE)
        assert len(lenses) >= 2
        # Each lens dict must have the required keys
        for lens in lenses:
            assert "focal_length" in lens
            assert "lens_type" in lens
            assert "why" in lens
            assert "budget_tier" in lens

    def test_budget_filter_returns_only_matching_tier(self, advisor):
        """budget='budget' should filter to only budget-tier lenses."""
        lenses = advisor.recommend_lens(PhotoCategory.WILDLIFE, budget="budget")
        assert len(lenses) >= 1
        for lens in lenses:
            assert lens["budget_tier"] == "budget", (
                f"Expected budget tier, got {lens['budget_tier']}"
            )

    def test_any_budget_returns_all_tiers(self, advisor):
        """budget='any' should return lenses across all tiers."""
        lenses = advisor.recommend_lens(PhotoCategory.PORTRAIT, budget="any")
        tiers = {lens["budget_tier"] for lens in lenses}
        # Portrait has budget, mid, and pro lenses in the knowledge base
        assert len(tiers) >= 2, f"Expected multiple budget tiers, got {tiers}"


# ─────────────────────── composition_tips ─────────────────────────────────

class TestCompositionTips:
    """Composition tips per category."""

    def test_beach_tips_are_specific(self, advisor):
        """Beach composition tips should mention beach-relevant guidance."""
        tips = advisor.composition_tips(PhotoCategory.BEACH)
        assert len(tips) >= 3
        # At least one tip should reference beach-specific elements
        combined = " ".join(tips).lower()
        assert any(word in combined for word in ["sand", "shore", "beach", "tide"]), (
            "Beach tips should reference beach elements"
        )

    @pytest.mark.parametrize("category", [
        PhotoCategory.OCEAN,
        PhotoCategory.SUNSET,
        PhotoCategory.BEACH,
        PhotoCategory.LANDSCAPE,
        PhotoCategory.WILDLIFE,
        PhotoCategory.PORTRAIT,
        PhotoCategory.OTHER,
    ])
    def test_non_empty_tips_for_every_category(self, advisor, category):
        """Every category must return a non-empty list of tips."""
        tips = advisor.composition_tips(category)
        assert len(tips) > 0, f"No tips returned for {category}"
        # Each tip should be a non-empty string
        for tip in tips:
            assert isinstance(tip, str) and len(tip.strip()) > 0


# ─────────────────────── maui_shooting_advice ─────────────────────────────

class TestMauiShootingAdvice:
    """Maui-specific shooting advice keyed by location."""

    def test_kapalua_returns_specific_advice(self, advisor):
        """Kapalua location should return Kapalua-specific best_time guidance."""
        advice = advisor.maui_shooting_advice("Kapalua")
        assert "best_time" in advice
        # Kapalua advice should reference Honolua Bay or Kapalua Bay
        combined = " ".join(str(v) for v in advice.values()).lower()
        assert "kapalua" in combined or "honolua" in combined, (
            "Kapalua advice should reference the location"
        )

    def test_advice_includes_safety_notes(self, advisor):
        """Every advice dict must include a non-empty safety_notes field."""
        advice = advisor.maui_shooting_advice("Kapalua")
        assert "safety_notes" in advice
        assert isinstance(advice["safety_notes"], str)
        assert len(advice["safety_notes"]) > 20, "safety_notes should be substantive"

    def test_advice_has_all_required_keys(self, advisor):
        """maui_shooting_advice must return all six required keys."""
        advice = advisor.maui_shooting_advice("Haleakala")
        required = {"best_time", "access_info", "tide_considerations",
                    "wind_considerations", "safety_notes", "gear_recommendations"}
        assert required.issubset(advice.keys()), (
            f"Missing keys: {required - set(advice.keys())}"
        )

    def test_unknown_location_falls_back_to_general(self, advisor):
        """An unrecognized location should return general Maui advice."""
        advice = advisor.maui_shooting_advice("Nowhere Special")
        assert "best_time" in advice
        # General advice should still be substantive
        assert len(advice["safety_notes"]) > 20

    def test_empty_location_returns_general_advice(self, advisor):
        """An empty location string should return general Maui advice."""
        advice = advisor.maui_shooting_advice("")
        assert "safety_notes" in advice
        assert len(advice["gear_recommendations"]) > 0


# ────────────────────────── answer_question ───────────────────────────────

class TestAnswerQuestion:
    """Keyword-matching Q&A responder."""

    def test_aperture_question(self, advisor):
        """A question about aperture should return aperture-specific guidance."""
        answer = advisor.answer_question("What is aperture and how does it affect depth of field?")
        assert "f-stop" in answer.lower() or "aperture" in answer.lower()
        assert "depth of field" in answer.lower() or "bokeh" in answer.lower()

    def test_shutter_speed_question(self, advisor):
        """A question about shutter speed should return shutter-specific guidance."""
        answer = advisor.answer_question("How do I freeze motion? What shutter speed should I use?")
        assert "shutter" in answer.lower()
        assert "motion" in answer.lower() or "freeze" in answer.lower()

    def test_iso_question(self, advisor):
        """A question about ISO should return ISO-specific guidance."""
        answer = advisor.answer_question("What does ISO do? When should I raise it?")
        assert "iso" in answer.lower()
        assert "noise" in answer.lower() or "grain" in answer.lower()

    def test_unknown_topic_returns_guidance(self, advisor):
        """A question that matches no topic should return a general guidance message."""
        answer = advisor.answer_question("What's the best pizza restaurant in Maui?")
        # Should be a non-empty, helpful fallback — not an empty string
        assert len(answer) > 50
        # Should suggest asking about a known topic or the exposure triangle
        assert "exposure" in answer.lower() or "aperture" in answer.lower() or "guidance" in answer.lower()

    def test_nd_filter_question(self, advisor):
        """A question about ND filters should return ND-specific guidance."""
        answer = advisor.answer_question("When should I use an ND filter?")
        assert "nd" in answer.lower() or "neutral density" in answer.lower()

    def test_empty_question_returns_guidance(self, advisor):
        """An empty question should return the general guidance fallback."""
        answer = advisor.answer_question("")
        assert len(answer) > 20


# ────────────────────────── gear_checklist ────────────────────────────────

class TestGearChecklist:
    """Session- and category-tuned gear checklists."""

    def test_beach_session_checklist(self, advisor):
        """A beach session checklist should include base + beach-specific items."""
        checklist = advisor.gear_checklist(session_type="beach")
        assert len(checklist) >= 10
        # Base items should be present
        assert any("polarizing" in item.lower() for item in checklist), (
            "Beach checklist should include a polarizing filter"
        )
        # Beach-specific items should be present
        assert any("nd" in item.lower() or "waterproof" in item.lower() for item in checklist), (
            "Beach checklist should include ND filter or waterproof gear"
        )

    def test_checklist_is_deduplicated(self, advisor):
        """The checklist should not contain duplicate items."""
        checklist = advisor.gear_checklist(
            category=PhotoCategory.OCEAN, session_type="beach"
        )
        assert len(checklist) == len(set(checklist)), "Checklist has duplicates"

    def test_category_adds_extras(self, advisor):
        """Adding a wildlife category should add wildlife-specific gear."""
        base = advisor.gear_checklist(session_type="beach")
        with_cat = advisor.gear_checklist(
            category=PhotoCategory.WILDLIFE, session_type="beach"
        )
        assert len(with_cat) >= len(base), "Category additions should not shrink the list"

    def test_unknown_session_type_still_returns_base(self, advisor):
        """An unknown session type should still return the base checklist."""
        checklist = advisor.gear_checklist(session_type="nonexistent_session")
        assert len(checklist) >= 8, "Base checklist should always be present"


# ─────────────────────────── troubleshoot ─────────────────────────────────

class TestTroubleshoot:
    """Problem-keyword-matching troubleshooter."""

    def test_blurry_photos_diagnosis(self, advisor):
        """'My photos are blurry' should return a blur-focused diagnosis."""
        answer = advisor.troubleshoot("My photos keep coming out blurry and soft")
        assert "blur" in answer.lower() or "shake" in answer.lower() or "focus" in answer.lower()
        # Should mention at least one of the three causes
        assert any(cause in answer.lower() for cause in ["camera shake", "focus", "motion"])

    def test_overexposed_sky_diagnosis(self, advisor):
        """'The sky is blown out' should return an overexposure diagnosis."""
        answer = advisor.troubleshoot("The sky in my sunset photos is blown out and white")
        assert "overexpos" in answer.lower() or "blown" in answer.lower() or "highlight" in answer.lower()
        # Should mention at least one fix
        assert any(fix in answer.lower() for fix in ["exposure compensation", "histogram", "graduated", "raw"])

    def test_noisy_images_diagnosis(self, advisor):
        """'Images are too dark and noisy' should return an underexposure/noise diagnosis."""
        answer = advisor.troubleshoot("My low-light photos are too dark and full of noise")
        assert "underexpos" in answer.lower() or "noise" in answer.lower() or "iso" in answer.lower()

    def test_unknown_problem_returns_guidance(self, advisor):
        """An unmatched problem should return a general troubleshooting prompt."""
        answer = advisor.troubleshoot("My camera makes a weird beeping sound")
        assert len(answer) > 50
        # Should list known problem types to help the user rephrase
        assert "blurry" in answer.lower() or "known" in answer.lower()

    def test_empty_problem_returns_guidance(self, advisor):
        """An empty problem string should return the general troubleshooting fallback."""
        answer = advisor.troubleshoot("")
        assert len(answer) > 20


# ─────────────────────── exposure_triangle_guide ──────────────────────────

class TestExposureTriangleGuide:
    """Structured exposure-triangle reference."""

    def test_returns_all_three_elements(self, advisor):
        """The guide must include aperture, shutter_speed, and iso entries."""
        guide = advisor.exposure_triangle_guide()
        assert "aperture" in guide
        assert "shutter_speed" in guide
        assert "iso" in guide

    def test_each_element_has_required_fields(self, advisor):
        """Each element dict should have name, definition, and creative_effect."""
        guide = advisor.exposure_triangle_guide()
        required_fields = {"name", "definition", "creative_effect"}
        for element in ["aperture", "shutter_speed", "iso"]:
            assert required_fields.issubset(guide[element].keys()), (
                f"{element} missing fields: {required_fields - set(guide[element].keys())}"
            )

    def test_relationship_field_present(self, advisor):
        """The guide should explain the relationship between the three settings."""
        guide = advisor.exposure_triangle_guide()
        assert "relationship" in guide
        assert len(guide["relationship"]) > 50

    def test_stops_table_present(self, advisor):
        """The guide should include a stops reference table."""
        guide = advisor.exposure_triangle_guide()
        assert "stops_table" in guide
        assert len(guide["stops_table"]) >= 3

    def test_maui_tip_present(self, advisor):
        """Each element should include a Maui-specific tip."""
        guide = advisor.exposure_triangle_guide()
        for element in ["aperture", "shutter_speed", "iso"]:
            assert "maui_tip" in guide[element], f"{element} missing maui_tip"
            assert len(guide[element]["maui_tip"]) > 20


# ─────────────────────── Integration / Smoke ──────────────────────────────

class TestPhotoAdvisorIntegration:
    """Smoke tests confirming the advisor works end-to-end in mock mode."""

    def test_mock_mode_returns_real_advice(self, advisor):
        """Mock mode should NOT change behavior — the knowledge base is static."""
        # All methods should return real, non-empty data
        settings = advisor.recommend_settings(PhotoCategory.OCEAN)
        assert settings["aperture"]

        lenses = advisor.recommend_lens(PhotoCategory.OCEAN)
        assert len(lenses) >= 1

        tips = advisor.composition_tips(PhotoCategory.OCEAN)
        assert len(tips) >= 1

        advice = advisor.maui_shooting_advice("Kapalua")
        assert advice["safety_notes"]

        answer = advisor.answer_question("What is ISO?")
        assert len(answer) > 50

    def test_defensive_copies_prevent_mutation(self, advisor):
        """Callers mutating returned dicts should not affect subsequent calls."""
        # Get settings, mutate them, then get again — the second call should
        # be unaffected (defensive copy pattern).
        s1 = advisor.recommend_settings(PhotoCategory.BEACH)
        original_aperture = s1["aperture"]
        s1["aperture"] = "f/999 MUTATED"

        s2 = advisor.recommend_settings(PhotoCategory.BEACH)
        assert s2["aperture"] == original_aperture, (
            "Mutating the first result should not affect the second call"
        )

    def test_lens_recommendations_not_mutated(self, advisor):
        """Mutating a returned lens dict should not affect future calls."""
        lenses1 = advisor.recommend_lens(PhotoCategory.LANDSCAPE)
        lenses1[0]["focal_length"] = "MUTATED"

        lenses2 = advisor.recommend_lens(PhotoCategory.LANDSCAPE)
        assert lenses2[0]["focal_length"] != "MUTATED", (
            "Mutating returned lens dicts should not leak into the knowledge base"
        )