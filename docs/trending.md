# Trending ideas

The dashboard's **Trending ideas** page lists viral photography **carousel posts only** (2 or more slides; Kint,
Dec 2 2026: no single image posts) that TPM can remake as its own
carousels (settings and how-to, gear and cameras, funny posts and memes, photographer stories,
inspiration, the business of photography). It is separate from Carousels and Photo news.

* Code: `src/trending.py` (collect, filter, score, and the dashboard panel).
* Settings and words: `config/trending.yaml` (plain lists; edit them freely).
* Data: `data/trending/curated.json` (hand-picked posts, see below), `data/trending/latest.json` (written by the
  search job, now empty because the search is off), `data/trending/reference.json` (TPM's own top
  performers, entered by hand from Kint's screenshots), `data/trending/status.json` (Kint's status per idea:
  New, Planned, Remade or Skipped; the id is printed at the bottom of each card).
* Schedule: none since Dec 2 2026. `.github/workflows/trending.yml` runs only when started by hand, and the
  Bluesky, Mastodon, Lemmy and editorial sources are `enabled: false` in `config/trending.yaml`. Kint looked at
  their results and found them weak ("all flops"); she wants viral carousels like TPM's calorie post: cheat
  sheets, relatable memes, food or object metaphors. No login, no API key, no secret, no Claude, no Slack message.

## Hand-picked posts (`data/trending/curated.json`)

Grok finds these in Kint's signed-in Facebook and adds them by hand. Each item has:

| Field | What goes in it |
| --- | --- |
| `id` | `facebook-` plus the `fbid` from the link; must be unique |
| `platform`, `source_label` | `Facebook`, and where and when the numbers were read, like `Facebook, checked Dec 2, 2026` |
| `creator`, `title`, `summary` | The page name, the post's text or a short plain description of it |
| `url` | The real link, like `https://www.facebook.com/photo/?fbid=...&set=...` |
| `date_text` | Facebook's own wording (`about 1y`, `Nov 23, 2026`); blank when it is not shown |
| `category` | One of the categories in `config/trending.yaml` |
| `engagement` | `reactions`, `comments`, `shares` exactly as Facebook shows them (`23K`, `490`, `6.6K`) |
| `remake` | A specific TPM remake idea, made with David's own photos |
| `top_performer`, `carousel`, `images` | Optional: TPM's own top post, and a known carousel with its image count |

X posts (added Dec 2 2026 from Grok's X search) use the same keys so one sort works: likes go in `reactions`,
reposts in `shares`, replies in `comments`, plus `quotes`. Their cards show X's own words (likes, reposts, replies).

Only carousels: `images` must be the real slide count and 2 or more, or the post is not shown and `check` fails.
A Facebook `photo/?fbid=...&set=a.<album>` link is often one photo from an album, so add it only when the post
is seen to have several photos. X image counts come from the X API (`attachments.media_keys`).

Instagram posts (added Dec 2 2026) use the same keys: likes in `reactions`, reposts in `shares`, comments in
`comments`. Their slide count is counted from the dots, so they have `images_approx: true` and the card says
"slide count approx.".

After adding one, run `python src/trending.py check` (it lists any problem, such as a missing field, a repeated id,
an unknown category, an unreadable number or a dash). The page sorts by shares (`K` and `M` are read as thousands
and millions for sorting only; the card shows the number as Facebook wrote it). Never copy or link a post's image.

## Rules

1. Every idea keeps its real link, platform, creator handle, date and engagement numbers exactly as the source
   returns them. A number the source does not give stays blank. Nothing is estimated.
2. Cards are text and links only. No image from another creator is copied, re-hosted or hot-linked (the page's
   security policy also blocks outside images).
3. TPM remakes use TPM's own photos or official brand images, never another photographer's photo without permission.
4. Left out: adult or graphic posts (Bluesky labels, Mastodon "sensitive", Lemmy NSFW), politics, rumors and leaks,
   giveaways and sales, AI images, games, posts not about photography, posts not in English.

## Automatic search sources (checked Dec 1 2026; all turned off on Dec 2 2026)

| Source | Used | Why |
| --- | --- | --- |
| Bluesky public search (`api.bsky.app` `searchPosts`, sort top) | Yes | Public, no key; gives likes, reposts, replies, quotes and image count. `public.api.bsky.app` answers 403 for search, `api.bsky.app` works. |
| Mastodon (mastodon.social trends and hashtag timelines) | Yes | Public, no key. Numbers are the ones mastodon.social shows on its own page for the post, so the link goes to that page (it links on to the original). |
| Lemmy photography communities (lemmy.world, top of the week) | Yes | Public, no key; score and comments. Small but real. |
| PetaPixel, Fstoppers, DIY Photography, Bored Panda feeds | Yes | Their own roundups of viral, funny, list and how-to posts. These sites show no engagement numbers, so none are shown. |
| Facebook | No (in the job; hand-picked posts only) | No public search or trending API. The Graph API only reads pages you manage, and needs an app and a token. Scraping behind a login is not allowed. |
| Instagram | No (in the job; hand-picked carousels only) | Hashtag search needs a Business account, a Meta app with review, and a token. No public endpoint. |
| Threads | No | The Threads API keyword search needs a Meta app, review and a token. No public endpoint. |
| X | No (in the daily job) | The X API needs a paid plan and a bearer token (a new secret). Grok can search X by hand when Kint asks, but a GitHub Action cannot use Grok's X tools. A test search on Dec 1 2026 found mostly low engagement and off-topic posts. |
| Reddit | No | `reddit.com/.../top.json` answers 403 to scripts without OAuth; the official API needs a registered app and a secret. |
| YouTube community posts | No | No feed or public API for community posts; the YouTube Data API needs a key. |
| Pinterest | No | The API (including trends) needs an app and a token. |
| Flickr | No | The public feed has no engagement numbers; Explore needs an API key. |

If Kint later wants Reddit or X, each needs one new repository secret (a Reddit app, or an X API plan). Ask first.

## Scoring

For each post: engagement = likes (or favourites, or Lemmy score) + 2 x reposts/boosts + 2 x quotes + replies or
comments. Velocity = engagement / (age in hours, at least 6) ^ 0.7. Posts are ranked against the other posts from
the same platform (so different platforms can share one list), giving 0 to 80 points, plus up to 20 points for raw
size (log scale). Bonuses: 2 or more images (carousel-like) x1.25, a numbered or bulleted list x1.1; text only x0.85.
Plain photo shares (category Inspiration) are weighted x0.75 and fill at most 30% of the page. Editorial roundups
show no numbers: 55 points when new, falling to about 28 after a week. At most 2 ideas per creator, 40 in total,
none under 40 points.
