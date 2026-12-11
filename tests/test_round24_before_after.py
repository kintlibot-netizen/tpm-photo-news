"""Round 24 (Kint: "show it like before and after"): an official before and after image may name its own split
line; the slide template draws BEFORE and AFTER badges on its two sides (the image file is unchanged)."""
import json
from pathlib import Path

import pytest

import carousel_render
import ui_panels


def test_split_is_a_fraction_of_the_shown_image():
    assert ui_panels.parse_before_after(None, None, (1920, 1080)) is None
    assert ui_panels.parse_before_after({"split": 672}, (0, 0, 1345, 1080), (1920, 1080)) == pytest.approx(0.4996, abs=1e-3)
    assert ui_panels.parse_before_after({"split": 960}, None, (1920, 1080)) == 0.5


@pytest.mark.parametrize("value", [{"split": 100}, {"split": 1800}, {"split": "672"}, {"split": True}, {"x": 672},
                                   {"split": 672, "label": "x"}, [672]])
def test_off_centre_or_malformed_splits_are_refused(value):
    with pytest.raises(ui_panels.CropError):
        ui_panels.parse_before_after(value, (0, 0, 1345, 1080), (1920, 1080))


def test_badges_are_drawn_only_for_the_exact_file(tmp_path):
    image = tmp_path / "01.png"
    image.write_bytes(b"abc")
    assert carousel_render._compare_for({"compare": 0.5, "bytes": 3}, image) == 0.5
    assert carousel_render._compare_for({"compare": 0.5, "bytes": 4}, image) is None
    assert carousel_render._compare_for({"compare": 1.5, "bytes": 3}, image) is None
    assert carousel_render._compare_for({"crop": None}, image) is None


def test_slide_document_carries_the_split_and_the_badge_style(tmp_path):
    image = tmp_path / "02.png"
    image.write_bytes(b"abc")
    view = {"type": "feature", "template": "left_body", "label": "TRY IT", "headline": "DREAMY EDITS",
            "accent": "ATMOSPHERIC", "body": "Apply a cinematic lighting effect.", "product": "Lightroom Classic",
            "specs": []}
    doc = carousel_render.slide_document(view, {"main": image, "old": None, "compare": 0.5}, None)
    assert "window.COMPARE" in doc and json.dumps(carousel_render.image_uri(image)) in doc
    assert ".ba-badge" in doc and "'BEFORE'" in carousel_render.FILL_SCRIPT and "'AFTER'" in carousel_render.FILL_SCRIPT
    plain = carousel_render.slide_document(view, {"main": image, "old": None}, None)
    assert "window.COMPARE" not in plain
