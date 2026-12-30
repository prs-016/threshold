// What the UI knows about offline data: which API responses came from the
// service worker's saved copy, and when that copy was fetched.
// Kept free of imports from src/sw/ so the worker bundle stays self-contained
// (offlineState.test.js checks the names match src/sw/routing.js).

export const CACHE_HEADER = "X-Threshold-Cache";
export const CACHED_AT_HEADER = "X-Threshold-Cached-At";
export const OFFLINE_MESSAGE = "threshold:offline-response";

const cachedResponses = new Map(); // request key -> ISO time of the saved copy (or null)
const listeners = new Set();

function keyFor(url) {
  try {
    const u = new URL(url, typeof window !== "undefined" ? window.location.origin : "http://localhost");
    return `${u.pathname}${u.search}`;
  } catch {
    return String(url);
  }
}

function emit() {
  const snapshot = getOfflineSnapshot();
  listeners.forEach((fn) => fn(snapshot));
}

/** { fromCache: boolean, cachedAt: ISO string of the oldest copy on screen, or null } */
export function getOfflineSnapshot() {
  const times = [...cachedResponses.values()].filter(Boolean).sort();
  return { fromCache: cachedResponses.size > 0, cachedAt: times[0] ?? null };
}

export function subscribeOffline(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** A saved copy of `url` is on screen. */
export function markFromCache(url, cachedAt) {
  cachedResponses.set(keyFor(url), cachedAt || null);
  emit();
}

/** `url` was loaded fresh from the network, so its saved copy is no longer on screen. */
export function markFresh(url) {
  if (cachedResponses.delete(keyFor(url))) emit();
}

export function resetOfflineState() {
  cachedResponses.clear();
  emit();
}

/** Called by utils/api.js for every response. */
export function reportApiResponse(url, response) {
  const flag = response?.headers?.get?.(CACHE_HEADER);
  if (flag === "offline") markFromCache(url, response.headers.get(CACHED_AT_HEADER));
  else if (flag !== "miss" && response?.ok) markFresh(url);
}

/** Messages posted by the worker (backup channel for cross-origin API responses). */
export function handleWorkerMessage(event) {
  const data = event?.data;
  if (data && data.type === OFFLINE_MESSAGE && data.url) markFromCache(data.url, data.cachedAt);
}
