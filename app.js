const track = (e, p) => window.track?.(e, p);
const EARLY_GAMES = 20000; // ~2 days: below this a new patch only gets an early read (same as scripts/common.py)
const INSIGHTS_VERSION = 4; // the data/khazix.json "insights" shape this page draws (scripts/insights.py VERSION)
const METRICS = {
  wr: { title: "Win rate", f: v => `${v.toFixed(1)}%`, axis: v => `${v}%` },
  rank: { title: "Jungle rank", f: v => `#${v}`, axis: v => `#${v}`, invert: true },
  pr: { title: "Pick rate", f: v => `${v.toFixed(1)}%`, axis: v => `${v}%` },
  br: { title: "Ban rate", f: v => `${v.toFixed(1)}%`, axis: v => `${v}%` },
};
const COLORS = {
  buff: "#3ddc97",
  nerf: "#ff5d6c",
  mixed: "#f0b35a",
  change: "#8fa3c7",
  new: "#8fa3c7",
  cosmetic: "#6f6888",
};
const TIER = { s: "#ffb547", a: "#5cc8ff", b: "#aeb6c8", c: "#e0895a", d: "#ff5d6c" };
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const $ = id => document.getElementById(id);
const esc = s =>
  String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
// Lolalytics uses game versions (16.22); players say 26.22.
const label = p => {
  const [a, b] = p.split(".");
  return +a >= 15 && +a < 25 ? `${+a + 10}.${b}` : p;
};
const fmtDate = d =>
  d ? new Date(`${d}T12:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "";
const tierColor = t => TIER[(t || "b")[0].toLowerCase()] || TIER.b;
const tierWord = t =>
  /^S[+]?$/.test(t)
    ? "Top tier"
    : /^S/.test(t)
      ? "Very strong"
      : /^A/.test(t)
        ? "Strong"
        : /^B/.test(t)
          ? "Okay"
          : /^C/.test(t)
            ? "Weak"
            : "Gutted";
const chip = t => `<span class="chip" style="--tc:${tierColor(t)}">${esc(t)}</span>`;
const sym = { buff: "▲", nerf: "▼", mixed: "⇅", change: "◆", new: "★", cosmetic: "✧" };
// Scraped values end up in class names and links: only known change types and https links get through.
const safeType = t => (Object.hasOwn(sym, t) ? t : "change");
const safeUrl = u => (/^https:\/\//i.test(u ?? "") ? u : "#");

// focusable: false where the icon sits inside a button or a tooltip (no focus stop nested in another control).
function abIcon(a, small, focusable = !small) {
  const raw = String((a.ids || ["GEN"])[0]).toLowerCase(),
    id = /^(p|q|w|e|r)$/.test(raw) ? raw : "gen",
    evo = /evolved/i.test(a.name);
  const src = id === "gen" ? "assets/khazix.png" : `assets/abilities/${id}${evo && id !== "p" ? "_evo" : ""}.png`;
  const key = id === "gen" ? "" : id.toUpperCase();
  return `<span class="ab${small ? " sm" : ""}"${focusable ? ' tabindex="0"' : ""} data-ab="${id}" data-name="${esc(a.name)}"><img src="${src}" alt="${esc(a.name)}" loading="lazy">${key ? `<span class="key">${key}</span>` : ""}${evo && !small ? `<span class="evo">EVO</span>` : ""}</span>`;
}

// "Base damage increased to 22 to 141 (based on level) from 17 to 136." -> stat · 17–136 → 22–141
const RX = /^(.*?) (?:increased|reduced|decreased|lowered|raised|changed|adjusted) to (.+?) from (.+?)\.?\)?$/i;
const clean = v =>
  v
    .replace(/\s*\(based on level\)/gi, "")
    .replace(/(\d[\d.%]*) to (\d)/g, "$1–$2")
    .replace(/ seconds?/g, "s")
    .replace(/ units?/g, "")
    .trim();
const shortStat = s => s.replace(/suration/, "duration"); // fixes a typo in the source notes; stat names stay in Riot's words
// Values keep Riot's "bonus AD"; it is left out only where the stat name already says "bonus AD ratio".
const unitless = (stat, v) => (/bonus (AD|attack damage) ratio/i.test(stat) ? v.replace(/ bonus AD\b/gi, "") : v);
function line(l) {
  const m = l.match(RX);
  if (!m) return `<span class="txt">${esc(l)}</span>`;
  const stat = shortStat(m[1]);
  return fromTo(stat, unitless(stat, clean(m[3])), unitless(stat, clean(m[2])));
}
// "Melee: 9% / Ranged: 7%" -> "Melee 9% → 8%" and "Ranged 7% → 6%" on their own lines; a trailing
// "of target's current health" moves up into the stat name instead of wrapping under the numbers.
const SPLIT = /^Melee:?\s*(\S+)\s*\/\s*Ranged:?\s*(\S+)\s*(.*)$/i;
function fromTo(stat, from, to) {
  const a = from.match(SPLIT),
    b = to.match(SPLIT);
  if (!a || !b)
    return `<span class="st">${esc(stat)}</span><span class="val">${esc(from)} → <span class="to">${esc(to)}</span></span>`;
  const unit = (b[3] || a[3]).replace(/^of /i, "");
  return `<span class="st">${esc(stat)}${unit ? ` · ${esc(unit)}` : ""}</span><span class="split">
    <span class="k">Melee</span><span class="val">${esc(a[1])} → <span class="to">${esc(b[1])}</span></span>
    <span class="k">Ranged</span><span class="val">${esc(a[2])} → <span class="to">${esc(b[2])}</span></span></span>`;
}

const sign = (v, d = 2) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(d)}`;
const DD = "https://ddragon.leagueoflegends.com/cdn/";
const KIND = { champion: "Kha'Zix himself", item: "Item", rune: "Rune", jungle: "Every jungler" };
// Icon URL for a change that hit him; ids and versions come from scraped data, so callers escape it.
function hitUrl(h) {
  const v = D.ddragon.version;
  return h.kind === "item"
    ? `${DD}${v}/img/item/${h.id}.png`
    : h.kind === "rune"
      ? `${DD}img/${D.ddragon.runeIcons[h.id]}`
      : h.kind === "jungle"
        ? `${DD}${v}/img/spell/SummonerSmite.png`
        : "assets/khazix.png";
}
function hitIcon(h) {
  const src = esc(hitUrl(h));
  return `<span class="hi" tabindex="0" data-id="${h.kind === "item" ? esc(h.id) : ""}" data-it="${esc(KIND[h.kind] || "")}" data-name="${esc(h.name)}" style="--rc:${COLORS[h.type] || COLORS.change}"><img src="${src}" alt="${esc(h.name)}" loading="lazy"></span>`;
}
const hitSrc = h => esc(hitUrl(h));
// Patch-note lines come as "Stat: old → new" (riftpatchnotes patch pages) or "Stat increased to new from old".
function detail(d) {
  const m = d.match(/^([^:]{2,48}):\s*(.+?)\s*→\s*(.+)$/);
  if (m) return fromTo(m[1], m[2], m[3]);
  const r = line(d);
  return r.includes('class="txt"') ? `<span class="txt">${esc(d.length > 140 ? `${d.slice(0, 137)}…` : d)}</span>` : r;
}
// Build shares come from the patch before the change (what he built when it landed).
const buildLabel = patch => {
  const i = D.patches.findIndex(p => p.patch === patch);
  return label((i > 0 ? D.patches[i - 1] : D.patches.at(-1)).patch);
};
function hitRows(h, patch) {
  // His own changes use the champion-page blocks: they carry the Q/W/E/R keys for the icons.
  if (h.kind === "champion") {
    const c = D.byPatch[patch];
    if (c)
      return c.abilities
        .flatMap(a =>
          a.lines.map(
            l =>
              `<div class="hit"><span style="--rc:${COLORS[h.type]}">${abIcon(a)}</span><div class="hb"><div class="hd2">${line(l)}</div></div></div>`,
          ),
        )
        .join("");
  }
  // agreed false (preview only): the reads of Riot's image gave different numbers, so none are shown as fact.
  const lines =
    h.agreed === false ? [] : h.changes.flatMap(c => c.details.filter(d => d && !/^bug fix/i.test(d))).slice(0, 2);
  return `<div class="hit" style="--rc:${COLORS[h.type] || COLORS.change}">${hitIcon(h)}<div class="hb">
    <div class="hn"><b>${esc(h.name)}</b><span class="tag ${h.type}">${sym[h.type] || "◆"} ${h.type}</span></div>
    <div class="share">${h.kind === "jungle" ? "Hits every jungler" : `<span class="sb"><i data-w="${h.share}"></i></span><span>built in <b>${Math.round(h.share)}%</b> of his ${esc(buildLabel(patch))} games</span>`}</div>
    ${h.agreed === false ? `<div class="hd2 unc">Numbers not confirmed yet</div>` : lines.map(l => `<div class="hd2">${detail(l)}</div>`).join("")}${withItem(h, patch)}</div></div>`;
}
// "Should I still build it?": his win rate in games where he built the item, the patch before vs this one.
// His win rate with the item next to his overall win rate: finished items always look higher (longer games).
function withItem(h, patch) {
  if (h.kind !== "item") return "";
  const P = D.patches,
    i = P.findIndex(p => p.patch === patch);
  const bp = i > 0 ? P[i - 1] : i < 0 ? P.at(-1) : null,
    np = i >= 0 ? P[i] : null;
  const before = bp?.build?.itemWr?.[h.id],
    now = np?.build?.itemWr?.[h.id];
  if (!before && !now) return "";
  const part = (v, p, what) => `${what} <b>${v[0].toFixed(1)}%</b> with it (all his games ${p.wr.toFixed(1)}%)`;
  const txt = [
    before && part(before, bp, `Patch ${label(bp.patch)}:`),
    now &&
      part(now, np, `${label(np.patch)} so far:`) + (now[1] < EARLY_GAMES ? `, ${now[1].toLocaleString()} games` : ""),
  ]
    .filter(Boolean)
    .join("<br>");
  return `<div class="hd2 wi">${txt}</div>`;
}
const VWORD = { stronger: "He got stronger", weaker: "He got weaker", same: "Within normal patch-to-patch movement" };
const vword = m => VWORD[m.verdict] || (m.games < EARLY_GAMES ? "Early read" : "Not clear yet");
const pts = v => `${sign(v, 1)} pts`;
// f = forecast of the live patch (fetch.py): where the same number should end, with its 80% range on the bar.
function verdictBlock(m, f) {
  if (!m) return "";
  const live = m.verdict === "unclear",
    band = m.band;
  const R = Math.max(
    1,
    Math.abs(m.delta) * 1.3,
    band * 1.5,
    ...(f ? [Math.abs(f.deltaLo) * 1.15, Math.abs(f.deltaHi) * 1.15] : []),
  );
  const pos = v => 50 + Math.max(-1, Math.min(1, v / R)) * 50;
  // Small tiles, one number each, so the eye finds the number instead of reading a sentence.
  const tile = (k, v, x = "") => `<span class="vtl"><small>${k}</small><b>${v}</b>${x}</span>`;
  const ctx = [
    tile("Change vs avg champ", pts(m.delta), `<span class="pm">± ${band.toFixed(1)}</span>`),
    tile("Pick rate", `${m.prBefore.toFixed(1)}<i>→</i>${m.prAfter.toFixed(1)}%`),
    live ? tile("Games so far", kfmt(m.games)) : tile("Jungle rank", `#${m.rankBefore}<i>→</i>#${m.rankAfter}`),
  ];
  if (f)
    ctx.splice(
      1,
      0,
      `<span class="vtl fcst"><small>Likely final</small><b>${pts(f.delta)}</b><span class="pm">80%: ${sign(f.deltaLo, 1)} to ${sign(f.deltaHi, 1)}</span></span>`,
    );
  return `<div class="vd ${m.verdict}"><div class="vt"><span class="vw">${vword(m)}</span></div>
    <div class="vs">${ctx.join("")}</div>
    <div class="nb"><span class="band" style="left:${pos(-band)}%;width:${pos(band) - pos(-band)}%"></span><span class="zero"></span>${f ? `<span class="fr" data-l="${pos(f.deltaLo)}" data-w="${pos(f.deltaHi) - pos(f.deltaLo)}" style="left:50%;width:0"></span>` : ""}<span class="mk" data-l="${pos(m.delta)}" style="left:50%"></span></div>
    <div class="nl"><span>weaker</span><span>grey = could be luck</span><span>stronger</span></div>${fnote(f)}</div>`;
}
// The forecast range is where the measured number should end (no drift in it); f.band is what a finished patch's
// number must then pass to count as real. One line says which side of it the range falls on.
function fnote(f) {
  if (!f || typeof f.band !== "number") return "";
  const b = f.band,
    inside = Math.abs(f.deltaLo) < b && Math.abs(f.deltaHi) < b,
    beyond = f.deltaLo >= b || f.deltaHi <= -b;
  const end = inside
    ? "so it will likely end within normal patch-to-patch movement"
    : beyond
      ? "so it will likely end as a real change"
      : "so it can still end either way";
  return `<div class="fnote">Likely final is where the number should end. To count as real once the patch is over it must pass ±&nbsp;${b.toFixed(1)}; the 80% range is ${inside ? "inside" : beyond ? "beyond" : "across"} that, ${end}.</div>`;
}
const nextLabel = l => {
  const [a, b] = l.split(".");
  return `${a}.${+b + 1}`;
};
const addDays = (d, n) => {
  const t = new Date(`${d}T12:00:00`);
  t.setDate(t.getDate() + n);
  return t.toISOString().slice(0, 10);
};

// Preview rows both reads of the image agree on, numbers included: only these feed a verdict or an alert.
const confirmed = hits => (hits || []).filter(h => h.agreed !== false);
// Only the rows that hit him matter: say whether GameRiv's text copy has the same numbers in its part about each.
function crossLine(pv) {
  const hs = confirmed(pv.hits).filter(h => h.crossOk !== null && h.crossOk !== undefined);
  if (!pv.crossCheck || !hs.length) return "";
  const a = `<a href="${esc(safeUrl(pv.crossCheck.article))}" target="_blank" rel="noopener">GameRiv's text copy</a>`;
  const bad = hs.filter(h => !h.crossOk);
  return bad.length
    ? ` ${a} has other numbers under ${bad.map(h => esc(h.name)).join(", ")}: check the image.`
    : ` ${a} has the same numbers under ${hs.map(h => esc(h.name)).join(", ")}.`;
}
// ---------- The math: five deeper reads of the live patch (scripts/insights.py) ----------
const sg = (x, n = 1) => (x > 0 ? "+" : x < 0 ? "−" : "") + Math.abs(x).toFixed(n);
const pc = (x, n = 1) => `${x.toFixed(n)}%`;
const kfmt = n => (n >= 1000 ? `${Math.round(n / 1000)}k` : String(n));
const pos = (v, lo, hi) => Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
const itemImg = id => `${DD}${encodeURIComponent(D.ddragon.version)}/img/item/${encodeURIComponent(id)}.png`;
const champImg = img => (img ? `${DD}${D.ddragon.version}/img/champion/${esc(img)}.png` : "assets/khazix.png");
const CREST = {
  Iron: "iron",
  Bronze: "bronze",
  Silver: "silver",
  Gold: "gold",
  Platinum: "platinum",
  Emerald: "emerald",
  Diamond: "diamond",
  "Master+": "master",
};
const crest = r => `assets/ranks/${CREST[r] || "master"}.svg`;
const how = items =>
  `<details class="mhow"><summary>The math</summary><ul>${items.map(i => `<li>${i}</li>`).join("")}</ul></details>`;
// Portrait with a badge; hover or tap shows the page's own tip (data-tip line + item stats when data-id is set).
const face = (o, c, badge, j, extra = "", tip = "") =>
  `<div class="fc ${extra}" tabindex="0" style="--c:${c};--rc:${c};--d:${0.15 + j * 0.07}s" data-name="${esc(o.name)}" data-it="${esc(o.kind || "")}" data-id="${esc(o.id || "")}" data-tip="${esc(tip.replace(`${o.name}: `, ""))}"><span class="pf"><img src="${esc(o.src)}" alt="" loading="lazy"></span>${badge ? `<span class="bd">${badge}</span>` : ""}${o.sit ? `<span class="sit">!</span>` : ""}<div class="nm">${esc(o.name)}</div></div>`;
const DEEP = {
  nerf(n) {
    const early = D.insights.early,
      risk = n.banRule || n.gap > 0 ? 2 : n.odds >= 25 ? 2 : n.odds >= 8 ? 1 : 0;
    const ac = early ? "var(--ink-2)" : ["var(--buff)", "#f0b35a", "var(--nerf)"][risk];
    // three equal zones: low 0-8 %, medium 8-25 %, high 25-60 %+
    const frac = o => (o <= 8 ? o / 8 / 3 : o <= 25 ? 1 / 3 + (o - 8) / 17 / 3 : 2 / 3 + Math.min(o - 25, 35) / 35 / 3);
    const ang = frac(n.odds) * 180 - 90;
    const P = (a, r) => [110 - r * Math.cos(Math.PI * a), 110 - r * Math.sin(Math.PI * a)];
    const arc = (a0, a1, c, w = 12, r = 88) => {
      const [x0, y0] = P(a0, r),
        [x1, y1] = P(a1, r);
      return `<path d="M${x0.toFixed(1)} ${y0.toFixed(1)} A${r} ${r} 0 0 1 ${x1.toFixed(1)} ${y1.toFixed(1)}" stroke="${c}" stroke-width="${w}" fill="none"/>`;
    };
    const zone = [
      [0, 1 / 3, "var(--buff)"],
      [1 / 3, 2 / 3, "#f0b35a"],
      [2 / 3, 1, "var(--nerf)"],
    ];
    const gap = 0.012;
    const gauge = `<svg class="gauge" viewBox="0 0 220 122">${zone
      .map(([a, b, c], i) => arc(a + (i ? gap : 0), b - (i < 2 ? gap : 0), c, 12))
      .join("")
      .replace(/stroke="/g, 'opacity=".22" stroke="')}
      ${zone.map(([a, b, c], i) => (i === risk ? arc(a + (i ? gap : 0), b - (i < 2 ? gap : 0), c, 12) : "")).join("")}
      ${[1 / 3, 2 / 3]
        .map(a => {
          const [x0, y0] = P(a, 70),
            [x1, y1] = P(a, 76);
          return `<line x1="${x0}" y1="${y0}" x2="${x1}" y2="${y1}" stroke="var(--ink-3)" stroke-width="2"/>`;
        })
        .join("")}
      <g class="ndl" style="--r:${ang}deg"><path d="M106 110 L110 30 L114 110 Z" fill="var(--ink)"/><circle cx="110" cy="110" r="10" fill="var(--ink)"/><circle cx="110" cy="110" r="4" fill="#12101b"/></g></svg>`;
    const rows = n.groups
      .map(g => {
        const left = pos(g.wr, g.line - 8, g.line);
        const ranks = { low: ["iron", "gold"], high: ["platinum", "diamond"], elite: ["diamond", "master"] }[g.group];
        return `<div class="ln2"><div class="g">${ranks.map(r => `<img src="assets/ranks/${r}.svg" alt="">`).join("")}${{ low: "Iron–Gold", high: "Plat–D3", elite: "D2+" }[g.group]}</div>
        <div class="rd"><div class="fl"></div><img class="me" src="assets/khazix.png" alt="" data-l="${left}"></div>
        <div class="v" style="color:${g.gap > 0 ? "var(--nerf)" : "var(--ink)"}">${sg(g.gap)}</div></div>`;
      })
      .join("");
    const bf = n.buffAll;
    const pills = `<div class="pills"><span class="pl ${bf ? "yes" : "no"}"><b>BUFF</b> ${bf ? "possible" : n.buff.find(b => !b.under)?.what === "picked or banned" ? "blocked: too popular in D2+" : "blocked: wins too much"}</span>
      ${(() => {
        const pv = D.preview?.status === "found" && D.preview.patch !== D.patches.at(-1).patch ? D.preview : null;
        const own = pv && confirmed(pv.hits).find(h => h.kind === "champion" || h.name === "Kha'Zix");
        return own
          ? `<span class="pl" style="border-color:var(--nerf)"><b style="color:var(--nerf)">${esc(own.type.toUpperCase())}</b> already in Riot's ${esc(pv.label)} preview</span>`
          : "";
      })()}</div>`;
    return {
      ac,
      hero: `${early ? `<div class="n" style="font-size:40px">EARLY</div><div class="s">Wait for 20k games</div>` : `${gauge}<div class="n">${n.odds}<small>%</small></div><div class="w">${["Low", "Medium", "High"][risk]} nerf risk</div><div class="s">historical rate, 95%: ${n.oddsRange[0]}–${n.oddsRange[1]}%</div>`}`,
      viz: `<div class="mv"><span class="cap">Points away from Riot's nerf line</span>${rows}${pills}</div>`,
      how: how([
        `Riot's <a href="${esc(safeUrl(n.source))}" target="_blank" rel="noopener">published balance rules (2020)</a>: a nerf line per rank group that drops as the ban rate rises. Our win rates are vs the average champion in those games, from Lolalytics. Riot says its own data differs, so this is a rough read.`,
        `The ${n.odds}% is a historical rate: of ${n.oddsOf[1]} past champion-patches this far from the line (16.13–16.21), ${n.oddsOf[0]} got a nerf within two patches, ${n.oddsNerfed} different champions (95% range ${n.oddsRange[0]}–${n.oddsRange[1]}%). All champions: ${Math.round(n.base)}%.`,
        `Buff targets: win rate in Iron–D3 (${n.buff[0].value == null ? "?" : pc(n.buff[0].value)}, target ${n.buff[0].line}%) and picked or banned in D2+ (${n.buff[1].value == null ? "?" : pc(n.buff[1].value)}, target ${n.buff[1].line}%). Missing both is the buff signal (${n.buffOf[0]} of ${n.buffOf[1]} got buffed). Pro play isn't read.`,
      ]),
    };
  },
  sites(x) {
    const em = x.rows[0],
      rows = [...x.rows].sort((a, b) => a.wr - b.wr);
    const rk = D.insights.ranks?.rows; // the rank card's averages show why Emerald+ sits above 50%
    const lo = Math.floor(Math.min(em.fair, ...rows.map(r => r.wr)) - 0.6),
      hi = Math.ceil(Math.max(...rows.map(r => r.wr)) + 0.6);
    // The site word is its own span: fitStrips drops it when a label has no room on a narrow phone.
    const short = r =>
      r.site === "Lolalytics"
        ? `<span class="st">Lolalytics </span>${esc(r.filter.split(",")[0].replace("All ranks", "all"))}`
        : esc(r.site);
    const lanes = rows
      .map(
        (r, j) =>
          `<div class="lane"><i class="pt3" style="left:${pos(r.wr, lo, hi)}%"></i><a class="ch ${pos(r.wr, lo, hi) > 55 ? "lf" : "rt"}" href="${esc(safeUrl(r.url))}" target="_blank" rel="noopener" style="left:${pos(r.wr, lo, hi)}%;--d:${j * 0.08}s" title="${esc(r.site)}: ${esc(r.filter)}${r.live ? "" : " · read by hand"}" aria-label="${esc(r.site)} ${esc(r.filter)}: ${pc(r.wr)}">${short(r)}<b>${pc(r.wr)}</b></a></div>`,
      )
      .join("");
    return {
      ac: "#b18cff",
      hero: `<div class="n">${pc(em.fair)}</div><div class="w">Adjusted win rate</div><div class="s">vs the average Emerald+ champ</div>`,
      viz: `<div class="mv"><span class="cap">${new Set(rows.map(r => r.site)).size} sites, ${new Set(rows.map(r => r.wr)).size} numbers</span><div class="strip">${lanes}<div class="real" style="left:${pos(em.fair, lo, hi)}%"><span>ADJUSTED</span></div><div class="ax"><span>${lo}%</span><span>${hi}%</span></div></div></div>`,
      how: how([
        `Sites count different games: ranks, queues, days. Lolalytics Emerald+ shows ${pc(em.wr)}, but there the average champion wins ${pc(em.avg)}: a game counts once for each Emerald+ player in it, and those players beat the lower ranks they get matched with${rk?.length > 1 ? ` (the average champion goes from ${pc(rk[0].avg)} in ${esc(rk[0].rank)} to ${pc(rk.at(-1).avg)} in ${esc(rk.at(-1).rank)})` : ""}. Set against that average, he's at ${pc(em.fair)}. This is the Emerald+ number; in lower ranks he does worse (see the rank card).`,
        `op.gg, League of Graphs and lolstats.gg don't print their average champion's win rate, so only their own number is shown. Hand readings are from ${fmtDate(rows.find(r => !r.live)?.read) || "this patch"}.`,
      ]),
    };
  },
  ranks(x) {
    const rk = x.rows,
      lim = Math.max(2, ...rk.map(r => Math.abs(r.vs)));
    const cls = r => (r.vs < -2 * r.se ? -1 : r.vs > 2 * r.se ? 1 : 0),
      c = rk.map(cls);
    const cut = c.findIndex(v => v !== -1),
      clean = cut > 0 && c.slice(cut).every(v => v === 0);
    const word = c.every(v => v === -1)
      ? "Weak in every rank"
      : c.every(v => v === 0)
        ? "Even in every rank"
        : clean
          ? `Weak below ${rk[cut].rank}`
          : c.some(v => v === 1) && !c.some(v => v === -1)
            ? "Strong in some ranks"
            : "Mixed by rank";
    const sub = clean ? `Even from ${rk[cut].rank} up` : "";
    const pick = rk.some(r => r.vs < 0)
      ? rk.reduce((a, b) => (a.vs < b.vs ? a : b))
      : rk.reduce((a, b) => (a.vs > b.vs ? a : b));
    const col = (r, j) => {
      const h = (Math.abs(r.vs) / lim) * 100,
        ev = cls(r) === 0 ? " even" : "";
      const bar = `<div class="bar${ev}" style="height:${Math.max(3, h * 0.6)}px;--d:${0.1 + j * 0.06}s"></div>`;
      return `<div class="cl" title="${esc(r.rank)}: ${pc(r.wr)} vs the average champ's ${pc(r.avg)} · ${kfmt(r.games)} games">
        <div class="up">${r.vs > 0 ? `<div class="vv">${sg(r.vs)}</div>${bar}` : ""}</div>
        <div class="dn">${r.vs <= 0 ? `${bar}<div class="vv">${sg(r.vs)}</div>` : ""}</div>
        <img src="${crest(r.rank)}" alt=""><div class="rn">${esc(r.rank)}</div></div>`;
    };
    return {
      ac: pick.vs < 0 ? "var(--nerf)" : "var(--buff)",
      hero: `<img class="pic" src="${crest(pick.rank)}" alt="" style="padding:12px;background:rgba(255,255,255,.04)"><div class="n">${sg(pick.vs)}</div><div class="w">${esc(word)}</div><div class="s">${esc(sub)}</div>`,
      viz: `<div class="mv"><div class="cols2" style="--n:${rk.length};--up:${rk.some(r => r.vs > 0) ? 90 : 0}px">${rk.map(col).join("")}</div></div>`,
      how: how([
        `Each bar: his win rate minus the average champion's in that rank (Lolalytics, jungle). Grey: within what chance alone could give.`,
        `Master+ is Master, Grandmaster and Challenger together.`,
      ]),
    };
  },
  counters(c) {
    // Only matchups (and bans) whose shrunk 95% interval leaves out 0 are listed (scripts/insights.py counters()).
    const h = c.hardest[0],
      b = c.bans,
      e = c.easiest[0];
    const tip = o =>
      `${o.name}: he won ${pc(o.raw)} in ${kfmt(o.games)} games (${sg(o.effect)} ± ${(1.96 * o.sd).toFixed(1)})`;
    const fs = (arr, col, off) =>
      arr
        .map((o, j) => face({ ...o, src: champImg(o.img), kind: "Matchup" }, col, sg(o.effect), j + off, "", tip(o)))
        .join("");
    const none = `<span class="s">none beyond chance</span>`;
    const ban = b.length
      ? `<span class="pl ban2" title="Met in ${pc(b[0].meet)} of games; banning gives back about ${b[0].banValue.toFixed(2)} pts of his win rate"><b>BEST JUNGLER BAN</b><img src="${champImg(b[0].img)}" alt="">${esc(b[0].name)} <span style="color:var(--buff)">about +${b[0].banValue.toFixed(2)} pts</span></span>`
      : `<span class="pl"><b>NO BAN</b> clearly pays off</span>`;
    return {
      ac: h ? "var(--nerf)" : e ? "var(--buff)" : "var(--ink)",
      hero: h
        ? `<img class="pic" src="${champImg(h.img)}" alt=""><div class="n">${sg(h.effect)}</div><div class="w">${esc(h.name)} beats him</div>`
        : e
          ? `<img class="pic" src="${champImg(e.img)}" alt=""><div class="n">${sg(e.effect)}</div><div class="w">Good into ${esc(e.name)}</div><div class="s">No matchup clearly hard</div>`
          : `<div class="w">No clear counter</div><div class="s">Every matchup is within chance this patch</div>`,
      viz: `<div class="grp"><div class="gr"><span class="cap bad">Hardest</span><div class="faces">${c.hardest.length ? fs(c.hardest, "var(--nerf)", 0) : none}</div></div>
        <div class="gr"><span class="cap good">Easiest</span><div class="faces">${c.easiest.length ? fs(c.easiest, "var(--buff)", 3) : none}</div></div>
        </div><div class="pills">${ban}</div>`,
      how: how([
        `Badge: how much worse or better he does into them than both champions' overall strength predicts (Lolalytics), pulled toward 0 when the sample is small (empirical Bayes). About ${Math.round((c.noise ** 2 / (c.noise ** 2 + c.spread ** 2)) * 100)}% of the spread in raw matchup numbers is chance.`,
        `Listed only when the pulled-in number is clear of 0 (95%), so there can be fewer than three, or none. Close ranks are close: the order between two hard matchups can be luck.`,
        b.length
          ? `Ban: how often you meet them × how much below his average he wins there, an estimate, and only where that deficit is clear of 0. ${
              b.length > 1
                ? `Next: ${b
                    .slice(1)
                    .map(o => `${esc(o.name)} (+${o.banValue.toFixed(2)})`)
                    .join(", ")}. `
                : ""
            }Bans are worth little: a fraction of a point per game.`
          : `No jungler costs him clearly more than chance would, so no ban is suggested.`,
        ...(c.flukes.length
          ? [
              `Raw numbers on too few games to trust: ${c.flukes.map(o => `${esc(o.name)} ${pc(o.raw)} (${o.games} games)`).join(", ")}.`,
            ]
          : []),
      ]),
    };
  },
  items(it) {
    const clear = it.items.filter(i => i.clear),
      up = clear.filter(i => i.vs > 0),
      dn = clear.filter(i => i.vs < 0).reverse();
    const top = up[0] || dn[0];
    const tip = i =>
      `${i.name}: ${pc(i.wr)} raw, finished ~min ${i.minute}, its timing predicts ${pc(i.expected)}${i.reactive ? " · situational buy (anti-heal, anti-shield or magic resist)" : ""}`;
    const fs = (arr, col, off) =>
      arr
        .map((i, j) =>
          face(
            { name: i.name, id: i.id, kind: "Item", src: itemImg(i.id), sit: i.reactive },
            col,
            sg(i.vs),
            j + off,
            "",
            tip(i),
          ),
        )
        .join("");
    return {
      ac: !top ? "var(--ink)" : top.vs < 0 ? "var(--nerf)" : "var(--buff)",
      hero: top
        ? `<img class="pic" src="${itemImg(top.id)}" alt=""><div class="n">${sg(top.vs)}</div><div class="w">${esc(top.name)}</div><div class="s">${top.vs > 0 ? "over" : "under"} its timing</div>`
        : `<div class="w">No item stands out</div><div class="s">every gap is within chance</div>`,
      viz: `<div class="mv"><div class="mnote">Late items look better: <b>${sg(it.slope, 2)}% per minute</b>. Taking that out:</div>
        <div class="grp two"><div class="gr"><span class="cap good">Better than they look</span><div class="faces">${up.length ? fs(up, "var(--buff)", 0) : `<span class="s">none</span>`}</div></div>
        <div class="gr"><span class="cap bad">Worse than they look</span><div class="faces">${dn.length ? fs(dn, "var(--nerf)", up.length) : `<span class="s">none</span>`}</div></div></div></div>`,
      how: how([
        `Each item vs a line of win rate by finish minute, drawn through his other ${it.items.length - 1} most-built finished items (weighted by games). Shown only when the gap is beyond chance and the line's own error, after a correction for testing ${it.items.length} items at once (Benjamini–Hochberg, at most ${Math.round((it.fdr ?? 0.05) * 100)}% of the items shown expected to be luck).`,
        `The minute trend is likely about being ahead and having more items, not the item itself. <span style="color:#f0b35a">!</span> = bought into specific enemies (healing, shields, magic damage), so it shows up in harder games.`,
      ]),
    };
  },
};
function renderDeep() {
  const ins = D.insights,
    grid = $("deepcard");
  const ok = t => ins?.v === INSIGHTS_VERSION && ins[t] && ins[t].patch === D.patches.at(-1).patch;
  grid.hidden = !Object.keys(DEEP).some(ok);
  for (const card of grid.querySelectorAll(".q")) {
    card.hidden = !ok(card.dataset.q);
    if (card.hidden) continue;
    try {
      renderDeepCard(card, ins);
    } catch (e) {
      card.hidden = true; // one bad insight hides its own card, not the ones after it
      console.error(`insight card ${card.dataset.q}`, e);
    }
  }
}
function renderDeepCard(card, ins) {
  const t = card.dataset.q;
  const v = DEEP[t](ins[t]),
    el = card.querySelector(".qb");
  el.style.setProperty("--ac", v.ac);
  el.innerHTML = `<div class="mm"><div class="mh">${v.hero}</div><div>${v.viz}</div></div>${v.how}`;
  const mh = el.querySelector(".mh"),
    tx = document.createElement("div");
  tx.className = "tx";
  [...mh.children]
    .filter(c => !c.matches(".pic, .gauge"))
    .forEach(c => {
      tx.appendChild(c);
    });
  mh.appendChild(tx);
  if (ins.early) card.querySelector(".sub").textContent += " · early read";
  fitStrips(el);
  document.fonts?.ready.then(() => fitStrips(el)); // the web font changes label widths once it loads
  const go = () => {
    el.querySelectorAll(".gauge").forEach(g => {
      g.classList.add("on");
    });
    el.querySelectorAll(".me").forEach(m => {
      m.style.left = `${m.dataset.l}%`;
    });
  };
  if (!("IntersectionObserver" in window)) {
    go();
    return;
  }
  const io = new IntersectionObserver(
    es => {
      if (es.some(e => e.isIntersecting)) {
        setTimeout(go, 250);
        io.disconnect();
      }
    },
    { threshold: 0.35 },
  );
  io.observe(card);
}

