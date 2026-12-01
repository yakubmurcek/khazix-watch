#!/bin/sh
# Push the checkout's current page and data to the public site (khazix-watch.pages.dev, Cloudflare Pages).
# After each refresh (4x a day) always; after a preview run (12x a day) only when the preview itself changed,
# to stay far under the Free plan's 500 deploys a month.
#   publish.sh            deploy
#   publish.sh --preview  deploy only if data/preview.json changed (ignoring its checkedAt)
# Needs CLOUDFLARE_API_TOKEN (Pages edit): from the environment, else from a local `secrets` CLI if one is installed.
set -e
cd "$(dirname "$0")/.."
STATE=.publish
WRANGLER="npx -y wrangler@4.162.0"
mkdir -p "$STATE"
# The refresh and preview jobs can fire together after a reboot: one upload at a time, same build folder.
exec 9>"$STATE/lock"
flock 9

if [ "$1" = "--preview" ]; then
  now=$(python3 -c "import json; d=json.load(open('data/preview.json')); d.pop('checkedAt', None); print(json.dumps(d, sort_keys=True))" | sha1sum | cut -c1-40)
  [ "$now" = "$(cat "$STATE/last-preview" 2>/dev/null)" ] && exit 0
fi

# Only what the page needs: no scripts, docs, notes, tests or past-preview test files.
OUT="$STATE/site"
rm -rf -- "$OUT"
mkdir -p "$OUT/data"
cp index.html style.css app.js track.js robots.txt sitemap.xml "$OUT/"
cp -R assets "$OUT/assets"
for f in data/*.json; do
  case "$f" in data/preview-*) ;; *) cp "$f" "$OUT/data/" ;; esac
done
# Link preview card with today's chart; on any failure the committed assets/og.jpg ships instead.
if timeout 120 node scripts/og-card.js "$STATE/og.png" >"$STATE/og.log" 2>&1 \
  && python3 -c "import sys; from PIL import Image; Image.open(sys.argv[1]).convert('RGB').save(sys.argv[2], quality=86, optimize=True, progressive=True)" "$STATE/og.png" "$STATE/og.jpg" >>"$STATE/og.log" 2>&1 \
  && cp "$STATE/og.jpg" "$OUT/assets/og.jpg"; then :; else echo "og card not redrawn, see $STATE/og.log" >&2; fi
# A real 404 (without it Pages answers every unknown path with the home page, so a missing JSON parses as HTML).
printf '<!doctype html><meta charset="utf-8"><title>Not found</title><p>Not found. <a href="/">Kha&#39;Zix Watch</a></p>\n' > "$OUT/404.html"
# Data changes every few hours: let browsers and Cloudflare keep it 5 minutes at most.
printf '/data/*\n  Cache-Control: public, max-age=300\n' > "$OUT/_headers"

CLOUDFLARE_API_TOKEN=${CLOUDFLARE_API_TOKEN:-$(secrets get CLOUDFLARE_API_TOKEN)}
export CLOUDFLARE_API_TOKEN
# The account: CLOUDFLARE_ACCOUNT_ID if set, else the token's only account (refuse to guess between several).
if [ -z "${CLOUDFLARE_ACCOUNT_ID:-}" ]; then
  CLOUDFLARE_ACCOUNT_ID=$(printf 'Authorization: Bearer %s\n' "$CLOUDFLARE_API_TOKEN" | curl -fsS -H @- https://api.cloudflare.com/client/v4/accounts \
    | python3 -c "import json, sys; r = json.load(sys.stdin)['result']; sys.exit('token sees %d Cloudflare accounts: set CLOUDFLARE_ACCOUNT_ID' % len(r)) if len(r) != 1 else print(r[0]['id'])")
fi
export CLOUDFLARE_ACCOUNT_ID
$WRANGLER pages deploy "$OUT" --project-name khazix-watch --branch main --commit-dirty=true >/dev/null

[ "$1" = "--preview" ] && echo "$now" > "$STATE/last-preview"
echo "published $(date -u +%FT%TZ)"
