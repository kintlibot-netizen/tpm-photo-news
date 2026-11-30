"""Round 16 (Kint): "make a step by step procedure", "make sure that everything is accurate", "make sure again that
the images are big".

- How-to step slides (label STEP n or HOW TO) come on top of the 3 to 5 feature slides, up to 7 slides in all (10 in
  the carousel), and are left out of the cover list and the closing recap.
- A slide may carry its own source_url (an official help page): its quotes must be on that page, every other quote on
  the official page itself, and the source is named in sources.md.
- A screenshot whose alt text names a person is allowed only when a plain crop leaves out every listed person.
- Callouts can number the steps; a short left_body headline stays on one line so the image is bigger.
"""
import copy
import json
from pathlib import Path

import pytest

import carousel_plan
import carousel_render
import design_check
import images
import plan_build
import ui_panels
from test_plan_build import jpeg

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "fixtures" / "carousel" / "photoshop-2027.json").read_text(encoding="utf-8"))
HELP = "https://helpx.adobe.com/photoshop/using/relight.html"
HELP_TEXT = "Relight an image. Select Image > Relight, then drag the Light position slider to move the light."


def step(label="HOW TO", quote="drag the Light position slider to move the light", **extra):
    return {"template": "left_body", "label": label, "headline": {"text": "DRAG LIGHT POSITION", "quote": quote},
            "accent": None, "body": None, "specs": [], **extra}


def plan_with_steps(count=1, **extra):
    plan = copy.deepcopy(FIXTURE["plan"])
    plan["slides"] += [step(**extra) for _ in range(count)]
    return plan


def test_step_slides_come_on_top_of_the_feature_slides_up_to_seven():
    assert carousel_plan.is_step_label("STEP 2") and carousel_plan.is_step_label("How to")
    assert not carousel_plan.is_step_label("NEW") and not carousel_plan.is_step_label("STEPPING")
    carousel_plan.load_plan(plan_with_steps(4))  # 3 features and 4 steps
    with pytest.raises(carousel_plan.PlanError, match="at most 7"):
        carousel_plan.load_plan(plan_with_steps(5))
    six = copy.deepcopy(FIXTURE["plan"])
    six["slides"] = six["slides"] * 2  # 6 features and no steps: still the 3 to 5 rule
    with pytest.raises(carousel_plan.PlanError, match="3 to 5"):
        carousel_plan.load_plan(six)


def test_step_slides_are_not_on_the_cover_list_or_the_closing_recap():
    plan = carousel_plan.load_plan(plan_with_steps(2, source_url=HELP))
    carousel_plan.verify(plan, FIXTURE["official_text"] + " " + HELP_TEXT)
    views = carousel_plan.build_views(plan)
    steps = [v for v in views if v.get("step")]
    assert len(steps) == 2
    assert "DRAG LIGHT POSITION" not in views[0]["features"]
    closing = carousel_plan.closing_view(views, design_check.slide_limit(views))
    assert closing and "DRAG LIGHT POSITION" not in closing["features"]
    assert design_check.slide_limit(views) == design_check.MAX_SLIDES_WITH_STEPS == 10
    assert design_check.slide_limit([v for v in views if not v.get("step")]) == design_check.MAX_SLIDES


def test_a_step_quote_must_be_on_its_own_source_page():
    plan = plan_with_steps(1, source_url=HELP)
    texts = {4: HELP_TEXT}
    plan_build.strict_check(plan, FIXTURE["official_text"], {}, texts)  # on the help page: fine
    with pytest.raises(carousel_plan.PlanError, match="slide4.headline"):
        plan_build.strict_check(plan, FIXTURE["official_text"], {})  # the official page alone does not have it
    moved = plan_with_steps(1, source_url=HELP, quote="new tools to relight an image")
    # Round 17: a slide with its own help page may also quote the official page (a feature slide that carries its
    # how-to steps quotes both); a quote on neither page still fails (above).
    plan_build.strict_check(moved, FIXTURE["official_text"], {}, texts)
    leak = copy.deepcopy(plan)
    leak["slides"][0]["body"]["quote"] = "drag the Light position slider"  # a feature slide quoting the help page
    with pytest.raises(carousel_plan.PlanError, match="slide1.body"):
        plan_build.strict_check(leak, FIXTURE["official_text"], {}, texts)


def test_a_slide_source_must_be_an_official_page():
    plan = plan_with_steps(1, source_url=HELP)
    assert plan_build.slide_sources(plan, "https://news.adobe.com/x", ["adobe.com"]) == {4: HELP}
    bad = plan_with_steps(1, source_url="https://petapixel.com/relight")
    with pytest.raises(plan_build.PlanInputError, match="official domains"):
        plan_build.slide_sources(bad, "https://news.adobe.com/x", ["adobe.com"])
    assert "Relight an image" in plan_build.merged_text("official", {4: HELP_TEXT, 5: HELP_TEXT})


LRD = "https://helpx-prod.scene7.com/is/image/HelpxProd/effects-in-edits-panel-lrd?$pjpeg$&wid=2000"


def test_a_person_in_the_alt_text_is_allowed_only_when_the_crop_leaves_every_person_out():
    alt = {"src": LRD, "alt": "The Effects panel next to a photo of a person climbing a ladder"}
    domains = ["adobe.com", "scene7.com"]
    page = "https://helpx.adobe.com/lightroom/desktop/edit-photos/edit-photos.html"
    data = jpeg(2000, 1292)
    assert "people" in images.reject_reason(alt, data, page, domains)
    assert images.reject_reason(alt, data, page, domains, crop=(1360, 731, 2000, 1289)) is None
    assert "people" in images.reject_reason(alt, data, page, domains, crop=(400, 500, 1000, 1000))  # the ladder
    assert "people" in images.reject_reason(alt, data, page, domains, crop=(1000, 900, 1600, 1292))  # filmstrip
    other = {"src": "https://helpx.adobe.com/x/portrait.jpg", "alt": "a portrait of a woman"}
    assert "people" in images.reject_reason(other, data, page, domains, crop=(1360, 731, 2000, 1289))


def test_callouts_can_number_the_steps():
    marks = ui_panels.parse_callouts([{"box": [10, 10, 200, 40], "label": "Glow", "step": 1}], None, (800, 600),
                                     "Glow Drag the slider")
    assert marks[0]["step"] == 1
    with pytest.raises(ui_panels.CropError, match="step"):
        ui_panels.parse_callouts([{"box": [10, 10, 200, 40], "label": "Glow", "step": 0}], None, (800, 600), "Glow")


def test_a_short_headline_stays_on_one_line_so_the_image_is_bigger():
    short = {"type": "feature", "headline": "TETHER CAPTURE", "accent": "A", "body": "B"}
    long = {"type": "feature", "headline": "HOLD ALT, MARK TO REMOVE", "accent": "A", "body": "B"}
    assert carousel_render.left_body_lines(short) == 1
    assert carousel_render.left_body_lines(long) == 2
    assert carousel_render.left_body_text_end(short) < carousel_render.left_body_text_end(long)
    assert design_check.FEATURE_IMAGE_TARGET_SHARE == 0.65
