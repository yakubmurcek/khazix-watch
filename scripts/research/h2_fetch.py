"""Fetch job for the H5-H9 research (findings: docs/methods.md).

Caches every parsed page as JSON under CACHE (default scripts/research/cache/h2, gitignored), 2 s between
requests, hard cap MAX_REQ requests per run. Re-running only fetches what is missing.

    python3 h2_fetch.py [cache_dir]

Pages (Lolalytics, patches 16.13 .. 16.23):
- Kha'Zix build page, Emerald+, jungle: header, rank average, enemy matchups (all lanes), items, runes
- Kha'Zix teammates (synergy), Emerald+, jungle: a1.lolalytics.com/mega/?ep=build-team (what the page loads on click)
- Jungle tier list, Emerald+ (every jungler's WR / pick / ban / games in the jungle)
- Tier lists lane=all per rank (iron .. master_plus): each champion's WR vs that rank's average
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
    os.path.dirname(os.path.abspath(__file__)), "cache", "h2")
FIRST, LAST = 13, 23
MAX_REQ = 200
PAUSE = 2.0
BUILD = "https://lolalytics.com/lol/khazix/build/?lane=jungle&tier=emerald_plus&patch=16.{n}"
TEAM = ("https://a1.lolalytics.com/mega/?ep=build-team&v=1&patch=16.{n}&c=khazix&lane=jungle&tier=emerald_plus"
        "&queue=ranked&region=all")
TL = "https://lolalytics.com/lol/tierlist/?lane={lane}&tier={tier}&patch=16.{n}"
TIERS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus"]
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


def build(n):
    h = fetch.get(BUILD.format(n=n))
    objs, r = insights.qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    return {k: r(root[k]) for k in ("header", "n", "enemy", "popularItem", "startItem", "boots", "runes", "spells")
            } | {"avg": insights.page_avg(h)}


def team(n):
    req = fetch.urllib.request.Request(TEAM.format(n=n), headers={"User-Agent": fetch.UA,
                                                                  "Referer": "https://lolalytics.com/"})
    with fetch.urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def tierlist(lane, tier, n):
    return insights.tierlist(fetch.get(TL.format(lane=lane, tier=tier, n=n)))


def main():
    os.makedirs(CACHE, exist_ok=True)
    for n in range(FIRST, LAST + 1):
        b = cached(f"build_16_{n}.json", lambda n=n: build(n))
        print(f"build 16.{n}: {b and b.get('header', {}).get('patch')} n={b and b.get('n')}", flush=True)
        t = cached(f"team_16_{n}.json", lambda n=n: team(n))
        print(f"team 16.{n}: {t and len((t.get('team') or {}).get('jungle', []) if isinstance(t.get('team'), dict) else 0)}",
              flush=True)
    for n in range(FIRST - 1, LAST + 1):
        t = cached(f"tl_jungle_16_{n}.json", lambda n=n: tierlist("jungle", "emerald_plus", n))
        print(f"jungle tl 16.{n}: {t and t.get('patch')} {t and len(t.get('rows', {}))}", flush=True)
    for n in range(FIRST, LAST + 1):
        for tier in TIERS:
            t = cached(f"tl_{tier}_16_{n}.json", lambda n=n, tier=tier: tierlist("all", tier, n))
            print(f"tl {tier} 16.{n}: {t and t.get('patch')} avg {t and t.get('avg')}", flush=True)
    print(f"done, {n_req} requests this run")


if __name__ == "__main__":
    main()
