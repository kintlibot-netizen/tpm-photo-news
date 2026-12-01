"""Round 17 (Kint): every slide has a real official graphic. A how-to step slide shows the real controls with
numbered callouts; steps that no official screenshot shows go on the matching feature slide as a short numbered
list (1. ... 2. ... 3. ...) under that feature's official image. A slide with no official image fails the build."""
import pytest
import carousel_plan
import design_check
import plan_build
import ui_panels


def _views():
    return [{"type": "cover"}, {"type": "feature", "headline": "GLOW"},
            {"type": "feature", "headline": "START TETHERED CAPTURE", "step": True}, {"type": "closing"}]


def test_a_step_slide_with_no_image_fails_like_any_feature_slide():
    with pytest.raises(plan_build.PlanInputError) as err:
        plan_build.require_feature_images({"02": {}}, _views())
    assert "slide 03 (START TETHERED CAPTURE)" in str(err.value)
    plan_build.require_feature_images({"02": {}, "03": {}}, _views())


def test_numbered_steps_in_a_body():
    text = "1. Select Edit, then Effects. 2. Drag the Glow slider to the right. 3. Pick Motion or Streak from the Style menu."
    assert carousel_plan.numbered_steps(text) == ["Select Edit, then Effects.", "Drag the Glow slider to the right.",
                                                  "Pick Motion or Streak from the Style menu."]
    assert carousel_plan.numbered_steps("Apply it to the whole photo. Then mask it.") == []
    assert carousel_plan.numbered_steps("1. One. 3. Three.") == []  # out of order
    assert carousel_plan.numbered_steps("1. A. 2. B. 3. C. 4. D.") == []  # at most 3 steps


def test_a_numbered_step_body_passes_the_copy_rules_but_two_sentences_in_a_step_do_not():
    ok = {"text": "1. Select the photos. 2. Right click, then select Stacking, Group into Stack. 3. Or press Ctrl or Command + G."}
    carousel_plan._body_check(ok, None, "slide1.body", hyphens=False)
    with pytest.raises(carousel_plan.PlanError):
        carousel_plan._body_check({"text": "Select the photos. Then right click them."}, None, "slide1.body", hyphens=False)
    with pytest.raises(carousel_plan.PlanError):
        carousel_plan._body_check({"text": "1. Select the photos. Then group. 2. Done."}, None, "slide1.body", hyphens=False)


def test_five_numbered_callouts_are_allowed():
    assert ui_panels.CALLOUT_MAX == 5


def test_numbered_steps_are_set_one_per_line():
    import carousel_render
    body = "1. Select Edit, then Effects. 2. Drag the Glow slider to the right. 3. Pick Motion or Streak from the Style menu."
    assert carousel_render.body_steps(body) == ["1. Select Edit, then Effects.", "2. Drag the Glow slider to the right.",
                                                "3. Pick Motion or Streak from the Style menu."]
    assert carousel_render.left_body_body_height(body) == 3 * carousel_render.LB_STEP_LINE + 4
    assert carousel_render.body_steps("Apply it to the whole photo or limit it to a mask.") == []
    one = "Apply it to the whole photo or limit it to a mask."
    assert carousel_render.left_body_body_height(one) == carousel_render._body_height(one, carousel_render.LB_BODY_CHARS,
                                                                                       carousel_render.LB_BODY_LINE)