// A site label goes on the side of its dot that has room for it, measured on the real screen: a fixed
// 55% cut-off let a long label run past a 390 px phone's edge, so the whole page scrolled sideways
// (2026-12-10). Room runs to the card's edge less STRIP_EDGE (labels may use the card's padding). The
// template's side stays whenever it fits, so wide screens look as before. When neither side fits, the
// label gets smaller step by step: a Lolalytics label drops its site word (.tight), then the name and
// the number stack on two lines in a taller lane (.stack); only if that still can't fit does it slide in
// over its dot (--sh) rather than past the screen edge.
const STRIP_EDGE = 6;
function fitStrips(root) {
  for (const lane of root.querySelectorAll(".strip .lane")) {
    const a = lane.querySelector(".ch"),
      box = lane.closest(".q");
    if (!a || !box || !lane.offsetWidth) continue; // not laid out (hidden card): keep the template's side
    // Layout px throughout: offsets ignore the label's translate, and dividing by s undoes any scale on
    // an ancestor (an entrance animation) in the two rects.
    const L = lane.getBoundingClientRect(),
      B = box.getBoundingClientRect(),
      s = L.width / lane.offsetWidth,
      x = a.offsetLeft, // the dot
      roomR = (B.right - L.left) / s - STRIP_EDGE - x,
      roomL = x + (L.left - B.left) / s - STRIP_EDGE;
    a.dataset.side ||= a.classList.contains("lf") ? "lf" : "rt";
    const want = a.dataset.side === "rt",
      need = () => a.offsetWidth + 11, // 10 px gap to the dot, 1 px for offsets rounding to whole pixels
      fits = r => (r ? roomR : roomL) >= need();
    const none = () => !fits(want) && !fits(!want);
    a.classList.remove("tight", "stack");
    lane.classList.remove("tall");
    if (none() && a.querySelector(".st")) a.classList.add("tight");
    if (none()) {
      a.classList.add("stack");
      lane.classList.add("tall");
    }
    const right = fits(want) ? want : fits(!want) ? !want : roomR >= roomL;
    a.classList.toggle("rt", right);
    a.classList.toggle("lf", !right);
    a.style.setProperty("--sh", `${Math.max(0, Math.ceil(need() - (right ? roomR : roomL)))}px`);
  }
}

