"""Round 25 (Kint, Dec 18 2026: "can we make everything look HD as well please").

- slides are drawn at 2x and scaled down to exactly 1080 x 1440 (crisper photos, screenshots and text, same file size)
- the design check fails a photo or product shot drawn past 1.5x its own pixels (flat edged cards too) and warns
  above 1.15x; a UI screenshot close up with callouts keeps the 2x limit so its control names stay readable
- the official image is downloaded at its own full size and best quality (Scene7 master size, lossless PNG for
  screenshots, never a server side upscale; Franklin media originals), only the size query changes
"""
import struct

import pytest

import carousel_render
import design_check
import hd_source
import plan_build


def _size(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_slides_are_supersampled_and_saved_at_exactly_1080_by_1440(tmp_path):
    assert carousel_render.SUPERSAMPLE >= 2
    document = ('<!doctype html><html><body style="margin:0;background:#0c2b52">'
                '<div style="font:700 80px sans-serif;color:#fff;padding:96px">HD SLIDE</div></body></html>')
    out = tmp_path / "01.png"
    problems = carousel_render.render_pngs([document], [out], tmp_path / "work")
    assert problems == []
    assert _size(out) == (carousel_render.WIDTH, carousel_render.HEIGHT) == (1080, 1440)


def test_a_screenshot_already_at_slide_size_is_kept_as_it_is():
    png = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + struct.pack(">II", 1080, 1440) + b"rest"
    assert carousel_render.downsample_png(None, png) == png


def _entry(scale, callouts=0, filled=False):
    return {"images": [{"left": 0, "top": 400, "width": 1080, "height": 900, "filled": filled, "scale": scale,
                        "veiled": False, "callouts": callouts}]}


def _levels(entry):
    return [f["level"] if "level" in f else f.get("status") for f in design_check.image_clarity(2, {"type": "feature"}, entry)]


def test_hd_limits_are_strict_for_photos():
    assert design_check.PHOTO_MAX_UPSCALE == 1.5 and design_check.HD_WARN_UPSCALE == 1.15
    assert design_check.MAX_UPSCALE == 2.0
    assert _levels(_entry(1.0)) == []
    assert _levels(_entry(1.3)) == ["WARN"]
    assert _levels(_entry(1.6)) == ["FAIL"]
    assert _levels(_entry(1.6, filled=True)) == ["FAIL"]  # a flat edged product card is no longer exempt
    assert _levels(_entry(1.8, callouts=2)) == ["WARN"]  # a UI close up with callouts may zoom to 2x
    assert _levels(_entry(2.2, callouts=2)) == ["FAIL"]


PROPS = "#S7Z OK\nimage.height={h}\nimage.width={w}\n"


def test_scene7_is_asked_for_the_master_at_its_own_size():
    url = "https://helpx-prod.scene7.com/is/image/HelpxProdLoc/glow-effect-lrc?$pjpeg$&jpegSize=400&wid=2000"
    asked = []

    def fetch(u):
        asked.append(u)
        return PROPS.format(w=2000, h=647)
    better, note = hd_source.best_url(url, fetch_text=fetch)
    assert asked == ["https://helpx-prod.scene7.com/is/image/HelpxProdLoc/glow-effect-lrc?req=imageprops"]
    assert better == "https://helpx-prod.scene7.com/is/image/HelpxProdLoc/glow-effect-lrc?wid=2000&fmt=png"
    assert "2000x647" in note and "lossless PNG" in note
    assert plan_build._url_key(better) == plan_build._url_key(url)  # still the file found on the official page


def test_scene7_never_upscales_a_small_master_and_caps_a_huge_one():
    small = "https://helpx-prod.scene7.com/is/image/HelpxProdLoc/whats-new-lrc-glow1?$pjpeg$&wid=2000"
    better, _ = hd_source.best_url(small, fetch_text=lambda u: PROPS.format(w=1200, h=675))
    assert better.endswith("?wid=1200&fmt=png")
    big = "https://nikon.scene7.com/is/image/Nikon/z70_front?wid=1500"
    better, note = hd_source.best_url(big, fetch_text=lambda u: PROPS.format(w=6000, h=4000))
    assert better.endswith("?wid=3000&fmt=jpeg&qlt=95") and "quality 95 JPEG" in note


def test_unknown_size_offline_or_other_hosts_keep_the_plan_address():
    url = "https://helpx-prod.scene7.com/is/image/HelpxProdLoc/x?wid=2000"
    assert hd_source.best_url(url) == (url, "")
    assert hd_source.best_url(url, fetch_text=lambda u: "Server Error") == (url, "")

    def boom(u):
        raise OSError("offline")
    assert hd_source.best_url(url, fetch_text=boom) == (url, "")
    other = "https://www.hasselblad.com/globalassets/x/lens.jpg?width=1200"
    assert hd_source.best_url(other, fetch_text=lambda u: "") == (other, "")


def test_franklin_media_comes_as_the_original_upload():
    url = ("https://blog.adobe.com/en/publish/2026/11/10/media_1c9fa888f8f19689535b64405c89f62ab7256ff3e.jpg"
           "?width=2000&format=jpg&optimize=medium")
    better, note = hd_source.best_url(url, fetch_text=lambda u: "")
    assert better == url.split("?")[0] and "original" in note
    assert hd_source.best_url(url.split("?")[0], fetch_text=lambda u: "") == (url.split("?")[0], "")


def test_tests_and_injected_downloads_never_reach_the_image_server(monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(hd_source, "fetch_text", lambda u: called.append(u) or "")
    with pytest.raises(plan_build.PlanInputError):
        plan_build.place_images({"X": {"image_url": "https://a.scene7.com/is/image/A/b?wid=9", "page_url": "https://a.com"}},
                                {}, [], tmp_path / "out", ["scene7.com"],
                                fetch_page=lambda u: "", fetch_image=lambda u: b"")
    assert called == []



def test_pages_without_a_charset_header_are_read_as_utf8():
    import official
    page = "<html><head><meta charSet=\"utf-8\"/></head><body>priced at $5,199 and \u20ac4\u00a0800</body></html>"
    data = page.encode("utf-8")
    assert "\u20ac4\u00a0800" in official.decode_page(data, "text/html")
    assert "\u20ac4" in official.decode_page("<p>\u20ac4</p>".encode("utf-8"), "text/html")  # no meta: valid UTF-8
    assert official.decode_page("caf\u00e9".encode("latin-1"), "text/html") == "caf\u00e9"  # not UTF-8: Latin-1
    assert official.decode_page("caf\u00e9".encode("cp1252"), "text/html; charset=windows-1252") == "caf\u00e9"
