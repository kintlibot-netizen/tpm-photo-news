"""Clear UI only (Kint): a slide never shows a vague, abstract or unlabeled settings panel.

Some official Adobe "What's new" images have a drawn mock panel in a corner: grey bars and knobs with no control
names. On a slide it looks like the details were removed, which defeats the purpose of the post. Those images are
listed in assets/official/abstract-panels.json with the panel's box. Such an image is refused unless a plain crop
leaves the whole panel out (only the real photo is kept), and a real, readable screenshot is used to show controls.

A crop is a rectangle of the official pixels: nothing is repainted, scaled, blurred or filtered.
Callouts are drawn by the slide template over an official screenshot (the image file is unchanged): a thin box around
one real control and its real name, which must be written on the official page.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
PANELS_PATH = ROOT / "assets" / "official" / "abstract-panels.json"
CROP_MIN_LONG, CROP_MIN_SHORT = 540, 400  # sharp on a 1080px slide: never shown more than 2x (design_check.MAX_UPSCALE)
CALLOUT_MAX = 5  # a how-to slide may number up to 5 controls in order (Glow, Style, Range, Spread, Warmth)
LABEL_MAX = 24
UI_FILE = "ui.json"  # images/ui.json: {slot: {"crop", "callouts", "panel"}} read by the renderer
ABSTRACT_REASON = "shows an unlabeled mock settings panel (no control names)"


class CropError(ValueError):
    pass


def load_panels(path: Path = PANELS_PATH) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in data.get("panels", []) if isinstance(p, dict) and p.get("image") and p.get("panel")]


def image_name(url_or_file: str) -> str:
    """The last path part without its extension: whats-new-acr-glow for the scene7 URL or the saved file."""
    path = urlsplit(url_or_file).path if "://" in url_or_file else url_or_file
    name = path.rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"\.(jpe?g|png|webp)$", "", name, flags=re.I).lower()


def panel_box(url_or_file: str, size: tuple[int, int], panels: list[dict] | None = None) -> tuple | None:
    """The mock panel's box in this image's pixels, or None when the image has no known mock panel."""
    name = image_name(url_or_file)
    for entry in load_panels() if panels is None else panels:
        if entry["image"].lower() == name:
            sw, sh = entry.get("source_size") or size
            f = size[1] / sh  # scaled by height
            pad = max(0.0, (size[0] - sw * f) / 2)  # a wider copy has side bars: the picture sits in the middle
            left, top, right, bottom = entry["panel"]
            return (pad + left * f, top * f, pad + right * f, bottom * f)
    return None


PEOPLE_PATH = ROOT / "assets" / "official" / "people-areas.json"


def people_cropped_out(url_or_file: str, size: tuple[int, int], crop: tuple | None,
                       path: Path = PEOPLE_PATH) -> bool:
    """True when the official image is listed in people-areas.json (its alt text names a person, who is not the subject
    of the slide) and the plan's plain crop leaves the whole listed area (every photo and thumbnail that may show a
    person) out. Without a crop, or for an image that is not listed, the alt text rule stands and the image is refused."""
    if not crop:
        return False
    entries = [e for e in load_panels(path) if e["image"].lower() == image_name(url_or_file)]
    boxes = [panel_box(url_or_file, size, [e]) for e in entries]
    return bool(boxes) and not any(_overlaps(crop, box) for box in boxes)


def parse_crop(value, size: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """[left, top, right, bottom] in pixels of the official image, checked. None when there is no crop."""
    if value in (None, [], ""):
        return None
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in value)):
        raise CropError("crop must be [left, top, right, bottom] in whole pixels of the official image")
    left, top, right, bottom = value
    width, height = size
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise CropError(f"crop {list(value)} is outside the {width}x{height} image")
    w, h = right - left, bottom - top
    if max(w, h) < CROP_MIN_LONG or min(w, h) < CROP_MIN_SHORT:
        raise CropError(f"crop {list(value)} is {w}x{h}: keep at least {CROP_MIN_LONG}px on the long side and "
                        f"{CROP_MIN_SHORT}px on the short side, so the slide stays sharp")
    return (left, top, right, bottom)


def _overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def panel_shown(url_or_file: str, size: tuple[int, int], crop: tuple | None,
                panels: list[dict] | None = None) -> bool:
    """True when the image's mock panel would be on the slide (no crop, or a crop that keeps any of it)."""
    box = panel_box(url_or_file, size, panels)
    if box is None:
        return False
    area = crop or (0, 0, size[0], size[1])
    return _overlaps(area, box)