// ---------- Climb in your rank (data/climb.json, built by scripts/climb_card.py) ----------
const CLIMB_RANKS = [
  ["Iron-Silver", "Iron–Silver", ["iron", "silver"]],
  ["Gold-Plat", "Gold–Plat", ["gold", "platinum"]],
  ["Emerald", "Emerald", ["emerald"]],
  ["Diamond", "Diamond", ["diamond"]],
  ["Master+", "Master+", ["master"]],
];
const SKILL = { Q: "Taste Their Fear", W: "Void Spike", E: "Leap" };
let climbRank = "Emerald";
const p2 = v => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(2)}`;
// one decimal, half away from zero (1.45 -> +1.5; toFixed would give 1.4 from 1.4499...)
const s1 = v => sg((Math.sign(v) * Math.round(Math.abs(v) * 10 + 1e-9)) / 10);
const rng = (a, b, f = s1) => `${f(a)} to ${f(b)}`;
const cface = (c, col, ban) =>
  `<span class="cf${ban ? " ban" : ""}" style="--c:${col}" title="${esc(c.name)}"><img src="${champImg(c.img)}" alt="${esc(c.name)}" loading="lazy"></span>`;
function renderClimb() {
  const C = D.climb,
    R = C?.ranks?.[climbRank];
  if (!R) return;
  const tiles = [],
    b = R.ban,
    s = R.skills,
    w = R.watch,
    keys = [...s.order],
    dflt = [...s.default].join("›");
  if (b)
    tiles.push({
      ac: "var(--buff)",
      k: "Ban",
      vis: cface(b, "var(--nerf)", true),
      num: `<b>${p2(b.perGame)}%</b><span>win rate per game</span>`,
      cap: `Ban ${esc(b.name)}`,
      dt: [
        `95% range <b>${rng(b.ci[0], b.ci[1], p2)}</b>`,
        b.vs != null ? `He wins <b>${s1(b.vs)}</b> into ${esc(b.name)}, other junglers <b>${s1(b.othersVs)}</b>` : "",
      ],
    });
  tiles.push({
    ac: s.edge ? "var(--buff)" : "var(--ink-2)",
    k: "Skill order",
    vis: keys
      .map((k, i) =>
        abIcon({ ids: [k], name: SKILL[k] }, false, false).replace(
          'class="ab"',
          `class="ab${!s.edge && i ? " dim" : ""}"`,
        ),
      )
      .join(`<span class="ar">›</span>`),
    num: s.edge ? `<b>${s1(s.edge)}%</b><span>win rate vs ${dflt}</span>` : `<b class="wd">Default is fine</b>`,
    cap: s.edge ? `Max ${keys[0]}, then ${keys[1]}` : `No max order beats ${dflt} here`,
    dt: s.edge
      ? [
          `95% range <b>${rng(s.ci[0], s.ci[1])}</b>`,
          s.othersLeaving != null ? `Other junglers leaving their usual order: <b>${s1(s.othersLeaving)}</b>` : "",
          s.winMore ? "Players often max E when they're ahead, so part of this can be the lead" : "",
        ]
      : [`Nothing beat ${dflt} in ${kfmt(R.games)} games`],
  });
  if (w) {
    const col = w.side === "ally" ? "var(--void)" : "var(--nerf)";
    tiles.push({
      ac: "var(--nerf)",
      k: "Watch out",
      tag: `${w.grade === "kha-specific" ? `<span class="tg">Only Kha'Zix</span>` : ""}<span class="side" style="--c:${col}">${esc(w.side)}</span>`,
      vis: w.champs.map(c => cface(c, col)).join(""),
      many: w.champs.length > 3,
      num: `<b>${s1(w.effect)}%</b><span>win rate, ${w.share}% of games</span>`,
      cap: esc(w.what),
      dt: [
        w.champs.some(c => !w.what.includes(c.name)) ? esc(w.champs.map(c => c.name).join(", ")) : "",
        `95% range <b>${rng(w.ci[0], w.ci[1])}</b>`,
        w.others != null ? `Other junglers: <b>${s1(w.others)}</b>` : "Not checked against other junglers",
        w.grade === "kha-specific" ? "The one finding outside every other jungler's range" : "",
      ],
    });
  }
  $("ctiles").innerHTML = tiles
    .map(
      (t, j) => `<button type="button" class="ct" style="--ac:${t.ac};--d:${j * 0.06}s" aria-expanded="false">
    <span class="k">${t.k}${t.tag ? `<span class="tgs">${t.tag}</span>` : ""}</span>
    <span class="vis${t.many ? " many" : ""}">${t.vis}</span>
    <span class="numw"><span class="num">${t.num}</span><span class="cap2">${t.cap}</span></span>
    <span class="dt">${t.dt.filter(Boolean).join("<br>")}</span><span class="more2">Tap for the range</span></button>`,
    )
    .join("");
  $("ctiles")
    .querySelectorAll(".ct")
    .forEach(t => {
      t.onclick = () => {
        const o = t.classList.toggle("open");
        t.setAttribute("aria-expanded", o);
        if (o) track("climb_tile", { rank: climbRank });
      };
    });
  $("cstamp").textContent = C.stamp;
}
function initClimb() {
  if (!D.climb?.ranks) return;
  $("climb").hidden = false;
  $("climbRank").innerHTML = CLIMB_RANKS.filter(([k]) => D.climb.ranks[k])
    .map(
      ([k, t, cr]) =>
        `<button data-r="${k}" aria-pressed="${k === climbRank}"><span class="cr">${cr.map(c => `<img src="assets/ranks/${c}.svg" alt="">`).join("")}</span>${t}</button>`,
    )
    .join("");
  $("climbRank").addEventListener("click", e => {
    const b = e.target.closest("button");
    if (!b || b.dataset.r === climbRank) return;
    climbRank = b.dataset.r;
    track("climb_rank", { rank: climbRank });
    $("climbRank")
      .querySelectorAll("button")
      .forEach(x => {
        x.setAttribute("aria-pressed", x === b);
      });
    renderClimb();
  });
  renderClimb();
}

function renderRadar() {
  const V = D.verdicts,
    cur = V.at(-1);
  const newer = (a, b) => {
    const [x, y] = a.split(".").map(Number),
      [u, w] = b.split(".").map(Number);
    return x > u || (x === u && y > w);
  };
  const pv = D.preview?.status === "found" && (pvFile || newer(D.preview.label, cur.label)) ? D.preview : null;
  // Riot's schedule names the next patch and its day (not always two weeks on). Until Riot lists it, neither the
  // number nor the date is guessed.
  const sched = D.schedule || {},
    upcoming = [nextLabel(cur.label), `${+cur.label.split(".")[0] + 1}.1`].find(l => sched[l]); // the direct successor only, also over new year
  const nl = pv?.label || upcoming || null,
    due = nl ? sched[nl] || null : null;
  let next;
  if (pv) {
    const hs = pv.hits || [];
    next =
      (hs.length
        ? `<div class="hits">${hs.map(h => hitRows(h, pv.patch)).join("")}</div>`
        : `<div class="empty"><b>Nothing for Kha'Zix.</b> The preview doesn't touch him, his items, his runes or the jungle.</div>`) +
      `<div class="src">From <a href="${esc(safeUrl(pv.post))}" target="_blank" rel="noopener">Phroxzon's ${pv.stage === "full" ? "full preview" : "first preview (names only, numbers follow a day later)"}</a>, ${fmtDate(pv.foundAt?.slice(0, 10))}.
        Planned changes, Riot can still adjust them.${crossLine(pv)}</div>`;
  } else {
    const ago = D.preview?.checkedAt
      ? Math.max(1, Math.round((Date.now() - new Date(D.preview.checkedAt)) / 36e5))
      : null;
    const exp = due ? addDays(due, -8) : null; // Phroxzon posts on the Tuesday, 8 days before go-live
    next = `<div class="wait steps">
      <div class="step done"><div><b>${esc(cur.label)} is live</b></div></div>
      <div class="step now"><div><b>Waiting for Riot's preview</b>${exp ? `usually around ${fmtDate(exp)}` : "about a week before the patch"}${ago ? `, last checked ${ago} h ago` : ""}</div></div>
      <div class="step"><div><b>Shown here within about 2–3 hours</b>anything that touches him, his items or the jungle</div></div>
      <div class="step"><div><b>${nl ? esc(nl) : "Next patch"} goes live</b>${due ? fmtDate(due) : "date not announced yet"}</div></div>
    </div>`;
  }
  const hs = cur.hits || [];
  const live =
    (hs.length
      ? `<div class="hits">${hs.map(h => hitRows(h, cur.patch)).join("")}</div>`
      : `<div class="empty"><b>Nothing in this patch touches Kha'Zix</b>, his items, his runes or the jungle.</div>`) +
    verdictBlock(cur.measured, D.forecast?.patch === cur.patch ? D.forecast : null);
  $("radar").innerHTML = `
    <div class="rc"><div class="lbl"><span class="dot live"></span>Live patch</div>
      <div class="pt2">${esc(cur.label)}</div>${live}</div>
    <div class="rc"><div class="lbl"><span class="dot ${pv ? "live" : "wait"}"></span>Next patch</div>
      <div class="pt2">${nl ? `${esc(nl)} <span class="sub">· ${due ? fmtDate(due) : "date not announced yet"}</span>` : `<span class="sub">Date not announced yet</span>`}</div>${next}</div>`;
  // The one thing to know, on the first screen: what hits him next, else what hit him now.
  const pvTop = confirmed(pv?.hits)[0];
  const top = pvTop
    ? { h: pvTop, p: pv.label, when: "next patch" }
    : hs[0]
      ? { h: hs[0], p: cur.label, when: "live" }
      : null;
  $("alert").innerHTML = top
    ? `<a class="alert" href="#watch" style="--rc:${COLORS[top.h.type] || COLORS.change}">
      <img src="${hitSrc(top.h)}" alt=""><span><b>${top.h.type === "buff" ? `<span class="ar upw">▲</span> Buff` : top.h.type === "nerf" ? `<span class="ar">▼</span> Nerf` : "Change"}</b> ${esc(top.h.name)}${top.h.share < 100 ? ` · in ${Math.round(top.h.share)}% of his ${esc(buildLabel(top.when === "live" ? cur.patch : pv.patch))} games` : ""} <span class="pp">${esc(top.p)}</span></span><span class="go">›</span></a>`
    : "";
  setTimeout(() => {
    $("radar")
      .querySelectorAll(".sb i")
      .forEach(i => {
        i.style.width = `${i.dataset.w}%`;
      });
    $("radar")
      .querySelectorAll(".mk")
      .forEach(m => {
        m.style.left = `${m.dataset.l}%`;
      });
    $("radar")
      .querySelectorAll(".fr")
      .forEach(m => {
        Object.assign(m.style, { left: `${m.dataset.l}%`, width: `${m.dataset.w}%` });
      });
  }, 400);
}

