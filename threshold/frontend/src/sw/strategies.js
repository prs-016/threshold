// Fetch strategies for the THRESHOLD service worker. Every browser API comes in
// through `deps`, so node tests can run them with an in-memory cache and fake fetch.

import {
  API_CACHE,
  ASSET_CACHE_PREFIX,
  CACHED_AT_HEADER,
  CACHE_HEADER,
  MAX_API_ENTRIES,
  OFFLINE_MESSAGE,
  SHELL_CACHE_PREFIX,
  apiCacheKey,
  isCacheableApiResponse,
  offlineHeaders,
  routeRequest,
  stampHeaders,
} from "./routing.js";

/**
 * @typedef {object} Deps
 * @property {(req: Request) => Promise<Response>} fetch
 * @property {CacheStorage} caches
 * @property {string} version
 * @property {string} origin
 * @property {string|null} apiOrigin
 * @property {() => Date} [now]
 * @property {(message: object) => void} [notify]  post a message to open pages
 */

async function trimCache(cache, max) {
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - max; i += 1) {
    await cache.delete(keys[i]);
  }
}

/** Network first; on a network error or a 5xx, the last stored JSON copy, flagged as offline. */
export async function apiNetworkFirst(request, deps) {
  const cache = await deps.caches.open(API_CACHE);
  const key = apiCacheKey(request.url);
  let networkResponse = null;
  try {
    networkResponse = await deps.fetch(request);
    if (isCacheableApiResponse(networkResponse)) {
      const body = await networkResponse.clone().arrayBuffer();
      const cachedAt = (deps.now ? deps.now() : new Date()).toISOString();
      await cache.put(
        key,
        new Response(body, {
          status: networkResponse.status,
          statusText: networkResponse.statusText,
          headers: stampHeaders(networkResponse.headers, cachedAt),
        })
      );
      await trimCache(cache, MAX_API_ENTRIES);
      return networkResponse;
    }
    if (networkResponse.status < 500) return networkResponse;
  } catch {
    // offline or the API host is unreachable: fall through to the stored copy
  }

  const cached = await cache.match(key);
  if (cached) {
    const cachedAt = cached.headers.get(CACHED_AT_HEADER);
    deps.notify?.({ type: OFFLINE_MESSAGE, url: request.url, cachedAt });
    return new Response(await cached.arrayBuffer(), {
      status: cached.status,
      statusText: cached.statusText,
      headers: offlineHeaders(cached.headers),
    });
  }
  if (networkResponse) return networkResponse;
  return new Response(
    JSON.stringify({ detail: "You are offline and this data has not been saved on this device yet.", offline: true }),
    { status: 503, headers: { "Content-Type": "application/json", [CACHE_HEADER]: "miss" } }
  );
}

/** Network first for page loads; the precached index.html when offline (client-side routing takes over). */
export async function navigateNetworkFirst(request, deps) {
  try {
    return await deps.fetch(request);
  } catch (err) {
    const shell = await deps.caches.open(SHELL_CACHE_PREFIX + deps.version);
    const cached =
      (await shell.match(new URL("/index.html", deps.origin).href)) || (await shell.match(new URL("/", deps.origin).href));
    if (cached) return cached;
    throw err;
  }
}

/** Cache first for build output: hashed file names never change content. */
export async function staticCacheFirst(request, deps) {
  const shell = await deps.caches.open(SHELL_CACHE_PREFIX + deps.version);
  const fromShell = await shell.match(request, { ignoreSearch: true });
  if (fromShell) return fromShell;
  const assets = await deps.caches.open(ASSET_CACHE_PREFIX + deps.version);
  const fromAssets = await assets.match(request);
  if (fromAssets) return fromAssets;

  const response = await deps.fetch(request);
  const path = new URL(request.url).pathname;
  // Store hashed chunks not in the precache (the 1.8 MB globe chunk) after first use.
  if (response.ok && response.type !== "opaque" && path.startsWith("/assets/")) {
    await assets.put(request, response.clone());
  }
  return response;
}

/** The fetch handler body: null means "let the browser handle it". */
export function handleFetch(request, deps) {
  const route = routeRequest(
    { method: request.method, url: request.url, mode: request.mode, headers: request.headers },
    { origin: deps.origin, apiOrigin: deps.apiOrigin }
  );
  if (route === "api") return apiNetworkFirst(request, deps);
  if (route === "navigate") return navigateNetworkFirst(request, deps);
  if (route === "static") return staticCacheFirst(request, deps);
  return null;
}
