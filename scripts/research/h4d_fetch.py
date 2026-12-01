"""Fetch job for the H11-H14 deep pass. Imports fetch.py / insights.py from scripts/.

Caches parsed pages as JSON under CACHE (default scripts/research/cache/h4d, gitignored), 1.5 s apart, hard cap
MAX_REQ requests per run (H4D_MAX_REQ). Re-running only fetches what is missing.

    python3 h4d_fetch.py [cache_dir]

Pages:
- Lolalytics tier lists lane=all for tier all / platinum_plus / d2_plus, 16.13 .. 16.23: the Riot 2020 framework
  groups (insights.groups), for the H12 decision model
- Kha'Zix jungle vs each of his 25 most-met enemy junglers (16.22 and 16.23): pet / item shares and WR per matchup
- Kha'Zix jungle build page per rank and for one-tricks (16.23): pet shares and WR per rank
"""
import json
import os
import sys
import time
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402
import insights  # noqa: E402

CACHE = os.path.expanduser(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "cache", "h4d")
MAX_REQ = int(os.environ.get("H4D_MAX_REQ", 150))
PAUSE = 1.5
TL = "https://lolalytics.com/lol/tierlist/?lane=all&tier={tier}&patch=16.{n}"
VS = "https://lolalytics.com/lol/khazix/vs/{slug}/build/?lane=jungle&vslane=jungle&tier=emerald_plus&patch=16.{n}"
RANK = "https://lolalytics.com/lol/khazix/build/?lane=jungle&tier={tier}&patch=16.{n}"
RANKS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus", "1trick"]
n_req = 0


def cached(name, fn):
    global n_req
    p = os.path.join(CACHE, name)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    if n_req >= MAX_REQ:
        raise SystemExit(f"request cap {MAX_REQ} reached, stopping (re-run continues from the cache)")
    n_req += 1
    try:
        v = fn()
    except urllib.error.HTTPError as e:
        v = {"error": e.code}
    except Exception as e:  # noqa: BLE001 - logged, retried next run
        print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(PAUSE)
        return None
    with open(p, "w") as f:
        json.dump(v, f)
    time.sleep(PAUSE)
    return v


def build(url):
    h = fetch.get(url)
    objs, r = insights.qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    keep = ("header", "n", "startItem", "item1", "item2", "item3", "boots", "popularItem")
    return {**{k: r(root[k]) for k in keep if k in root}, "avg": insights.page_avg(h)}


def main():
    os.makedirs(CACHE, exist_ok=True)
    champs = json.load(open(os.path.join(CACHE, "champions.json")))
    slug = {c["key"]: ("wukong" if c["id"] == "MonkeyKing" else c["id"].lower()) for c in champs.values()}
    for n in range(13, 24):
        for tier in insights.GROUP_TIERS:
            t = cached(f"tl_{tier}_16_{n}.json", lambda tier=tier, n=n: insights.tierlist(fetch.get(TL.format(tier=tier, n=n))))
            if t and t.get("patch") != f"16.{n}":
                print(f"tier list {tier} 16.{n}: page shows {t and t.get('patch')}", file=sys.stderr)
        print(f"tier lists 16.{n} done, {n_req} requests", flush=True)
    for n in (23, 22):
        for tier in RANKS:
            cached(f"rank_{tier}_16_{n}.json", lambda tier=tier, n=n: build(RANK.format(tier=tier, n=n)))
        print(f"rank pages 16.{n} done, {n_req} requests", flush=True)
    kha = json.load(open(os.path.join(CACHE, "kha_16_23.json")))
    enemies = sorted(kha["enemy"]["jungle"], key=lambda e: -e[5])[:25]  # [cid, wr, ?, delta, pick %, games]
    for n in (23, 22):
        for e in enemies:
            c = str(e[0])
            cached(f"vs_{c}_16_{n}.json", lambda c=c, n=n: build(VS.format(slug=slug[c], n=n)))
        print(f"matchup pages 16.{n} done, {n_req} requests", flush=True)
    print(f"requests this run: {n_req}")


if __name__ == "__main__":
    main()
