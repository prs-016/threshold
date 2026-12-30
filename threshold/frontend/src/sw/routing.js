// Pure routing and caching rules for the THRESHOLD service worker.
// No browser globals here: sw.js and the node tests both import this file.

export const SHELL_CACHE_PREFIX = "threshold-shell-";
export const ASSET_CACHE_PREFIX = "threshold-assets-";
// API data survives app updates on purpose, so offline users still see the
// last numbers they loaded. Bump the suffix if the cached format ever changes.
export const API_CACHE = "threshold-api-v1";
export const OUR_CACHE_PREFIXES = [SHELL_CACHE_PREFIX, ASSET_CACHE_PREFIX, "threshold-api-"];

/** Set on every response the worker answers from its API cache: "offline" (stale copy) or "miss" (no copy). */
export const CACHE_HEADER = "X-Threshold-Cache";
/** ISO time the cached copy was fetched from the network. */
export const CACHED_AT_HEADER = "X-Threshold-Cached-At";
/** postMessage type sent to open pages when a cached copy was served. */
export const OFFLINE_MESSAGE = "threshold:offline-response";

export const API_PREFIX = "/api/v1/";
export const MAX_API_ENTRIES = 120;

// Never stored: admin pages, alert sign-ups/unsubscribes, payment status and anything auth-like.
const NEVER_CACHE_SEGMENTS = ["admin", "alerts", "solana-pay", "stripe", "payments", "payment-intent", "webhook", "webhooks", "auth", "subscribe", "unsubscribe"];
const SECRET_PARAM = /^(token|access_token|id_token|refresh_token|auth|authorization|key|api_key|apikey|secret|signature|sig|password|code|session|session_id|jwt)$/i;
const SECRET_HEADERS = ["authorization", "x-admin-token", "x-api-key", "cookie"];

function readHeader(headers, name) {
  if (!headers) return null;
  if (typeof headers.get === "function") return headers.get(name);
  const key = Object.keys(headers).find((k) => k.toLowerCase() === name.toLowerCase());
  return key ? headers[key] : null;
}

/** Origin of an absolute http(s) URL, or null (relative, empty or malformed). */
export function originOf(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  try {
    const url = new URL(value.trim());
    return url.protocol === "http:" || url.protocol === "https:" ? url.origin : null;
  } catch {
    return null;
  }
}

/** True when the URL or the request headers carry anything that looks like a credential. */
export function hasSecret(url, headers) {
  for (const [name, value] of url.searchParams) {
    if (SECRET_PARAM.test(name) || /token/i.test(name)) return true;
    if (/^(sk|pk|rk)_(test|live)_/.test(value) || /^Bearer\s/i.test(value)) return true;
  }
  if (/token|secret/i.test(url.pathname)) return true;
  if (url.username || url.password) return true;
  return SECRET_HEADERS.some((h) => {
    const v = readHeader(headers, h);
    return v != null && v !== "";
  });
}

function isNeverCachedApiPath(pathname) {
  const segments = pathname.slice(API_PREFIX.length).toLowerCase().split("/");
  return segments.some((s) => NEVER_CACHE_SEGMENTS.includes(s));
}

/**
 * Decide how the worker handles one request.
 *   "navigate"    : network first, cached index.html when offline (SPA shell)
 *   "api"         : network first, cached JSON copy when offline or the API is down
 *   "static"      : cache first (hashed build assets, icons, manifest)
 *   "passthrough" : the worker does not touch it
 *
 * @param {{method?: string, url: string, mode?: string, headers?: object}} request
 * @param {{origin: string, apiOrigin?: string|null}} config
 */
export function routeRequest(request, config) {
  const method = String(request?.method || "GET").toUpperCase();
  if (method !== "GET") return "passthrough";

  let url;
  try {
    url = new URL(request.url, config.origin);
  } catch {
    return "passthrough";
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return "passthrough";
  if (hasSecret(url, request.headers)) return "passthrough";

  const sameOrigin = url.origin === config.origin;
  const apiHost = sameOrigin || (config.apiOrigin && url.origin === config.apiOrigin);

  if (apiHost && url.pathname.startsWith(API_PREFIX)) {
    return isNeverCachedApiPath(url.pathname) ? "passthrough" : "api";
  }
  if (!sameOrigin) return "passthrough";

  if (request.mode === "navigate") {
    // /embed/ is framed by other sites and has its own framing headers: leave it to the network.
    if (url.pathname.startsWith("/embed/") || url.pathname.startsWith("/api/")) return "passthrough";
    return "navigate";
  }
  if (url.pathname === "/sw.js" || url.pathname === "/sw-manifest.json") return "passthrough";
  if (url.pathname.startsWith("/api/") || url.pathname === "/health") return "passthrough";
  return "static";
}

/** Only successful JSON responses that the server did not mark no-store are kept. */
export function isCacheableApiResponse(response) {
  if (!response || response.status !== 200 || response.type === "opaque" || response.type === "error") return false;
  const type = String(readHeader(response.headers, "content-type") || "").toLowerCase();
  if (!type.includes("json")) return false;
  const cc = String(readHeader(response.headers, "cache-control") || "").toLowerCase();
  if (cc.includes("no-store") || cc.includes("private")) return false;
  return readHeader(response.headers, "set-cookie") == null;
}

/** API cache key: the URL without its fragment (query kept, since it selects the data). */
export function apiCacheKey(url) {
  const u = new URL(url);
  u.hash = "";
  return u.toString();
}

/** Copy of headers with the fetch time stamped on, for the stored copy. */
export function stampHeaders(headers, cachedAt) {
  const out = new Headers(headers);
  out.set(CACHED_AT_HEADER, cachedAt);
  return out;
}

/** Headers for a stored copy served in place of the network response. */
export function offlineHeaders(headers) {
  const out = new Headers(headers);
  out.set(CACHE_HEADER, "offline");
  return out;
}

/** Names of caches to delete on activate: ours, but not the current version's. */
export function staleCaches(names, version) {
  const keep = new Set([SHELL_CACHE_PREFIX + version, ASSET_CACHE_PREFIX + version, API_CACHE]);
  return names.filter((n) => OUR_CACHE_PREFIXES.some((p) => n.startsWith(p)) && !keep.has(n));
}

/** Precache URLs from sw-manifest.json, kept to same-origin paths. */
export function precacheUrls(manifest) {
  const list = Array.isArray(manifest?.precache) ? manifest.precache : [];
  return [...new Set(list.filter((p) => typeof p === "string" && p.startsWith("/") && !p.startsWith("//")))];
}
