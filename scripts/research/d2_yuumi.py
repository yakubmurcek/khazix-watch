"""Deep-dive isolation: enemy Yuumi (never leaves her carry, so the carry is never alone) vs every jungler.

    python3 d2_yuumi.py <h2 cache dir> <shared pages dir> <deep2 cache dir>
"""
import math
import os
import runpy
import statistics as st
import contextlib
import io

with contextlib.redirect_stdout(io.StringIO()):
    g = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "d2_peel.py"))
EN, NAME, ASS, OTH, load, H2 = g["EN"], g["NAME"], g["ASSASSINS"], g["AD_BRUISER_TANK"], g["load"], g["H2"]
for sid in (350, 40, 37, 16):   # Yuumi, Janna, Sona, Soraka (enchanters that stay vs roam)
    rows = sorted(((EN[j][sid][0], NAME[j], EN[j][sid][1]) for j in EN if sid in EN[j] and EN[j][sid][1] >= 300))
    k = next(r for r in rows if r[1] == "Kha'Zix")
    oth = [r[0] for r in rows if r[1] != "Kha'Zix"]
    a = [EN[j][sid][0] for j in EN if j in ASS and sid in EN[j]]
    o = [EN[j][sid][0] for j in EN if j in OTH and sid in EN[j]]
    print(f"enemy {NAME[sid]} 16.21-23: Kha {k[0]:+.2f} +- {50 / math.sqrt(k[2]):.2f} ({k[2]} games); rank {rows.index(k) + 1} of {len(rows)}; "
          f"others mean {st.mean(oth):+.2f} sd {st.stdev(oth):.2f}; z {(k[0] - st.mean(oth)) / st.stdev(oth):+.2f}; "
          f"assassins {st.mean(a):+.2f}, fighters/tanks {st.mean(o):+.2f}")
    print("   worst 6: " + ", ".join(f"{n} {v:+.2f} ({gm})" for v, n, gm in rows[:6]))
# Kha vs enemy Yuumi every patch 16.13-16.23
per = []
for n in range(13, 24):
    b = load(os.path.join(H2, f"build_16_{n}.json"))
    r = next((r for r in b["enemy"]["support"] if r[0] == 350), None)
    if r:
        per.append((n, r[3], r[5]))
print("Kha vs enemy Yuumi per patch (d2, games): " + ", ".join(f"16.{n} {v:+.1f} ({gm})" for n, v, gm in per))
tg = sum(gm for _, _, gm in per)
print(f"  pooled 11 patches {sum(v * gm for _, v, gm in per) / tg:+.2f} +- {50 / math.sqrt(tg):.2f} ({tg} games); negative in "
      f"{sum(v < 0 for _, v, _ in per)}/{len(per)}")

# Kha minus the jungler population for every enemy support / bottom cell, population sd, BH q 0.10
enemy = g["enemy"]
out = []
for lane in ("support", "bottom"):
    ED = {j: enemy(j, lane) for j in EN}
    for s, (v, gm) in ED[KHA := g["KHA"]].items():
        oth = [ED[j][s] for j in ED if j != KHA and s in ED[j] and ED[j][s][1] >= 300]
        if gm < 1500 or len(oth) < 10:
            continue
        cm = st.mean(o for o, _ in oth)
        tv = max(st.pvariance([o for o, _ in oth]) - st.mean(2500 / n_ for _, n_ in oth), 0)
        z = (v - cm) / math.sqrt(2500 / gm + tv)
        out.append((math.erfc(abs(z) / math.sqrt(2)), lane, NAME[s], v, cm, z))
out.sort()
m = len(out)
k = max([i + 1 for i, o in enumerate(out) if o[0] <= 0.10 * (i + 1) / m] or [0])
print(f"\nKha minus population, enemy support + bottom cells (population sd): {k} of {m} survive BH q 0.10; smallest p:")
for p, lane, nm, v, cm, z in out[:5]:
    print(f"  {nm:10s} {lane:7s} Kha {v:+.2f} vs others {cm:+.2f}, z {z:+.2f}, p {p:.4f}")
