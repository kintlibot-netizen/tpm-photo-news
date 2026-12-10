"""Round 23 (Kint): the Leica Q3 43 Monochrom carousel is published from Leica's own press release and images."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_leica_q3_43_monochrom_preview_is_published_with_its_zip_and_no_dashes():
    folders = sorted((ROOT / "state" / "previews").glob("2026-12-03-leica-launches-the-q3-43-monochrom-*"))
    assert len(folders) == 1
    folder = folders[0]
    assert (folder / f"{folder.name}.zip").is_file()
    assert sorted(p.name for p in folder.glob("0*.png")) == [f"0{n}.png" for n in range(1, 7)]
    text = " ".join((folder / name).read_text(encoding="utf-8") for name in ("captions.txt", "factcheck.md", "sources.md"))
    assert "\u2013" not in text and "\u2014" not in text
    assert "leica-camera.com/en-US/press/leica-q3-43-monochrom" in text
