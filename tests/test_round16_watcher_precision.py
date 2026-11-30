"""Watcher precision (Dec 1 2026). Kint: "please make sure that we are only providing the accurate information" and
"please do not provide wrong ones". Every wrong Slack alert from the week of Nov 23 to Dec 1 must now be skipped (or
held as a rumor), and the right ones must still go out, once. Nothing here sends a Slack message."""
import re
from datetime import timedelta
from pathlib import Path

import pytest

import classify
import cloud_nudge
import run
from conftest import NOW, make_item
from dedupe import Store

ROOT = Path(__file__).resolve().parents[1]

# (title, source, source_type, summary): this week's wrong alerts, word for word from the feeds.
WRONG = {
    "ttartisan": ("Just announced: New TTArtisan AF 12mm f/2.8 FE lens", "Sony Alpha Rumors", "rumor",
                  "TTartisan announced the new 12mm f/2.8 FE lens you can preorder now at BHphoto, Amazon, TTartisan."),
    "masoc": ("masoc RAW photo and video editor for iPhone, iPad and Mac price and availability announced",
              "Camera Jabber", "news", "A solo developer's Apple-only editor promises film looks."),
    "chinese lenses": ("Four new Chinese lenses for Leica M-mount released", "Photo Rumors", "rumor",
                       "Four new Chinese lenses for Leica M-mount were recently released."),
    "om leak": ("OM Digital Solutions reports OM SYSTEM member-data leak linked to KARTE breach", "43 Rumors", "rumor",
                "OM Digital Solutions says some OM SYSTEM member information was exposed."),
    "leica bags": ("Leica Introduces Two New Camera Bags Made by Billingham", "PetaPixel", "news",
                   "Leica has partnered with British camera bag manufacturer Billingham to introduce two new camera "
                   "bags designed specifically for its mirrorless cameras."),
    "3 legged thing": ("3 Legged Thing Fred QD L-bracket for Fujifilm X100 VI price, specifications and availability "
                       "announced", "Camera Jabber", "news",
                       "Britain's 3 Legged Thing has made a dedicated Arca-Swiss L-bracket for the X100 VI."),
    "gfx firmware": ("Fujifilm GFX100RF firmware 1.14 released", "Camera Jabber", "news",
                     "Fujifilm has released firmware version 1.14 for the GFX100RF medium format compact, a minor "
                     "bug-fix update."),
    "sg-image": ("Now available: SG-image 7.5mm f/2.8 APS-C lens for Nikon Z-mount", "Nikon Rumors", "rumor",
                 "The previously reported SG-image 7.5mm f/2.8 APS-C lens for Nikon Z-mount is now available."),
}
SONY_RUMOR = ("One source claims Sony will announce some kind of new \u201csoftware\u201d related news on December 2",
              "Sony Alpha Rumors", "rumor",
              "One source claims that Sony will have some kind of photography related software announcement on "
              "December 2.")
OPINION = [
    "1985 body, modern tech\u2026 Does Canon\u2019s R8 refresh actually work?",
    "Is the Legendary Nikon D700 Still Relevant at 19 Years Old?",
    "What to expect next from Nikon (updated November 2026)",
    "Photographer fakes Fujifilm Classic Chrome on a Nikon Zf \u2013did they succeed?",
    "Is your phone quality holding your content back? I think Canon's compact creator camera is the upgrade you need",
]
NIKON_ZR = [
    ("Nikon ZR firmware 2.00 is out now \u2013 bringing RED color science to this compact video camera",
     "Digital Camera World", "news",
     "Firmware 2.00 for the Nikon ZR increases RED color science options, improves operability and more"),
    ("Nikon ZR firmware 2.00 brings RED\u2019s Log3G10 to H.265 recording", "Camera Jabber", "news",
     "Nikon's first major firmware update for the ZR adds RED colour science to compact H.265 files."),
]
LEICA_FW = ("6 Leica cameras get 8 new features, including focus bracketing and AF improvements, in free firmware "
            "update", "Digital Camera World", "news",
            "All Leica cameras from the Q3 and SL3 family receive a major free firmware update \u2013 and a shared "
            "new feature is focus bracketing")
LUMINAR = [
    ("Skylum Luminar has been updated \u2013 and it\u2019s made photo editing so much easier than before!",
     "Amateur Photographer", "news", "Learn how the Skylum Luminar Fall Upgrade 2026 makes photo editing easier."),
    ("The Luminar Fall Update Adds Intelligent Masking", "Fstoppers", "news",
     "Luminar has responded with cutting-edge features that will make editors happy."),
]