// Hover (or tap) any ability, item or rune icon: its name, key and what it does. One floating tip for the whole page,
// so it is never cut off by a card edge. Ability texts come from Riot's Data Dragon, loaded on the first hover.
const htip = Object.assign(document.createElement("div"), { className: "tip htip" });
document.body.append(htip);
let spells;
const plain = t =>
  String(t || "")
    .replace(/<br\s*\/?>/gi, " ")
    .replace(/<[^>]+>/g, "")
    .replace(/\s+/g, " ")
    .trim();
const firstBits = t => {
  const m = t.match(/^(.{40,220}?[.!?])(\s|$)/);
  return m ? m[1] : t.slice(0, 200);
};
async function loadSpells() {
  if (spells) return spells;
  try {
    const r = await fetch(`${DD}${D.ddragon.version}/data/en_US/champion/Khazix.json`),
      c = (await r.json()).data.Khazix;
    spells = { p: plain(c.passive.description) };
    ["q", "w", "e", "r"].forEach((k, i) => {
      spells[k] = plain(c.spells[i].description);
    });
  } catch {
    spells = {};
  }
  return spells;
}
async function showHtip(el) {
  const ab = el.dataset.ab,
    name = el.dataset.name,
    evo = /evolved/i.test(name),
    img = el.querySelector("img")?.getAttribute("src");
  const key = ab && ab !== "gen" ? (ab === "p" ? "P" : ab.toUpperCase()) : "";
  const kind = ab
    ? ab === "gen"
      ? "Base stats"
      : ab === "p"
        ? "Passive"
        : evo
          ? "Evolved ability"
          : "Ability"
    : el.dataset.it || "";
  const line = el.dataset.tip ? `<div class="hd3">${esc(el.dataset.tip)}</div>` : "";
  const ac = ab ? (evo ? "#ff4f9a" : "#b18cff") : getComputedStyle(el).getPropertyValue("--rc").trim() || "#b18cff";
  htip.style.setProperty("--ac", ac);
  const fill = (body = "") => `<div class="ht-top">${img ? `<img src="${esc(img)}" alt="">` : ""}<div>
      <div class="ht-k">${key ? `<span class="kc">${esc(key)}</span>` : ""}${esc(kind)}${evo ? ` <span class="ev">EVO</span>` : ""}</div>
      <div class="hn2">${esc(ab === "gen" ? "Kha'Zix" : name)}</div></div></div>${body}`;
  htip.innerHTML = fill(
    ab === "gen"
      ? `<div class="hd3">His numbers before items and levels: health, armor, attack damage, movement speed.</div>`
      : line,
  );
  place(el);
  htip.classList.add("on");
  htipFor = el;
  if (el.dataset.id) {
    const t = await itemText(el.dataset.id);
    if (htipFor === el && t) {
      htip.innerHTML = fill(`${line}${
        t.stats.length
          ? `<div class="ht-stats">${t.stats
              .map(x => {
                const m = x.match(/^([\d.]+%?)\s+(.*)$/);
                return `<span>${m ? `<b>${esc(m[1])}</b> ${esc(m[2])}` : esc(x)}</span>`;
              })
              .join("")}</div>`
          : ""
      }
        ${t.passive ? `<div class="hd3"><b class="pn">${esc(t.passive.name)}</b> ${esc(firstBits(t.passive.text))}</div>` : ""}`);
      place(el);
    }
  }
  if (ab && ab !== "gen") {
    const d = (await loadSpells())[ab] || "";
    // Evolved: Riot's text has one sentence on the evolve ("If he chooses to Evolve Spike Racks, ..."): show that one.
    const t = evo
      ? d
          .split(/(?<=[.!?])\s+/)
          .filter(x => /evolve/i.test(x))
          .join(" ") || d
      : d;
    if (htipFor === el && t) {
      htip.innerHTML = fill(`<div class="hd3">${esc(firstBits(t))}</div>`);
      place(el);
    }
  }
}
let items;
async function itemText(id) {
  if (!items)
    try {
      items = (await (await fetch(`${DD}${D.ddragon.version}/data/en_US/item.json`)).json()).data;
    } catch {
      items = {};
    }
  const it = items[id];
  if (!it) return null;
  // Stats as chips ("55 Attack Damage") and its first passive, what players compare.
  const st = it.description.match(/<stats>(.*?)<\/stats>/i)?.[1];
  const ps = it.description.match(
    /<passive>(.*?)<\/passive>(?:<br\s*\/?>)?(.*?)(?:<br\s*\/?><br\s*\/?>|<\/mainText>|$)/i,
  );
  return {
    stats: st
      ? st
          .split(/<br\s*\/?>/i)
          .map(plain)
          .filter(Boolean)
      : [],
    passive: ps ? { name: plain(ps[1]), text: plain(ps[2]) } : null,
  };
}
let htipFor = null;
function place(el) {
  const r = el.getBoundingClientRect(),
    w = htip.offsetWidth,
    h = htip.offsetHeight;
  htip.style.left = `${Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2))}px`;
  htip.style.top = `${r.top - h - 10 < 8 ? r.bottom + 10 : r.top - h - 10}px`;
}
const hideHtip = () => {
  htip.classList.remove("on");
  htipFor = null;
};
document.addEventListener("pointerover", e => {
  const el = e.target.closest?.(".ab[data-ab], .hi[data-name], .fc[data-name]");
  if (el && el !== htipFor) showHtip(el);
  else if (!el && htipFor && e.pointerType === "mouse") hideHtip();
});
document.addEventListener("click", e => {
  const el = e.target.closest?.(".ab[data-ab], .hi[data-name], .fc[data-name]");
  if (!el) hideHtip();
});
// Keyboard users get the same tooltip on focus.
const TIP_TARGETS = ".ab[data-ab], .hi[data-name], .fc[data-name]";
document.addEventListener("focusin", e => {
  const el = e.target.closest?.(TIP_TARGETS);
  if (el && el !== htipFor) showHtip(el);
});
document.addEventListener("focusout", e => {
  if (e.target.closest?.(TIP_TARGETS)) hideHtip();
});
addEventListener("scroll", hideHtip, { passive: true });

