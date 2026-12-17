"""Carousels without Claude: a person (or Grok Bot) writes the plan, and the existing code checks and renders it.

Claude is never called here. The plan JSON has the same shape as the plan Claude used to draft (see
docs/plan-schema.md), plus a few build fields: the official page, the official images for each slide and,
optionally, the fact and image check verdicts. Everything that does not need Claude still runs exactly as on any
build:

- the official page must be on the brand's official domains (config/carousel.yaml) and long enough to be a source,
- every fact's quote must appear word for word in the official page text (carousel_plan.verify),
- the product name must be written the way the official page writes it,
- no em or en dashes, spaced hyphens, hashtags or overflowing text (carousel_text lint, design check),
- every image must be on an official domain, must really appear on the official page named for it, must download
  as a real JPEG, PNG or WebP of at least 1000px with no AI metadata, and must pass the image check verdict
  (matches the product, real photo or official screenshot, shows the slide's subject, no watermark, no person as
  the subject, not AI generated). A feature slide only takes an image named for its own feature,
- the slides are rendered at 1080 x 1440, with the YOUR TAKE closing slide when there is room,
- the fact check, sources and review files are written, and a draft that passes becomes Waiting for approval.

By default the build is strict: a claim whose quote is not on the official page stops the build with the list of
claims to fix (nothing is silently dropped). --allow-removed keeps the old behaviour (the claim is removed).

python scripts/build_from_plan.py --story 72 --plan data/plans/story-72.json --dry-run
python scripts/build_from_plan.py --story 72 --plan data/plans/story-72.json [--verdicts v.json]

A dry run writes to output/plan-previews/ (never synced, never on the dashboard), sends no Slack message, records
nothing and pushes nothing. A real build writes the carousel folder, records it, sends the existing "Carousel ready
for approval" Slack message (the webhook from .env, never printed) and pushes state/ after the public safety check.
Nothing is ever posted to Facebook or Instagram.
"""
from __future__ import annotations

import contextlib
import copy
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import activity
import border_trim
import hd_source
import ui_panels
import carousel
import carousel_plan
import carousel_status
import dashboard
import dedupe
import downloads
import image_override
import image_pick
import images
import official
import timing

ROOT = Path(__file__).resolve().parent.parent
PLAN_DIR = ROOT / "data" / "plans"  # local only (data/ is never committed)
PREVIEW_ROOT = ROOT / "output" / "plan-previews"  # dry runs: never synced to state/, never on the dashboard
BUILD_KEYS = ("story", "brand", "official_url", "images", "verdicts", "author", "notes", "instagram_hashtags", "title",
              "closing_question", "price_source_url", "folder_date")
FEATURE_TITLE_MIN, FEATURE_TITLE_MAX = 12, 110  # a feature carousel's own title (see feature_title)
HASHTAG = re.compile(r"[A-Za-z][A-Za-z0-9]{1,29}")
HASHTAGS_MIN, HASHTAGS_MAX = 3, 8
DEFAULT_AUTHOR = "Grok Bot"
NUMBERED_IMAGE = re.compile(r"^\d\d(-old)?\.(jpg|jpeg|png|webp)$", re.I)


class PlanInputError(carousel.Refused):
    """The plan file or the verdicts file cannot be used as written."""


# ---------- reading the files ----------

