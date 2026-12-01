// Render the link preview card: node scripts/og-card.js <out.png>
// Draws scripts/og-card.html with the patches from data/khazix.json (the same win-rate chart as the page).
const path = require("node:path"),
  fs = require("node:fs");
// playwright-core: the repo's dev dependency (npm ci), else a global install; Chrome path overridable by CHROME_PATH.
function loadPlaywright() {
  try {
    return require("playwright-core");
  } catch {
    const globalRoot = require("node:child_process").execSync("npm root -g").toString().trim();
    return require(path.join(globalRoot, "playwright-core"));
  }
}
const { chromium } = loadPlaywright();
const root = path.join(__dirname, "..");
const out = process.argv[2];
if (!out) {
  console.error("usage: og-card.js <out.png>");
  process.exit(2);
}
(async () => {
  const patches = JSON.parse(fs.readFileSync(path.join(root, "data/khazix.json")))
    .patches.filter(p => p.wr && p.avgWr)
    .slice(-12);
  // A chart needs two points; otherwise fail so publish.sh ships the committed card.
  if (patches.length < 2) throw new Error(`only ${patches.length} patch(es) with data`);
  const b = await chromium.launch({
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    args: ["--font-render-hinting=none"],
  });
  const p = await b.newPage({ viewport: { width: 1200, height: 630 } });
  await p.goto(`file://${path.join(__dirname, "og-card.html")}`, { waitUntil: "networkidle" });
  await p.evaluate(P => window.draw(P), patches);
  await p.waitForTimeout(500);
  await p.screenshot({ path: out });
  await b.close();
})().catch(e => {
  console.error(e);
  process.exit(1);
});