def item(entry, hours_old=1):
    title, source, source_type, summary = entry
    return make_item(title, source=source, source_type=source_type, summary=summary, hours_old=hours_old)


def ready_titles(result):
    return [story.title for story, _, _ in result["ready"]]


@pytest.mark.parametrize("name", sorted(WRONG))
def test_each_wrong_alert_of_the_week_is_now_skipped(rules, now, name):
    result = run.process([item(WRONG[name])], Store(), rules, False, now)
    assert result["ready"] == [] and result["held"] == [], name


def test_a_rumor_sites_claim_is_never_sent_as_official(rules, now):
    assert classify.item_label({"title": SONY_RUMOR[0], "source_type": "rumor", "summary": SONY_RUMOR[3]},
                               rules) == classify.RUMOR
    result = run.process([item(SONY_RUMOR)], Store(), rules, False, now)
    assert result["ready"] == []  # one source, a rumor: held at most, never alerted
    guess = "Fujifilm X Summit Paris announced for December 2nd (new X-T6 & XF 50-140mm f/2.8 II?)"
    assert classify.item_label({"title": guess, "source_type": "rumor"}, rules) == classify.RUMOR


@pytest.mark.parametrize("title", OPINION)
def test_opinion_and_explainer_headlines_are_skipped_not_held(rules, now, title):
    result = run.process([make_item(title, source="Digital Camera World")], Store(), rules, False, now)
    assert result["ready"] == [] and result["held"] == []


def test_the_right_alerts_still_go_out_once(rules, now):
    items = [item(e) for e in NIKON_ZR] + [item(LEICA_FW)] + [item(LUMINAR[0], 30), item(LUMINAR[1], 2)]
    result = run.process(items, Store(), rules, False, now)
    titles = ready_titles(result)
    assert len(titles) == 3, titles
    assert sum("Nikon ZR firmware 2.00" in t for t in titles) == 1
    assert sum("6 Leica cameras" in t for t in titles) == 1
    assert sum("Luminar" in t for t in titles) == 1  # the Fall Update once, not twice
    assert all(label == classify.OFFICIAL for _, label, _ in result["ready"])


def test_luminar_told_twice_on_two_days_is_one_story_and_one_alert(rules, now):
    store = Store()
    first = run.process([item(LUMINAR[0], 2)], store, rules, False, now - timedelta(days=2))
    assert len(first["ready"]) == 1
    store.mark_alerted(first["ready"][0][0], classify.OFFICIAL)
    second = run.process([item(LUMINAR[1], 1)], store, rules, False, now)
    assert second["ready"] == []


def test_an_unrelated_headline_no_longer_rescues_a_skipped_story(rules, now):
    # The OM data leak was grouped with "Do we want to invest in a new sensor? Yeah" (both only named "OM"), and
    # that second headline let the leak through as a 2-source rumor.
    leak = item(WRONG["om leak"], 3)
    sensor = make_item('"Do we want to invest in a new sensor? Yeah" says OM System, amid rumors of new Micro Four '
                       'Thirds camera tech', source="Digital Camera World", hours_old=1)
    store = Store()
    result = run.process([leak, sensor], store, rules, False, now)
    assert not any("data leak" in t for t in ready_titles(result))
    stories = store.recent_stories(30, now)
    assert not any(len(s.sources) > 1 for s in stories)  # not grouped any more


def test_insta360_stories_are_not_grouped_just_for_the_brand_name(rules, now):
    winter = make_item("Insta360\u2019s X6 Winter Update Syncs 360\u00b0 Video Capture with the Slopes App",
                       summary="Insta360 has announced a winter update for the X6 360-degree camera.")
    rumor = make_item("Insta360 Ace Pro 3 camera rumored to be announced on December 1st", source="Photo Rumors",
                      source_type="rumor")
    store = Store()
    run.process([winter, rumor], store, rules, False, now)
    assert all(len(s.sources) == 1 for s in store.recent_stories(30, now))


def test_a_big_brands_own_lens_for_another_mount_still_counts(rules):
    assert classify.gate_problem("Sigma releases 3 lenses for Canon RF mount", "", "Sigma", rules) is None
    assert classify.mount_maker("Four new Chinese lenses for Leica M-mount released", rules)
    assert classify.gate_problem("Canon Announces R6 III: what's new?", "", "Canon", rules) is None