// One rAF per scroll: hero parallax (--py), which card title is stuck, and how far through that card you are.
let ticking = false;
function onScroll() {
  ticking = false;
  const y = scrollY,
    hero = document.querySelector(".hero");
  if (!reduce && y < hero.offsetHeight + 200) hero.style.setProperty("--py", Math.round(y));
  const art = document.querySelector(".bgart");
  art.style.setProperty("--sy", Math.round(y));
  art.style.setProperty("--artop", Math.max(0.28, 0.8 - y / 1400).toFixed(3));
  document.querySelectorAll(".card > .head").forEach(h => {
    const card = h.parentElement,
      r = card.getBoundingClientRect(),
      stuck = r.top < -1 && r.bottom > h.offsetHeight + 19;
    h.classList.toggle("stuck", stuck);
    if (stuck)
      h.style.setProperty(
        "--prog",
        `${Math.min(100, Math.max(0, (-r.top / (r.height - innerHeight / 2)) * 100)).toFixed(1)}%`,
      );
  });
}
addEventListener(
  "scroll",
  () => {
    if (!ticking) {
      ticking = true;
      requestAnimationFrame(onScroll);
    }
  },
  { passive: true },
);

// ---- game feel: particles, cursor glow + tilt, scroll reveal ----
// Void embers drifting up through the splash; they lean away from the cursor. Paused off screen.
function voidFx() {
  if (reduce) return;
  const host = document.querySelector(".bgart"),
    c = document.createElement("canvas"),
    g = c.getContext("2d");
  host.append(c);
  let W,
    H,
    dpr,
    mx = -1e3,
    my = -1e3;
  const size = () => {
    dpr = Math.min(2, devicePixelRatio || 1);
    W = innerWidth;
    H = innerHeight;
    c.width = W * dpr;
    c.height = H * dpr;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
  };
  size();
  addEventListener("resize", size);
  // Embers all over the background (about one per 15k px², at most 90), plus a few big soft void motes far back.
  const N = Math.round(Math.min(90, Math.max(28, (W * H) / 15000))),
    cols = ["177,140,255", "177,140,255", "255,79,154", "143,163,255"];
  const P = Array.from({ length: N }, () => ({
    x: Math.random() * W,
    y: Math.random() * H,
    r: 0.6 + Math.random() * 1.7,
    v: 0.12 + Math.random() * 0.5,
    w: Math.random() * 6.28,
    c: cols[(Math.random() * 4) | 0],
    a: 0.3 + Math.random() * 0.4,
    z: 0.3 + Math.random() * 0.7,
    h: 0.1,
  }));
  for (let i = 0; i < 7; i++)
    P.push({
      x: Math.random() * W,
      y: Math.random() * H,
      r: 10 + Math.random() * 22,
      v: 0.05 + Math.random() * 0.12,
      w: Math.random() * 6.28,
      c: cols[i % 3],
      a: 0.05 + Math.random() * 0.05,
      z: 0.08,
      h: 0,
      big: true,
    });
  addEventListener(
    "pointermove",
    e => {
      mx = e.clientX;
      my = e.clientY;
    },
    { passive: true },
  );
  let lastY = scrollY;
  function tick(t) {
    if (document.hidden) return requestAnimationFrame(tick);
    const dy = scrollY - lastY;
    lastY = scrollY;
    g.clearRect(0, 0, W, H);
    for (const p of P) {
      p.y -= p.v + dy * p.z * 0.35;
      p.x += Math.sin(t / 1400 + p.w) * 0.25; // nearer embers move more with the scroll: depth
      const ex = p.x - mx,
        ey = p.y - my,
        d2 = ex * ex + ey * ey;
      if (d2 < 14000) {
        const f = ((14000 - d2) / 14000) * 2.2,
          d = Math.sqrt(d2 + 1);
        p.x += (ex / d) * f;
        p.y += (ey / d) * f;
      }
      if (p.y < -40) {
        p.y = H + 40;
        p.x = Math.random() * W;
      } else if (p.y > H + 40) {
        p.y = -40;
        p.x = Math.random() * W;
      }
      const fl = p.a * (0.6 + 0.4 * Math.sin(t / 300 + p.w * 3));
      if (p.big) {
        // soft out-of-focus mote
        const gr = g.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r);
        gr.addColorStop(0, `rgba(${p.c},${fl})`);
        gr.addColorStop(1, `rgba(${p.c},0)`);
        g.beginPath();
        g.arc(p.x, p.y, p.r, 0, 6.28);
        g.fillStyle = gr;
        g.fill();
        continue;
      }
      g.beginPath();
      g.arc(p.x, p.y, p.r * 4.5, 0, 6.28);
      g.fillStyle = `rgba(${p.c},${fl * 0.12})`;
      g.fill();
      g.beginPath();
      g.arc(p.x, p.y, p.r, 0, 6.28);
      g.fillStyle = `rgba(${p.c},${fl})`;
      g.fill();
    }
    requestAnimationFrame(tick);
  }
  requestAnimationFrame(tick);
}
// Glow follows the pointer on every card. The innermost card also tilts toward it (mouse only): a stat or change card,
// else a big card with none of those inside, so a parent never tilts under its own small cards.
const tiltOf = t =>
  t.closest(".stat, .chg") || (c => (c && !c.querySelector(".stat, .chg") ? c : null))(t.closest(".card"));
document.addEventListener(
  "pointermove",
  e => {
    const el = e.target.closest?.(".card, .stat, .chg");
    if (!el) return;
    const r = el.getBoundingClientRect(),
      x = e.clientX - r.left,
      y = e.clientY - r.top;
    el.style.setProperty("--mx", `${x}px`);
    el.style.setProperty("--my", `${y}px`);
    const tilt = tiltOf(e.target);
    if (tilt && e.pointerType === "mouse" && !reduce && !tilt.classList.contains("rise")) {
      // Big cards get smaller angles, so their edges move about as far as a small card's.
      const tr = tilt.getBoundingClientRect(),
        kx = Math.min(1, 320 / tr.height),
        ky = Math.min(1, 480 / tr.width);
      const rx = ((e.clientY - tr.top) / tr.height - 0.5) * -4 * kx,
        ry = ((e.clientX - tr.left) / tr.width - 0.5) * 5 * ky;
      tilt.style.transform = `perspective(900px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg) translateY(-3px)`;
    }
  },
  { passive: true },
);
document.addEventListener("pointerout", e => {
  const t = e.target.closest && tiltOf(e.target);
  if (t && !t.contains(e.relatedTarget)) t.style.transform = "";
});
// The entrance animation ends with transform: none, which would block the tilt: drop the class once it has played.
document.addEventListener("animationend", e => {
  if (e.animationName === "rise" && e.target.classList.contains("rise")) {
    e.target.classList.remove("rise");
    e.target.style.animationDelay = "";
  }
});
// Below the fold, cards play their entrance when they scroll into view, not unseen at page load.
const revealIO =
  "IntersectionObserver" in window
    ? new IntersectionObserver(
        es =>
          es.forEach(e => {
            if (e.isIntersecting) {
              // Load-time delays (up to .4s) would make a card you scroll to wait for nothing: cap them.
              if (parseFloat(e.target.style.animationDelay) > 0.15) e.target.style.animationDelay = ".05s";
              e.target.classList.remove("wait");
              revealIO.unobserve(e.target);
            }
          }),
        { rootMargin: "0px 0px -8% 0px" },
      )
    : null;
