"""Round 21 (Kint): a price slide may quote a second official page (the brand's US newsroom release), and a page-wide
ASP.NET form no longer hides the page text."""
import pytest

import official
import plan_build

NEWSROOM = ('<html><body><form action="default.aspx" method="post"><h1>Release</h1>'
            '<p>The camera is expected late December 2026 at a Manufacturer\u2019s Suggested Retail Price of $2,099.95 USD.</p>'
            '</form></body></html>')
SIGNUP = ('<html><body><p>Visible words here.</p><form action="/subscribe"><p>Sign up for our newsletter now</p>'
          '</form><p>More visible words.</p></body></html>')


def test_wrapper_form_text_is_page_text():
    text = official.page_text(NEWSROOM)
    assert "$2,099.95 USD" in text


def test_signup_form_is_still_skipped():
    text = official.page_text(SIGNUP)
    assert "Visible words here." in text and "More visible words." in text
    assert "newsletter" not in text


def test_price_source_domain_rules():
    domains = ["fujifilm.com"]
    meta = {"price_source_url": "https://newsroom-us.fujifilm.com/x/default.aspx"}
    assert plan_build.price_source(meta, "https://www.fujifilm.com/a", domains) == meta["price_source_url"]
    assert plan_build.price_source({}, "https://www.fujifilm.com/a", domains) is None
    assert plan_build.price_source({"price_source_url": "https://www.fujifilm.com/a"}, "https://www.fujifilm.com/a", domains) is None
    for bad in ("https://example.com/x", "http://newsroom-us.fujifilm.com/x"):
        with pytest.raises(plan_build.PlanInputError):
            plan_build.price_source({"price_source_url": bad}, "https://www.fujifilm.com/a", domains)
