#!/usr/bin/env python3
"""Deep-dive 3 charts (plain SVG, stdlib): Q-damage ratio histogram (P6), win rate by gold lead at 15 min (P4),
danger map (kill % of HP per target per minute).

Usage: python3 scripts/research/d3_charts.py DEEP3_DIR
"""
import collections as C
import json
import sys
from pathlib import Path

BG, FG, MUTED, GRID = "#111", "#ddd", "#888", "#333"


def svg(w, h, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="11">'
            f'<rect width="{w}" height="{h}" fill="{BG}"/>' + "".join(body) + "</svg>")


def q_hist(d3):
    ks = [json.loads(x) for x in open(d3 / "kz_kills.jsonl") if x.strip()]
    rs = [k["ratio"] for k in ks if k.get("ratio") and not k["boughtSinceFrame"]]
    bw, top = 0.04, 5.0
    h = C.Counter(int(r / bw) for r in rs if r < top)
    W, H, pl, pr, pt, pb = 760, 320, 40, 20, 40, 40
    mx = max(h.values())
    x = lambda v: pl + v / top * (W - pl - pr)
    y = lambda n: H - pb - n / mx * (H - pt - pb)
    b = [f'<text x="{pl}" y="18" fill="{FG}" font-size="13">Kha\'Zix Q damage in real kills ÷ the formula\'s plain Q '
         f'(n={len(rs)} kills, EUW 13.6-14.24)</text>']
    for i, n in sorted(h.items()):
        b.append(f'<rect x="{x(i * bw):.1f}" y="{y(n):.1f}" width="{x(bw) - x(0) - 0.5:.1f}" height="{H - pb - y(n):.1f}" fill="#c8f"/>')
    for v, lab in ((1.0, "1 plain Q"), (2.1, "1 isolated Q"), (3.1, "iso + plain"), (4.2, "2 isolated")):
        b.append(f'<line x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{pt}" y2="{H - pb}" stroke="#f8c" stroke-dasharray="3 3"/>')
        b.append(f'<text x="{x(v) + 3:.1f}" y="{pt + 10}" fill="#f8c">{lab}</text>')
    for v in range(0, 6):
        b.append(f'<text x="{x(v):.1f}" y="{H - pb + 16}" fill="{MUTED}" text-anchor="middle">{v}x</text>')
    (d3 / "q_ratio.svg").write_text(svg(W, H, b))


def wr_gold(d3):
    ex = json.loads((d3 / "analysis.json").read_text())["p4"]["wrByGoldDiff"]
    W, H, pl, pr, pt, pb = 520, 300, 50, 20, 40, 40
    keys = ["-2k", "-1k", "+0k", "+1k", "+2k"]
    x = lambda i: pl + (i + 0.5) * (W - pl - pr) / len(keys)
    y = lambda v: pt + (100 - v) * (H - pt - pb) / 100
    b = [f'<text x="{pl}" y="18" fill="{FG}" font-size="13">Win rate by gold lead over the enemy jungler at 15 min</text>',
         f'<line x1="{pl}" x2="{W - pr}" y1="{y(50):.1f}" y2="{y(50):.1f}" stroke="{GRID}"/>']
    for key, col, lab, dx in (("15", "#f8c", "Kha'Zix", -9), ("others_15", "#888", "other junglers", 9)):
        for i, k in enumerate(keys):
            wr, n = ex[key][k]
            b.append(f'<rect x="{x(i) + dx - 8:.1f}" y="{y(wr):.1f}" width="16" height="{H - pb - y(wr):.1f}" fill="{col}"/>')
            if key == "15":
                b.append(f'<text x="{x(i) + dx:.1f}" y="{y(wr) - 4:.1f}" fill="{FG}" text-anchor="middle">{wr:.0f}</text>')
                b.append(f'<text x="{x(i):.1f}" y="{H - pb + 28}" fill="{MUTED}" text-anchor="middle">n={n}</text>')
        b.append(f'<text x="{W - pr - (110 if dx < 0 else 10)}" y="{pt - 8}" fill="{col}" text-anchor="end">{lab}</text>')
    labels = ["-2k or worse", "-1k", "even", "+1k", "+2k or more"]
    for i, k in enumerate(labels):
        b.append(f'<text x="{x(i):.1f}" y="{H - pb + 14}" fill="{FG}" text-anchor="middle">{k}</text>')
    (d3 / "wr_gold15.svg").write_text(svg(W, H, b))


def danger(d3):
    dg = json.loads((d3 / "danger.json").read_text())
    rows = sorted(dg["targets"], key=lambda r: -r["cells"]["20"]["central"])
    W, pl, pt = 900, 110, 66
    mins = list(range(8, 41))
    H = pt + len(rows) * 14 + 30
    b = [f'<text x="10" y="18" fill="{FG}" font-size="13">One isolated full combo, % of target HP by minute '
         f'(26.23, Umbral &gt; Voltaic &gt; Edge of Night; same level)</text>',
         f'<text x="10" y="34" fill="{MUTED}">pink = dead (100%+), dark red = 90-99%, grey = survives. Model, not game data; no GA/Zhonya/armor on targets.</text>',
         f'<text x="10" y="48" fill="{MUTED}">14-16 min dip = his level 11 (R point, no combo damage) before item 2; its timing is set by the level schedule</text>']
    cw = (W - pl - 10) / len(mins)
    for j, m in enumerate(mins):
        if m % 2 == 0:
            b.append(f'<text x="{pl + j * cw + cw / 2:.1f}" y="{pt - 4}" fill="{MUTED}" text-anchor="middle" font-size="9">{m}</text>')
    for i, r in enumerate(rows):
        yy = pt + i * 14
        b.append(f'<text x="{pl - 4}" y="{yy + 10}" fill="{FG}" text-anchor="end" font-size="10">{r["name"]} ({r["role"]})</text>')
        for j, v in enumerate(r["window"]):
            col = "#f8c" if v >= 100 else ("#644" if v >= 90 else "#333")
            b.append(f'<rect x="{pl + j * cw:.1f}" y="{yy}" width="{cw - 1:.1f}" height="12" fill="{col}"/>')
    (d3 / "danger.svg").write_text(svg(W, H, b))


if __name__ == "__main__":
    d = Path(sys.argv[1])
    q_hist(d)
    wr_gold(d)
    danger(d)