def test_wrong_waiting_for_a_carousel_stories_are_withdrawn_and_a_made_carousel_is_kept(rules, now):
    # Fix 9: the stories sent under the old rules leave "Waiting for a carousel". Nothing is deleted or sent.
    store = Store()
    store.db.executescript("CREATE TABLE IF NOT EXISTS carousel_builds (id INTEGER PRIMARY KEY, story_id INTEGER, "
                           "built_at TEXT, status TEXT, folder TEXT, message TEXT);")
    loose = dict(rules, big_brands=[], photo_relevance={k: [] for k in classify.RELEVANCE_KEYS},
                 rumor_site_block_words=[])
    entries = [WRONG["sg-image"], WRONG["leica bags"], SONY_RUMOR, LEICA_FW, WRONG["gfx firmware"]]
    old = run.process([item(e) for e in entries], store, loose, False, now)  # what the old, looser rules sent
    sent = [(story, label) for story, label, _ in old["ready"]]
    sent += [(story, classify.OFFICIAL) for story in old["held"]]  # the old rules sent the Sony claim as OFFICIAL
    for story, label in sent:
        store.mark_alerted(story, label)
        store.db.execute("INSERT INTO carousel_builds(story_id,built_at,status,folder,message) VALUES(?,?,?,?,?)",
                         (story.id, now.isoformat(), "needs_kint", None, "Waiting for a carousel."))
    made = next(s for s, _ in sent if "GFX100RF" in s.title)
    store.db.execute("INSERT INTO carousel_builds(story_id,built_at,status,folder,message) VALUES(?,?,?,?,?)",
                     (made.id, now.isoformat(), "ok", "x", "built"))
    store.db.commit()
    run.refresh_stored(store, rules, now)
    status = {row[1]: row[0] for row in store.db.execute(
        "SELECT b.status, s.title FROM carousel_builds b JOIN stories s ON s.id=b.story_id WHERE b.status!='ok'")}
    by = lambda word: next(v for k, v in status.items() if word in k)  # noqa: E731
    assert by("SG-image") == "withdrawn" and by("Billingham") == "withdrawn" and by("One source claims") == "withdrawn"
    assert by("6 Leica cameras") == "needs_kint"  # the right one stays
    assert by("GFX100RF") == "needs_kint"  # a carousel was already made: never touched
    sony = next(s for s in store.recent_stories(30, now) if "One source claims" in s.title)
    assert sony.last_alert_label == classify.RUMOR and not sony.dismissed
    pending = [row[0] for row in store.db.execute(
        "SELECT title FROM stories WHERE last_alert_label='OFFICIAL' AND dismissed=0")]
    assert not any("SG-image" in t or "Billingham" in t for t in pending)


def test_the_cloud_is_asked_to_run_more_often_and_the_state_push_retries():
    workflow = (ROOT / ".github" / "workflows" / "watch.yml").read_text(encoding="utf-8")
    assert len(re.findall(r'- cron: "\d+ \* \* \* \*"', workflow)) == 4
    assert "for attempt in 1 2 3 4 5 6" in workflow and "git rebase --abort" in workflow
    assert cloud_nudge.QUIET_MINUTES <= 50
    task = (ROOT / "scripts" / "setup-hourly-task.ps1").read_text(encoding="utf-8")
    assert "-RepetitionInterval (New-TimeSpan -Minutes 30)" in task


def test_a_wrong_story_sent_this_week_as_a_rumor_is_dismissed_too(rules, now):
    # The OM member-data leak was sent as a rumor (no "Waiting for a carousel" row), so it leaves the sent list too.
    store = Store()
    loose = dict(rules, big_brands=[], photo_relevance={k: [] for k in classify.RELEVANCE_KEYS})
    store.db.executescript("CREATE TABLE IF NOT EXISTS carousel_builds (id INTEGER PRIMARY KEY, story_id INTEGER, "
                           "built_at TEXT, status TEXT, folder TEXT, message TEXT);")
    old = run.process([item(WRONG["om leak"])], store, loose, False, now)
    story = (old["held"] or [s for s, _, _ in old["ready"]])[0]
    store.mark_alerted(story, classify.RUMOR)
    store.db.commit()
    run.refresh_stored(store, rules, now)
    leak = next(s for s in store.recent_stories(30, now) if "data leak" in s.title)
    assert leak.dismissed
    # The same story, but sent long ago: left as it was.
    store2 = Store()
    store2.db.executescript("CREATE TABLE IF NOT EXISTS carousel_builds (id INTEGER PRIMARY KEY, story_id INTEGER, "
                            "built_at TEXT, status TEXT, folder TEXT, message TEXT);")
    later = now + timedelta(days=10)
    old = run.process([item(WRONG["om leak"])], store2, loose, False, now)
    story = (old["held"] or [s for s, _, _ in old["ready"]])[0]
    store2.mark_alerted(story, classify.RUMOR)
    store2.db.commit()
    run.refresh_stored(store2, rules, later)
    assert not next(s for s in store2.recent_stories(30, later) if "data leak" in s.title).dismissed


