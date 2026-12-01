"""Baseline of objective conversion + game-length WR for the 25 most-played Emerald+ junglers (capped)."""
import sys, re, json, os, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import fetch
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cache')  # gitignored
tl = json.load(open(os.path.join(OUT, 'tl.json')))['emerald_plus']['rows']
top = sorted(tl.items(), key=lambda kv: -kv[1]['games'])[:25]
import urllib.request
ver = json.load(urllib.request.urlopen('https://ddragon.leagueoflegends.com/api/versions.json'))[0]
ch = json.load(urllib.request.urlopen(f'https://ddragon.leagueoflegends.com/cdn/{ver}/data/en_US/champion.json'))['data']
slug = {c['key']: ('wukong' if c['id']=='MonkeyKing' else c['id'].lower()) for c in ch.values()}; nm = {c['key']: c['name'] for c in ch.values()}
rows = []
for cid, r in top:
    p = os.path.join(OUT, f'build_{cid}.json')
    if not os.path.exists(p):
        try:
            h = fetch.get(f'https://lolalytics.com/lol/{slug[cid]}/build/?lane=jungle&tier=emerald_plus')
        except Exception as e:
            print('skip', nm[cid], e); continue
        objs = json.loads(re.search(r'<script type="qwik/json">(.*?)</script>', h, re.S).group(1))["objs"]
        def rr(v, d=0):
            if d > 8: return None
            if isinstance(v, str) and re.fullmatch(r"[0-9a-z]+", v):
                try: return rr(objs[int(v, 36)], d + 1)
                except Exception: return v
            if isinstance(v, dict): return {k: rr(x, d + 1) for k, x in v.items() if not k.startswith('$$')}
            if isinstance(v, list): return [rr(x, d + 1) for x in v]
            return v
        side = next((rr(o) for o in objs if isinstance(o, dict) and 'objective' in o and 'time' in o), None)
        json.dump({'objective': side and side['objective'], 'time': side and side['time']}, open(p, 'w')); time.sleep(1)
    d = json.load(open(p))
    if not d['objective']: continue
    o = d['objective']; t = d['time']
    fb = o['blood1']; dr = o['dragon1']; tw = o['tower1']
    wl = [t['timeWin'][k] / t['time'][k] * 100 for k in sorted(t['time'], key=int)]
    rows.append({'name': nm[cid], 'wr': r['wr'], 'fb_take': fb[0], 'fb_swing': round(fb[1] - fb[3], 2), 'fb_comeback': fb[3],
                 'dr_take': dr[0], 'dr_swing': round(dr[1] - dr[3], 2), 'tw_swing': round(tw[1] - tw[3], 2),
                 'len': [round(x - r['wr'], 1) for x in wl], 'share': [round(t['time'][k] / sum(t['time'].values()) * 100, 1) for k in sorted(t['time'], key=int)]})
import statistics as s
kz = next(x for x in rows if x['name'] == "Kha'Zix")
for key in ['fb_take', 'fb_swing', 'fb_comeback', 'dr_take', 'dr_swing', 'tw_swing']:
    vals = sorted([x[key] for x in rows]); rank = sorted(rows, key=lambda x: -x[key]).index(kz) + 1
    print(f"{key}: Kha'Zix {kz[key]}  median {s.median(vals):.2f}  range {vals[0]}..{vals[-1]}  rank {rank}/{len(rows)}")
for i in range(7):
    v = [x['len'][i] for x in rows]
    print(f"len bucket {i+1}: Kha'Zix {kz['len'][i]:+.1f} vs median {s.median(v):+.1f} (share {kz['share'][i]}%)")
print('late-early (b6+b7 avg - b2+b3 avg):', sorted([(round((x['len'][5]+x['len'][6]-x['len'][1]-x['len'][2])/2,1), x['name']) for x in rows], reverse=True))
