"""Round 24 (Kint): the Lightroom Classic Glow carousel is reworked with simpler pictures and clearer steps. The
closing grid shows the feature images, not the how-to STEP screenshots, and the reworked preview replaces the old one."""
from pathlib import Path

import carousel_render

ROOT = Path(__file__).resolve().parent.parent
GLOW = "lightroom-classic-adds-glow-bloom-halation-diffusion-motion"


def _views():
    return [{"type": "cover"}, {"type": "feature"}, {"type": "feature", "step": True},
            {"type": "feature", "step": True}, {"type": "feature"}, {"type": "closing"}]


def test_closing_grid_leaves_out_the_step_screenshots(tmp_path):
    for n in range(1, 6):
        (tmp_path / f"0{n}.png").write_bytes(b"x")
    slots, missing = carousel_render.slot_images(tmp_path, _views())
    assert not missing
    assert [p.name for p in slots[5]["collage"]] == ["02.png", "05.png"]


def test_closing_grid_falls_back_to_step_screenshots_when_there_is_nothing_else(tmp_path):
    views = [{"type": "cover"}, {"type": "feature", "step": True}, {"type": "feature", "step": True},
             {"type": "closing"}]
    for n in range(1, 4):
        (tmp_path / f"0{n}.png").write_bytes(b"x")
    slots, _ = carousel_render.slot_images(tmp_path, views)
    assert [p.name for p in slots[3]["collage"]] == ["02.png", "03.png"]


def test_reworked_glow_preview_replaces_the_old_one_with_its_zip_and_no_dashes():
    folders = sorted((ROOT / "state" / "previews").glob(f"*-{GLOW}"))
    assert [f.name[:10] for f in folders] == ["2026-12-12"]
    folder = folders[0]
    assert (folder / f"{folder.name}.zip").is_file()
    assert sorted(p.name for p in folder.glob("0*.png")) == [f"0{n}.png" for n in range(1, 8)]
    text = " ".join((folder / name).read_text(encoding="utf-8") for name in ("captions.txt", "factcheck.md", "sources.md"))
    assert "\u2013" not in text and "\u2014" not in text
    assert "helpx.adobe.com/lightroom-classic/desktop/process-and-develop-photos/retouch-photos.html" in text
