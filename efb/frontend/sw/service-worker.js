/*
 * Pilot EFB service worker: the app shell, so the app installs on the iPad
 * and opens with no network.
 *
 * It keeps only the app itself (HTML, scripts, styles, the PDF worker,
 * icons) in Cache Storage. Manuals are not kept here: the app saves them in
 * IndexedDB and answers API requests from there when offline
 * (src/offline/). API requests therefore pass straight through.
 *
 * The build (vite.config.ts) fills in the file list and a version taken from
 * those files, so every release installs a new worker and a fresh cache, and
 * the previous cache is deleted once the new one is complete.
 */
const VERSION = "__EFB_VERSION__";
const PRECACHE = __EFB_PRECACHE__;
const PREFIX = "pilot-efb-shell-";
const CACHE = `${PREFIX}${VERSION}`;
const INDEX = "/index.html";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(PRECACHE.map((path) => new Request(path, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((key) => key.startsWith(PREFIX) && key !== CACHE).map((key) => caches.delete(key))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("message", (event) => {
  if (event.data === "efb-version") event.source?.postMessage({ type: "efb-version", version: VERSION });
});

async function fromNetworkElseIndex(request) {
  try {
    const response = await fetch(request);
    if (response.ok) {
      const cache = await caches.open(CACHE);
      await cache.put(INDEX, response.clone());
    }
    return response;
  } catch {
    const cached = await caches.match(INDEX, MATCH);
    return cached ?? Response.error();
  }
}

// Match on the URL alone. Module scripts are requested in CORS mode with an
// Origin header, and a cached response that says "Vary: Origin" would
// otherwise not match the copy saved at install.
const MATCH = { cacheName: CACHE, ignoreVary: true };

async function fromCacheElseNetwork(request) {
  const cached = await caches.match(request.url, MATCH);
  if (cached) return cached;
  const response = await fetch(request);
  if (response.ok && response.type === "basic") {
    const cache = await caches.open(CACHE);
    await cache.put(request, response.clone());
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // Manuals, notes and everything else from the API: the app handles offline.
  if (url.pathname.startsWith("/api/")) return;
  if (request.mode === "navigate") {
    // Every route of the app is the same page: the newest one when online,
    // the saved one when not.
    event.respondWith(fromNetworkElseIndex(request));
    return;
  }
  event.respondWith(fromCacheElseNetwork(request));
});
