"""Round 15 (Kint): everything clear and the images much bigger.

- A vague, abstract or unlabeled settings panel is never shown: the known Adobe What's new images with a drawn mock
  panel (assets/official/abstract-panels.json) are refused unless a plain crop leaves the whole panel out.
- A plan may show an official screenshot as a plain crop (its panel close up) with callouts naming its real controls;
  every callout label must be written on the official page.
- Nothing on a slide blurs, fades, masks or darkens an image, and the design check fails a slide that does, an image
  blown up past twice its pixels, and a feature image under 60 percent of the slide.
"""
import json
import struct
import zlib
from pathlib import Path

import pytest

import carousel_render
import design_check
import images
import plan_build
import ui_panels
from test_plan_build import PAGE, PASS_CHECK, jpeg, views

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "assets" / "fonts"
MOCK = "https://helpx-prod.scene7.com/is/image/HelpxProdLoc/whats-new-lrd-glow?$pjpeg$&wid=2000"
REAL = "https://blog.adobe.com/media/glow-effect-lrc.jpg"


def test_the_known_mock_panels_are_found_at_both_published_sizes():
    assert ui_panels.panel_shown(MOCK, (2000, 675), None)  # scene7: the picture on white side bars
    assert ui_panels.panel_shown("whats-new-lrd-glow.jpg", (1200, 675), None)  # helpx dam: the picture alone
    assert not ui_panels.panel_shown(MOCK, (2000, 675), (736, 0, 1488, 675))  # cropped out
    assert not ui_panels.panel_shown("whats-new-lrd-glow.jpg", (1200, 675), (336, 0, 1088, 675))
    assert ui_panels.panel_shown(MOCK, (2000, 675), (700, 0, 1400, 675))  # a crop that keeps part of it
    assert not ui_panels.panel_shown(REAL, (2000, 647), None)  # a real screenshot is not listed


def test_images_refuses_an_unlabeled_mock_panel_unless_a_crop_leaves_it_out():
    reason = images.reject_reason({"src": MOCK, "alt": "Glow"}, jpeg(2000, 675), PAGE, ["adobe.com", "scene7.com"])
    assert reason == ui_panels.ABSTRACT_REASON
    assert images.reject_reason({"src": MOCK, "alt": "Glow"}, jpeg(2000, 675), PAGE, ["adobe.com", "scene7.com"],
                                crop=(736, 0, 1488, 675)) is None


@pytest.mark.parametrize("crop, words", [
    ([0, 0, 2100, 600], "outside"), ([0, 0, 500, 300], "at least"), ([0, 0, 900.5, 600], "whole pixels"),
    ("left", "whole pixels"),
])
def test_a_crop_is_checked(crop, words):
    with pytest.raises(ui_panels.CropError, match=words):
        ui_panels.parse_crop(crop, (2000, 675))


def test_callouts_name_real_controls_written_on_the_official_page():
    text = "In the Glow section, drag the Amount slider. Select a style from the Style dropdown menu."
    marks = ui_panels.parse_callouts([{"box": [1612, 438, 1966, 466], "label": "Amount"}], (1360, 100, 2000, 647),
                                     (2000, 647), text)
    assert marks[0]["label"] == "Amount" and 0 < marks[0]["x"] < 1 and 0 < marks[0]["y"] < 1
    with pytest.raises(ui_panels.CropError, match="not a control name"):
        ui_panels.parse_callouts([{"box": [1612, 438, 1966, 466], "label": "Bloom Boost"}], None, (2000, 647), text)
    with pytest.raises(ui_panels.CropError, match="not inside"):
        ui_panels.parse_callouts([{"box": [10, 10, 90, 40], "label": "Amount"}], (1360, 100, 2000, 647),
                                 (2000, 647), text)


def place(tmp_path, entries, markup, data):
    return plan_build.place_images(
        entries, {}, views(), tmp_path / "out", ["adobe.com", "blog.adobe.com", "scene7.com"],
        fetch_page=lambda url: markup, fetch_image=lambda url: data, trim=None,
        crop_images=lambda items: [jpeg(c[2] - c[0], c[3] - c[1]) for _, c in items])


def test_a_plan_cannot_show_a_mock_panel_but_can_crop_it_out(tmp_path):
    markup = f'<img src="{MOCK}" alt="Glow">'
    entry = {"image_url": MOCK, "page_url": PAGE, "check": PASS_CHECK}
    with pytest.raises(plan_build.PlanInputError, match="unlabeled mock settings panel"):
        place(tmp_path, {"RELIGHT IMAGES": entry}, markup, jpeg(2000, 675))
    placed, log, _ = place(tmp_path, {"RELIGHT IMAGES": {**entry, "crop": [736, 0, 1488, 675]}}, markup,
                           jpeg(2000, 675))
    assert list(placed) == ["02"]
    assert "plain crop of the official image" in log[0] and "leaves out the official image's unlabeled mock" in log[0]