def parse_callouts(value, crop: tuple | None, size: tuple[int, int], page_text: str) -> list[dict]:
    """[{"box": [l, t, r, b], "label": "Amount", "step": 2}] ("step" optional) in pixels of the official image. Each label is a real control name:
    it must be written on the official page (case and spacing as there, word for word). Returns the callouts with
    the box as fractions of the shown (cropped) image: {"x", "y", "w", "h", "label"}."""
    if not value:
        return []
    if not isinstance(value, list) or len(value) > CALLOUT_MAX:
        raise CropError(f"callouts must be a list of at most {CALLOUT_MAX}")
    area = crop or (0, 0, size[0], size[1])
    aw, ah = area[2] - area[0], area[3] - area[1]
    text = " ".join(page_text.split())
    out = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("label"), str) or not item.get("box"):
            raise CropError("each callout needs a box and a label")
        label = " ".join(item["label"].split())
        if not label or len(label) > LABEL_MAX:
            raise CropError(f"callout label {label!r} must be 1 to {LABEL_MAX} characters")
        if not re.search(r"(?<![A-Za-z])" + re.escape(label) + r"(?![A-Za-z])", text):
            raise CropError(f"callout label {label!r} is not a control name written on the official page")
        box = item["box"]
        if (not isinstance(box, list) or len(box) != 4
                or not all(isinstance(v, int) and not isinstance(v, bool) for v in box)):
            raise CropError("a callout box is [left, top, right, bottom] in whole pixels of the official image")
        left, top, right, bottom = box
        if not (area[0] <= left < right <= area[2] and area[1] <= top < bottom <= area[3]):
            raise CropError(f"callout {label!r} box {box} is not inside the shown image")
        mark = {"x": (left - area[0]) / aw, "y": (top - area[1]) / ah,
                "w": (right - left) / aw, "h": (bottom - top) / ah, "label": label}
        step = item.get("step")
        if step is not None:
            if not isinstance(step, int) or isinstance(step, bool) or not 1 <= step <= 9:
                raise CropError(f"callout {label!r} step must be a whole number from 1 to 9")
            mark["step"] = step  # shown as "1. Glow": the order of the official steps
        out.append(mark)
    return out


BEFORE_AFTER_BALANCE = (0.4, 0.6)  # the split sits near the middle of the shown image, so both sides read clearly


def parse_before_after(value, crop: tuple | None, size: tuple[int, int]) -> float | None:
    """Round 24 (Kint: "show it like before and after"): {"split": x} names the x pixel (in the official image) of
    the before and after line an official comparison image already shows, BEFORE on the left and AFTER on the right.
    The slide template then draws a BEFORE and an AFTER badge on the two sides; the image file is unchanged. The split
    must be inside the shown image and near its middle. Returns the split as a fraction of the shown width."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"split"}:
        raise CropError('before_after must be {"split": x}, the x pixel of the official before and after line')
    split = value["split"]
    if not isinstance(split, int) or isinstance(split, bool):
        raise CropError("before_after split is a whole pixel of the official image")
    area = crop or (0, 0, size[0], size[1])
    fraction = (split - area[0]) / (area[2] - area[0])
    low, high = BEFORE_AFTER_BALANCE
    if not low <= fraction <= high:
        raise CropError(f"before_after split {split} is at {fraction:.0%} of the shown image; crop so the line sits "
                        f"between {low:.0%} and {high:.0%} (both sides must read clearly)")
    return round(fraction, 4)


def describe_crop(crop: tuple, size: tuple[int, int]) -> str:
    left, top, right, bottom = crop
    return (f"plain crop of the official image to x {left} to {right}, y {top} to {bottom} "
            f"({size[0]}x{size[1]} became {right - left}x{bottom - top}), nothing repainted, scaled or blurred")


def write_ui(images_dir: Path, ui: dict) -> None:
    path = Path(images_dir) / UI_FILE
    if ui:
        path.write_text(json.dumps(ui, indent=2), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def read_ui(images_dir: Path) -> dict:
    try:
        data = json.loads((Path(images_dir) / UI_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
