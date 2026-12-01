"""Replication of the engage-support finding on Kha'Zix's own earlier games (16.13-16.20), per support.

    python3 d2_engage_rep.py <h2 cache dir> <shared pages dir> <deep2 cache dir>
"""
import contextlib
import io
import os
import runpy
import statistics as st

with contextlib.redirect_stdout(io.StringIO()):
    g = runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "d2_peel.py"))
EN, AL, NAME, pool, load, H2, index = g["EN"], g["AL"], g["NAME"], g["pool"], g["load"], g["H2"], g["index"]
ENGAGE, PEEL, KHA = g["ENGAGE"], g["PEEL"], g["KHA"]
early_en = pool(load(os.path.join(H2, f"build_16_{n}.json"))["enemy"]["support"] for n in range(13, 21))
early_al = pool(load(os.path.join(H2, f"team_16_{n}.json"))["team"]["support"] for n in range(13, 21))
for side, D, E in (("enemy", EN, early_en), ("ally", AL, early_al)):
    for nm, grp in (("engage", ENGAGE), ("peel", PEEL)):
        others = [index(D[j], grp)[0] for j in D if j != KHA]
        e = index(E, grp)
        print(f"{side} {nm}: Kha 16.13-20 {e[0]:+.2f} +- {e[1]:.2f} ({e[2]} games) vs other junglers 16.21-23 mean "
              f"{st.mean(others):+.2f} sd {st.stdev(others):.2f}; Kha 16.21-23 {index(D[KHA], grp)[0]:+.2f}")
    print(f"  per engage support ({side}, Kha 16.13-20 / 16.21-23 / others 16.21-23): " + "; ".join(
        f"{NAME[s]} {E[s][0]:+.2f} / {D[KHA][s][0]:+.2f} / {st.mean(D[j][s][0] for j in D if j != KHA and s in D[j]):+.2f}"
        for s in sorted(ENGAGE)))
