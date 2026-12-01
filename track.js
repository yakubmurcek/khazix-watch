// Counts what strangers do on the public site, so each Reddit post can be judged by visits, not upvotes.
// PostHog EU, no cookies (memory persistence), nothing on local or dev hosts.
// Memory persistence makes every page load a new anonymous visitor, so visitors = page loads.
// The project key below is PostHog's public client key, meant to ship in page code.

const PUBLIC_HOSTS = ["khazix-watch.pages.dev"];
const KEY = "phc_wzw2c65xUfKdmHJKTVrT8pSvhzRua6GA3AZJ67TEUFrN"; // gitleaks:allow (PostHog public client key, meant for page code)
const on = PUBLIC_HOSTS.includes(location.hostname);
let ph = null;
const queue = [];

window.track = (event, props = {}) => {
  if (ph) ph.capture(event, props);
  else if (on) queue.push([event, props]);
};

if (on) {
  import("https://cdn.jsdelivr.net/npm/posthog-js@1.434.13/dist/module.js")
    .then(({ default: posthog }) => {
      posthog.init(KEY, {
        api_host: "https://eu.i.posthog.com",
        persistence: "memory",
        person_profiles: "identified_only",
        autocapture: false,
        capture_pageview: false, // sent below, after ref is registered
        disable_session_recording: true,
      });
      // Where the visit came from: the referring site (reddit.com, ...). Links stay clean, no ?ref= in posts.
      const from = (() => {
        try {
          return new URL(document.referrer).hostname.replace(/^www\./, "");
        } catch {
          return "";
        }
      })();
      posthog.register({ app: "khazix", ref: new URLSearchParams(location.search).get("ref") || from || "direct" });
      posthog.capture("$pageview");
      ph = posthog;
      for (const [e, p] of queue.splice(0)) ph.capture(e, p);
    })
    .catch(() => {});

  // How far people get: each section once per visit.
  const seen = new Set();
  const io = new IntersectionObserver(
    es =>
      es.forEach(e => {
        if (e.isIntersecting && !seen.has(e.target.dataset.sec)) {
          seen.add(e.target.dataset.sec);
          window.track("section_seen", { section: e.target.dataset.sec });
        }
      }),
    { threshold: 0.4 },
  );
  addEventListener("DOMContentLoaded", () =>
    document.querySelectorAll("[data-sec]").forEach(s => {
      io.observe(s);
    }),
  );
}
