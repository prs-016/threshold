/* THRESHOLD service worker (hand-written, no Workbox).
 *
 * Built by tools/pwaPlugin.js into dist/sw.js as one classic script. At build
 * time the plugin replaces the two placeholders below: the version (a hash of
 * the build output, so every new build gives a byte-different sw.js and the
 * browser sees an update) and the API origin (from VITE_API_URL).
 *
 * - install : precache the app shell listed in /sw-manifest.json
 * - activate: delete caches from older versions, take control of open pages
 * - fetch   : see src/sw/routing.js for what is cached and what never is
 * - message : SKIP_WAITING from the in-app "Update available" toast
 */
import { SHELL_CACHE_PREFIX, originOf, precacheUrls, staleCaches } from "./routing.js";
import { handleFetch } from "./strategies.js";

const VERSION = "__THRESHOLD_SW_VERSION__";
const API_URL = "__THRESHOLD_API_URL__";

const deps = {
  fetch: (req) => fetch(req),
  caches,
  version: VERSION,
  origin: self.location.origin,
  apiOrigin: originOf(API_URL),
  notify: (message) => {
    self.clients
      .matchAll({ type: "window" })
      .then((clients) => clients.forEach((c) => c.postMessage(message)))
      .catch(() => {});
  },
};

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const res = await fetch(new URL(`/sw-manifest.json?v=${VERSION}`, self.location.origin).href, { cache: "no-store" });
      if (!res.ok) throw new Error(`sw-manifest.json: ${res.status}`);
      const urls = precacheUrls(await res.json());
      const cache = await caches.open(SHELL_CACHE_PREFIX + VERSION);
      await cache.addAll(urls.map((u) => new Request(new URL(u, self.location.origin).href, { cache: "reload" })));
    })()
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(staleCaches(names, VERSION).map((n) => caches.delete(n)));
      await self.clients.claim();
    })()
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const pending = handleFetch(event.request, deps);
  if (pending) event.respondWith(pending);
});
