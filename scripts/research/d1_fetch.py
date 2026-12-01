"""Fetch job for deep-dive round 1 (d1). Stdlib only.

    python3 scripts/research/d1_fetch.py [cache_dir]      # after h_fetch.py (reads its champions.json)

Caches under CACHE (default scripts/research/cache/deep1, gitignored), 1.5 s between requests, hard cap MAX_REQ:
- riftpatchnotes champion history page of every champion: the raw RSC payload (gzip) plus the parsed blocks
  (patch, date, Riot's buff/nerf label, dev note, per-ability lines with the ability slot ids P/Q/W/E/R)
- Meraki champion data (one file): ability base values and ratios, used to turn a base-damage line into a
  share of the ability's damage. It is last updated 2025-08, so it is only an approximation for 26.x kits.
Re-running only fetches what is missing.
"""
import gzip
import json
import os
import re
import sys
import time
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fetch  # noqa: E402

CACHE = os.path.expanduser(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "cache", "deep1")
MAX_REQ = 200
PAUSE = 1.5
RPN = "https://www.riftpatchnotes.com/lol/champion/{}"
MERAKI = "https://cdn.merakianalytics.com/riot/lol/resources/latest/en-US/champions.json"
n_req = 0


def slug_of(name):
    if name == "Wukong":
        return "wukong"
    return re.sub(r"\s+", "-", re.sub(r"[^a-z0-9 ]", "", name.lower()).strip())


def parse(raw):
    """Same block parser as fetch.changes(), for any champion page."""
    s = fetch.rsc_inline(raw)
    m = re.search(r'"currentGamePatches":(\[.*?\])', raw)
    dates = json.loads(m.group(1)) if m else []
    out = []
    starts = [m.start() for m in re.finditer(r'"data-patch":"', s)]
    for i, a in enumerate(starts):
        block = s[a: starts[i + 1] if i + 1 < len(starts) else len(s)]
        name = re.match(r'"data-patch":"([^"]+)"', block).group(1)
        status = re.search(r'capitalize bg-(\w+)/10', block)
        date = re.search(r'"dateTime":"([\d-]+)"', block)
        note = re.search(r'italic","children":\["((?:[^"\\]|\\.)*)"\]', block)
        abilities = []
        for part in block.split('"data-ability":"')[1:]:
            mm = re.match(r'((?:[^"\\]|\\.)*)","data-ability-ids":"([^"]*)"', part)
            if not mm:
                continue
            ab, ids = mm.groups()
            lines = re.findall(r'"li","\d+",\{"className":"[^"]*","children":"((?:[^"\\]|\\.)*)"', part)
            abilities.append({"name": json.loads(f'"{ab}"'), "ids": ids.split("|"),
                              "lines": [json.loads(f'"{x}"') for x in lines]})
        out.append({"label": name, "date": date.group(1) if date else None,
                    "type": {"adjust": "change"}.get(status.group(1), status.group(1)) if status else "change",
                    "note": json.loads(f'"{note.group(1)}"') if note else None, "abilities": abilities})
    return {"blocks": out, "patches": dates}


def fetch_once(path, fn, binary=False):
    global n_req
    if os.path.exists(path):
        return True
    if n_req >= MAX_REQ:
        raise SystemExit(f"request cap {MAX_REQ} reached, stopping (re-run continues from the cache)")
    n_req += 1
    try:
        data = fn()
    except urllib.error.HTTPError as e:
        print(f"{path}: HTTP {e.code}", file=sys.stderr)
        with open(path + ".err", "w") as f:
            f.write(str(e.code))
        time.sleep(PAUSE)
        return False
    except Exception as e:  # noqa: BLE001 - one bad page must not end the run; logged, retried next run
        print(f"{path}: {type(e).__name__}: {e}", file=sys.stderr)
        time.sleep(PAUSE)
        return False
    mode = "wb" if binary else "w"
    with open(path, mode) as f:
        f.write(data)
    time.sleep(PAUSE)
    return True


def main():
    os.makedirs(os.path.join(CACHE, "rpn"), exist_ok=True)
    fetch_once(os.path.join(CACHE, "meraki_champions.json"), lambda: fetch.get(MERAKI))
    champs = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache", "pages", "champions.json")))
    names = sorted(c["name"] for c in champs.values())
    for name in names:
        slug = slug_of(name)
        raw_p = os.path.join(CACHE, "rpn", f"{slug}.rsc.gz")
        if not os.path.exists(raw_p + ".err"):
            fetch_once(raw_p, lambda: gzip.compress(fetch.rsc_payload(fetch.get(RPN.format(slug))).encode()), binary=True)
        out_p = os.path.join(CACHE, "rpn", f"{slug}.json")
        if os.path.exists(raw_p) and not os.path.exists(out_p):
            with gzip.open(raw_p, "rt") as f:
                parsed = parse(f.read())
            parsed["name"] = name
            with open(out_p, "w") as f:
                json.dump(parsed, f)
            print(f"{name}: {len(parsed['blocks'])} blocks", flush=True)
    print(f"done, {n_req} requests this run")


if __name__ == "__main__":
    main()
