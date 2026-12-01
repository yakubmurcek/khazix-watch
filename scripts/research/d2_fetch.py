"""Fetch job for the deep-dive round 2 research (findings: docs/methods.md).

Caches every parsed page as JSON under CACHE (default scripts/research/cache/deep2, gitignored), PAUSE s between
requests, hard cap MAX_REQ requests per run (retries count). Re-running only fetches what is missing.

    python3 d2_fetch.py [cache_dir]      # next to fetch.py / insights.py

Pages (Lolalytics, Emerald+ unless noted):
- build pages, jungle: 32 control junglers x 16.21-16.23 (enemy per lane, game-length buckets); 5 big junglers x
  16.13-16.20 (patch-wide game-length mix); Kha'Zix 16.13-16.23 (game-length buckets, skill/rune summary)
- build-team (teammate synergy): the 32 control junglers x 16.21-16.23; top supports (lane=support) at 16.23 for
  their bot-lane partners; Kha'Zix at other tiers x 16.21-16.23
- jungle tier lists per region x 16.13-16.23 (region mix of his games)
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fetch  # noqa: E402
import insights  # noqa: E402

CACHE = os.path.expanduser(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "cache", "deep2")
MAX_REQ = int(os.environ.get("D2_MAX_REQ", 380))
PAUSE = 1.5
BUILD = "https://lolalytics.com/lol/{slug}/build/?lane={lane}&tier=emerald_plus&patch=16.{n}"
TEAM = ("https://a1.lolalytics.com/mega/?ep=build-team&v=1&patch=16.{n}&c={slug}&lane={lane}&tier={tier}"
        "&queue=ranked&region=all")
TL = "https://lolalytics.com/lol/tierlist/?lane=jungle&tier=emerald_plus&patch=16.{n}&region={region}"
# 16.23 jungle tier list, most games first, Kha'Zix left out (he has his own pages)
JUNGLERS = [64, 234, 59, 104, 62, 141, 517, 254, 246, 91, 120, 11, 31, 950, 876, 126, 245, 35, 56, 233, 107, 102,
            131, 28, 163, 60, 5, 200, 19, 203, 76, 154]
BIG5 = [64, 234, 104, 141, 59]
SUPPORTS = [412, 117, 111, 267, 89, 43, 53, 12, 147, 99, 902, 235, 555, 350, 201, 497, 432, 16, 37, 40, 25, 526, 161,
            26, 50, 518, 223, 63, 888, 57, 44]
KHA_TIERS = ["silver", "gold", "platinum", "emerald", "diamond_plus", "master_plus", "1trick"]
REGIONS = ["kr", "euw", "na", "eune", "br", "vn"]
n_req = 0
slugs = {}


class Cap(Exception):
    pass


def cached(name, fn):
    global n_req
    p = os.path.join(CACHE, name)
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)
    if n_req >= MAX_REQ:
        raise Cap
    n_req += 1
    try:
        v = fn()
    except urllib.error.HTTPError as e:
        v = {"error": e.code}
    except Exception as e:  # noqa: BLE001 - one bad page must not end the run; logged, retried next run
        print(f"{name}: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(PAUSE)
        return None
    with open(p, "w") as f:
        json.dump(v, f)
    time.sleep(PAUSE)
    return v


def build(slug, lane, n):
    h = fetch.get(BUILD.format(slug=slug, lane=lane, n=n))
    objs, r = insights.qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    keep = ("header", "n", "avgWr", "nav", "enemy", "summary", "skillOrder", "spells", "startItem", "item1", "boots",
            "runes")
    out = {k: r(root[k]) for k in keep if k in root} | {"avg": insights.page_avg(h)}
    tw = next((o for o in objs if isinstance(o, dict) and set(o) >= {"time", "timeWin"}), None)
    if tw:
        out["time"], out["timeWin"] = r(tw["time"]), r(tw["timeWin"])
    return out


def team(slug, lane, n, tier="emerald_plus"):
    req = urllib.request.Request(TEAM.format(n=n, slug=slug, lane=lane, tier=tier),
                                 headers={"User-Agent": fetch.UA, "Referer": "https://lolalytics.com/"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def main():
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, "champions.json")) as f:  # ddragon champion.json "data" (h_fetch.py caches it)
        for c in json.load(f).values():
            slugs[int(c["key"])] = c["id"].lower()
    steps = []
    for n in range(23, 12, -1):
        steps.append((f"build_121_16_{n}.json", lambda n=n: build("khazix", "jungle", n)))
    for n in (23, 22, 21):
        for cid in JUNGLERS:
            steps.append((f"build_{cid}_16_{n}.json", lambda n=n, c=cid: build(slugs[c], "jungle", n)))
            steps.append((f"team_{cid}_16_{n}.json", lambda n=n, c=cid: team(slugs[c], "jungle", n)))
    for cid in SUPPORTS:
        steps.append((f"steam_{cid}_16_23.json", lambda c=cid: team(slugs[c], "support", 23)))
    for n in (22, 21):
        steps.append((f"steam_201_16_{n}.json", lambda n=n: team("braum", "support", n)))
    for n in (23, 22, 21):
        for tier in KHA_TIERS:
            steps.append((f"team_121_{tier}_16_{n}.json", lambda n=n, t=tier: team("khazix", "jungle", n, t)))
    for n in range(20, 12, -1):
        for cid in BIG5:
            steps.append((f"build_{cid}_16_{n}.json", lambda n=n, c=cid: build(slugs[c], "jungle", n)))
    for n in range(23, 12, -1):
        for reg in REGIONS:
            steps.append((f"tl_{reg}_16_{n}.json",
                          lambda n=n, g=reg: insights.tierlist(fetch.get(TL.format(n=n, region=g)))))
    try:
        for i, (name, fn) in enumerate(steps):
            v = cached(name, fn)
            bad = v is None or (isinstance(v, dict) and "error" in v)
            if bad or i % 20 == 0:
                print(f"{i}/{len(steps)} {name}: {'FAIL ' + str(v) if bad else 'ok'} (req {n_req})", flush=True)
    except Cap:
        print(f"request cap {MAX_REQ} reached, stopping (re-run continues from the cache)")
    print(f"done, {n_req} requests this run, {len(steps)} steps")


if __name__ == "__main__":
    main()
