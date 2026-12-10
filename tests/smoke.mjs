// Smoke test: serve the repo, open the page in Chrome at phone and desktop width, and fail on anything a
// visitor would notice: a console error, a card that didn't render, sideways scroll, a value drawn as
// "undefined"/"NaN", a font that fell back to the system one, a blank page when the data can't load, or a link
// preview card (scripts/og-card.js, drawn on every publish) that no longer renders.
// Run: npm run smoke (CHROME_PATH overrides the browser; default /usr/bin/google-chrome).
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const PORT = 8000 + Math.floor(Math.random() * 1000);
const URL_ = `http://127.0.0.1:${PORT}/`;
const CHROME = process.env.CHROME_PATH || "/usr/bin/google-chrome";
const SECTIONS = ["Patch watch", "Every buff and nerf", "How this works"];
const VIEWPORTS = [
  { name: "phone", width: 390, height: 844 },
  { name: "desktop", width: 1280, height: 900 },
];

// Narrow phones, for the cases about fitting labels.
const SMALL_PHONES = [
  { name: "small phone", width: 360, height: 780 },
  { name: "smallest phone", width: 320, height: 700 },
];

const failures = [];
const fail = (where, what) => failures.push(`${where}: ${what}`);

async function waitForServer() {
  for (let i = 0; i < 50; i++) {
    try {
      if ((await fetch(URL_)).ok) return;
    } catch {
      // not up yet
    }
    await sleep(100);
  }
  throw new Error(`static server did not start on ${URL_}`);
}

