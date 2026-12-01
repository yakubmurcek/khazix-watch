# Kha'Zix Watch

**Is Kha'Zix strong this patch, and did the last nerf actually hurt?** One page that answers it for a single
League of Legends champion: win, pick and ban rate per patch, every buff and nerf since 2012, what each change
measurably did, and what Riot's next-patch preview means for him.

Live: **https://khazix-watch.pages.dev**

![Kha'Zix Watch on desktop](docs/desktop.jpg)

## Why it exists

The big stat sites (Lolalytics, U.GG, op.gg) cover every champion and show raw numbers. None of them tell you
whether a change to one champion was real or noise. Kha'Zix Watch does one champion deeply:

- **Verdicts with error bars.** A change is called "stronger" or "weaker" only when his win rate against the
  average champion moved by more than chance allows: sampling error for that many games, plus his own normal
  patch-to-patch drift (from patches where nothing touched him). Otherwise it says so.
- **Indirect hits count.** An item or rune change counts when it is in at least 5% of his games, so a nerf to
  his core item shows up even when the patch notes never mention him.
- **Next patch, read automatically.** Riot's preview is a single image. A watcher reads it twice, shows numbers
  only where both reads agree (the rest say "not confirmed yet"), and cross-checks them against a published text copy.
- **The math, shown.** Nerf odds on Riot's own published balance thresholds (historical rate with its range), counters with
  small samples shrunk toward zero (empirical Bayes), item win rates corrected for when they are finished, and why
  the stat sites disagree about the same patch.

## How it works

```
 Lolalytics, Riot, Rift Patch Notes,     scripts/fetch.py      (every 6 h)     data/khazix.json ─┐
 Data Dragon, wiki fixes (by hand)   ──▶ scripts/insights.py                                     ├─▶ index.html
 Riot's preview image + text copy    ──▶ scripts/preview.py    (every 2 h)     data/preview.json ─┤   app.js
 one-off research (scripts/research) ──▶ scripts/climb_card.py (by hand)       data/climb.json  ─┘   style.css
```

- **No build step.** The page is static HTML, CSS and plain JavaScript reading three JSON files; its only
  third-party script is cookieless PostHog page analytics, loaded on the public host only. The data scripts use
  the Python standard library only (`publish.sh` also uses Pillow to compress the link preview card).
- **Fails safe.** A source that stops parsing ends the run non-zero and keeps the last good JSON. JSON is
  written atomically. On the page, each card renders on its own, so one bad value can't blank the rest.
- **Untrusted input stays data.** Scraped text and attribute values are HTML-escaped, change types are pinned
  to a known set, and only `https:` links are rendered. The preview watcher accepts tweets from Riot's balance
  lead only, reads the image with a tool sandbox that can't leave its folder, and validates every row it returns.
- **Hosting.** Cloudflare Pages. `scripts/publish.sh` uploads only the page and its data after each run.

## Run it

```sh
python3 -m http.server 8000          # then open http://localhost:8000
python3 scripts/fetch.py             # refresh data/khazix.json (network, ~1 min)
python3 scripts/preview.py 26.23     # read a past patch preview into data/preview-26.23.json (needs the claude CLI)
```

Requirements: Python 3.12+. For the dev tooling below: Node 20+, [uv](https://docs.astral.sh/uv/) (runs ruff),
and Google Chrome (`CHROME_PATH` if it isn't at `/usr/bin/google-chrome`).

## Quality

One command runs everything, the same way locally and in CI (`.github/workflows/check.yml`):

```sh
npm ci && npm run check
```

| Step | Tool |
|---|---|
| Python format + lint | `ruff format --check`, `ruff check` (rules in `pyproject.toml`) |
| JS/CSS format + lint | Biome (`biome.jsonc`) |
| Unit tests | `python3 -m unittest`: parsers (against trimmed real pages), statistics, preview voting, untrusted-input validation, page/data constants in sync |
| Page smoke test | `tests/smoke.mjs`: real Chrome at phone and desktop width; fails on console errors, missing cards, sideways scroll, `undefined`/`NaN` on screen, font fallback, a blank page when data can't load, and a link preview card that no longer renders |

How each number is computed, with sample sizes and caveats: [`docs/methods.md`](docs/methods.md).
`scripts/research/` holds the one-off analyses behind it. They are kept for
reproducibility and are linted for errors only, not for style.

## Data and credits

Stats: [Lolalytics](https://lolalytics.com) (Emerald+ ranked jungle games). Change history:
[Rift Patch Notes](https://www.riftpatchnotes.com), checked against the [League of Legends Wiki](https://wiki.leagueoflegends.com)
(CC BY-SA). Icons and splash art: Riot's Data Dragon. Fonts: Chakra Petch and Inter (SIL Open Font License),
self-hosted.

Kha'Zix Watch isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone
officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are
trademarks or registered trademarks of Riot Games, Inc.