def read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise PlanInputError(f"cannot read {Path(path).name}: {type(exc).__name__}") from exc
    except ValueError as exc:
        raise PlanInputError(f"{Path(path).name} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PlanInputError(f"{Path(path).name} must hold one JSON object")
    return data


def split_input(data: dict) -> tuple[dict, dict]:
    """(the plan exactly as Claude used to draft it, the build fields). plan.json in the folder keeps only the plan."""
    plan = {k: copy.deepcopy(v) for k, v in data.items() if k not in BUILD_KEYS}
    meta = {k: copy.deepcopy(data[k]) for k in BUILD_KEYS if k in data}
    return plan, meta


def folder_date(meta: dict) -> str | None:
    """The plan's optional "folder_date" (YYYY-MM-DD): the date in the preview folder's name. The share page keeps the
    newest folders first, so a story whose official announcement is later than the day its rumor was first seen gets
    the announcement day. The rest of the folder name (the title slug) is not changed. None when the plan has none."""
    value = meta.get("folder_date")
    if value is None:
        return None
    text = str(value).strip()
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        raise PlanInputError(f"folder_date must be a date written YYYY-MM-DD, not {text!r}") from None
    if len(text) != 10:
        raise PlanInputError(f"folder_date must be a date written YYYY-MM-DD, not {text!r}")
    return text


def feature_title(meta: dict) -> str | None:
    """The plan's own "title": a second carousel about one feature of a story (for example Glow from the Lightroom
    release story), with its own title and its own preview folder, so the story's main preview is kept. None when the
    plan has no title (the carousel is the story's own, named after the story as before)."""
    value = meta.get("title")
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not FEATURE_TITLE_MIN <= len(text) <= FEATURE_TITLE_MAX:
        raise PlanInputError(f"title must be {FEATURE_TITLE_MIN} to {FEATURE_TITLE_MAX} characters, not {len(text)}")
    if re.search(r"[\u2013\u2014]|\s-\s", text):
        raise PlanInputError("title: no em or en dashes and no spaced hyphens")
    return text


def plan_path_for(story_id, plan_dir: Path | None = None) -> Path | None:
    """data/plans/story-<id>.json (or <id>.json). None when no plan was written for the story."""
    folder = Path(plan_dir) if plan_dir else PLAN_DIR
    for name in (f"story-{story_id}.json", f"{story_id}.json"):
        if (folder / name).is_file():
            return folder / name
    return None


def verdicts_path_for(plan_path: Path) -> Path | None:
    """story-72.verdicts.json beside story-72.json, when there is one."""
    candidate = plan_path.with_name(plan_path.stem + ".verdicts.json")
    return candidate if candidate.is_file() else None


def load_verdicts(data: dict | None) -> tuple[dict[str, dict], dict[str, dict]]:
    """({fact id: {"verdict", "quote"}}, {image key: check}) from a verdicts object.

    {"facts": {"slide1.body": {"verdict": "CONFIRMED", "quote": "..."}}, "images": {"ENHANCE": {...}}}
    Facts not listed are decided by the quote check alone (the quote must be on the official page)."""
    if not data:
        return {}, {}
    facts_in = data.get("facts") or {}
    images_in = data.get("images") or {}
    if not isinstance(facts_in, dict) or not isinstance(images_in, dict):
        raise PlanInputError("verdicts: facts and images must be JSON objects")
    facts = {}
    for fact_id, value in facts_in.items():
        if not isinstance(value, dict) or value.get("verdict") not in carousel_plan.VERDICTS:
            raise PlanInputError(f"verdicts: {fact_id} needs a verdict, one of {', '.join(carousel_plan.VERDICTS)}")
        facts[str(fact_id)] = {"verdict": value["verdict"], "quote": str(value.get("quote") or "")}
    return facts, {str(k): v for k, v in images_in.items()}


# ---------- images ----------

def _url_key(url: str) -> str:
    parts = urlsplit(url if "//" in url else "https://" + url.lstrip("/"))
    return f"{(parts.hostname or '').lower()}{parts.path}"


def image_on_page(image_url: str, markup: str, page_url: str) -> tuple[bool, str]:
    """(found, alt text): the image really appears on the official page (an img, srcset, og:image, or the file's
    address anywhere in the page source, ignoring the size query)."""
    found, _ = images.parse_page(markup, page_url)
    want = _url_key(image_url)
    for item in found:
        if _url_key(item["src"]) == want:
            return True, item.get("alt", "")
    path = urlsplit(image_url).path
    # The whole file name: /whats-new-acr-glow must not match inside /whats-new-acr-glow-tool (another picture).
    if path and len(path) > 8 and re.search(re.escape(path) + r"(?![\w.-])", markup):
        return True, ""
    return False, ""


def slot_for_key(key: str, views: list[dict]) -> str | None:
    """The image slot ("03", "05-old") a plan image key points at: cover, price, comparison, comparison-old, or a
    feature slide's headline (the feature name, so the image follows its feature)."""
    wanted = key.strip().lower()
    for number, view in enumerate(views, 1):
        if wanted == "cover" and view["type"] == "cover":
            return f"{number:02d}"
        if wanted in ("price", "comparison") and view["type"] == wanted:
            return f"{number:02d}"
        if wanted == "comparison-old" and view["type"] == "comparison":
            return f"{number:02d}-old"
    if wanted in ("cover", "price", "comparison", "comparison-old"):
        return None
    return image_override.slot_for_feature(key, views)


def instagram_hashtags(value) -> list[str]:
    """The plan's Instagram hashtags as ["#Photoshop", ...]. They go on the TPM Instagram caption only (Facebook and
    David's caption never carry hashtags): letters and digits, 3 to 8 of them, no repeats."""
    if not value:
        return []
    if not isinstance(value, list):
        raise PlanInputError("instagram_hashtags must be a list of words, for example [\"Photoshop\", \"PhotoEditing\"]")
    tags, seen = [], set()
    for item in value:
        word = str(item).strip().lstrip("#")
        if not HASHTAG.fullmatch(word):
            raise PlanInputError(f"instagram_hashtags: {item!r} must be one word of letters and digits")
        if word.lower() in seen:
            raise PlanInputError(f"instagram_hashtags: {item!r} is listed twice")
        seen.add(word.lower())
        tags.append("#" + word)
    if not HASHTAGS_MIN <= len(tags) <= HASHTAGS_MAX:
        raise PlanInputError(f"instagram_hashtags: use {HASHTAGS_MIN} to {HASHTAGS_MAX} hashtags, not {len(tags)}")
    return tags


CLOSING_QUESTION_MAX = 48


def closing_question(value) -> str | None:
    """The plan's own closing slide question (a build field), for a carousel about one product, for example
    "Would you add this lens to your kit?". Shown in capitals. None keeps the standard wording. It must be a plain
    question that states no product fact: one sentence ending in a question mark, with no digits, no dashes."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text.endswith("?") or text.count("?") != 1 or len(text) > CLOSING_QUESTION_MAX:
        raise PlanInputError(f"closing_question: one question of at most {CLOSING_QUESTION_MAX} characters ending in "
                             "a question mark")
    if any(ch.isdigit() for ch in text) or any(ch in text for ch in "\u2014\u2013-/"):
        raise PlanInputError("closing_question: no digits, dashes or slashes (it states no product fact)")
    return text.upper()


def add_instagram_hashtags(out_dir: Path, tags: list[str]) -> None:
    """Appends the hashtag block to captions.txt (read by downloads.account_captions for TPM Instagram only)."""
    if not tags:
        return
    path = out_dir / "captions.txt"
    text = path.read_text(encoding="utf-8").rstrip("\n")
    path.write_text(text + "\n\n" + downloads.HASHTAG_HEADER + "\n" + " ".join(tags) + "\n", encoding="utf-8")


def feature_slots(views: list[dict]) -> dict[str, str]:
    """{slot: headline} of every feature slide ("02": "RELIGHT")."""
    return {f"{number:02d}": view.get("headline", "") for number, view in enumerate(views, 1)
            if view.get("type") == "feature"}


def require_feature_images(placed: dict, views: list[dict]) -> None:
    """Every feature slide must show its own checked official image. A slide with none stops the build: find a real
    official image of that feature, or leave the feature out. The cover may be a collage of the feature images, and
    the YOUR TAKE closing slide states no product fact. How-to STEP slides are no exception (Kint): every slide has a
    real official graphic. Steps whose controls no official screenshot shows go on the matching feature slide."""
    bare = [f"slide {slot} ({' '.join(str(head).split())})" for slot, head in feature_slots(views).items()
            if slot not in placed]
    if bare:
        raise PlanInputError(
            f"{len(bare)} feature slide(s) have no official image: {', '.join(bare)}. Every feature slide needs its "
            "own real official image (add it under images, keyed by the slide's headline), or drop that slide")


def place_images(entries: dict, checks: dict, views: list[dict], out_dir: Path, domains: list[str],
                 fetch_page=None, fetch_image=None, trim=border_trim.trim_border,
                 known_images: dict | None = None, crop_images=border_trim.crop_many,
                 hd_fetch_text=None) -> tuple[dict, list[str], str]:
    """Checks and places every image the plan names. Returns ({slot: entry}, log lines for sources.md, candidates.md).

    Strict: an image that fails any rule stops the build with the reason, so a wrong photo is never shown."""
    fetch_page = fetch_page or official.fetch_html
    if hd_fetch_text is None and fetch_image is None:
        hd_fetch_text = hd_source.fetch_text  # a real build asks the image server for the full size file (HD)
    fetch_image = fetch_image or images.fetch_bytes
    if entries and not isinstance(entries, dict):
        raise PlanInputError("images must be a JSON object: {\"FEATURE NAME\": {\"image_url\", \"page_url\"}}")
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    for stale in images_dir.iterdir():  # only this plan's images can be rendered
        if stale.is_file() and NUMBERED_IMAGE.match(stale.name):
            stale.unlink()
    pages: dict[str, str] = {}
    known_pages = image_override.known_page_image_list() if known_images is None else known_images
    unreadable_notes: list[str] = []
    chosen: list[tuple[str, str, dict, bytes, str]] = []
    used_on_features: dict[tuple, str] = {}
    crops: dict[str, tuple] = {}
    compares: dict[str, float] = {}  # key: where the official before and after line sits (BEFORE and AFTER badges)
    for key, entry in (entries or {}).items():
        if not isinstance(entry, dict) or not entry.get("image_url") or not entry.get("page_url"):
            raise PlanInputError(f"image {key!r}: needs image_url and page_url")
        image_url, page_url = entry["image_url"], entry["page_url"]
        slot = slot_for_key(key, views)
        if slot is None:
            raise PlanInputError(f"image {key!r}: no slide is about that (use cover, price, comparison, "
                                 "comparison-old or a feature slide's headline)")
        if not official.host_allowed(page_url, domains):
            raise PlanInputError(f"image {key!r}: the page {page_url} is not on an official domain ({', '.join(domains)})")
        if not (official.host_allowed(image_url, domains)
                or urlsplit(image_url).hostname == urlsplit(page_url).hostname):
            raise PlanInputError(f"image {key!r}: {image_url} is not hosted on an official domain")
        view = views[int(slot[:2]) - 1]
        if view["type"] == "feature":
            # One official screenshot may show two different steps as two different plain crops (its whole window,
            # then its panel close up); the same crop is never on two feature slides.
            same = (image_url, tuple(entry.get("crop") or ()))
            if same in used_on_features:
                raise PlanInputError(f"image {key!r}: the same image is already on the {used_on_features[same]} "
                                     "slide; a feature slide only shows its own feature")
            used_on_features[same] = view["headline"]
        if page_url not in pages:
            try:
                pages[page_url] = fetch_page(page_url)
            except Exception as exc:
                known = known_pages.get(page_url) or []
                known = [known] if isinstance(known, dict) else known
                if not any(_url_key(k["image_url"]) == _url_key(image_url) for k in known):
                    raise PlanInputError(f"image {key!r}: the official page {page_url} could not be read "
                                         f"({type(exc).__name__})") from exc
                # helpx.adobe.com refuses scripts (403): the images a person saved by hand from the real page
                # (assets/official/overrides.json) stand in for the page. Every other image rule still applies.
                pages[page_url] = "".join(images.og_image_markup(k["image_url"], k.get("title", "")) for k in known)
                unreadable_notes.append(f"image {key}: the page {page_url} refuses scripts, so its known official "
                                        "og:image (assets/official/overrides.json) was matched instead")
        found, alt = image_on_page(image_url, pages[page_url], page_url)
        if not found:
            raise PlanInputError(f"image {key!r}: {image_url} does not appear on the official page {page_url}")
        # HD (round 25): the same official file at its own full size and best quality (no server side upscale,
        # no size capped JPEG). Only the size query changes, so it is still the file found on the official page.
        image_url, hd_note = hd_source.best_url(image_url, fetch_text=hd_fetch_text)
        if hd_note:
            unreadable_notes.append(f"image {key}: {hd_note}")
        try:
            data = fetch_image(image_url)
        except Exception as exc:
            raise PlanInputError(f"image {key!r}: could not be downloaded ({type(exc).__name__})") from exc
        size = images.image_dimensions(data) or (0, 0)
        try:
            crop = ui_panels.parse_crop(entry.get("crop"), size)
            callouts = ui_panels.parse_callouts(entry.get("callouts"), crop, size,
                                                official.page_text(pages[page_url]) if entry.get("callouts") else "")
            compare = ui_panels.parse_before_after(entry.get("before_after"), crop, size)
        except ui_panels.CropError as exc:
            raise PlanInputError(f"image {key!r}: {exc}") from exc
        reason = images.reject_reason({"src": image_url, "alt": alt or entry.get("alt", "")}, data, page_url, domains,
                                      crop=crop)
        if reason == ui_panels.ABSTRACT_REASON:
            raise PlanInputError(f"image {key!r}: {reason}; Kint: never a vague panel. Use a real screenshot whose "
                                 "control names can be read, or a crop (\"crop\") that leaves the whole panel out")
        if reason:
            raise PlanInputError(f"image {key!r}: {reason}")
        check = checks.get(key, entry.get("check"))
        verdict = image_pick.parse_verdict(json.dumps(check)) if isinstance(check, dict) else {
            "unreadable": True, "notes": "no image check was written for it"}
        ok, why = image_pick.decide(verdict, demo=bool(entry.get("demo")))
        if not ok:
            raise PlanInputError(f"image {key!r}: the image check did not pass ({why})")
        chosen.append((key, slot, entry, data, verdict.get("notes", "")))
        crops[key] = (crop, size, callouts)
        if compare is not None:
            compares[key] = compare
    log: list[str] = list(unreadable_notes)
    placed: dict[str, dict] = {}
    # A crop the plan asks for is exact (its callouts are measured on it), so a cropped image is not trimmed again.
    to_crop = [(data, crops[key][0]) for key, _, _, data, _ in chosen if crops[key][0]]
    try:
        cropped = iter(crop_images(to_crop))
    except RuntimeError as exc:
        raise PlanInputError(f"an image could not be cropped ({exc})") from exc
    plain = [data for key, _, _, data, _ in chosen if not crops[key][0]]
    trimmed = iter(images.trim_all(trim, plain))
    ui: dict[str, dict] = {}
    for key, slot, entry, data, notes in chosen:
        crop, source_size, callouts = crops[key]
        if crop:
            final, info = next(cropped), {}
            note = ui_panels.describe_crop(crop, source_size)
            if ui_panels.panel_box(entry["image_url"], source_size):
                note += "; the crop leaves out the official image's unlabeled mock settings panel"
        else:
            result = next(trimmed)
            final, info = result if result is not None else (data, {})
            note = border_trim.describe(info) if info.get("trimmed") else "no strip to trim, used as published"
        if crop or callouts or key in compares:
            # "bytes" ties the entry to this exact file: a later build that puts another image there ignores it.
            ui[slot] = {"crop": list(crop) if crop else None, "callouts": callouts, "bytes": len(final)}
            if key in compares:
                ui[slot]["compare"] = compares[key]
                note += ("; BEFORE and AFTER badges drawn by the slide template on the two sides of the official "
                         "image's own before and after line, the image file itself is unchanged")
        if callouts:
            note += ("; callout boxes drawn by the slide template over the screenshot name its real controls ("
                     + ", ".join(c["label"] for c in callouts) + "), the image file itself is unchanged")
        target = image_override._save(images_dir, slot, final)
        size = images.image_dimensions(final) or (0, 0)
        log.append(f"slide {slot} ({key}): official image placed as {target.name} ({size[0]}x{size[1]}). "
                   f"Image: {entry['image_url']}. Official page: {entry['page_url']}. {note}. "
                   f"Image check (written by the plan author): passes every check. {notes}".rstrip())
        placed[slot] = entry
    md = ["# Images chosen for this plan", "",
          "Every image was picked by the plan author from the brand's official pages and checked by code: official "
          "domain, present on the named official page, real JPEG, PNG or WebP of at least 1000px, no AI metadata, "
          "and a passing image check.", ""]
    md += [f"- slide {slot}: {entry['image_url']} (on {entry['page_url']})" for slot, entry in sorted(placed.items())]
    ui_panels.write_ui(images_dir, ui)
    return placed, log, "\n".join(md + [""])


# ---------- the build ----------

@contextlib.contextmanager
def quiet_activity(enabled: bool):
    """A dry run writes nothing to the Activity log (it is synced and shown on the dashboard)."""
    if not enabled:
        yield
        return
    original = activity.log_event
    activity.log_event = lambda *args, **kwargs: False
    try:
        yield
    finally:
        activity.log_event = original


def slide_sources(plan_data: dict, main_url: str, domains: list[str]) -> dict[int, str]:
    """{slide number: source_url} for the slides that quote another official page than official_url (Kint: how-to
    step slides quote Adobe's help pages). Each URL must be on the brand's official domains."""
    found = {}
    for number, slide in enumerate(plan_data.get("slides") or [], 1):
        url = slide.get("source_url") if isinstance(slide, dict) else None
        if url in (None, "", main_url):
            continue
        if not isinstance(url, str) or not url.startswith("https://") or not official.host_allowed(url, domains):
            raise PlanInputError(f"slide{number}.source_url {url!r} is not a page on the official domains "
                                 f"({', '.join(domains)})")
        found[number] = url
    return found


def read_sources(urls) -> dict[str, str]:
    """{url: the page's text} for the extra official pages (read once each, through the page cache)."""
    texts = {}
    for url in dict.fromkeys(urls):
        try:
            texts[url] = official.page_text(official.fetch_html(url))
        except Exception as exc:  # noqa: BLE001 (a page that cannot be read stops the build with its reason)
            raise carousel.Refused(f"could not read the slide source {url}: {official.describe_error(exc)}") from exc
    return texts


def merged_text(official_text: str, slide_texts: dict[int, str] | None) -> str:
    """The text every quote is looked up in: the official page, then each extra slide source once."""
    extra = list(dict.fromkeys((slide_texts or {}).values()))
    return "\n".join([official_text, *extra])


def _slide_number(fact_id: str) -> int | None:
    match = re.match(r"slide(\d+)\.", fact_id)
    return int(match.group(1)) if match else None


def price_source(meta: dict, main_url: str, domains: list[str]) -> str | None:
    """The official page the price slide quotes (price_source_url), when it is not official_url itself."""
    url = meta.get("price_source_url")
    if url in (None, "", main_url):
        return None
    if not isinstance(url, str) or not url.startswith("https://") or not official.host_allowed(url, domains):
        raise PlanInputError(f"price_source_url {url!r} is not a page on the official domains ({', '.join(domains)})")
    return url


def strict_check(plan_data: dict, official_text: str, verdicts: dict,
                 slide_texts: dict[int, str] | None = None, price_text: str | None = None) -> None:
    """Every claim must match the official page word for word, or the build stops with the list to fix.
    slide_texts ({slide number: page text}) holds the slides that carry their own source_url: each of their quotes
    must be on that page or on the official page (a feature slide that also carries its how-to steps quotes both),
    and every other quote (cover, other slides, captions) on the official page itself."""
    plan = carousel_plan.load_plan(plan_data)
    all_text = merged_text(official_text, slide_texts)
    if price_text:
        all_text = "\n".join([all_text, price_text])
    report = carousel_plan.verify(plan, all_text, verdicts)
    if slide_texts or price_text:
        facts = {f["id"]: f for f in carousel_plan.iter_facts(plan)}
        for line in report:
            fact = facts.get(line["id"])
            if line["verdict"] != "CONFIRMED" or not fact or not fact.get("matched"):
                continue
            if price_text and line["id"].startswith("price."):
                own = price_text  # the price slide quotes the price source page
            else:
                own = (slide_texts or {}).get(_slide_number(line["id"]))
                if own is None:
                    own = official_text
                elif carousel_plan.quote_found(fact["matched"], official_text):
                    continue  # a feature slide with its how-to steps: its feature facts quote the official page itself
            if not carousel_plan.quote_found(fact["matched"], own):
                line["verdict"] = "NOT CONFIRMED"  # the quote is real, but not on the page this slide names
    bad = [r for r in report if r["verdict"] == "NOT CONFIRMED"]
    if bad:
        lines = "; ".join(f"{r['id']} ({r['text']!r})" for r in bad)
        raise carousel_plan.PlanError(
            f"{len(bad)} claim(s) do not match the official page word for word, fix the quote or leave the claim "
            f"out: {lines}")


def build_story(key: str, plan_path: Path, verdicts_path: Path | None = None, *, dry_run: bool = True,
                render: bool = True, allow_removed: bool = False, rebuild: bool = False, ignore_cap: bool = False,
                now: datetime | None = None, config: dict | None = None, locate=None, place=None,
                preview_root: Path | None = None) -> dict:
    """Builds one story's carousel from a written plan. Returns the assemble result plus "dry_run" and "story".
    Raises carousel.Refused, carousel_plan.PlanError, carousel.DesignFailed or LintError like any build."""
    now = now or datetime.now(timezone.utc)
    config = config or carousel.load_config()
    locate = locate or carousel.locate_official
    clock = timing.Clock(f"story {key} (plan)")
    if not carousel.DATA_PATH.exists():
        raise carousel.Refused("No watcher data yet. Run scripts\\pending_carousels.py --sync first.")
    store = dedupe.Store(carousel.DATA_PATH)
    try:
        story = carousel.find_story(store, str(key), now)
    finally:
        store.db.close()
    rules = carousel.load_rules()
    carousel.check_eligible(story, rules)
    override = carousel.official_override(story.id, rules)
    data = read_json(plan_path)
    plan_data, meta = split_input(data)
    if meta.get("story") not in (None, story.id, str(story.id)):
        raise PlanInputError(f"the plan is for story {meta['story']}, not story {story.id}")
    if verdicts_path:
        facts, checks = load_verdicts(read_json(verdicts_path))
    else:
        facts, checks = load_verdicts(meta.get("verdicts"))
    brand = meta.get("brand") or story.brand
    if not brand:
        raise carousel.Refused("The story has no brand. Add \"brand\" to the plan and the brand's official domains "
                               "to config/carousel.yaml.")
    if not meta.get("official_url"):
        raise PlanInputError("the plan needs official_url: the brand's own page every fact is quoted from")
    if override and meta["official_url"] not in override["official_urls"]:
        raise PlanInputError(f"story {story.id} is built under Kint's official override: official_url must be one "
                             f"of {', '.join(override['official_urls'])}")
    hashtags = instagram_hashtags(meta.get("instagram_hashtags"))
    closing_text = closing_question(meta.get("closing_question"))
    own_title = feature_title(meta)
    if own_title and not dry_run:
        raise carousel.Refused("A feature carousel (a plan with its own title) is a preview only for now: build it "
                               "with --dry-run. A real build records one carousel per story.")
    official.enable_page_cache(carousel.PAGE_CACHE_DIR, float(config.get("page_cache_hours", 6)))
    images.IMAGE_CACHE_DIR = carousel.IMAGE_CACHE_DIR
    try:
        with clock.step("official page"):
            page = locate(story, brand, config, meta["official_url"])
        carousel_plan.load_plan(plan_data)  # shape and copy rules first, with the exact error
        sources = slide_sources(plan_data, page.url, config["official_domains"].get(brand, []))
        source_texts = read_sources(sources.values())
        slide_texts = {number: source_texts[url] for number, url in sources.items()}
        price_url = price_source(meta, page.url, config["official_domains"].get(brand, []))
        price_text = read_sources([price_url])[price_url] if price_url else None
        if not allow_removed:
            strict_check(plan_data, page.text, facts, slide_texts, price_text)
        fact_text = merged_text(page.text, slide_texts)
        if price_text:
            fact_text = "\n".join([fact_text, price_text])
        recheck = lambda new_plan, ids: {i: v for i, v in facts.items() if i in ids}  # noqa: E731
        names = carousel_plan.official_names(page.text, page.terms)
        plan_data, verdicts, notes = carousel.settle_cover(plan_data, fact_text, dict(facts), names, recheck)
        heads = [h["text"] for h in (s["headline"] for s in carousel_plan.load_plan(plan_data)["slides"]) if h]
        plan_data, verdicts, hook_notes = carousel.settle_hook(
            plan_data, fact_text, verdicts, [" ".join(carousel_plan.strip_parentheses(f).split()) for f in heads],
            recheck)
        notes += hook_notes
        plan_data = carousel_plan.with_event_label(plan_data, official.page_text(page.markup))
        plan = carousel_plan.load_plan(plan_data)
        carousel_plan.verify(plan, fact_text, verdicts)
        views = carousel_plan.build_views(plan)

        folder = carousel.item_folder(own_title or story.title, story.first_seen)
        if folder_date(meta):
            folder = folder.with_name(folder_date(meta) + folder.name[10:])
        out_dir = (Path(preview_root) if preview_root else PREVIEW_ROOT) / folder.name if dry_run else folder
        if not dry_run:
            current = carousel_status.read_status(out_dir)["status"] if out_dir.exists() else None
            if current in ("approved", "posted"):
                raise carousel.Refused(f"This carousel is already {current}; it is not rebuilt.")
            import carousel_auto
            if carousel_auto.already_built(carousel.DATA_PATH, story.id) and not rebuild:
                raise carousel.Refused("This story already has a carousel. Pass --rebuild to replace the draft.")
            if not ignore_cap and not carousel_auto.already_built(carousel.DATA_PATH, story.id):
                allowed, reason = carousel_auto.may_build(carousel.DATA_PATH, now)
                if not allowed:
                    raise carousel.Refused(f"Not built now: {reason}. Try again tomorrow or pass --ignore-cap.")
        out_dir.mkdir(parents=True, exist_ok=True)
        domains = config["official_domains"].get(brand, [])
        with clock.step("official images (checked plan images)"):
            placer = place or place_images
            placed, image_log, candidates_md = placer(meta.get("images") or {}, checks, views, out_dir, domains)
        if config.get("require_feature_images", True):
            require_feature_images(placed or {}, views)
        author = meta.get("author") or DEFAULT_AUTHOR
        extra = [f"made without Claude: the plan was written by {author} from the official page and checked by code "
                 "(quotes word for word, official images, lint, design check)"]
        if meta.get("brand") and meta["brand"] != story.brand:
            extra.append(f"brand: {meta['brand']} (the story was filed under {story.brand or 'no brand'})")
        if page.note:
            extra.append(f"fact source: {page.note}")
        for number, url in sources.items():
            head = plan_data["slides"][number - 1]["headline"]["text"]
            extra.append(f"slide source: feature slide {number} ({head}) is quoted word for word from {url}")
        if price_url:
            extra.append(f"price source: the price slide is quoted word for word from {price_url}")
        extra += notes + image_log
        if dry_run:
            extra.append("DRY RUN: not recorded, no Slack message, nothing pushed, not on the dashboard")
        article_links = [(src["source"], src.get("link") or src["url"]) for src in story.sources]
        title = story.title
        if override:
            # The rumor article is left out: the card and sources.md list only the official pages Kint named.
            article_links = [(f"{brand} official", url) for url in override["official_urls"] if url != page.url]
            title = override.get("title") or story.title
            extra.append(f"official override: story {story.id} approved by {override.get('approved_by', 'Kint')} "
                         f"(rules.yaml official_override_stories); facts only from {', '.join(override['official_urls'])}")
        if price_url and price_url not in [link for _, link in article_links]:
            article_links.append((f"{brand} official (price)", price_url))
        article_links += [(f"{brand} help (how-to steps)", url) for url in dict.fromkeys(sources.values())
                          if url not in [link for _, link in article_links]]
        if own_title:
            title = own_title
            extra.append(f"feature carousel of story {story.id}: its own title and preview folder, the story's main "
                         "preview is kept")
        with quiet_activity(dry_run):
            result = carousel.assemble(
                plan_data, title=title, official_text=fact_text, verdicts=verdicts, out_dir=out_dir,
                official_url=page.url, article_links=article_links, press_images=True, render=render,
                checked_on=now.astimezone(dashboard.MANILA).strftime("%Y-%m-%d"), extra_notes=extra,
                candidates_md=candidates_md, closing=bool(config.get("closing_slide", True)), clock=clock,
                closing_question=closing_text)
    finally:
        official.disable_page_cache()
        images.IMAGE_CACHE_DIR = None
    add_instagram_hashtags(out_dir, hashtags)
    carousel_status.update_fields(out_dir, made_by=author, made_without_claude=True)
    if dry_run:
        # A preview is never sent for approval: it stays a draft until a real build, whatever the checks said.
        carousel_status.update_fields(out_dir, status="draft", preview=True)
    result.update({"dry_run": dry_run, "story": story.id, "title": own_title or story.title})
    return result


# ---------- publishing a real build ----------

def publish(result: dict, now: datetime | None = None, *, root: Path = ROOT, git=None, sync=None, safety=None,
            notify=None, webhook=None) -> dict:
    """Records the build, sends the existing "Carousel ready for approval" Slack message and pushes state/ after the
    public safety check (src/laptop_sync.py). Never called for a dry run."""
    import carousel_auto
    import laptop_sync
    import cloud_state
    if result.get("dry_run"):
        raise ValueError("a dry run is never published")
    now = now or datetime.now(timezone.utc)
    db_path = root / "data" / "seen.sqlite"
    folder = Path(result["folder"])
    summary = {"slack": "not sent", "push": "not tried"}
    status = carousel_status.read_status(folder)
    carousel_auto.record(db_path, int(result["story"]), now, "ok", str(folder), "draft ready (plan, no Claude)")
    activity.log_event("carousel", "built", f"Story {result['story']}, {result['title']}: draft ready in "
                       f"{folder.name}, {result.get('slides', '?')} slides (plan written without Claude)", now=now)
    if status["status"] == "waiting_for_david":
        url = webhook if webhook is not None else laptop_sync.webhook_or_none()
        if url:
            carousel_auto._notify_safely(notify or carousel_auto.alert.send_to_slack,
                                         carousel_auto.ready_message(result["title"], result), url,
                                         sent_line="Carousel ready for approval sent")
            summary["slack"] = "sent"
        else:
            summary["slack"] = "not sent (no Slack address in .env)"
    else:
        summary["slack"] = f"not sent (status is {status['status']}, not waiting for approval)"
    laptop_sync.refresh_pages(root)
    (sync or cloud_state).push("laptop", root)
    problems = (safety or laptop_sync.safety_problems)(root)
    if problems:
        summary["push"] = "not pushed: the safety check found " + "; ".join(problems[:3])
        return summary
    summary["push"] = laptop_sync.commit_and_push(git or laptop_sync.run_git, root)
    return summary


def sync_first(root: Path = ROOT, git=None, sync=None) -> bool:
    """git pull and state/ into data/ and output/, so the build sees the cloud's latest stories."""
    import laptop_sync
    import cloud_state
    pulled = laptop_sync.pull(git or laptop_sync.run_git, root)
    (sync or cloud_state).pull("laptop", root)
    return pulled


# ---------- the watcher with Claude off ----------

def last_failure_at(db_path: Path, story_id: int) -> datetime | None:
    if not Path(db_path).exists():
        return None
    db = sqlite3.connect(db_path)
    try:
        row = db.execute("SELECT built_at FROM carousel_builds WHERE story_id=? AND status='failed' "
                         "ORDER BY built_at DESC", (story_id,)).fetchone()
    except sqlite3.OperationalError:
        row = None
    finally:
        db.close()
    try:
        return datetime.fromisoformat(row[0]) if row and row[0] else None
    except ValueError:
        return None


def stories_with_plans(db_path: Path, stories: list[tuple[int, str]], plan_dir: Path | None = None
                       ) -> tuple[list[tuple[int, str]], list[str]]:
    """(stories that have a plan to build from, outcome lines for the rest). A plan that already failed is only
    tried again once the plan file is saved again (newer than the failure), so a broken plan is never retried hourly."""
    ready, skipped = [], []
    for story_id, title in stories:
        path = plan_path_for(story_id, plan_dir)
        if path is None:
            skipped.append(f"{story_id}: skipped (no plan written yet; Claude is off)")
            continue
        failed = last_failure_at(db_path, story_id)
        changed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        if failed is not None and failed >= changed:
            skipped.append(f"{story_id}: skipped (its plan failed; save a fixed plan to try again)")
            continue
        ready.append((story_id, title))
    return ready, skipped


def plan_builder(plan_dir: Path | None = None):
    """build(story_id) for carousel_auto.after_alerts: a real build from the story's plan (recorded and announced by
    after_alerts itself). Claude is never called."""
    def build(story_id: int) -> dict:
        path = plan_path_for(story_id, plan_dir)
        if path is None:
            raise carousel.Refused("no plan written for this story")
        return build_story(str(story_id), path, verdicts_path_for(path), dry_run=False, ignore_cap=True,
                           rebuild=False)
    return build


def build_waiting_from_plans(db_path: Path, now: datetime, webhook, notify=None, plan_dir: Path | None = None,
                             stories: list[tuple[int, str]] | None = None) -> list[str]:
    """Every waiting official story that has a plan, within the caps (after_alerts checks them). No Claude."""
    import carousel_auto
    if stories is None:
        stories = carousel_auto.pending_stories(db_path, now)
    ready, skipped = stories_with_plans(db_path, stories, plan_dir)
    outcomes = list(skipped)
    if ready:
        outcomes += carousel_auto.after_alerts(db_path, ready, now, webhook, plan_builder(plan_dir),
                                               notify=notify or carousel_auto.alert.send_to_slack,
                                               max_failed=10 ** 6)
    return outcomes


# ---------- the command ----------

def main(argv: list[str] | None = None) -> int:
    import argparse

    from dotenv import load_dotenv

    from carousel_text import LintError
    parser = argparse.ArgumentParser(description="Build a carousel from a written plan, without Claude. Posts nothing.")
    parser.add_argument("--story", required=True, help="stored story id (see scripts/pending_carousels.py)")
    parser.add_argument("--plan", help="the plan JSON (default: data/plans/story-<id>.json)")
    parser.add_argument("--verdicts", help="fact and image check verdicts JSON (default: story-<id>.verdicts.json "
                                           "beside the plan, or the plan's own \"verdicts\")")
    parser.add_argument("--dry-run", action="store_true",
                        help="write to output/plan-previews only: no record, no Slack, no push")
    parser.add_argument("--skip-render", action="store_true", help="write the text files without rendering PNGs")
    parser.add_argument("--allow-removed", action="store_true",
                        help="remove claims that do not match the official page instead of stopping")
    parser.add_argument("--rebuild", action="store_true", help="replace a draft this story already has")
    parser.add_argument("--ignore-cap", action="store_true", help="build even when the 1 a day cap is reached")
    parser.add_argument("--no-sync", action="store_true", help="real build: skip git pull and the state pull first")
    args = parser.parse_args(argv)
    load_dotenv(ROOT / ".env")
    plan_path = Path(args.plan) if args.plan else plan_path_for(args.story)
    if plan_path is None:
        print(f"No plan for story {args.story}. Write data/plans/story-{args.story}.json (see docs/plan-schema.md).")
        return 2
    verdicts = Path(args.verdicts) if args.verdicts else verdicts_path_for(plan_path)
    try:
        if not args.dry_run and not args.no_sync:
            if not sync_first():
                print("git pull did not work; nothing was built. Try again, or pass --no-sync.")
                return 1
        result = build_story(args.story, plan_path, verdicts, dry_run=args.dry_run, render=not args.skip_render,
                             allow_removed=args.allow_removed, rebuild=args.rebuild, ignore_cap=args.ignore_cap)
    except carousel.Refused as exc:
        print(f"Not made: {exc}")
        return 2
    except carousel_plan.PlanError as exc:
        print(f"The plan needs fixing: {exc}")
        return 1
    except carousel.DesignFailed as exc:
        print(f"Design check failed, see factcheck.md: {exc}")
        return 1
    except LintError as exc:
        print(f"Lint failed, nothing is ready: {exc}")
        return 1
    carousel.print_summary(result)
    status = carousel_status.read_status(Path(result["folder"]))["status"]
    print(f"Status: {carousel_status.STATUS_LABELS.get(status, status)}")
    if args.dry_run:
        print("Dry run: nothing recorded, no Slack message, nothing pushed, not on the dashboard.")
        return 0
    summary = publish(result)
    print(f"Slack: {summary['slack']}. Push: {summary['push']}.")
    return 0