def test_the_dashboard_shows_a_withdrawn_story_as_withdrawn_not_waiting():
    import dashboard
    import runlog
    outcome = {"story_id": 1, "title": "t", "status": runlog.ALERTED, "label": classify.OFFICIAL, "seen_at": None}
    repeat = dashboard.story_from_outcome(outcome, {"id": 1, "title": "t", "brand": "Skylum"}, [], None)
    dashboard.withdrawn_by_rules(repeat, {"dismissed": 1, "skipped": None, "last_alert_label": classify.OFFICIAL})
    assert repeat["status"] == runlog.REJECTED and repeat["reason"].startswith("Withdrawn")
    claim = dashboard.story_from_outcome(outcome, {"id": 1, "title": "t", "brand": "Sony"}, [], None)
    dashboard.withdrawn_by_rules(claim, {"dismissed": 0, "last_alert_label": classify.RUMOR})
    assert claim["status"] == runlog.ALERTED and claim["label"] == classify.RUMOR
    kept = dashboard.story_from_outcome(outcome, {"id": 1, "title": "t", "brand": "Nikon"}, [], None)
    dashboard.withdrawn_by_rules(kept, {"dismissed": 0, "last_alert_label": classify.OFFICIAL})
    assert kept["status"] == runlog.ALERTED and kept["label"] == classify.OFFICIAL


LUMIX_GUESS = ("Everything points towards major Lumix releases in early 2027", "L-Rumors", "rumor",
               "Panasonic is expected to release major new Lumix cameras early next year.")
LEICA_ON_RUMOR_SITE = ("Leica releases firmware 5.0.0 for SL3 and Q3 cameras", "L-Rumors", "rumor",
                       "Leica released firmware 5.0.0 for the SL3 and Q3 cameras.")


def test_a_rumor_sites_guess_about_next_year_is_never_official(rules, now):
    # Sent as official on Dec 1 2026 (2:18 AM Manila) after the first precision change: "releases" read as a release.
    assert classify.item_label({"title": LUMIX_GUESS[0], "source_type": "rumor"}, rules) == classify.RUMOR
    result = run.process([item(LUMIX_GUESS)], Store(), rules, False, now)
    assert result["ready"] == []


def test_a_rumor_site_alone_never_makes_a_story_official(rules, now):
    # The same Leica firmware was already sent from Digital Camera World; L-Rumors alone must not send it again.
    result = run.process([item(LEICA_ON_RUMOR_SITE)], Store(), rules, False, now)
    assert result["ready"] == [] and len(result["held"]) == 1
    both = run.process([item(LEICA_ON_RUMOR_SITE, 3), make_item(
        "Leica releases firmware 5.0.0 for SL3 and Q3 cameras with focus bracketing", source="PetaPixel")],
        Store(), rules, False, now)
    assert [label for _, label, _ in both["ready"]] == [classify.OFFICIAL]


def test_an_old_held_story_is_never_sent_after_a_rules_change(rules, now):
    # Story 22 was first seen 18 days earlier, held as a rumor, and sent when the rules changed. Never again.
    store = Store()
    old = make_item("Canon EOS R5 Mark III announced with 60MP sensor", source="PetaPixel", hours_old=1)
    run.process([old], store, dict(rules, big_brands=["Nikon"]), False, now - timedelta(days=18))  # skipped then
    result = run.process([], store, rules, False, now)
    assert result["ready"] == []


def test_a_sent_rumor_site_only_story_is_withdrawn_from_waiting(rules, now):
    store = Store()
    store.db.executescript("CREATE TABLE IF NOT EXISTS carousel_builds (id INTEGER PRIMARY KEY, story_id INTEGER, "
                           "built_at TEXT, status TEXT, folder TEXT, message TEXT);")
    old = run.process([item(LEICA_ON_RUMOR_SITE)], store, rules, False, now)
    story = old["held"][0]
    store.mark_alerted(story, classify.OFFICIAL)  # what happened on Dec 1 2026
    store.db.execute("INSERT INTO carousel_builds(story_id,built_at,status,folder,message) VALUES(?,?,?,?,?)",
                     (story.id, now.isoformat(), "needs_kint", None, "Waiting for a carousel."))
    store.db.commit()
    run.refresh_stored(store, rules, now)
    assert store.db.execute("SELECT status FROM carousel_builds WHERE story_id=?", (story.id,)).fetchone()[0] == \
        "withdrawn"
