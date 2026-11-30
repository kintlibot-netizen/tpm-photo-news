"""Round 17 (Kint): a how-to step slide shows the real controls with numbered callouts, or, when no official
screenshot shows that step's controls legibly, it is text only (never an unrelated photo)."""
import pytest
import plan_build
import ui_panels


def _views():
    return [{"type": "cover"}, {"type": "feature", "headline": "GLOW"},
            {"type": "feature", "headline": "START TETHERED CAPTURE", "step": True}, {"type": "closing"}]


def test_a_step_slide_may_have_no_image_but_a_feature_slide_may_not():
    plan_build.require_feature_images({"02": {}}, _views())  # the step slide 03 is text only
    with pytest.raises(plan_build.PlanInputError):
        plan_build.require_feature_images({"03": {}}, _views())


def test_sources_note_names_each_text_only_step():
    notes = plan_build.step_notes({"02": {}}, _views())
    assert len(notes) == 1 and "slide 03 (START TETHERED CAPTURE)" in notes[0]
    assert "no official Adobe screenshot" in notes[0]
    assert plan_build.step_notes({"02": {}, "03": {}}, _views()) == []


def test_five_numbered_callouts_are_allowed():
    assert ui_panels.CALLOUT_MAX == 5
