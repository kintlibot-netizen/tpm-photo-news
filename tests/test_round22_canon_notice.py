"""Round 22 (Kint): the Canon Extender RF1.4x/RF2x service notice (story 59) is built from Canon's own notice and press
photos, and a plan may name the date in its preview folder (folder_date) so the newest-first share page keeps the card."""
from pathlib import Path

import pytest
import yaml

import carousel
import images
import official
import plan_build

ROOT = Path(__file__).resolve().parent.parent
NOTICE = "https://asia.canon/en/support/to-users-of-extender-rf14rf2/notice"
USA = ("https://www.usa.canon.com/support/canon-product-advisories/Service-Notice-Extender-RF1-4-x-Extender-RF2x-"
       "Check-the-Locking-Mechanism-when-Attaching-a-Lens")
PRESS = "https://canon.jp/corporate/newsrelease/2020/2020-07/pr-extender"
PHOTO = ("https://canon.jp/-/media/Project/Canon/CanonJP/Website/corporate/newsrelease/2020/2020-07/photo-library/"
         "extender-rf14.png")


def canon():
    return carousel.load_config()["official_domains"]["Canon"]


def test_canon_gets_only_the_notice_folder_and_the_july_2020_release_folder():
    domains = canon()
    assert official.host_allowed(USA, domains)  # the earlier domains are unchanged
    assert official.host_allowed("https://global.canon/en/c-museum/product/rf494.html", domains)
    assert official.host_allowed(NOTICE, domains)
    assert official.host_allowed(PRESS, domains)
    # nothing else on those hosts
    assert not official.host_allowed("https://asia.canon/en/consumer/extender-rf-1-4x/main/product", domains)
    assert not official.host_allowed("https://asia.canon/en/support/to-users-of-extender-rf14rf2x/notice", domains)
    assert not official.host_allowed("https://asia.canon/", domains)
    assert not official.host_allowed("https://canon.jp/corporate/newsrelease/2020/2020-08/pr-other", domains)
    assert not official.host_allowed("https://canon.jp/corporate/newsrelease/2020/2020-07x/a", domains)
    assert not official.host_allowed("https://canon.jp/", domains)
    assert not official.host_allowed("https://evil.canon.jp/corporate/newsrelease/2020/2020-07/pr-extender", domains)
    assert not official.host_allowed("https://hk.canon/en/support/to-users-of-extender-rf14rf2/notice", domains)


def test_no_other_brand_gained_the_canon_pages():
    for brand, domains in carousel.load_config()["official_domains"].items():
        if brand != "Canon":
            assert not official.host_allowed(NOTICE, domains)
            assert not official.host_allowed(PRESS, domains)


def test_the_press_photo_is_accepted_on_the_press_page_and_nowhere_else():
    domains = canon()
    # same host as the press page that shows it
    assert images.reject_reason({"src": PHOTO, "alt": ""}, None, PRESS, domains) != "image is not hosted on an official domain"
    elsewhere = "https://example.com/extender.png"
    assert images.reject_reason({"src": elsewhere, "alt": ""}, None, PRESS, domains) == "image is not hosted on an official domain"


def test_story_59_override_is_kints_and_names_canons_notice():
    rules = yaml.safe_load((ROOT / "config" / "rules.yaml").read_text(encoding="utf-8"))
    entry = rules["official_override_stories"][59]
    assert entry["approved_by"] == "Kint" and entry["approved_on"] == "2026-12-09"
    assert USA in entry["official_urls"] and NOTICE in entry["official_urls"]
    assert not any(ch in entry["title"] for ch in "\u2013\u2014")
    assert carousel.official_override(59, rules)["title"] == entry["title"]
    assert set(rules["official_override_stories"]) >= {21, 95, 96, 98, 100, 101}


def test_folder_date_is_a_plain_date_or_nothing():
    assert plan_build.folder_date({}) is None
    assert plan_build.folder_date({"folder_date": "2026-12-02"}) == "2026-12-02"
    assert "folder_date" in plan_build.BUILD_KEYS
    for bad in ("2026-13-02", "12-02-2026", "2026-1-2", "yesterday", "2026-12-02 10:00", ""):
        with pytest.raises(plan_build.PlanInputError):
            plan_build.folder_date({"folder_date": bad})
    _, meta = plan_build.split_input({"folder_date": "2026-12-02", "story": 9, "slides": []})
    assert meta["folder_date"] == "2026-12-02"


def test_xt6_preview_folder_carries_its_december_announcement_date_and_stays_consistent():
    folders = sorted((ROOT / "state" / "previews").glob("*-rumor-fujifilm-x-t6-powered-by-a-new-40mp-sensor"))
    assert [f.name[:10] for f in folders] == ["2026-12-02"]  # one folder, no stale November copy
    folder = folders[0]
    assert (folder / f"{folder.name}.zip").is_file()
    assert f"Folder: {folder.name}" in (folder / "README-for-review.txt").read_text(encoding="utf-8")


def test_canon_notice_preview_is_published_with_its_zip_and_no_dashes():
    folders = sorted((ROOT / "state" / "previews").glob("2026-12-09-canon-issues-a-service-notice-*"))
    assert len(folders) == 1
    folder = folders[0]
    assert (folder / f"{folder.name}.zip").is_file()
    assert sorted(p.name for p in folder.glob("0*.png")) == [f"0{n}.png" for n in range(1, 7)]
    text = " ".join((folder / name).read_text(encoding="utf-8") for name in ("captions.txt", "factcheck.md", "sources.md"))
    assert "\u2013" not in text and "\u2014" not in text
    assert "asia.canon/en/support/to-users-of-extender-rf14rf2/notice" in text
