"""Round 19 (Dec 1 2026): the Trending ideas page. Kint: find trending photography posts TPM can remake.
Real links and real numbers only (blank when the source shows none), text and link cards only, no image copied,
no login, no secret, no Slack message."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from conftest import ROOT
from test_dashboard import sample_db
from test_round12_dashboard import DASHES, build

import trending

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=7)


@pytest.fixture
def config():
    return trending.load_config()


def idea(text, platform="Bluesky", likes=300, images=1, hours=10, **extra):
    base = {"id": f"x-{abs(hash(text))}", "platform": platform, "creator": "@someone.bsky.social", "text": text,
            "url": "https://bsky.app/profile/someone.bsky.social/post/abc",
            "date": (NOW - timedelta(hours=hours)).isoformat(),
            "engagement": {"likes": likes, "reposts": 10, "replies": 3, "quotes": None},
            "weight": likes + 20 + 3, "min": True, "images": images, "video": False, "sensitive": False}
    base.update(extra)
    return base


@pytest.mark.parametrize("text", [
    "Election night photos from the protest downtown, shot on my Canon",
    "RUMOR: Sony a7 VI leaked specs, what lens would you pair?",
    "Boudoir photography session behind the scenes",
    "Made this AI art with Midjourney, camera settings in the prompt",
    "GTA 6 knew what they were doing with these camera settings",
    "Look at my new kitchen, it is so pretty",
])
def test_politics_rumors_adult_ai_games_and_off_topic_posts_are_left_out(config, text):
    assert trending.problem(idea(text), config, SINCE) is not None


def test_a_photography_post_with_engagement_stays(config):
    assert trending.problem(idea("New lens day! Just got the Canon RF 45mm f1.2 and tested it"), config, SINCE) is None


def test_old_sensitive_low_engagement_and_broken_links_are_left_out(config):
    text = "My camera settings for the aurora"
    assert trending.problem(idea(text, hours=24 * 9), config, SINCE) == "older than the window"
    assert trending.problem(idea(text, sensitive=True), config, SINCE)
    assert trending.problem(idea(text, min=False), config, SINCE) == "not enough engagement"
    assert trending.problem(idea(text, url="https://bsky.app/profile/handle.invalid/post/x"), config, SINCE)
    assert trending.problem(idea(text, url="http://example.com/x"), config, SINCE) == "no public link"
    assert trending.problem(idea(text, creator="@fuckthis.bsky.social"), config, SINCE)


def test_categories_read_the_headline_not_the_camera_list_at_the_end(config):
    share = "A male indigo bunting. Taken this summer.\nNikon Z8, Nikkor 500mm, ISO 800"
    assert trending.category(share, config) == "Inspiration"
    assert trending.category("New lens day! Just got a copy of Canon's RF 45mm", config) == "Gear & Cameras"
    assert trending.category("My camera settings for the northern lights, step by step", config) == "Settings/How-to"
    assert trending.category("When you want to treat yourself, just remember: 0 CALORIES", config) == "Funny/Memes"
    assert trending.category("Wedding season is over, now the client invoices", config) == "Business of Photography"
    assert trending.category("I finally went out yesterday to do more wildlife photography", config) == \
        "Photographer Experiences"


def test_engagement_numbers_are_kept_exactly_and_a_missing_one_stays_blank(config):
    posts = [idea("Camera settings cheat sheet for beginners", likes=1234)]
    trending.score(posts, NOW, config)
    saved = trending.finish(posts[0], config)
    assert saved["engagement"] == {"likes": 1234, "reposts": 10, "replies": 3}  # quotes not given: left out
    assert saved["url"] == posts[0]["url"] and saved["creator"] == "@someone.bsky.social"
    assert trending.engagement_text({}) == "Engagement not shown by the source"
    assert trending.engagement_text({"reactions": "1.2K", "comments": "102", "shares": "478"}) == \
        "1.2K reactions \u00b7 102 comments \u00b7 478 shares"


def test_scoring_favours_fast_engagement_and_carousel_like_posts(config):
    fast = idea("Camera settings for birds in flight", likes=500, hours=10, images=4)
    slow = idea("Camera settings for birds in flight, part two", likes=500, hours=150, images=4)
    single = idea("Camera settings for birds in flight, part three", likes=500, hours=10, images=1)
    trending.score([fast, slow, single], NOW, config)
    assert fast["score"] > single["score"] > slow["score"]
    editorial = idea("10 funny photography memes", platform="PetaPixel", editorial=True, weight=0, images=0)
    trending.score([editorial], NOW, config)
    assert 40 < editorial["score"] <= 55


def test_one_creator_cannot_fill_the_page_and_repeats_are_dropped(config):
    posts = [idea(f"Camera settings tip number {n} for landscape photography", likes=500 - n) for n in range(5)]
    posts.append(dict(posts[0], id="other-id"))  # the same text again
    trending.score(posts, NOW, config)
    assert len(trending.pick(posts, config)) == 2


def test_a_broken_source_never_stops_the_others(config):
    def broken(session, config, since):
        raise RuntimeError("down")

    def works(session, config, since):
        return [idea("My camera settings for the aurora, step by step", likes=900, images=3)]

    config = dict(config, bluesky={"enabled": True}, mastodon={"enabled": True})
    result = trending.collect(config, NOW, session=object(), sources=(("Bluesky", works), ("Mastodon", broken)))
    assert [s["ok"] for s in result["sources"]] == [True, False]
    assert len(result["items"]) == 1 and result["items"][0]["carousel"] is True
    assert result["items"][0]["category"] == "Settings/How-to" and result["items"][0]["remake"]


def test_bluesky_adult_labels_are_left_out_and_links_point_to_the_post(config):
    class Session:
        def get(self, url, **kwargs):
            class Response:
                def raise_for_status(self):
                    pass

                def json(self):
                    post = {"uri": "at://did:plc:x/app.bsky.feed.post/3abc", "author": {"handle": "a.bsky.social"},
                            "record": {"text": "Camera settings for night photos", "createdAt": NOW.isoformat()},
                            "likeCount": 99, "repostCount": 1, "replyCount": 0, "quoteCount": 0,
                            "embed": {"$type": "app.bsky.embed.images#view", "images": [{}, {}]}}
                    bad = dict(post, uri="at://did:plc:y/app.bsky.feed.post/3bad", labels=[{"val": "porn"}])
                    return {"posts": [post, bad]}
            return Response()

    got = trending.bluesky(Session(), {"bluesky": {"queries": ["x"], "min_likes": 25}}, SINCE)
    assert len(got) == 1
    assert got[0]["url"] == "https://bsky.app/profile/a.bsky.social/post/3abc" and got[0]["images"] == 2
    assert got[0]["engagement"] == {"likes": 99, "reposts": 1, "replies": 0, "quotes": 0}


def test_the_reference_post_has_only_kints_numbers():
    ref = json.loads((ROOT / "data" / "trending" / "reference.json").read_text(encoding="utf-8"))["items"][0]
    assert ref["engagement"] == {"reactions": "1.2K", "comments": "102", "shares": "478"}
    assert ref["url"].startswith("https://www.facebook.com/photomentorship/posts/")


def test_both_pages_show_the_trending_section_apart_with_the_rights_note_and_no_images(tmp_path):
    db = sample_db(tmp_path / "seen.sqlite")
    latest, reference, _ = trending.load()
    for page in (build(tmp_path, db), build(tmp_path, db, read_only=True)):
        assert 'data-nav="trending" data-label="Trending ideas"' in page
        section = page.split('data-page="trending"', 1)[1].split('<section class="page"', 1)[0]
        assert section.index("insp-note") < section.index("tr-card")
        assert "never another photographer" in section
        assert "TPM top performer" in section and "1.2K reactions" in section
        assert "Carousel: images" not in section and "Carousel: None" not in section
        assert section.count('class="tr-card') == len(latest.get("items") or []) + len(reference)
        assert "<img" not in section and 'data-tr-cat=""' in section
        assert 'href="http:' not in section
        assert not any(d in section for d in DASHES)
        nav = page.split('data-nav="trending"', 1)[1].split("</button>", 1)[0]
        assert f'<span class="badge">{len(latest.get("items") or [])}</span>' in nav


def test_a_status_from_kint_shows_on_the_card(tmp_path):
    folder = tmp_path / "trending"
    folder.mkdir()
    item = {"id": "bluesky-1", "platform": "Bluesky", "creator": "@a", "title": "Camera settings", "summary": "",
            "url": "https://bsky.app/profile/a/post/1", "date": NOW.isoformat(), "engagement": {"likes": 5},
            "images": 3, "carousel": True, "category": "Settings/How-to", "remake": "Do it", "score": 50}
    (folder / "latest.json").write_text(json.dumps({"items": [item]}), encoding="utf-8")
    (folder / "status.json").write_text(json.dumps({"status": {"bluesky-1": "Planned"}}), encoding="utf-8")
    html = trending.panel(folder)
    assert ">Planned<" in html and "Carousel: 3 images" in html and "5 likes" in html


def test_the_daily_job_uses_no_secret_and_sends_no_slack_message():
    workflow = (ROOT / ".github" / "workflows" / "trending.yml").read_text(encoding="utf-8")
    assert "secrets." not in workflow and "SLACK" not in workflow.upper().replace("NO SLACK", "")
    assert "python src/trending.py collect" in workflow and "check_public_safe.py" in workflow
    for path in ("config/trending.yaml", "docs/trending.md", "src/trending.py", ".github/workflows/trending.yml",
                 "data/trending/reference.json", "data/trending/status.json"):
        assert not any(d in (ROOT / path).read_text(encoding="utf-8") for d in DASHES), path


def test_open_platform_collectors_are_off_and_the_job_is_manual_only(config):
    # Dec 2 2026, Kint: "what you provided are all flops!". Nothing is fetched from Bluesky, Mastodon, Lemmy or feeds.
    for key in ("bluesky", "mastodon", "lemmy", "editorial"):
        assert config[key]["enabled"] is False, key
    calls = []

    def fetch(session, config, since):
        calls.append(1)
        return []

    result = trending.collect(config, NOW, session=object(),
                              sources=tuple((name, fetch) for name, _ in trending.SOURCES))
    assert calls == [] and result["items"] == [] and all(s.get("off") for s in result["sources"])
    workflow = (ROOT / ".github" / "workflows" / "trending.yml").read_text(encoding="utf-8")
    assert "schedule:" not in workflow and "cron:" not in workflow and "workflow_dispatch:" in workflow
    assert json.loads((ROOT / "data" / "trending" / "latest.json").read_text(encoding="utf-8"))["items"] == []