function reveal(root = document) {
  if (!revealIO || reduce) return;
  root.querySelectorAll(".rise").forEach(el => {
    if (el.getBoundingClientRect().top > innerHeight * 0.92) {
      el.classList.add("wait");
      revealIO.observe(el);
    }
  });
}

let D,
  metric = "wr",
  filter = "bn",
  shown = 6,
  logCols = 0;

// ?pv=26.23 shows a past preview instead, to check how a found one looks.
const pvFile = new URLSearchParams(location.search).get("pv");
const getJson = url =>
  fetch(url, { cache: "no-cache" }).then(r => {
    if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
    return r.json();
  });
// Only the main data is required; the preview and climb card hide themselves when theirs is missing.
const optional = url =>
  getJson(url).catch(e => {
    console.warn(e);
    return null;
  });

// Every change type the page draws comes from scraped pages: pin it to the known set once, at load.
function pinTypes(d) {
  const fix = o => {
    if (o && "type" in o) o.type = safeType(o.type);
  };
  d.changes.forEach(fix);
  d.verdicts.forEach(v => {
    (v.hits || []).forEach(fix);
  });
  Object.values(d.patchNotes || {}).forEach(n => {
    Object.values(n).forEach(list => {
      Array.isArray(list) && list.forEach(fix);
    });
  });
  (d.preview?.hits || []).forEach(fix);
}

// One broken card must not take the rest of the page with it.
function safely(name, fn) {
  try {
    fn();
  } catch (e) {
    console.error(name, e);
  }
}

function showLoadError(e) {
  console.error(e);
  $("verdict").innerHTML = `<div class="loaderr">The stats could not load right now. Try again in a minute.</div>`;
}

Promise.all([
  getJson("data/khazix.json"),
  optional(pvFile ? `data/preview-${pvFile}.json` : "data/preview.json"),
  optional("data/climb.json"),
])
  .then(([d, pv, cl]) => {
    D = d;
    D.preview = pv;
    D.climb = cl;
    pinTypes(D);
    D.patches.forEach((p, i) => {
      p.early = i === D.patches.length - 1 && p.games < EARLY_GAMES;
    });
    D.byPatch = Object.fromEntries(D.changes.map(c => [c.patch, c]));
    D.byVerdict = Object.fromEntries(D.verdicts.map(v => [v.patch, v]));
    safely("hero", renderHero);
    safely("stats", renderStats);
    safely("radar", renderRadar);
    safely("deep", renderDeep);
    try {
      initClimb();
    } catch (e) {
      $("climb").hidden = true;
      console.warn("climb card", e);
    }
    safely("chart", () => renderChart(true));
    safely("career", renderCareer);
    safely("log", renderLog);
    safely("footer", renderFooter);
    voidFx();
    reveal();
  })
  .catch(showLoadError);

const solid = () => [...D.patches].reverse().find(p => !p.early);

