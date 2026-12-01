"""Trending ideas: popular public photography posts that TPM can remake with its own or official images.

    python src/trending.py collect          # fetch, filter, score, write data/trending/latest.json
    python src/trending.py collect --dry    # the same, but only print the top ideas
    python src/trending.py check            # check data/trending/curated.json after adding a post by hand

Since Dec 2 2026 the open platform search (Bluesky, Mastodon, Lemmy, editorial feeds) is turned off in
config/trending.yaml and .github/workflows/trending.yml runs only by hand: Kint found those results weak. The page
now shows hand-picked Facebook posts from data/trending/curated.json (added by Grok from Kint's signed-in browser,
numbers exactly as Facebook showed them). The dashboard reads the JSON files in data/trending/ and shows them on the
"Trending" page (panel() below). Settings, sources and
words are in config/trending.yaml; why some platforms are not used is in docs/trending.md.

Rules that never change:
  * Every idea keeps its real link, platform, creator handle, date and engagement numbers exactly as the source
    returns them. A number the source does not give stays blank. Nothing is estimated or made up.
  * No image from another creator is copied, re-hosted or hot-linked: the cards are text and links only.
  * TPM remakes use TPM's own photos or official brand images, never another photographer's photo without permission.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "trending.yaml"
DATA_DIR = ROOT / "data" / "trending"
LATEST = DATA_DIR / "latest.json"
REFERENCE = DATA_DIR / "reference.json"
CURATED = DATA_DIR / "curated.json"
STATUS = DATA_DIR / "status.json"
MANILA = timezone(timedelta(hours=8), "Asia/Manila")
USER_AGENT = "tpm-trending/1.0 (+https://github.com/kintlibot-netizen/tpm-photo-news)"
STATUSES = ("New", "Planned", "Remade", "Skipped")
DASHES = ("\u2014", "\u2013")
# Bluesky's own moderation labels for adult or graphic posts. A post or author with one of these is never shown.
BLOCKED_LABELS = {"porn", "sexual", "nudity", "graphic-media", "gore", "nsfl", "sexual-figurative"}
PHOTO_PATTERNS = (re.compile(r"\bf/\d"), re.compile(r"\b\d{2,3}\s?mm\b"))


# ---------- small helpers ----------

def load_config(path: Path = CONFIG) -> dict:
    import yaml
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def clean(text) -> str:
    """Plain text: HTML tags removed, entities decoded, dashes turned into commas, spaces squeezed."""
    text = html.unescape(re.sub(r"<br\s*/?>|</p>", "\n", str(text or "")))
    text = re.sub(r"<[^>]+>", " ", text)
    for dash in DASHES:
        text = text.replace(f" {dash} ", ", ").replace(dash, ", ")
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def has_word(text: str, words) -> str | None:
    """The first word or phrase from words found in text as a whole word (any case), else None."""
    low = text.lower()
    for word in words or []:
        w = str(word).lower()
        if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low):
            return w
    return None


def is_photo(text: str, config: dict) -> bool:
    return bool(has_word(text, config.get("photo_words")) or any(p.search(text.lower()) for p in PHOTO_PATTERNS))


def parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def first_line(text: str, limit: int = 140) -> str:
    line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    return line if len(line) <= limit else line[: limit - 3].rstrip() + "..."


def list_style(text: str) -> bool:
    """A numbered or bulleted list (three lines or more): the kind of post that becomes a carousel easily."""
    marks = re.findall(r"(?m)^\s*(?:\d{1,2}[.)]|[-*\u2022]|[\u0031-\u0039]\ufe0f?\u20e3)\s+\S", text)
    return len(marks) >= 3


def get_json(session, url: str):
    response = session.get(url, timeout=25, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    response.raise_for_status()
    return response.json()


# ---------- sources (each returns raw ideas; filtering and scoring come later) ----------

def bluesky(session, config: dict, since: datetime) -> list[dict]:
    settings = config.get("bluesky") or {}
    out = []
    for query in settings.get("queries") or []:
        url = ("https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?sort=top&limit=60&lang=en"
               f"&q={quote(query)}&since={since.strftime('%Y-%m-%dT%H:%M:%SZ')}")
        for post in get_json(session, url).get("posts", []):
            labels = {l.get("val") for l in (post.get("labels") or []) + (post["author"].get("labels") or [])}
            if labels & BLOCKED_LABELS:
                continue
            embed = post.get("embed") or {}
            media = embed.get("media") or embed  # a quote post with pictures keeps them under "media"
            images = len(media.get("images") or [])
            video = "video" in str(media.get("$type", ""))
            handle = post["author"]["handle"]
            rkey = post["uri"].rsplit("/", 1)[-1]
            text = clean(post.get("record", {}).get("text"))
            out.append({
                "id": f"bluesky-{rkey}", "platform": "Bluesky", "creator": f"@{handle}",
                "text": text, "url": f"https://bsky.app/profile/{handle}/post/{rkey}",
                "date": post.get("record", {}).get("createdAt") or post.get("indexedAt"),
                "engagement": {"likes": post.get("likeCount"), "reposts": post.get("repostCount"),
                               "replies": post.get("replyCount"), "quotes": post.get("quoteCount")},
                "weight": (post.get("likeCount") or 0) + 2 * (post.get("repostCount") or 0)
                          + 2 * (post.get("quoteCount") or 0) + (post.get("replyCount") or 0),
                "min": (post.get("likeCount") or 0) >= int(settings.get("min_likes", 25)),
                "images": images, "video": video, "sensitive": False, "query": query,
            })
    return out


def _mastodon_status(status: dict, instance: str, settings: dict) -> dict:
    acct = status["account"]["acct"]
    text = clean(status.get("content"))
    if status.get("spoiler_text"):
        text = clean(status["spoiler_text"]) + "\n" + text
    images = sum(1 for m in status.get("media_attachments") or [] if m.get("type") == "image")
    return {
        "id": f"mastodon-{instance}-{status['id']}", "platform": "Mastodon", "creator": f"@{acct}",
        "text": text,
        # The instance's own page for the post: it shows the same numbers as below, and links to the original.
        "url": f"https://{instance}/@{acct}/{status['id']}",
        "date": status.get("created_at"),
        "engagement": {"favourites": status.get("favourites_count"), "boosts": status.get("reblogs_count"),
                       "replies": status.get("replies_count")},
        "weight": (status.get("favourites_count") or 0) + 2 * (status.get("reblogs_count") or 0)
                  + (status.get("replies_count") or 0),
        "min": (status.get("favourites_count") or 0) >= int(settings.get("min_favourites", 15)),
        "images": images, "video": any(m.get("type") in ("video", "gifv") for m in status.get("media_attachments") or []),
        "sensitive": bool(status.get("sensitive")) or (status.get("language") not in (None, "en")),
    }


def mastodon(session, config: dict, since: datetime) -> list[dict]:
    settings = config.get("mastodon") or {}
    out = []
    for instance in settings.get("instances") or []:
        statuses = []
        for offset in (0, 40):
            statuses += get_json(session, f"https://{instance}/api/v1/trends/statuses?limit=40&offset={offset}")
        for tag in settings.get("tags") or []:
            max_id = ""
            for _ in range(3):  # the newest 120 posts per tag
                page = get_json(session, f"https://{instance}/api/v1/timelines/tag/{quote(tag)}?limit=40{max_id}")
                if not page:
                    break
                statuses += page
                max_id = f"&max_id={page[-1]['id']}"
        out += [_mastodon_status(s, instance, settings) for s in statuses if not s.get("reblog")]
    return out


def lemmy(session, config: dict, since: datetime) -> list[dict]:
    settings = config.get("lemmy") or {}
    instance = settings.get("instance", "lemmy.world")
    out = []
    for community in settings.get("communities") or []:
        url = f"https://{instance}/api/v3/post/list?community_name={quote(community)}&sort=TopWeek&limit=30"
        try:
            posts = get_json(session, url).get("posts", [])
        except Exception:  # noqa: BLE001  (one missing community does not stop the others)
            continue
        for row in posts:
            post, counts, creator = row["post"], row["counts"], row["creator"]
            host = re.sub(r"^https?://([^/]+)/.*$", r"\1", creator.get("actor_id", ""))
            link = str(post.get("url") or "")
            out.append({
                "id": f"lemmy-{instance}-{post['id']}", "platform": "Lemmy",
                "creator": f"@{creator['name']}@{host}" if host else f"@{creator['name']}",
                "text": clean(post.get("name")) + ("\n" + clean(post.get("body")) if post.get("body") else ""),
                "url": f"https://{instance}/post/{post['id']}",  # the page that shows these numbers
                "date": post.get("published"),
                "engagement": {"score": counts.get("score"), "comments": counts.get("comments")},
                "weight": (counts.get("score") or 0) + (counts.get("comments") or 0),
                "min": (counts.get("score") or 0) >= int(settings.get("min_score", 60)),
                "images": 1 if re.search(r"\.(jpe?g|png|webp|gif)(\?|$)", link, re.I) else 0, "video": False,
                "sensitive": bool(post.get("nsfw")), "community": community,
            })
    return out


def editorial(session, config: dict, since: datetime) -> list[dict]:
    import feedparser
    settings = config.get("editorial") or {}
    out = []
    for site, url in (settings.get("feeds") or {}).items():
        response = session.get(url, timeout=25, headers={"User-Agent": USER_AGENT})
        response.raise_for_status()
        for entry in feedparser.parse(response.content).entries:
            title = clean(entry.get("title"))
            if not has_word(title, settings.get("words")):
                continue
            stamp = entry.get("published_parsed") or entry.get("updated_parsed")
            date = datetime(*stamp[:6], tzinfo=timezone.utc).isoformat() if stamp else None
            author = clean(entry.get("author"))
            out.append({
                "id": "editorial-" + re.sub(r"[^a-z0-9]+", "-", str(entry.get("link", "")).lower()).strip("-")[-80:],
                "platform": site, "creator": author or site,
                "text": title + "\n" + clean(entry.get("summary"))[:400], "url": entry.get("link"),
                "date": date, "engagement": {}, "weight": 0, "min": True,
                "images": 0, "video": False, "sensitive": False, "editorial": True,
            })
    return out


SOURCE_KEYS = {"Bluesky": "bluesky", "Mastodon": "mastodon", "Lemmy": "lemmy", "Editorial roundups": "editorial"}
SOURCES = (("Bluesky", bluesky), ("Mastodon", mastodon), ("Lemmy", lemmy), ("Editorial roundups", editorial))


# ---------- filter, categorise, score ----------

def problem(idea: dict, config: dict, since: datetime) -> str | None:
    """Why an idea is left out, or None when it stays."""
    text = idea.get("text") or ""
    moment = parse_time(idea.get("date"))
    if not idea.get("url") or not str(idea["url"]).startswith("https://") or ".invalid" in str(idea["url"]):
        return "no public link"
    if moment is None or moment < since:
        return "older than the window"
    if idea.get("sensitive"):
        return "marked sensitive or not in English"
    if not idea.get("min"):
        return "not enough engagement"
    handle = str(idea.get("creator") or "").lower()
    if any(str(w).lower() in handle for w in config.get("exclude_in_handle") or []):
        return "excluded word in the handle"
    bad = has_word(text, config.get("exclude"))
    if bad:
        return f'excluded word "{bad}"'
    if not is_photo(text, config):
        return "not about photography"
    if not idea.get("editorial") and len(text) < 25 and not idea.get("images"):
        return "too little to remake"
    return None


def category(text: str, config: dict) -> str:
    """The first category whose words appear in the post (title_words: in its first line only)."""
    title = first_line(text, 400)
    for cat in config.get("categories") or []:
        if not cat.get("words") and not cat.get("title_words"):
            return cat["name"]
        if has_word(text, cat.get("words")) or has_word(title, cat.get("title_words")):
            return cat["name"]
    return "Inspiration"


def score(ideas: list[dict], now: datetime, config: dict | None = None) -> None:
    """Score 0 to 100: engagement per hour of age, ranked against the other posts from the same platform (so
    Bluesky, Mastodon and Lemmy numbers, which mean different things, can sit on one list), then a bonus for
    carousel-like posts (2 or more images: x1.25) and list posts (x1.1), and a small cut for text-only posts (x0.85).
    Editorial roundups show no numbers: they get 55 points when new, falling to about 28 after a week.
    Plain photo shares (category Inspiration) are then weighted by inspiration_weight (x0.75 by default)."""
    by_platform: dict[str, list[dict]] = {}
    for idea in ideas:
        age = max((now - parse_time(idea["date"])).total_seconds() / 3600, 6)
        idea["_velocity"] = idea["weight"] / math.pow(age, 0.7)
        idea["_age"] = age
        if not idea.get("editorial"):
            by_platform.setdefault(idea["platform"], []).append(idea)
    for group in by_platform.values():
        for idea in group:
            # Share of the platform's posts this one beats or ties (equal posts get the same rank).
            pct = sum(1 for other in group if other["_velocity"] <= idea["_velocity"]) / len(group)
            boost = 1.25 if idea["images"] >= 2 else (1.0 if idea["images"] or idea["video"] else 0.85)
            if list_style(idea["text"]):
                boost *= 1.1
            idea["score"] = round(min(100, 80 * pct * boost + 20 * min(1, math.log10(idea["weight"] + 1) / 3)))
    for idea in ideas:
        if idea.get("editorial"):
            idea["score"] = round(55 / (1 + idea["_age"] / 168))
        if config is not None and category(idea["text"], config) == "Inspiration":
            idea["score"] = round(idea["score"] * float(config.get("inspiration_weight", 0.75)))


def pick(ideas: list[dict], config: dict) -> list[dict]:
    """Best first, at most per_creator from one creator, at most keep in total, one copy of each post."""
    seen_ids, seen_text, per, kept = set(), set(), {}, []
    inspiration_cap = round(int(config.get("keep", 40)) * float(config.get("inspiration_share", 0.3)))
    for idea in sorted(ideas, key=lambda i: (-i["score"], -i["weight"])):
        key = re.sub(r"\W+", " ", idea["text"].lower())[:120]
        if idea["id"] in seen_ids or key in seen_text or idea["score"] < int(config.get("min_score", 40)):
            continue
        if per.get(idea["creator"], 0) >= int(config.get("per_creator", 2)):
            continue
        if (category(idea["text"], config) == "Inspiration"
                and sum(1 for k in kept if category(k["text"], config) == "Inspiration") >= inspiration_cap):
            continue  # plain photo shares are easy to find; the page leans to ideas TPM can turn into carousels
        seen_ids.add(idea["id"])
        seen_text.add(key)
        per[idea["creator"]] = per.get(idea["creator"], 0) + 1
        kept.append(idea)
        if len(kept) >= int(config.get("keep", 40)):
            break
    return kept


def finish(idea: dict, config: dict) -> dict:
    """The fields saved to latest.json (and nothing else)."""
    text = idea["text"]
    cat = category(text, config)
    return {
        "id": idea["id"], "platform": idea["platform"], "creator": idea["creator"],
        "title": first_line(text), "summary": text[:300], "url": idea["url"], "date": idea["date"],
        "engagement": {k: v for k, v in idea["engagement"].items() if v is not None},
        "images": idea["images"], "video": bool(idea.get("video")), "carousel": idea["images"] >= 2,
        "list_post": list_style(text), "category": cat, "score": idea["score"],
        "remake": (config.get("remake") or {}).get(cat, ""),
    }


def collect(config: dict, now: datetime | None = None, session=None, sources=SOURCES) -> dict:
    import requests
    now = now or datetime.now(timezone.utc)
    session = session or requests.Session()
    since = now - timedelta(days=int(config.get("days", 7)))
    raw, report = [], []
    for name, fetch in sources:
        if (config.get(SOURCE_KEYS.get(name, "")) or {}).get("enabled", True) is False:
            report.append({"name": name, "ok": True, "fetched": 0, "off": True})
            continue  # turned off in config/trending.yaml
        try:
            got = fetch(session, config, since)
            raw += got
            report.append({"name": name, "ok": True, "fetched": len(got)})
        except Exception as error:  # noqa: BLE001  (one broken source never stops the others)
            report.append({"name": name, "ok": False, "fetched": 0, "error": type(error).__name__})
    kept, left_out = [], {}
    for idea in raw:
        why = problem(idea, config, since)
        if why is None:
            kept.append(idea)
        else:
            reason = why.split(' "')[0]
            left_out.setdefault(source_name(idea), {}).setdefault(reason, 0)
            left_out[source_name(idea)][reason] += 1
    score(kept, now, config)
    items = [finish(i, config) for i in pick(kept, config)]
    for entry in report:
        entry["kept"] = sum(1 for i in items if source_name(i) == entry["name"])
        entry["left_out"] = left_out.get(entry["name"], {})
    return {"generated_at": now.isoformat(timespec="seconds"), "window_days": int(config.get("days", 7)),
            "sources": report, "items": items}


def source_name(item: dict) -> str:
    return item["platform"] if item["platform"] in ("Bluesky", "Mastodon", "Lemmy") else "Editorial roundups"


# ---------- the dashboard page ----------

def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load(folder: Path | None = None) -> tuple[dict, list[dict], dict]:
    """(latest run, reference items, statuses) from data/trending/. Missing files read as empty."""
    folder = Path(folder) if folder is not None else DATA_DIR
    latest = _read(folder / "latest.json")
    reference = _read(folder / "reference.json").get("items") or []
    status = _read(folder / "status.json").get("status") or {}
    return latest, reference, status


def is_carousel(item: dict) -> bool:
    """Kint, Dec 2 2026: carousel posts only. A post counts when its stored image count is 2 or more."""
    images = item.get("images")
    return isinstance(images, int) and not isinstance(images, bool) and images >= 2


def load_curated(folder: Path | None = None) -> list[dict]:
    """Hand-picked posts from data/trending/curated.json (empty when the file is missing)."""
    folder = Path(folder) if folder is not None else DATA_DIR
    return _read(folder / "curated.json").get("items") or []


CURATED_FIELDS = ("id", "platform", "source_label", "creator", "title", "url", "category", "engagement", "remake")


def check_curated(items: list[dict], config: dict | None = None) -> list[str]:
    """Problems in curated items, as plain sentences. An empty list means every item is fine."""
    cats = {c.get("name") for c in (config or {}).get("categories") or []} | {"Inspiration"}
    problems, seen = [], set()
    for n, item in enumerate(items, 1):
        name = f'item {n} ({item.get("id", "no id")})'
        problems += [f"{name}: {f} is missing" for f in CURATED_FIELDS if not item.get(f)]
        if item.get("id") in seen:
            problems.append(f"{name}: the id is used twice")
        seen.add(item.get("id"))
        if item.get("url") and not safe(item["url"]):
            problems.append(f"{name}: the link must start with https://")
        if config and item.get("category") and item["category"] not in cats:
            problems.append(f'{name}: unknown category "{item["category"]}"')
        for key, value in (item.get("engagement") or {}).items():
            if value not in (None, "") and parse_count(value) is None:
                problems.append(f'{name}: {key} "{value}" is not a number as Facebook shows it (like 23K or 490)')
        if not is_carousel(item):
            problems.append(f"{name}: not a carousel (set images to the real count; it must be 2 or more)")
        if any(d in json.dumps(item, ensure_ascii=False) for d in DASHES):
            problems.append(f"{name}: uses an em or en dash")
    return problems


def parse_count(value) -> float | None:
    """A number as a site shows it ("490", "6.6K", "1,204", "1.2M") as a float, for sorting only. None if unreadable."""
    if isinstance(value, (int, float)):
        return float(value)
    match = re.fullmatch(r"\s*([\d,]*\.?\d+)\s*([KkMm]?)\s*", str(value or ""))
    if not match:
        return None
    return float(match.group(1).replace(",", "")) * {"": 1, "k": 1e3, "m": 1e6}[match.group(2).lower()]


def number(item: dict, key: str) -> float:
    return parse_count((item.get("engagement") or {}).get(key)) or 0.0


def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def safe(url) -> str | None:
    return url if isinstance(url, str) and url.startswith("https://") else None


def show_date(value) -> str:
    moment = parse_time(value)
    return moment.astimezone(MANILA).strftime("%b %d, %Y") if moment else ""


# X and Instagram posts are stored with Facebook's keys so one sort works for all; the card shows each site's words.
X_WORDS = {"reactions": "likes", "shares": "reposts", "comments": "replies"}
PLATFORM_WORDS = {"X": X_WORDS, "Instagram": {"reactions": "likes", "shares": "reposts"}}


def engagement_text(engagement: dict, platform: str = "") -> str:
    words = PLATFORM_WORDS.get(platform, {})
    parts = [f"{v} {words.get(k, k)}" for k, v in (engagement or {}).items() if v not in (None, "")]
    return " \u00b7 ".join(parts) if parts else "Engagement not shown by the source"


def count(latest: dict, curated: list[dict] | None = None) -> int:
    """The number on the sidebar badge: curated posts plus any posts from the (now turned off) search."""
    return sum(1 for i in (latest.get("items") or []) + (curated or []) if is_carousel(i))


def card(item: dict, status: str, reference: bool = False) -> str:
    from dashboard_assets import icon
    url = safe(item.get("url"))
    title = clean(item.get("title")) or "Post"
    title_html = (f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(title)}</a>'
                  if url else esc(title))
    tags = [f'<span class="pill p-official">{esc(item.get("category"))}</span>',
            f'<span class="tag st-accent">{esc(item.get("platform"))}</span>']
    if reference or item.get("top_performer"):
        tags.append('<span class="tag st-ok">TPM top performer</span>')
    if not reference:
        cls = {"Planned": "st-wait", "Remade": "st-ok", "Skipped": "st-dry"}.get(status, "st-sent")
        tags.append(f'<span class="tag {cls}">{esc(status)}</span>')
    if item.get("carousel"):
        shown = f': {esc(item["images"])} images' if item.get("images") else ""
        if item.get("images") and item.get("images_approx"):
            shown = f': about {esc(item["images"])} images (slide count approx.)'
        tags.append(f'<span class="tag">Carousel{shown}</span>')
    elif item.get("list_post"):
        tags.append('<span class="tag">List post</span>')
    when = clean(item.get("date_text")) or show_date(item.get("date"))
    meta = " \u00b7 ".join(x for x in (esc(item.get("creator")), esc(when)) if x)
    label = clean(item.get("source_label"))
    eng = engagement_text(item.get("engagement"), item.get("platform", "")) + (f" ({label})" if label else "")
    sort = "".join(f' data-{k}="{number(item, k):g}"' for k in ("shares", "reactions", "comments"))
    summary = clean(item.get("summary"))
    summary_html = f'<p class="tr-sum">{esc(summary)}</p>' if summary and summary != title else ""
    return (f'<li class="tr-card{" tr-ref" if reference else ""}" data-cat="{esc(item.get("category"))}"{sort}>'
            f'<div class="tr-top">{"".join(tags)}</div>'
            f'<h3 class="tr-title">{title_html}</h3>'
            f'<p class="tr-meta">{icon("user")}<span>{meta}</span></p>'
            f'<p class="tr-eng">{esc(eng)}</p>'
            + summary_html
            + f'<dl class="tr-dl"><dt>TPM remake idea</dt><dd>{esc(clean(item.get("remake")))}</dd></dl>'
            + (f'<div class="tr-links"><a href="{esc(url)}" target="_blank" rel="noopener noreferrer">'
               f'Open the original on {esc(item.get("platform"))}</a>'
               f'<span class="tr-id">id: {esc(item.get("id"))}</span></div>' if url else "")
            + "</li>")


NOTE = ("Ideas only. TPM remakes use our own photos or official brand images, never another photographer's photo "
        "without their permission. Cards are text and links only: no image is copied from these posts.")


SORTS = (("shares", "Shares"), ("reactions", "Reactions"), ("comments", "Comments"))


def panel(folder: Path | None = None) -> str:
    """The Trending page: TPM's own top performer first, then curated posts (most shared first), then any search results.

    The category chips and the sort buttons work in the browser (small inline script); the top performer stays first.
    """
    from dashboard_assets import icon
    latest, reference, status = load(folder)
    reference = [i for i in reference if is_carousel(i)]
    curated = [i for i in load_curated(folder) if is_carousel(i)]
    items = sorted(curated + [i for i in latest.get("items") or [] if is_carousel(i)],
                   key=lambda i: (number(i, "shares"), number(i, "reactions"), number(i, "comments")), reverse=True)
    cats: list[str] = []
    for item in reference + items:
        if item.get("category") and item["category"] not in cats:
            cats.append(item["category"])
    chips = ['<button type="button" class="tr-chip" data-tr-cat="" aria-pressed="true">All '
             f'<span>{len(items) + len(reference)}</span></button>']
    chips += [f'<button type="button" class="tr-chip" data-tr-cat="{esc(c)}" aria-pressed="false">{esc(c)} '
              f'<span>{sum(1 for i in reference + items if i.get("category") == c)}</span></button>' for c in cats]
    sorts = [f'<button type="button" class="tr-chip" data-tr-sort="{k}" aria-pressed="{"true" if k == "shares" else "false"}">'
             f'{esc(label)}</button>' for k, label in SORTS]
    labels = sorted({clean(i.get("source_label")) for i in curated if i.get("source_label")})
    run = "Carousel posts only (2 or more slides). "
    run += (f"Hand-picked posts; numbers exactly as the source showed them ({esc('; '.join(labels))}). "
           if curated else "")
    run += ("The automatic search of Bluesky, Mastodon and Lemmy is turned off. "
            if not latest.get("items") else f"Plus {count(latest)} from the automatic search. ")
    run += "Most shared first; TPM's own top performer stays at the top."
    cards = ([card(i, "", reference=True) for i in reference]
             + [card(i, status.get(i.get("id"), "New") if status.get(i.get("id")) in STATUSES else "New")
                for i in items])
    empty = "" if items else '<p class="tr-empty">No trending ideas yet. Add posts to data/trending/curated.json.</p>'
    return (f'<div class="insp-note" role="note">{icon("lock")}<span>{esc(NOTE)}</span></div>'
            f'<p class="tr-run">{run}</p>'
            f'<div class="tr-chips" role="group" aria-label="Filter by category">{"".join(chips)}</div>'
            f'<div class="tr-chips tr-sorts" role="group" aria-label="Sort by"><span class="tr-lbl">Sort by</span>'
            f'{"".join(sorts)}</div>'
            f'<ul class="tr-grid">{"".join(cards)}</ul>{empty}'
            "<script>(function(){var chips=document.querySelectorAll('[data-tr-cat]');"
            "chips.forEach(function(c){c.addEventListener('click',function(){var cat=c.getAttribute('data-tr-cat');"
            "chips.forEach(function(o){o.setAttribute('aria-pressed',o===c?'true':'false');});"
            "document.querySelectorAll('.tr-card').forEach(function(card){"
            "card.hidden=!!cat&&card.getAttribute('data-cat')!==cat;});});});"
            "var sorts=document.querySelectorAll('[data-tr-sort]');"
            "sorts.forEach(function(b){b.addEventListener('click',function(){var k=b.getAttribute('data-tr-sort');"
            "sorts.forEach(function(o){o.setAttribute('aria-pressed',o===b?'true':'false');});"
            "var grid=document.querySelector('.tr-grid');if(!grid)return;"
            "var cards=Array.prototype.slice.call(grid.querySelectorAll('.tr-card:not(.tr-ref)'));"
            "cards.sort(function(x,y){return (+y.getAttribute('data-'+k)||0)-(+x.getAttribute('data-'+k)||0);});"
            "cards.forEach(function(c){grid.appendChild(c);});});});})();</script>")


CSS = r"""
/* Trending ideas: text and link cards, no images from other creators */
.tr-run{margin:12px 0 0;font-size:var(--t-sm);color:var(--muted)}
.tr-chips{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 var(--s2)}
.tr-chip{border:1px solid var(--line);background:var(--surface);border-radius:999px;padding:6px 12px;font:inherit;
font-size:var(--t-sm);font-weight:600;color:var(--ink-2);cursor:pointer}
.tr-chip span{color:var(--muted);margin-left:4px}
.tr-sorts{align-items:center;margin-top:0}
.tr-lbl{font-size:var(--t-sm);color:var(--muted);font-weight:600}
.tr-chip[aria-pressed="true"]{background:var(--accent-tint);border-color:var(--accent-line);color:var(--accent-ink)}
.tr-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:var(--s2)}
.tr-card{display:flex;flex-direction:column;gap:8px;padding:18px;background:var(--surface);border:1px solid var(--line);
border-radius:var(--r3);box-shadow:var(--shadow);border-top:3px solid var(--accent)}
.tr-card[hidden]{display:none}
.tr-ref{border-top-color:#1f9d55}
.tr-top{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.tr-title{font-size:var(--t-lg);font-weight:600;line-height:1.35;overflow-wrap:anywhere}
.tr-title a{color:var(--ink);text-decoration:none}
.tr-title a:hover{color:var(--accent);text-decoration:underline}
.tr-meta{display:flex;gap:6px;align-items:center;font-size:var(--t-sm);color:var(--accent-ink);font-weight:600;overflow-wrap:anywhere}
.tr-meta .ic{width:15px;height:15px;flex:none}
.tr-eng{font-size:var(--t-sm);font-weight:600;color:var(--ink)}
.tr-sum{font-size:var(--t-sm);color:var(--ink-2);display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}
.tr-dl{display:grid;gap:4px;font-size:var(--t-sm)}
.tr-dl dt{font-weight:600;color:var(--muted);font-size:var(--t-xs);text-transform:uppercase;letter-spacing:.04em}
.tr-dl dd{color:var(--ink-2)}
.tr-links{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px 14px;margin-top:auto;padding-top:6px;font-size:var(--t-sm);font-weight:600}
.tr-id{font-weight:400;color:var(--muted);font-size:var(--t-xs)}
.tr-empty{color:var(--muted)}
@media (max-width:720px){.tr-grid{grid-template-columns:1fr}.tr-card{padding:14px}}
"""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["collect", "check"])
    parser.add_argument("--dry", action="store_true", help="print the top ideas, write nothing")
    args = parser.parse_args(argv)
    if args.command == "check":
        problems = check_curated(load_curated(), load_config())
        print("\n".join(problems) or f"curated.json is fine: {len(load_curated())} posts.")
        return 1 if problems else 0
    result = collect(load_config())
    for s in result["sources"]:
        print(f'{s["name"]}: {"ok" if s["ok"] else "FAILED " + s.get("error", "")}, fetched {s["fetched"]}, '
              f'kept {s.get("kept", 0)}, left out {s.get("left_out", {})}')
    for i in result["items"][:15]:
        print(f'{i["score"]:3} {i["platform"]:9} {i["category"]:24} {engagement_text(i["engagement"])} | {i["title"][:70]}')
    if not args.dry:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        LATEST.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Wrote {len(result['items'])} ideas to {LATEST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
