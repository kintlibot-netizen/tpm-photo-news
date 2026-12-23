"""Round 26 (Dec 21, 2026): Adobe Camera Raw 19.1 (story 135) and Fujifilm Modified Firmware Notice (story 123)
rendered in HD, plus HTTP/2 curl fallback on 403 in official.py and images.py."""
import struct
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

import images
import official

ROOT = Path(__file__).resolve().parent.parent


def _assert_six_hd_slides(folder: Path, expected_source_fragment: str) -> None:
    assert (folder / f"{folder.name}.zip").is_file()
    assert not (folder / "images").exists()
    slides = sorted(folder.glob("0*.png"))
    assert [p.name for p in slides] == [f"0{n}.png" for n in range(1, 7)]
    for slide in slides:
        data = slide.read_bytes()
        assert struct.unpack(">II", data[16:24]) == (1080, 1440)
    text = " ".join((folder / name).read_text(encoding="utf-8") for name in ("captions.txt", "factcheck.md", "sources.md"))
    assert "\u2013" not in text and "\u2014" not in text
    assert expected_source_fragment in text


def test_acr_19_1_preview_is_published_in_hd_with_zip_and_no_dashes():
    folders = sorted((ROOT / "state" / "previews").glob("2026-12-21-adobe-camera-raw-19-1-*"))
    assert len(folders) == 1
    _assert_six_hd_slides(folders[0], "helpx.adobe.com/camera-raw/desktop/whats-new/whats-new.html")


def test_fujifilm_modified_firmware_notice_is_published_in_hd_with_zip_and_no_dashes():
    folders = sorted((ROOT / "state" / "previews").glob("2026-12-14-fujifilm-warns-against-modified-firmware-*"))
    assert len(folders) == 1
    _assert_six_hd_slides(folders[0], "fujifilm-x.com/global/news/important-notice-regarding-software-modification-tools")


def test_fetch_html_plain_uses_curl_fallback_on_403(monkeypatch):
    resp = MagicMock()
    resp.status_code = 403
    resp.raise_for_status.side_effect = requests.HTTPError("403 Forbidden", response=resp)
    monkeypatch.setattr(official.requests, "get", lambda *a, **kw: resp)
    monkeypatch.setattr(official, "_fetch_html_curl", lambda url: "<html>via-curl</html>")
    assert official.fetch_html_plain("https://helpx.adobe.com/test.html") == "<html>via-curl</html>"


def test_fetch_bytes_uses_curl_fallback_on_403(monkeypatch):
    resp = MagicMock()
    resp.status_code = 403
    resp.raise_for_status.side_effect = requests.HTTPError("403 Forbidden", response=resp)
    monkeypatch.setattr(images, "IMAGE_CACHE_DIR", None)
    monkeypatch.setattr(images.requests, "get", lambda *a, **kw: resp)
    monkeypatch.setattr(images, "_fetch_bytes_curl", lambda url: b"PNGDATA")
    assert images.fetch_bytes("https://helpx.adobe.com/content/dam/test.jpg") == b"PNGDATA"
