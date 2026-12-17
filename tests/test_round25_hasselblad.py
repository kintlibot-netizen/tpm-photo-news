"""Round 25 (Kint, Dec 18 2026): the Hasselblad XCD 1,7/65E carousel, from Hasselblad's own press release and
images, rendered with the HD pipeline. Press images whose metadata names AI tools are never used."""
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AI_FLAGGED = ("product-kv_xcd65e", "hasselblad-news-1", "hasselblad-news-2", "hasselblad-news-3", "filters-box",
              "filter-box", "3_x2dii-xcd65e")


def test_hasselblad_xcd_65e_preview_is_published_in_hd_with_its_zip_and_no_dashes():
    folders = sorted((ROOT / "state" / "previews").glob("2026-12-17-hasselblad-introduces-the-xcd-1-7-65e-*"))
    assert len(folders) == 1
    folder = folders[0]
    assert (folder / f"{folder.name}.zip").is_file()
    slides = sorted(folder.glob("0*.png"))
    assert [p.name for p in slides] == [f"0{n}.png" for n in range(1, 6)]
    for slide in slides:
        data = slide.read_bytes()
        assert struct.unpack(">II", data[16:24]) == (1080, 1440)
    text = " ".join((folder / name).read_text(encoding="utf-8") for name in ("captions.txt", "factcheck.md", "sources.md"))
    assert "\u2013" not in text and "\u2014" not in text
    assert "hasselblad.com/press/press-releases/2026/hasselblad-introduces-new-flagship-standard-prime-lens" in text
    sources = (folder / "sources.md").read_text(encoding="utf-8")
    assert not any(name in sources for name in AI_FLAGGED)