function countUp(el, to, f, ms = 1000) {
  if (reduce) {
    el.textContent = f(to);
    return;
  }
  const t0 = performance.now();
  const step = t => {
    const k = Math.min(1, (t - t0) / ms),
      e = 1 - (1 - k) ** 3;
    el.textContent = f(to * e);
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function renderHero() {
  const p = solid(),
    tc = tierColor(p.tier);
  const crest = /^emerald/i.test(D.elo) ? `<img src="assets/rank-emerald.svg" alt="">` : "";
  $("who").innerHTML = `<span class="pill"><img src="assets/role-jungle.png" alt="">Jungle</span>
    <span class="pill${crest ? " em" : ""}">${crest}${esc(D.elo)}</span><span class="pill rq">Ranked Solo/Duo</span>`;
  const now = p === D.patches.at(-1);
  // The whole jungle tier list for that patch, so "#29 of 78" can be checked.
  const tl = `https://lolalytics.com/lol/tierlist/?lane=jungle&tier=emerald_plus&patch=${p.patch}`;
  $("verdict").innerHTML =
    `<span class="word d" style="color:${tc}">${tierWord(p.tier)} ${now ? "right now" : "last patch"}</span>
    <a class="ctx rk" href="${tl}" target="_blank" rel="noopener"><b>#${p.rank}</b> of ${p.of} junglers on patch ${label(p.patch)}<span class="ext">↗</span></a>`;
  $("verdict").querySelector(".rk").onclick = () => track("tierlist");
  $("emblem").style.setProperty("--tc", tc);
  // The tier letter writes itself: the outline is drawn stroke by stroke, then it fills and starts to glow.
  const t = p.tier.replace("-", "−");
  // then a light sweeps across it now and then, and the ladder below shows where the letter sits
  const vw = 60 + t.length * 52,
    L = ["S", "A", "B", "C", "D"],
    at = L.indexOf(p.tier[0]);
  $("emblem").innerHTML =
    `<span class="in"><svg class="tw" viewBox="0 0 ${vw} 92" role="img" aria-label="${esc(p.tier)} tier">
      <defs><linearGradient id="tshine" gradientUnits="userSpaceOnUse" x1="-60" y1="0" x2="0" y2="40">
        <stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset=".5" stop-color="#fff" stop-opacity=".75"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>
        <animateTransform attributeName="gradientTransform" type="translate" values="-40 0;${vw + 80} 0;${vw + 80} 0" keyTimes="0;.28;1" dur="5.5s" begin="2.8s" repeatCount="indefinite"/></linearGradient></defs>
      <text x="50%" y="76" text-anchor="middle" class="d">${esc(t)}</text>
      <text x="50%" y="76" text-anchor="middle" class="d sh2" fill="url(#tshine)">${esc(t)}</text></svg>
    <span class="lad">${L.map((l, i) => `<i class="${i === at ? "on" : ""}" style="--i:${i}">${l}</i>`).join("")}</span><span class="s">tier</span></span>`;
}

function spark(key) {
  const P = D.patches.filter(p => !p.early),
    v = P.map(p => p[key]);
  const lo = Math.min(...v),
    hi = Math.max(...v),
    W = 92,
    H = 38;
  const pts = v.map((x, i) => [(i / (v.length - 1)) * (W - 8) + 4, H - 5 - ((x - lo) / (hi - lo || 1)) * (H - 10)]);
  const d = pts.map((q, i) => `${(i ? "L" : "M") + q[0].toFixed(1)},${q[1].toFixed(1)}`).join("");
  const l = pts.at(-1);
  const area = `${d}L${l[0].toFixed(1)},${H}L${pts[0][0].toFixed(1)},${H}Z`;
  return `<svg class="spk" viewBox="0 0 ${W} ${H}"><defs><linearGradient id="sg-${key}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b18cff" stop-opacity=".28"/><stop offset="1" stop-color="#b18cff" stop-opacity="0"/></linearGradient></defs>
    <path class="sa" d="${area}" fill="url(#sg-${key})"/>
    <path class="sl" d="${d}" pathLength="1" fill="none" stroke="#b18cff" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" opacity=".9"/>
    <circle class="sd" cx="${l[0]}" cy="${l[1]}" r="3.5" fill="#b18cff" stroke="#12101b" stroke-width="2"/><circle class="sr" cx="${l[0]}" cy="${l[1]}" r="3.5" fill="none" stroke="#b18cff"/></svg>`;
}

function renderStats() {
  const p = solid(),
    i = D.patches.indexOf(p),
    prev = D.patches[i - 1];
  const delta = k => {
    if (!prev) return "";
    const d = p[k] - prev[k];
    if (Math.abs(d) < 0.05) return `<span class="dl flat">= last patch</span>`;
    return `<span class="dl ${d > 0 ? "up" : "down"}">${d > 0 ? "▲" : "▼"} ${Math.abs(d).toFixed(1)}</span> <span class="sub">vs ${label(prev.patch)}</span>`;
  };
  const vsAvg = p.wr - p.avgWr;
  const rows = [
    [
      "Win rate",
      "wr",
      `<span class="dl ${vsAvg >= 0 ? "up" : "down"}">${vsAvg >= 0 ? "▲" : "▼"} ${Math.abs(vsAvg).toFixed(1)}</span> <span class="sub">vs the average champ</span><span class="sub2">vs avg</span>`,
    ],
    ["Pick rate", "pr", delta("pr")],
    ["Ban rate", "br", delta("br")],
  ];
  $("stats").innerHTML = rows
    .map(
      (
        [k, key, dl],
        j,
      ) => `<div class="stat rise" style="animation-delay:${0.22 + j * 0.05}s; --sd:${(0.45 + j * 0.15).toFixed(2)}s">
      <div><div class="k">${k}</div><div class="v d" data-v="${p[key]}">0</div>${dl}</div>${spark(key)}</div>`,
    )
    .join("");
  $("stats")
    .querySelectorAll(".v")
    .forEach(el => {
      countUp(el, +el.dataset.v, v => `${v.toFixed(1)}%`);
    });
}

function niceTicks(lo, hi, n = 4) {
  const step0 = (hi - lo) / n,
    mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map(s => s * mag).find(s => s >= step0);
  const t = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) t.push(+v.toFixed(6));
  return t;
}

function renderChart(first) {
  const M = METRICS[metric],
    P = D.patches,
    el = $("chart");
  const W = Math.max(320, el.clientWidth),
    small = W < 560;
  const H = small ? 280 : 350,
    pad = { l: small ? 38 : 46, r: 16, t: 44, b: 62 };
  const iw = W - pad.l - pad.r,
    ih = H - pad.t - pad.b;
  const vals = P.map(p => p[metric]);
  let lo = Math.min(...vals),
    hi = Math.max(...vals);
  if (metric === "wr") {
    const a = P.map(p => p.avgWr);
    lo = Math.min(lo, ...a);
    hi = Math.max(hi, ...a);
  }
  if (metric === "rank") {
    lo = 1;
    hi = Math.max(hi, 30);
  }
  const pv = (hi - lo) * 0.15 || 1;
  lo = metric === "rank" ? 1 : Math.max(0, lo - pv);
  hi += pv;
  const x = i => pad.l + (i / (P.length - 1)) * iw;
  const y = v => (M.invert ? pad.t + ((v - lo) / (hi - lo)) * ih : pad.t + ih - ((v - lo) / (hi - lo)) * ih);
  const ticks = metric === "rank" ? [1, ...niceTicks(1, hi).filter(t => t > 5)] : niceTicks(lo, hi);
  const S = P.filter(p => !p.early),
    last = P.at(-1);
  const path = pts =>
    pts.map((p, j) => `${j ? "L" : "M"}${x(P.indexOf(p)).toFixed(1)},${y(p[metric]).toFixed(1)}`).join("");
  const base = M.invert ? pad.t : pad.t + ih;
  const area = `${path(S)}L${x(P.indexOf(S.at(-1)))},${base}L${x(0)},${base}Z`;
  const every = small && P.length > 7 ? 2 : 1;
  const stripY = pad.t + ih + 14;

  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Kha'Zix ${M.title} by patch">
    <defs><linearGradient id="ga" x1="0" y1="${M.invert ? 1 : 0}" x2="0" y2="${M.invert ? 0 : 1}">
      <stop offset="0" stop-color="#b18cff" stop-opacity=".32"/><stop offset="1" stop-color="#b18cff" stop-opacity="0"/></linearGradient>
      <filter id="gl" x="-10%" y="-50%" width="120%" height="200%"><feGaussianBlur stdDeviation="4"/></filter></defs>`;
  for (const t of ticks)
    s += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(t)}" y2="${y(t)}" stroke="#1f1c2e"/>
    <text x="${pad.l - 8}" y="${y(t) + 4}" fill="#6f6888" font-size="11" text-anchor="end">${M.axis(t)}</text>`;
  // change markers: his own change as ▲/▼, then the items, runes and jungle changes that reached him
  P.forEach((p, i) => {
    const c = D.byPatch[p.patch];
    const ind = (D.byVerdict[p.patch]?.hits || []).filter(
      h => h.kind !== "champion" && (h.type === "buff" || h.type === "nerf"),
    );
    if (!c && !ind.length) return;
    const n = (c ? 1 : 0) + ind.length,
      step = 24,
      x0 = x(i) - ((n - 1) * step) / 2,
      my = pad.t - 24;
    const col = COLORS[c?.type || ind[0].type];
    s += `<line x1="${x(i)}" x2="${x(i)}" y1="${pad.t - 10}" y2="${pad.t + ih}" stroke="${col}" stroke-opacity=".5" stroke-dasharray="2 4"/>`;
    let k = 0;
    if (c) {
      s += `<circle cx="${x0}" cy="${my}" r="11" fill="${COLORS[c.type]}" fill-opacity=".16" stroke="${COLORS[c.type]}" stroke-width="1.5"/>
      <text x="${x0}" y="${my + 4}" fill="${COLORS[c.type]}" font-size="11" text-anchor="middle">${sym[c.type]}</text>`;
      k++;
    }
    for (const h of ind) {
      const cx = x0 + k * step;
      k++;
      s += `<rect x="${cx - 11}" y="${my - 11}" width="22" height="22" rx="6" fill="#12101b" stroke="${COLORS[h.type]}" stroke-width="1.5"/>
      <image href="${hitSrc(h)}" x="${cx - 9}" y="${my - 9}" width="18" height="18" clip-path="inset(0 round 4px)"/>`;
    }
  });
  if (metric === "wr") {
    s += `<path d="${P.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.avgWr).toFixed(1)}`).join("")}" fill="none" stroke="#5d5774" stroke-width="1.5" stroke-dasharray="4 5"/>
    ${avgLabel()}`;
  }
  // "avg champ" sits between the two patches where his line is farthest from the average, on the far side.
  function avgLabel() {
    let best = 0,
      gap = -1;
    for (let i = 0; i < P.length - 2; i++) {
      const g = Math.min(Math.abs(y(P[i].avgWr) - y(P[i].wr)), Math.abs(y(P[i + 1].avgWr) - y(P[i + 1].wr)));
      if (g > gap) {
        gap = g;
        best = i;
      }
    }
    const a = P[best],
      b = P[best + 1],
      ya = (y(a.avgWr) + y(b.avgWr)) / 2,
      above = ya < (y(a.wr) + y(b.wr)) / 2;
    return `<text x="${((x(best) + x(best + 1)) / 2).toFixed(1)}" y="${(ya + (above ? -8 : 16)).toFixed(1)}" fill="#6f6888" font-size="11" text-anchor="middle">avg champ</text>`;
  }
  s += `<path class="area" d="${area}" fill="url(#ga)" opacity="0"/>
    <path class="glow" d="${path(S)}" fill="none" stroke="#b18cff" stroke-width="6" opacity=".35" filter="url(#gl)"/>
    <path class="ln" d="${path(S)}" fill="none" stroke="#b18cff" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`;
  s += `<path class="flow" d="${path(S)}" pathLength="1000" fill="none" stroke="#fff" stroke-opacity=".75" stroke-width="2.5" stroke-linecap="round" stroke-dasharray="70 930" style="filter: drop-shadow(0 0 4px #c9a8ff)" opacity="0"/>`;
  if (last.early)
    s += `<path class="late" d="${path([S.at(-1), last])}" fill="none" stroke="#b18cff" stroke-opacity=".5" stroke-width="2" stroke-dasharray="2 5" stroke-linecap="round" opacity="0"/>`;
  P.forEach((p, i) => {
    s += `<circle class="pt" cx="${x(i)}" cy="${y(p[metric])}" r="${p.early ? 4.5 : 4}" fill="${p.early ? "#12101b" : "#b18cff"}" stroke="${p.early ? "#b18cff88" : "#12101b"}" stroke-width="2" opacity="0"/>`;
    // tier strip under the axis: strength per patch at a glance
    if ((P.length - 1 - i) % every === 0) {
      const tc = tierColor(p.tier),
        o = p.early ? 0.45 : 1;
      s += `<g opacity="${o}"><rect x="${x(i) - 15}" y="${stripY}" width="30" height="20" rx="6" fill="${tc}" fill-opacity=".14" stroke="${tc}" stroke-opacity=".5"/>
        <text x="${x(i)}" y="${stripY + 14}" fill="${tc}" font-size="12" font-weight="700" text-anchor="middle" font-family="Chakra Petch">${esc(p.tier)}</text>
        <text x="${x(i)}" y="${stripY + 38}" fill="#6f6888" font-size="11" text-anchor="middle">${label(p.patch)}</text></g>`;
    }
  });
  const sp = solid(),
    si = P.indexOf(sp);
  s += `<circle class="lastp" cx="${x(si)}" cy="${y(sp[metric])}" r="5" fill="none" stroke="#b18cff" stroke-width="1.5"/>`;
  s += `<text class="cur" x="${x(si)}" y="${y(sp[metric]) + (M.invert ? 24 : -14)}" fill="#f3f0fc" font-size="14" font-weight="700" text-anchor="middle" font-family="Chakra Petch" opacity="0">${M.f(sp[metric])}</text>
    <line class="xh" y1="${pad.t}" y2="${pad.t + ih}" stroke="#f3f0fc" stroke-opacity=".2" visibility="hidden"/>
    <rect x="${pad.l - 14}" y="0" width="${iw + 28}" height="${H}" fill="transparent"/></svg>`;
  el.innerHTML = `${s}<div class="tip"></div>`;
  $("ctitle").textContent = M.title;
  $("csub").textContent =
    `Last ${P.length} patches, ${D.elo}` +
    (last.early ? `. ${label(last.patch)} is new, ${last.games.toLocaleString()} games so far` : "");

  // draw-in
  const svg = el.querySelector("svg"),
    ln = svg.querySelector(".ln"),
    gl = svg.querySelector(".glow");
  const dur = reduce ? 0 : first ? 1.4 : 0.8;
  if (!reduce) {
    const len = ln.getTotalLength();
    for (const q of [ln, gl]) {
      q.style.strokeDasharray = len;
      q.style.strokeDashoffset = len;
      q.getBoundingClientRect();
      q.style.transition = `stroke-dashoffset ${dur}s cubic-bezier(.4,0,.2,1)`;
      q.style.strokeDashoffset = 0;
    }
  }
  const show = (q, delay, to = 1) => {
    if (!q) return;
    q.style.transition = `opacity .45s ${delay}s`;
    q.getBoundingClientRect();
    q.setAttribute("opacity", to);
  };
  show(svg.querySelector(".area"), dur * 0.4);
  svg.querySelectorAll(".pt").forEach((c, i) => {
    show(c, (i / P.length) * dur);
  });
  show(svg.querySelector(".late"), dur);
  show(svg.querySelector(".cur"), dur);
  show(svg.querySelector(".flow"), dur + 0.2);

  // hover / tap
  const tip = el.querySelector(".tip"),
    xh = svg.querySelector(".xh"),
    pts = svg.querySelectorAll(".pt");
  const move = ev => {
    const r = svg.getBoundingClientRect(),
      px = (ev.clientX - r.left) * (W / r.width);
    const i = Math.max(0, Math.min(P.length - 1, Math.round(((px - pad.l) / iw) * (P.length - 1))));
    const p = P[i],
      c = D.byPatch[p.patch],
      v = D.byVerdict[p.patch];
    const ind = (v?.hits || []).filter(h => h.kind !== "champion");
    const vw = v?.measured?.verdict,
      vwText = v?.measured ? ({ stronger: "▲ ", weaker: "▼ " }[vw] || "") + vword(v.measured).toLowerCase() : null;
    pts.forEach((q, j) => {
      q.setAttribute("r", j === i ? 7 : P[j].early ? 4.5 : 4);
    });
    xh.setAttribute("x1", x(i));
    xh.setAttribute("x2", x(i));
    xh.setAttribute("visibility", "visible");
    tip.innerHTML = `<div class="p">PATCH ${label(p.patch)}${p.early ? " · EARLY" : ""}</div>
      <div class="top"><span class="big">${M.f(p[metric])}</span>${chip(p.tier)}</div>
      ${c ? `<div class="icons"><span class="tag ${c.type}">${sym[c.type]} ${c.type}</span>${c.abilities.map(a => abIcon(a, true)).join("")}</div>` : ""}
      ${ind.length ? `<div class="icons">${ind.map(h => `<span class="tag ${h.type}">${sym[h.type] || "◆"}</span><img src="${hitSrc(h)}" alt="" style="width:24px;height:24px;border-radius:6px">`).join("")}</div>` : ""}
      ${vwText ? `<div class="p" style="margin-top:6px;color:${vw === "stronger" ? "var(--buff)" : vw === "weaker" ? "var(--nerf)" : "var(--ink-3)"}">${vwText.toUpperCase()}</div>` : ""}`;
    const tx = (x(i) / W) * r.width,
      tw = tip.offsetWidth;
    tip.style.left = `${Math.max(0, Math.min(r.width - tw, tx - tw / 2))}px`;
    tip.style.top = `${Math.max(0, (y(p[metric]) / H) * r.height - tip.offsetHeight - 18)}px`;
    tip.classList.add("on");
  };
  const leave = () => {
    tip.classList.remove("on");
    xh.setAttribute("visibility", "hidden");
    pts.forEach((q, j) => {
      q.setAttribute("r", P[j].early ? 4.5 : 4);
    });
  };
  svg.addEventListener("pointermove", move);
  svg.addEventListener("pointerdown", move);
  svg.addEventListener("pointerleave", leave);
}

// Every change since release on one timeline: buffs above, nerfs below, other gameplay changes on the line.
// Plain time scale (real spacing), so how rarely he is touched now stays visible.
const isBN = c => c.type === "buff" || c.type === "nerf" || c.type === "mixed";
// Looks and sounds only. Gameplay bug fixes (stealth breaking, isolation not applying) stay: players feel those.
const COSMETIC =
  /indicator|tooltip|vfx|sfx|\bicons?\b|icon border|texture|\bskins?\b|chroma|visual|audio|\bvo\b|animation|model/i;
