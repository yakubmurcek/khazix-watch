"""H8 robustness: baseline two patches before the change (skips the patch Riot looked at), and SE clustered by champion.

    python3 h2_h8_check.py <h2 cache dir> <shared pages dir> <out dir>
"""
import contextlib
import io
import math
import os
import runpy
import statistics as st

with contextlib.redirect_stdout(io.StringIO()):
    g = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "h2_analyze.py"))
group_rel, changed, RT, TIERS, P = g["group_rel"], g["changed"], g["RT"], g["TIERS"], g["P"]


def hl(n, c):
    h, lo = group_rel(n, c, "high"), group_rel(n, c, "low")
    if not h or not lo or h[3] != lo[3]:
        return None
    return h[0] - lo[0], h[3]


for lag in (1, 2):
    ev = {"buff": [], "nerf": []}
    for b in P:
        a = b - lag
        if a < P[0]:
            continue
        ch_b = changed(b)
        ch_mid = {c for k in range(a + 1, b) for c in changed(k)}
        allc = set().union(*[(RT.get((t, b)) or {}).get("rows", {}).keys() for t in TIERS])
        base, cur = [], []
        for c in allc:
            x, y = hl(a, c), hl(b, c)
            if not x or not y or x[1] != y[1] or c in ch_mid:
                continue
            (cur if c in ch_b else base).append((c, y[0] - x[0]))
        bm = st.mean(v for _, v in base)
        for c, v in cur:
            if ch_b[c] in ev:
                ev[ch_b[c]].append((c, v - bm))
    for t, rows in ev.items():
        vals = [v for _, v in rows]
        per = {}
        for c, v in rows:
            per.setdefault(c, []).append(v)
        cm = [st.mean(v) for v in per.values()]
        print(f"baseline n-{lag}: {t}s n {len(vals)} ({len(per)} champions): high minus low {st.mean(vals):+.2f} "
              f"+- {st.stdev(vals) / math.sqrt(len(vals)):.2f}; per-champion mean {st.mean(cm):+.2f} "
              f"+- {st.stdev(cm) / math.sqrt(len(cm)):.2f} (t {st.mean(cm) / (st.stdev(cm) / math.sqrt(len(cm))):.1f})")
