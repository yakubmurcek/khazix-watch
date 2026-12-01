#!/usr/bin/env python3
"""Deep-dive 3: stream the Hugging Face AngryBacteria/league_of_legends dump (MongoDB pretty JSON arrays) and keep
only compact features, so the 14.4 GB timeline never touches disk.

Fed by curl on stdin (documents are separated by "\\n},\\n{" at column 0; pretty JSON strings can't
hold raw newlines, so a "}" at column 0 only ends a top-level document).

  curl -sL URL/match_v5.json | python3 -I d3_hf_extract.py match OUT.jsonl.gz
  curl -sL -r S- URL/timeline_v5.json | python3 -I d3_hf_extract.py timeline OUT.jsonl.gz --start S --end E --kz KZ_IDS

With --start/--end a run owns the documents that START in [S, E): it skips to the first boundary after S (unless
S == 0) and stops after the document that started before E, so byte ranges can run in parallel and resume.
"""
import argparse
import gzip
import json
import sys

SEP = b"\n},\n{"
CHUNK = 8 << 20


def docs(stream, start, end):
    """Yield (offset, bytes) of each top-level document starting in [start, end)."""
    buf = b""
    pos = start  # file offset of buf[0]
    first = True
    while True:
        data = stream.read(CHUNK)
        if data:
            buf += data
        if first:
            if start == 0:
                i = buf.find(b"[{")
                if i < 0:
                    if not data:
                        return
                    continue
                cut = i + 1
            else:
                i = buf.find(SEP)
                if i < 0:
                    if not data:
                        return
                    continue
                cut = i + 4  # the "{"
            buf, pos, first = buf[cut:], pos + cut, False
        while True:
            if pos >= end:
                return
            j = buf.find(SEP)
            if j < 0:
                break
            yield pos, buf[: j + 2]
            buf, pos = buf[j + 4:], pos + j + 4
        if not data:
            tail = buf.rstrip().rstrip(b"]").rstrip()
            if tail and pos < end:
                yield pos, tail
            return


def num(v):
    if isinstance(v, dict) and len(v) == 1:
        (k, x), = v.items()
        if k in ("$numberLong", "$numberInt"):
            return int(x)
        if k == "$numberDouble":
            return float(x)
    return v


def unwrap(o):
    if isinstance(o, dict):
        if len(o) == 1 and next(iter(o)) in ("$numberLong", "$numberInt", "$numberDouble"):
            return num(o)
        return {k: unwrap(v) for k, v in o.items()}
    if isinstance(o, list):
        return [unwrap(v) for v in o]
    return o


P_KEEP = ("participantId", "puuid", "championName", "teamId", "teamPosition", "individualPosition", "win", "kills",
          "deaths", "assists", "champLevel", "goldEarned", "totalMinionsKilled", "neutralMinionsKilled",
          "summoner1Id", "summoner2Id", "totalDamageDealtToChampions", "physicalDamageDealtToChampions",
          "gameEndedInEarlySurrender", "teamEarlySurrendered", "timePlayed", "firstBloodKill")


def match_row(d):
    info = d["info"]
    parts = []
    for p in info["participants"]:
        r = {k: p.get(k) for k in P_KEEP}
        r["items"] = [p.get(f"item{i}") for i in range(7)]
        st = p.get("perks", {}).get("styles", [])
        r["keystone"] = st[0]["selections"][0]["perk"] if st else None
        r["styles"] = [s.get("style") for s in st]
        r["perks"] = [sel["perk"] for s in st for sel in s.get("selections", [])]
        if p.get("teamPosition") == "JUNGLE" or p.get("championName") == "Khazix":
            r["challenges"] = p.get("challenges")
        parts.append(r)
    return {"matchId": d["metadata"]["matchId"], "gameVersion": info.get("gameVersion"), "queueId": info.get("queueId"),
            "gameMode": info.get("gameMode"), "gameDuration": info.get("gameDuration"),
            "gameCreation": info.get("gameCreation"), "platformId": info.get("platformId"), "participants": parts}


FRAME_KEYS = ("totalGold", "xp", "level", "minionsKilled", "jungleMinionsKilled", "currentGold")
KEEP_EVENTS = {"CHAMPION_KILL", "SKILL_LEVEL_UP", "ITEM_PURCHASED", "ITEM_SOLD", "ITEM_DESTROYED", "ITEM_UNDO",
               "ELITE_MONSTER_KILL", "BUILDING_KILL", "CHAMPION_SPECIAL_KILL", "LEVEL_UP", "TURRET_PLATE_DESTROYED",
               "GAME_END"}


def timeline_row(d, kz_ids):
    info = d["info"]
    mid = d["metadata"]["matchId"]
    is_kz = mid in kz_ids
    frames, events, stats = [], [], []
    for f in info.get("frames", []):
        pf = f.get("participantFrames", {})
        row = {}
        srow = {}
        for pid, x in pf.items():
            pos = x.get("position") or {}
            row[pid] = [x.get(k) for k in FRAME_KEYS] + [pos.get("x"), pos.get("y")]
            if is_kz:
                srow[pid] = {"c": x.get("championStats"), "d": x.get("damageStats")}
        frames.append(row)
        if is_kz:
            stats.append(srow)
        for e in f.get("events", []):
            if e.get("type") in KEEP_EVENTS:
                e.pop("realTimestamp", None)
                events.append(e)
    out = {"matchId": mid, "kz": is_kz,
           "participants": {str(p["participantId"]): p.get("puuid") for p in info.get("participants", [])},
           "frames": frames, "events": events}
    if is_kz:
        out["stats"] = stats
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["match", "timeline"])
    ap.add_argument("out")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int, default=1 << 62)
    ap.add_argument("--kz", help="file with Kha'Zix matchIds, one per line (timeline mode)")
    a = ap.parse_args()
    kz_ids = set(open(a.kz).read().split()) if a.kz else set()
    n = bad = 0
    last = a.start
    with gzip.open(a.out, "wt", compresslevel=6) as fo:
        for off, raw in docs(sys.stdin.buffer, a.start, a.end):
            last = off
            try:
                d = unwrap(json.loads(raw))
                row = match_row(d) if a.mode == "match" else timeline_row(d, kz_ids)
            except Exception as ex:  # keep going; count and report
                bad += 1
                print(f"bad doc at {off}: {ex!r} {raw[:80]!r}", file=sys.stderr)
                continue
            fo.write(json.dumps(row, separators=(",", ":")) + "\n")
            n += 1
            if n % 500 == 0:
                print(f"{n} docs, offset {off}", file=sys.stderr, flush=True)
    print(json.dumps({"docs": n, "bad": bad, "lastOffset": last}), file=sys.stderr)


if __name__ == "__main__":
    main()