const gameplay = c =>
  c.type !== "cosmetic" &&
  (isBN(c) || c.abilities.some(a => !/kha'zix$/i.test(a.name) && a.lines.some(l => !COSMETIC.test(l))));
function renderCareer() {
  const C = D.changes.filter(c => c.date && gameplay(c)).reverse(),
    el = $("career");
  const W = Math.max(320, el.clientWidth),
    small = W < 560,
    R = small ? 6 : 7,
    L = 30,
    Rr = 10;
  const y1 = new Date().getFullYear();
  const yv = d => {
    const t = new Date(d),
      y = t.getFullYear(),
      s = new Date(y, 0, 1);
    return y + (t - s) / (new Date(y + 1, 0, 1) - s);
  };
  const pos = v => v; // plain time scale: every year the same width
  const p0 = pos(yv(C[0].date) - 0.12),
    p1 = pos(yv(new Date().toISOString().slice(0, 10)) + 0.06);
  const x = d => L + ((pos(typeof d === "number" ? d : yv(d)) - p0) / (p1 - p0)) * (W - L - Rr);
  const placed = [];
  for (const c of C) {
    const cx = x(c.date),
      lane = c.type === "buff" ? -1 : c.type === "nerf" ? 1 : 0;
    let lvl = 0;
    while (lane && placed.some(q => q.lane === lane && q.lvl === lvl && Math.abs(q.cx - cx) < 2 * R + 2)) lvl++;
    placed.push({ c, cx, lane, lvl });
  }
  const depth = Math.max(1, ...placed.map(q => q.lvl + 1)),
    lane = 2 * R + 4;
  const mid = 14 + depth * lane,
    H = mid * 2 + 20;
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Every Kha'Zix change since release">
    <rect x="${L}" y="4" width="${W - L - Rr}" height="${mid - 8}" rx="10" fill="#3ddc97" fill-opacity=".045"/>
    <rect x="${L}" y="${mid + 4}" width="${W - L - Rr}" height="${mid - 8}" rx="10" fill="#ff5d6c" fill-opacity=".045"/>
    <line x1="${L}" x2="${W - Rr}" y1="${mid}" y2="${mid}" stroke="#2f2a45"/>
    <text x="0" y="${mid - 6}" fill="#3ddc97" font-size="11" font-family="Chakra Petch" font-weight="700">▲</text>
    <text x="0" y="${mid + 16}" fill="#ff5d6c" font-size="11" font-family="Chakra Petch" font-weight="700">▼</text>`;
  let lastLx = -99;
  for (let yr = Math.floor(yv(C[0].date)) + 1; yr <= y1; yr++) {
    const xx = x(yr),
      lab = xx - lastLx >= (small ? 30 : 36) && (yr === y1 || x(y1) - xx >= (small ? 30 : 36));
    s += `<line x1="${xx}" x2="${xx}" y1="${mid - 4}" y2="${mid + 4}" stroke="#4a4363"/>`;
    if (lab) {
      s += `<text x="${xx}" y="${H - 2}" fill="#6f6888" font-size="11" text-anchor="middle">${small && yr < y1 ? `’${String(yr).slice(2)}` : yr}</text>`;
      lastLx = xx;
    }
  }
  placed.forEach((q, j) => {
    const cy = q.lane ? mid + q.lane * (R + 5 + q.lvl * lane) : mid;
    q.cy = cy;
    const anim = `style="animation: rise .4s ${(j * 0.012).toFixed(3)}s both"`;
    s += q.lane
      ? `<circle class="cd" data-j="${j}" cx="${q.cx}" cy="${cy}" r="${R}" fill="${COLORS[q.c.type]}" stroke="#12101b" stroke-width="2" ${anim}/>`
      : `<path class="cd" data-j="${j}" d="M${q.cx},${cy - R - 1}L${q.cx + R + 1},${cy}L${q.cx},${cy + R + 1}L${q.cx - R - 1},${cy}Z"
          fill="${q.c.type === "mixed" ? COLORS.mixed : "#12101b"}" stroke="${q.c.type === "mixed" ? "#12101b" : COLORS.change}" stroke-width="2" stroke-linejoin="round" ${anim}/>`;
  });
  const nw = placed.at(-1);
  s += `<circle class="newest" cx="${nw.cx}" cy="${nw.cy}" r="${R}" fill="none" stroke="${COLORS[nw.c.type]}" stroke-width="1.5" pointer-events="none"/>`;
  el.innerHTML = `${s}</svg><div class="tip"></div>`;
  const svg = el.querySelector("svg"),
    tip = el.querySelector(".tip"),
    dots = svg.querySelectorAll(".cd");
  const grow = (d, on) =>
    d.tagName === "circle" ? d.setAttribute("r", on ? R + 4 : R) : d.setAttribute("stroke-width", on ? 3.5 : 2);
  let on = -1;
  const showTip = j => {
    const q = placed[j],
      c = q.c,
      r = svg.getBoundingClientRect(),
      first = c.abilities.flatMap(a => a.lines).find(l => !COSMETIC.test(l));
    dots.forEach((d, k) => {
      grow(d, k === j);
    });
    const kind = c.type === "new" ? "release" : c.type;
    tip.innerHTML = `<div class="p">PATCH ${esc(c.label)} · ${fmtDate(c.date).toUpperCase()}</div>
      <div class="icons"><span class="tag ${c.type}">${sym[c.type]} ${kind}</span>${c.abilities.map(a => abIcon(a, true)).join("")}</div>
      ${first ? `<div class="ln">${line(first)}</div>` : ""}<div class="go">${matchMedia("(hover: hover)").matches ? "Click" : "Tap again"} to open ›</div>`;
    tip.classList.add("on");
    const tw = tip.offsetWidth,
      tx = (q.cx / W) * r.width,
      ty = (q.cy / H) * r.height;
    tip.style.left = `${Math.max(0, Math.min(r.width - tw, tx - tw / 2))}px`;
    tip.style.top = `${q.lane < 0 ? ty + 16 : ty - tip.offsetHeight - 16}px`;
    on = j;
  };
  const hide = () => {
    tip.classList.remove("on");
    dots.forEach(d => {
      grow(d, false);
    });
    on = -1;
  };
  // Nearest dot to the pointer, so small dots are easy to hit with a finger.
  const nearest = ev => {
    const r = svg.getBoundingClientRect(),
      px = (ev.clientX - r.left) * (W / r.width),
      py = (ev.clientY - r.top) * (H / r.height);
    let best = -1,
      bd = (R + 12) ** 2;
    placed.forEach((q, j) => {
      const d = (q.cx - px) ** 2 + (q.cy - py) ** 2;
      if (d < bd) {
        bd = d;
        best = j;
      }
    });
    return best;
  };
  svg.addEventListener("pointermove", ev => {
    if (ev.pointerType !== "mouse") return;
    const j = nearest(ev);
    j < 0 ? hide() : j !== on && showTip(j);
    svg.style.cursor = j < 0 ? "" : "pointer";
  });
  svg.addEventListener("pointerleave", ev => ev.pointerType === "mouse" && hide());
  svg.addEventListener("click", ev => {
    const j = nearest(ev);
    if (j < 0) return hide();
    if (ev.pointerType === "mouse" || on === j || matchMedia("(hover: hover)").matches) jumpTo(placed[j].c);
    else showTip(j);
  });
  // He is rarely touched: say so, so a short list reads as the real history, not missing data.
  const n = t => C.filter(c => c.type === t).length,
    other = C.filter(c => !isBN(c) && c.type !== "new").length;
  const recent = C.filter(c => isBN(c) && yv(c.date) > yv(new Date().toISOString().slice(0, 10)) - 5).length;
  const chip = (cls, ic, v, w) => `<span class="cc ${cls}"><i>${ic}</i><b>${v}</b>${w}</span>`;
  $("lsub").innerHTML =
    `<div class="ccs"><span class="cy">Since ${new Date(C[0].date).getFullYear()}</span>${chip("up", "▲", n("buff"), "buffs")}${chip("down", "▼", n("nerf"), "nerfs")}${chip("mix", "⇅", n("mixed"), "mixed")}${chip("oth", "◆", other, "other")}<span class="cy">Last 5 years: <b>${recent}</b> balance changes</span></div>`;
}

function jumpTo(c) {
  track("timeline_jump", { patch: c.label });
  const want = isBN(c) ? filter : "all";
  if (want !== filter) {
    filter = want;
    $("filter")
      .querySelectorAll("button")
      .forEach(t => {
        t.setAttribute("aria-pressed", t.dataset.f === filter);
      });
  }
  const list = D.changes.filter(x => x.abilities.some(a => a.lines.length) && (filter === "all" || isBN(x))),
    idx = list.indexOf(c);
  if (idx >= shown) shown = idx + 1;
  renderLog();
  const card = $("log").querySelector(`[data-patch="${CSS.escape(c.patch)}"]`);
  if (!card) return; // on the timeline but without rows to show in the log
  card.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
  card.classList.remove("flash");
  void card.offsetWidth;
  card.classList.add("flash");
}

// What the change actually did: his win rate vs the average champion, before vs after, beyond noise.
function impact(c) {
  const m = D.byVerdict[c.patch]?.measured;
  if (!m) return "";
  const cls = { stronger: "up", weaker: "down" }[m.verdict] || "flat",
    ar = { stronger: "▲ ", weaker: "▼ " }[m.verdict] || "";
  return `<div class="impact">Result: <span class="i ${cls}">${ar}${vword(m)}</span><span class="i">${pts(m.delta)} vs other champs, before → after</span><span class="i">pick ${m.prBefore.toFixed(1)}% → ${m.prAfter.toFixed(1)}%</span></div>`;
}

// Riot's reason without a tap: a long dev quote shows its first sentence, the full quote stays one tap away.
// Short notes on old patches are a summary ("Q damage increased."), not a quote: the rows already show it.
function reason(c) {
  if (!c.note) return "";
  const n = c.note.trim(),
    first = n.match(/^.+?[.!?](?=\s|$)/)?.[0] || n;
  // Only Riot's own words ("we", "our") get the Riot badge. Short summaries ("Q damage increased.") are the source's,
  // and the rows above already say them with numbers.
  if (!/\b(we|we're|we've|our|us)\b/i.test(n)) return "";
  const more = first.length < n.length;
  return `<p class="tldr"><span class="ql">Riot</span>${esc(first)}</p>${more ? `<button type="button" class="why" aria-expanded="false">Full quote ›</button><p class="quote">“${esc(n)}”</p>` : ""}`;
}

function renderLog() {
  const C = D.changes.filter(c => c.abilities.some(a => a.lines.length) && (filter === "all" || isBN(c)));
  // A "change" that only touches looks or sound (skin rename, VO bug fix) is labelled as such, like on the timeline.
  const kindOf = c =>
    c.type === "cosmetic" || (c.type === "change" && !gameplay(c)) ? ["cosmetic", "looks only"] : [c.type, c.type];
  const html = C.slice(0, shown).map((c, j) => {
    const [t, label] = kindOf(c);
    return `<article class="chg rise" data-patch="${esc(c.patch)}" style="--rc:${COLORS[t]}; animation-delay:${Math.min(j, 8) * 0.04}s">
      <div class="hd"><span class="pn">${esc(c.label)}</span><span class="tag ${t}">${sym[t]} ${label}</span>${c.unlisted ? `<span class="tag unl">not in Riot's notes</span>` : ""}<span class="dt">${fmtDate(c.date)}</span></div>
      <div class="rows">${c.abilities.map(a => a.lines.map(l => `<div class="row">${abIcon(a)}<div class="ln">${line(l)}</div></div>`).join("")).join("")}</div>
      ${impact(c)}
      ${reason(c)}
    </article>`;
  });
  // Two columns, each card into the shorter one: no holes between cards of different heights, newest still first.
  const cols = matchMedia("(max-width: 760px)").matches ? 1 : 2,
    log = $("log");
  log.innerHTML = Array(cols).fill(`<div class="col"></div>`).join("");
  const colEls = [...log.children],
    t = document.createElement("template");
  for (const h of html) {
    t.innerHTML = h;
    colEls.reduce((a, b) => (b.offsetHeight < a.offsetHeight ? b : a)).append(t.content.firstElementChild);
  }
  logCols = cols;
  reveal(log);
  $("log")
    .querySelectorAll(".why")
    .forEach(b => {
      b.onclick = () => {
        const open = b.closest(".chg").classList.toggle("open");
        b.setAttribute("aria-expanded", open);
        if (open) track("riot_reason");
      };
    });
  const m = $("more");
  m.hidden = shown >= C.length;
  m.textContent = `Show older (${C.length - shown})`;
}

function renderFooter() {
  const u = new Date(D.updated).toLocaleString("en-GB", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZoneName: "short",
  });
  $("srcs").innerHTML =
    `<a class="src2" href="${esc(safeUrl(D.sources.stats))}" target="_blank" rel="noopener"><span class="lb">Stats</span>Lolalytics ↗</a>
    <a class="src2" href="${esc(safeUrl(D.sources.changes))}" target="_blank" rel="noopener"><span class="lb">Patch notes</span>Rift Patch Notes ↗</a>
    <a class="src2" href="${esc(safeUrl(D.sources.wiki || "https://wiki.leagueoflegends.com/en-us/Kha%27Zix/Patch_history"))}" target="_blank" rel="noopener"><span class="lb">History check</span>LoL Wiki ↗</a>
    <span class="src2"><span class="ld"></span><span class="lb">Updated</span>${esc(u)}</span>`;
}

$("metric").addEventListener("click", e => {
  const b = e.target.closest("button");
  if (!b || b.dataset.m === metric) return;
  metric = b.dataset.m;
  track("chart_tab", { tab: metric });
  $("metric")
    .querySelectorAll("button")
    .forEach(t => {
      t.setAttribute("aria-pressed", t === b);
    });
  renderChart(false);
});
$("filter").addEventListener("click", e => {
  const b = e.target.closest("button");
  if (!b) return;
  filter = b.dataset.f;
  track("filter", { filter });
  shown = 6;
  $("filter")
    .querySelectorAll("button")
    .forEach(t => {
      t.setAttribute("aria-pressed", t === b);
    });
  renderLog();
});
$("more").onclick = () => {
  track("show_older");
  shown += 10;
  renderLog();
};
let rt,
  lastW = innerWidth;
addEventListener("resize", () => {
  if (innerWidth === lastW) return;
  lastW = innerWidth;
  clearTimeout(rt);
  rt = setTimeout(() => {
    if (D) {
      renderChart(false);
      renderCareer();
      fitStrips($("deepcard"));
      if (logCols !== (matchMedia("(max-width: 760px)").matches ? 1 : 2)) renderLog();
    }
  }, 150);
});
