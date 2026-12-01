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
        assert section.count('class="tr-card') == (len(latest.get("items") or []) + len(reference)
                                                   + len(trending.load_curated()))
        assert "<img" not in section and 'data-tr-cat=""' in section
        assert 'href="http:' not in section
        assert not any(d in section for d in DASHES)
        nav = page.split('data-nav="trending"', 1)[1].split("</button>", 1)[0]
        assert f'<span class="badge">{trending.count(latest, trending.load_curated())}</span>' in nav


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


# ---------- Dec 2 2026: hand-picked Facebook posts replace the open platform search ----------

CURATED_PATH = ROOT / "data" / "trending" / "curated.json"


def test_curated_posts_are_the_twelve_facebook_finds_with_numbers_as_facebook_showed_them(config):
    assert trending.check_curated(trending.load_curated(), config) == []
    items = [i for i in trending.load_curated() if i["platform"] == "Facebook"][:12]
    assert all(i["platform"] == "Facebook" and i["source_label"] == "Facebook, checked Dec 2, 2026" for i in items)
    assert all(i["url"].startswith("https://www.facebook.com/photo/?fbid=") for i in items)
    first = items[0]
    assert first["creator"] == "CamGeek PH" and first["engagement"] == {"reactions": "23K", "comments": "490",
                                                                         "shares": "6.6K"}
    assert first["url"] == "https://www.facebook.com/photo/?fbid=658350616569266&set=a.227384456332553"
    david = [i for i in items if i["creator"] == "David Molnar"]
    assert len(david) == 1 and david[0].get("top_performer") is True and david[0]["date_text"] == "Nov 23, 2026"
    text = CURATED_PATH.read_text(encoding="utf-8")
    for unread in ("Shadi", "Amanda Hays", "Scenic Snapper", "Joel Grimes"):
        assert unread not in text
    assert not any(d in text for d in DASHES)


def test_numbers_as_facebook_writes_them_sort_correctly():
    assert trending.parse_count("6.6K") == 6600 and trending.parse_count("23K") == 23000
    assert trending.parse_count("1K") == 1000 and trending.parse_count("490") == 490
    assert trending.parse_count("1,204") == 1204 and trending.parse_count("1.2M") == 1_200_000
    assert trending.parse_count("lots") is None and trending.parse_count("") is None


def test_the_page_shows_only_the_top_performer_then_curated_posts_most_shared_first():
    html = trending.panel()
    items = trending.load_curated()
    assert html.count('class="tr-card') == 1 + len(items)
    order = [html.index(f"id: {i['id']}") for i in sorted(items, key=lambda i: -trending.number(i, "shares"))]
    assert order == sorted(order) and html.index("tpm-facebook-calories") < order[0]
    assert "6.6K shares (Facebook, checked Dec 2, 2026)" in html and "about 1y" in html
    assert 'data-tr-sort="shares" aria-pressed="true"' in html and 'data-tr-sort="reactions"' in html
    assert 'data-shares="6600"' in html and 'data-tr-cat="Settings/How-to"' in html
    assert "Bluesky" in html and "turned off" in html
    assert "bsky.app" not in html and "mastodon.social" not in html and "lemmy.world" not in html
    assert html.count("TPM top performer") == 2 and "<img" not in html
    assert "&amp;idorvanity=1712132369005247" in html and not any(d in html for d in DASHES)


def test_a_bad_curated_item_is_reported(config):
    good = trending.load_curated()[0]
    bad = [good, dict(good), dict(good, id="x", url="http://a", category="Cats",
                                  engagement={"shares": "many"}, remake="")]
    problems = " | ".join(trending.check_curated(bad, config))
    for words in ("used twice", "https://", "unknown category", '"many"', "remake is missing"):
        assert words in problems


X_KEPT = {"2127016320965509577": "noorielova", "1669160550956253185": "historyinmemes",
          "1841932890952892768": "historyinmemes", "2010421332987482578": "Rainmaker1973",
          "2122595096499777626": "noorielova", "1524113965415952384": "HarrisHeller",
          "1967209214905909734": "Rainmaker1973"}


def test_the_seven_chosen_x_posts_keep_exact_numbers_and_their_warnings(config):
    xs = {i["id"][2:]: i for i in trending.load_curated() if i["platform"] == "X"}
    assert set(xs) == set(X_KEPT)
    for status, handle in X_KEPT.items():
        item = xs[status]
        assert item["url"] == f"https://x.com/{handle}/status/{status}"
        assert set(item) <= set(trending.CURATED_FIELDS) | {"summary", "date_text", "carousel", "images"}
    assert xs["2127016320965509577"]["engagement"] == {"reactions": "26097", "comments": "19", "shares": "5344",
                                                        "quotes": "122"}
    for status in ("2127016320965509577", "2122595096499777626"):
        assert "Engagement may be boosted; use the concept only." in xs[status]["summary"]
    for status in ("1669160550956253185", "1841932890952892768"):
        assert "museum or Kodak sources" in xs[status]["summary"]
    text = CURATED_PATH.read_text(encoding="utf-8")
    for dropped in ("source_text", "image_note", "created_at", '"rank"', "elleyoon0", "FIFAWorldCup", "Kubrick"):
        assert dropped not in text


def test_x_cards_use_x_words_and_sort_with_the_facebook_posts():
    html = trending.panel()
    assert "26097 likes \u00b7 19 replies \u00b7 5344 reposts \u00b7 122 quotes (X API, checked Dec 2, 2026)" in html
    assert html.index("tpm-facebook-calories") < html.index("facebook-658350616569266") < html.index(
        "x-2127016320965509577") < html.index("facebook-1108983236957430")
    assert "pbs.twimg.com" not in html and "<img" not in html and "never another photographer" in html


def test_green_label_lighting_carousel_is_added_with_its_numbers():
    item = [i for i in trending.load_curated() if i["creator"] == "Green Label"]
    assert len(item) == 1 and item[0]["engagement"] == {"reactions": "461", "comments": "76", "shares": "240"}
    assert item[0]["url"].startswith("https://www.facebook.com/greenlabel2016/posts/pfbid027H7UVZ")
    assert item[0]["date_text"] == "May 25, 2025" and item[0]["images"] == 7
    assert len([i for i in trending.load_curated() if i["platform"] == "Facebook"]) == 13
    assert "Carousel: 7 images" in trending.panel()
