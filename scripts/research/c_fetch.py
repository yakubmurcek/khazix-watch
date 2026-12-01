"""Fetch job for the per-rank "how to climb" levers (c_* scripts).

Caches every parsed page as JSON under CACHE (default scripts/research/cache/climb, gitignored), PAUSE s between
requests, hard cap MAX_REQ requests per run (retries count). Re-running only fetches what is missing.

    python3 c_fetch.py [cache_dir]      # next to fetch.py / insights.py

Pages (Lolalytics, jungle, disjoint base tiers iron .. master_plus so rank groups can be summed):
- Kha'Zix build page per tier, 16.13 .. 16.23 (enemy per lane, runes, pets, skill order, items, game length)
- control junglers (Lee Sin, Viego, Jarvan IV, Graves, Rengar, Naafiri, Talon, Nocturne) per tier, 16.21 .. 16.23
- Kha'Zix build-team (teammates) for iron, bronze, diamond, 16.21 .. 16.23 (other tiers: deep2 cache)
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
    os.path.dirname(os.path.abspath(__file__)), "cache", "climb")
MAX_REQ = int(os.environ.get("C_MAX_REQ", 330))
PAUSE = 1.5
BUILD = "https://lolalytics.com/lol/{slug}/build/?lane=jungle&tier={tier}&patch=16.{n}"
TEAM = ("https://a1.lolalytics.com/mega/?ep=build-team&v=1&patch=16.{n}&c={slug}&lane=jungle&tier={tier}"
        "&queue=ranked&region=all")
TIERS = ["iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond", "master_plus"]
CONTROLS = {64: "leesin", 234: "viego", 59: "jarvaniv", 104: "graves", 107: "rengar", 950: "naafiri", 91: "talon",
            56: "nocturne"}
KEEP = ("header", "n", "avgWr", "nav", "enemy", "summary", "skillOrder", "spells", "startItem", "item1", "item2",
        "item3", "boots", "popularItem", "runes")
n_req = 0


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


def build(slug, tier, n):
    h = fetch.get(BUILD.format(slug=slug, tier=tier, n=n))
    objs, r = insights.qwik(h)
    root = next(o for o in objs if isinstance(o, dict) and "popularItem" in o)
    out = {k: r(root[k]) for k in KEEP if k in root} | {"avg": insights.page_avg(h)}
    tw = next((o for o in objs if isinstance(o, dict) and set(o) >= {"time", "timeWin"}), None)
    if tw:
        out["time"], out["timeWin"] = r(tw["time"]), r(tw["timeWin"])
    return out


def team(slug, tier, n):
    req = urllib.request.Request(TEAM.format(n=n, slug=slug, tier=tier),
                                 headers={"User-Agent": fetch.UA, "Referer": "https://lolalytics.com/"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def main():
    os.makedirs(CACHE, exist_ok=True)
    steps = []
    for n in range(23, 12, -1):
        for t in TIERS:
            steps.append((f"build_121_{t}_16_{n}.json", lambda n=n, t=t: build("khazix", t, n)))
    for n in (23, 22, 21):
        for t in ("iron", "bronze", "diamond"):
            steps.append((f"team_121_{t}_16_{n}.json", lambda n=n, t=t: team("khazix", t, n)))
    for n in (23, 22, 21):
        for cid, slug in CONTROLS.items():
            for t in TIERS:
                steps.append((f"build_{cid}_{t}_16_{n}.json", lambda n=n, t=t, s=slug: build(s, t, n)))
    try:
        for i, (name, fn) in enumerate(steps):
            v = cached(name, fn)
            bad = v is None or (isinstance(v, dict) and "error" in v)
            if bad or i % 20 == 0:
                print(f"{i}/{len(steps)} {name}: {'FAIL ' + str(v)[:80] if bad else 'ok'} (req {n_req})", flush=True)
    except Cap:
        print(f"request cap {MAX_REQ} reached, stopping (re-run continues from the cache)")
    print(f"done, {n_req} requests this run, {len(steps)} steps")


if __name__ == "__main__":
    main()
