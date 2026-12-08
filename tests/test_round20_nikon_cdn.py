"""Round 20 (Kint): Nikon USA's own Contentstack path is an allowed image host, and a plan about one product may word
its own closing slide question. Every other carousel keeps the standard closing wording."""
import pytest

import carousel
import carousel_plan
import official
import plan_build

STACK = "images.contentstack.io/v3/assets/blt0e5ec1de4817c440/"
NIKON_IMAGE = "https://images.contentstack.io/v3/assets/blt0e5ec1de4817c440/blt0327f59e9b494463/dx-8-16mm.jpg"
OTHER_STACK = "https://images.contentstack.io/v3/assets/bltffffffffffffffff/blt0327f59e9b494463/other.jpg"


def nikon_domains():
    return carousel.load_config()["official_domains"]["Nikon"]


def test_nikons_contentstack_path_is_an_official_nikon_image_host_and_nothing_else_on_that_host_is():
    domains = nikon_domains()
    assert STACK in domains
    assert official.host_allowed(NIKON_IMAGE, domains)
    assert not official.host_allowed(OTHER_STACK, domains)  # another company's files on the same CDN host
    assert not official.host_allowed("https://images.contentstack.io/v3/assets/blt0e5ec1de4817c440x/a.jpg", domains)
    assert not official.host_allowed("https://images.contentstack.io/", domains)
    assert not official.host_allowed("https://evil.images.contentstack.io/v3/assets/blt0e5ec1de4817c440/a.jpg", domains)
    assert not official.host_allowed("https://contentstack.io/v3/assets/blt0e5ec1de4817c440/a.jpg", domains)


def test_the_earlier_nikon_hosts_still_match_and_no_other_brand_gained_the_cdn():
    domains = nikon_domains()
    for url in ("https://www.nikonusa.com/press-room/z70-da-dx-8-16mm", "https://www.nikon.com/company/news/2026/1203_02/",
                "https://imaging.nikon.com/imaging/lineup/mirrorless/z_70/",
                "https://nikon.scene7.com/is/image/nikonco/1203_02_01_en"):
        assert official.host_allowed(url, domains)
    assert not official.host_allowed("https://other.scene7.com/is/image/x", domains)
    for brand, listed in carousel.load_config()["official_domains"].items():
        if brand != "Nikon":
            assert not official.host_allowed(NIKON_IMAGE, listed), brand


def test_a_plain_domain_entry_still_matches_its_subdomains():
    assert official.host_allowed("https://usa.canon.com/x", ["canon.com"])
    assert not official.host_allowed("https://notcanon.com/x", ["canon.com"])


def views(features):
    return [{"type": "cover", "headline": "NIKKOR Z"}] + [{"type": "feature", "headline": f"F{n}"} for n in range(features)]


def test_the_closing_question_is_standard_unless_the_plan_words_its_own():
    assert carousel_plan.closing_view(views(3), 7)["headline"] == "WHICH ONE WOULD YOU TRY FIRST?"
    assert carousel_plan.closing_view(views(1), 7)["headline"] == "WOULD YOU USE THIS?"
    own = carousel_plan.closing_view(views(3), 7, "WOULD YOU ADD THIS LENS TO YOUR KIT?")
    assert own["headline"] == "WOULD YOU ADD THIS LENS TO YOUR KIT?"
    assert own["features"] == ["F0", "F1", "F2"] and own["cta"] == "SAVE THIS POST. SHARE YOUR TAKE."


def test_closing_question_is_a_build_field_kept_out_of_the_plan_and_checked():
    plan, meta = plan_build.split_input({"product": "x", "closing_question": "Would you add this lens to your kit?"})
    assert "closing_question" not in plan and meta["closing_question"].startswith("Would you")
    assert plan_build.closing_question(None) is None
    assert plan_build.closing_question("Would you add this lens to your kit?") == "WOULD YOU ADD THIS LENS TO YOUR KIT?"
    for bad in ("Add this lens to your kit.", "Is it 8-16mm?", "Would you? Really?", "Would you add it \u2014 yes?",
                "Would you add this lens to your kit and also tell all of your friends about it?"):
        with pytest.raises(plan_build.PlanInputError):
            plan_build.closing_question(bad)