def test_a_cropped_screenshot_keeps_its_callouts_for_the_renderer(tmp_path):
    markup = f'<img src="{REAL}" alt="Glow panel"><p>Drag the Amount slider. Pick a Style.</p>'
    entry = {"image_url": REAL, "page_url": PAGE, "check": PASS_CHECK, "crop": [1360, 100, 2000, 647],
             "callouts": [{"box": [1612, 438, 1966, 466], "label": "Amount"}]}
    placed, log, _ = place(tmp_path, {"RELIGHT IMAGES": entry}, markup, jpeg(2000, 647))
    ui = json.loads((tmp_path / "out" / "images" / "ui.json").read_text())
    assert ui["02"]["crop"] == [1360, 100, 2000, 647] and ui["02"]["callouts"][0]["label"] == "Amount"
    assert "callout boxes drawn by the slide template" in log[0]
    # The same screenshot may show another step as a different crop, never the same crop twice.
    v = views()
    second = next(x["headline"] for x in v if x["type"] == "feature" and x["headline"] != "RELIGHT IMAGES")
    with pytest.raises(plan_build.PlanInputError, match="same image"):
        place(tmp_path, {"RELIGHT IMAGES": entry, second: dict(entry)}, markup, jpeg(2000, 647))
    place(tmp_path, {"RELIGHT IMAGES": entry, second: {**entry, "crop": [1300, 0, 2000, 647], "callouts": []}},
          markup, jpeg(2000, 647))


def test_an_image_file_name_is_matched_whole_on_the_page():
    other = '<img src="https://helpx-prod.scene7.com/is/image/HelpxProd/whats-new-acr-glow-tool?$png$">'
    url = "https://helpx-prod.scene7.com/is/image/HelpxProd/whats-new-acr-glow?$pjpeg$"
    assert plan_build.image_on_page(url, other, PAGE) == (False, "")
    assert plan_build.image_on_page(url, '<script>"/is/image/HelpxProd/whats-new-acr-glow?x=1"</script>', PAGE)[0]


def test_no_slide_style_blurs_fades_masks_or_darkens_an_image():
    css = carousel_render.CSS
    assert "mask-image" not in css and "blur(" not in css and "backdrop-filter" not in css
    assert "brightness(" not in css and "grayscale(" not in css


def measured(**image):
    return {"images": [{"left": 0, "top": 360, "width": 1080, "height": 950, "filled": False, "scale": 1.0,
                        "veiled": False, **image}], "boxes": []}


def test_the_design_check_fails_an_unclear_image():
    view = {"type": "feature"}
    assert design_check.image_clarity(2, view, measured()) == []
    assert design_check.image_clarity(2, view, measured(veiled=True))[0]["rule"] == "clear image"
    assert "soft" in design_check.image_clarity(2, view, measured(scale=2.4))[0]["message"]
    assert design_check.image_clarity(2, view, measured(abstract_panel=True))[0]["rule"] == "unlabeled panel"


def test_the_design_check_wants_feature_images_to_cover_most_of_the_slide():
    view = {"type": "feature"}
    assert design_check.image_share(2, view, measured()) == []  # 66 percent
    small = measured(height=607)  # a whole 16:9 screenshot across the slide: 42 percent
    assert design_check.image_share(2, view, small)[0]["level"] == "FAIL"
    assert design_check.image_share(2, {"type": "cover"}, small) == []


def png(path: Path, width: int, height: int) -> Path:
    rows = b"".join(b"\x00" + b"".join(bytes(((x * 7) % 256, (y * 5) % 256, 90)) for x in range(width))
                    for y in range(height))
    chunk = lambda kind, data: (struct.pack(">I", len(data)) + kind + data  # noqa: E731
                                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def test_callouts_are_drawn_over_the_screenshot_in_the_browser(tmp_path):
    pytest.importorskip("playwright.sync_api")
    shot = png(tmp_path / "02.png", 640, 547)
    view = {"type": "feature", "template": "left_body", "label": "STEP 2", "headline": "AMOUNT, THEN STYLE",
            "accent": "PICK FROM THE STYLE MENU", "body": "In the Glow section, drag Amount.", "product": "LIGHTROOM"}
    slot = {"main": shot, "old": None,
            "callouts": [{"x": 0.4, "y": 0.62, "w": 0.55, "h": 0.05, "label": "Amount"}]}
    document = carousel_render.slide_document(view, slot, FONTS if FONTS.exists() else None)
    assert "window.CALLOUTS" in document
    log: list = []
    problems = carousel_render.render_pngs([document], [tmp_path / "out.png"], tmp_path / "work", measure_log=log)
    assert problems == []
    image = log[0]["images"][0]
    assert image["callouts"] == 1 and image["veiled"] is False and image["scale"] < 2
    assert [f for f in design_check.image_share(2, view, log[0]) if f["level"] == "FAIL"] == []