// variant: { name, path (after the site root), data (a modified data/khazix.json), preview (a modified preview
// file, same URL), expect / absent (text that must or must not be on the page) }.
async function checkPage(browser, vp, variant = {}) {
  const where = variant.name ? `${vp.name} ${variant.name}` : vp.name;
  const page = await browser.newPage({ viewport: { width: vp.width, height: vp.height } });
  const errors = [];
  page.on("console", m => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", e => errors.push(e.message));
  // Third-party images (Riot's CDN) are not under test: answer them locally so the run works offline.
  await page.route(/^https:\/\/(ddragon|raw\.communitydragon)/, r =>
    r.request().resourceType() === "image" ? r.fulfill({ status: 204 }) : r.continue(),
  );
  const json = body => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  if (variant.data) await page.route("**/data/khazix.json", r => r.fulfill(json(variant.data)));
  if (variant.preview) await page.route("**/data/preview*.json", r => r.fulfill(json(variant.preview)));
  await page.goto(URL_ + (variant.path || ""), { waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  const r = await page.evaluate(() => ({
    text: document.body.innerText,
    // Tooltips and titles are read too: a NaN there is just as visible on hover.
    attrs: [...document.querySelectorAll("[data-tip], [title], [aria-label], [alt]")]
      .flatMap(el => ["data-tip", "title", "aria-label", "alt"].map(a => el.getAttribute(a) || ""))
      .join(" "),
    sideways: document.documentElement.scrollWidth > window.innerWidth + 1,
    // Which cards stick out past the right edge, so a failure says where to look.
    past: [
      ...new Set(
        [...document.querySelectorAll("main *")]
          .filter(el => el.getBoundingClientRect().right > window.innerWidth + 1)
          .map(el => {
            const c = el.closest("[data-q], section[id], article");
            return c?.dataset.q ? `[data-q=${c.dataset.q}]` : c?.id ? `#${c.id}` : el.tagName.toLowerCase();
          }),
      ),
    ].slice(0, 3),
    fonts: [...document.fonts].filter(f => f.status === "loaded").map(f => f.family),
    verdict: document.getElementById("verdict")?.innerText.trim(),
    // A site label on the "Why do sites disagree?" strip must stay inside its card and off its own dot.
    strip: [...document.querySelectorAll(".strip .lane")].flatMap(lane => {
      const a = lane.querySelector(".ch")?.getBoundingClientRect(),
        dot = lane.querySelector(".pt3"),
        q = lane.closest(".q")?.getBoundingClientRect(),
        name = lane.querySelector(".ch")?.textContent;
      if (!a || !dot || !q || !a.width) return [];
      // The dot from layout, not its rect: its pop-in animation scales it from 0.
      const l = lane.getBoundingClientRect().left + dot.offsetLeft,
        d = { left: l, right: l + dot.offsetWidth };
      const out = [];
      if (a.left < q.left - 1 || a.right > q.right + 1) out.push(`site label leaves its card: ${name}`);
      if (a.left < d.right - 1 && a.right > d.left + 1) out.push(`site label covers its dot: ${name}`);
      return out;
    }),
  }));
  for (const e of errors) fail(where, `console error: ${e}`);
  if (!r.verdict) fail(where, "hero verdict is empty");
  for (const s of SECTIONS) if (!r.text.includes(s)) fail(where, `section missing: ${s}`);
  if (r.sideways) fail(where, `page scrolls sideways (${r.past.join(", ") || "?"})`);
  for (const m of r.strip) fail(where, m);
  const bad = `${r.text} ${r.attrs}`.match(/\b(undefined|NaN|null)\b/);
  if (bad) fail(where, `drawn as a word: "${bad[0]}"`);
  for (const f of ["Chakra Petch", "Inter"]) if (!r.fonts.includes(f)) fail(where, `font not loaded: ${f}`);
  for (const t of variant.expect || []) if (!r.text.includes(t)) fail(where, `missing text: "${t}"`);
  for (const t of variant.absent || []) if (r.text.includes(t)) fail(where, `text that must not show: "${t}"`);
  await page.close();
}

// Modified copies of the repo's data, served in place of the real files (data/ itself is never written).
function variants() {
  const read = f => JSON.parse(readFileSync(join(ROOT, f), "utf8"));
  const data = read("data/khazix.json"),
    pv = read("data/preview-26.23.json");
  const last = data.patches.at(-1),
    verdict = data.verdicts.at(-1),
    label = verdict.label;
  // A live-patch forecast whose 80% range sits inside the finished-patch band, and no successor in Riot's schedule.
  const [major, minor] = label.split(".").map(Number);
  const schedule = Object.fromEntries(
    Object.entries(data.schedule || {}).filter(([k]) => k !== `${major}.${minor + 1}` && k !== `${major + 1}.1`),
  );
  const forecast = {
    patch: last.patch,
    label,
    change: "none",
    games: last.games,
    gamesExpected: last.games * 2,
    gapNow: -0.6,
    gapBefore: -0.3,
    gap: -0.6,
    lo: -0.7,
    hi: -0.5,
    delta: -0.3,
    deltaLo: -0.4,
    deltaHi: -0.2,
    band: 0.55,
  };
  const measured = { ...verdict.measured, verdict: "unclear", band: 0.7 };
  // The insight cards in their current shape (tests/fixtures/insights-v4.json), stamped with the live patch.
  const ins = JSON.parse(readFileSync(join(ROOT, "tests/fixtures/insights-v4.json"), "utf8"));
  for (const k of Object.keys(ins)) if (ins[k]?.patch) ins[k].patch = last.patch;
  ins.patch = last.patch;
  const live = {
    ...data,
    schedule,
    forecast,
    insights: ins,
    verdicts: [...data.verdicts.slice(0, -1), { ...verdict, measured }],
  };
  // The 26.24 site readings of 2026-12-10: "Lolalytics Platinum+" sat at 54% of the strip and, with a fixed
  // side cut-off, its label ran past a 390 px phone's edge (the page scrolled sideways).
  const L = "https://lolalytics.com/lol/khazix/build/?lane=jungle&tier=";
  const lola = (filter, tier, wr, avg, fair) => ({
    site: "Lolalytics",
    filter,
    wr,
    avg,
    fair,
    live: true,
    url: L + tier,
  });
  const sites = {
    ...ins.sites,
    fairLow: 48.72,
    fairHigh: 49.87,
    rows: [
      lola("Emerald+, ranked solo/duo, jungle", "emerald_plus", 50.8, 50.93, 49.87),
      lola("Platinum+, ranked solo/duo, jungle", "platinum_plus", 50.18, 50.63, 49.55),
      lola("All ranks, ranked solo/duo, jungle", "all", 48.72, 50.0, 48.72),
      {
        site: "op.gg",
        filter: "Emerald+, ranked solo/duo, jungle",
        wr: 50.24,
        live: true,
        url: "https://op.gg/lol/champions/khazix/build/jungle",
      },
    ],
  };
  // The 26.23 preview with its one hit marked as numbers the image reads disagreed on.
  const unagreed = { ...pv, hits: pv.hits.map(h => ({ ...h, agreed: false })) };
  return [
    { name: "found preview", path: "?pv=26.23", expect: ["Voltaic Cyclosword", "full preview"] },
    {
      name: "unconfirmed preview",
      path: "?pv=26.23",
      preview: unagreed,
      expect: ["Numbers not confirmed yet"],
      absent: ["9% / 7%"],
    },
    {
      name: "forecast",
      data: live,
      expect: [
        "Likely final",
        "likely end within normal patch-to-patch movement",
        "date not announced yet",
        "historical rate",
        "over its timing",
        "about +",
      ],
      // Two insight cards to a row and each as narrow as on a phone (iPad portrait is 768).
      viewports: [
        { name: "tablet", width: 768, height: 1024 },
        { name: "wide tablet", width: 800, height: 1024 },
      ],
    },
    {
      name: "long site label",
      data: { ...live, insights: { ...ins, sites } },
      expect: ["Platinum+"],
      viewports: SMALL_PHONES,
    },
    {
      // A long label with no site word to drop, mid-strip: it has to stack on two lines, not cover its dot.
      name: "long label mid-strip",
      data: {
        ...live,
        insights: {
          ...ins,
          sites: {
            ...sites,
            rows: [
              ...sites.rows,
              {
                site: "League of Graphs",
                filter: "Platinum+, ranked and normal games, last 2 days",
                wr: 50.0,
                live: false,
                read: "2026-12-10",
                url: "https://www.leagueofgraphs.com/champions/stats/khazix/jungle",
              },
            ],
          },
        },
      },
      expect: ["League of Graphs"],
      viewports: SMALL_PHONES,
    },
  ];
}

async function checkLoadError(browser) {
  const page = await browser.newPage();
  await page.route("**/data/khazix.json", r => r.fulfill({ status: 503, body: "down" }));
  await page.goto(URL_, { waitUntil: "networkidle" });
  const msg = await page.evaluate(() => document.getElementById("verdict")?.innerText.trim());
  if (!msg) fail("load error", "no message when data/khazix.json fails");
  await page.close();
}

// The link preview card publish.sh redraws on every deploy (it ships the old one silently when this fails).
function checkOgCard() {
  const dir = mkdtempSync(join(tmpdir(), "og-"));
  const out = join(dir, "og.png");
  try {
    const run = spawnSync("node", ["scripts/og-card.js", out], { cwd: ROOT, encoding: "utf8", timeout: 60000 });
    if (run.status !== 0) fail("og card", (run.stderr || run.error?.message || "failed").trim().split("\n")[0]);
    else if (statSync(out).size < 10000) fail("og card", "image is nearly empty");
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

const server = spawn("python3", ["-m", "http.server", String(PORT), "--bind", "127.0.0.1"], {
  cwd: ROOT,
  stdio: "ignore",
});
try {
  await waitForServer();
  const browser = await chromium.launch({ executablePath: CHROME, args: ["--no-sandbox"] });
  try {
    for (const vp of VIEWPORTS) await checkPage(browser, vp);
    for (const v of variants())
      for (const vp of [...VIEWPORTS, ...(v.viewports || [])]) await checkPage(browser, vp, v);
    await checkLoadError(browser);
    checkOgCard();
  } finally {
    await browser.close();
  }
} finally {
  server.kill();
}

if (failures.length) {
  console.error(`smoke: ${failures.length} problem(s)\n  ${failures.join("\n  ")}`);
  process.exit(1);
}
console.log(
  `smoke: ok (${VIEWPORTS.map(v => v.name).join(", ")}, ${variants()
    .map(v => v.name)
    .join(", ")}, load error, og card)`,
);
