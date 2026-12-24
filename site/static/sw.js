/* Lyrebird service worker: offline after the first visit.
   - same-origin files: precached at install, stale-while-revalidate afterwards
   - pinned jsDelivr files (Pyodide, Mermaid): cache-first, filled on first use */
const VERSION = "__VERSION__";
const SHELL = "lyrebird-shell-" + VERSION;
const CDN = "lyrebird-cdn-v1";
const FILES = __FILES__;

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SHELL).then((c) => c.addAll(FILES.map((f) => new Request(f, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith("lyrebird-shell-") && k !== SHELL).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.pathname.endsWith(".mp4")) return;   // the film is large and is fetched in ranges: leave it to the browser
  if (url.origin === self.location.origin) {
    e.respondWith((async () => {
      const cache = await caches.open(SHELL);
      const hit = await cache.match(req, { ignoreSearch: true });
      const net = fetch(req).then((r) => { if (r.ok) cache.put(req, r.clone()); return r; }).catch(() => null);
      if (hit) { e.waitUntil(net); return hit; }
      return (await net) || (await cache.match("index.html")) || Response.error();
    })());
  } else if (url.hostname === "cdn.jsdelivr.net") {
    e.respondWith((async () => {
      const cache = await caches.open(CDN);
      const hit = await cache.match(req);
      if (hit) return hit;
      const r = await fetch(req);
      if (r.ok || r.type === "opaque") cache.put(req, r.clone());
      return r;
    })());
  }
});
