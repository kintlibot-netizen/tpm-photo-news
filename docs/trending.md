# Trending ideas

The dashboard's **Trending ideas** page lists popular public photography posts from the last 7 days that TPM can
remake as its own carousels (settings and how-to, gear and cameras, funny posts and memes, photographer stories,
inspiration, the business of photography). It is separate from Carousels and Photo news.

* Code: `src/trending.py` (collect, filter, score, and the dashboard panel).
* Settings and words: `config/trending.yaml` (plain lists; edit them freely).
* Data: `data/trending/latest.json` (written by the daily job), `data/trending/reference.json` (TPM's own top
  performers, entered by hand from Kint's screenshots), `data/trending/status.json` (Kint's status per idea:
  New, Planned, Remade or Skipped; the id is printed at the bottom of each card).
* Schedule: `.github/workflows/trending.yml`, every day at 6:41 AM Manila time, plus a second try at 12:41 PM.
  The next watcher run publishes the page. Run it by hand: `python src/trending.py collect` (add `--dry` to only
  print the results). No login, no API key, no secret, no Claude and no Slack message.

## Rules

1. Every idea keeps its real link, platform, creator handle, date and engagement numbers exactly as the source
   returns them. A number the source does not give stays blank. Nothing is estimated.
2. Cards are text and links only. No image from another creator is copied, re-hosted or hot-linked (the page's
   security policy also blocks outside images).
3. TPM remakes use TPM's own photos or official brand images, never another photographer's photo without permission.
4. Left out: adult or graphic posts (Bluesky labels, Mastodon "sensitive", Lemmy NSFW), politics, rumors and leaks,
   giveaways and sales, AI images, games, posts not about photography, posts not in English.

## Sources (checked Dec 1 2026)

| Source | Used | Why |
| --- | --- | --- |
| Bluesky public search (`api.bsky.app` `searchPosts`, sort top) | Yes | Public, no key; gives likes, reposts, replies, quotes and image count. `public.api.bsky.app` answers 403 for search, `api.bsky.app` works. |
| Mastodon (mastodon.social trends and hashtag timelines) | Yes | Public, no key. Numbers are the ones mastodon.social shows on its own page for the post, so the link goes to that page (it links on to the original). |
| Lemmy photography communities (lemmy.world, top of the week) | Yes | Public, no key; score and comments. Small but real. |
| PetaPixel, Fstoppers, DIY Photography, Bored Panda feeds | Yes | Their own roundups of viral, funny, list and how-to posts. These sites show no engagement numbers, so none are shown. |
| Facebook | No | No public search or trending API. The Graph API only reads pages you manage, and needs an app and a token. Scraping behind a login is not allowed. |
| Instagram | No | Hashtag search needs a Business account, a Meta app with review, and a token. No public endpoint. |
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
