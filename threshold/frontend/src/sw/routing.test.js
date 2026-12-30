// @vitest-environment node
import { describe, expect, it } from "vitest";

import {
  API_CACHE,
  apiCacheKey,
  hasSecret,
  isCacheableApiResponse,
  originOf,
  precacheUrls,
  routeRequest,
  staleCaches,
} from "./routing.js";

const cfg = { origin: "https://threshold.example", apiOrigin: "https://api.threshold.example" };
const route = (url, extra = {}) => routeRequest({ method: "GET", url, ...extra }, cfg);

describe("service worker routing", () => {
  it("caches public API GETs on the app origin and the configured API origin", () => {
    expect(route("https://threshold.example/api/v1/regions")).toBe("api");
    expect(route("https://api.threshold.example/api/v1/regions/great_barrier_reef/score")).toBe("api");
    expect(route("https://api.threshold.example/api/v1/triage?sort=score")).toBe("api");
    expect(route("/api/v1/funding/gap")).toBe("api"); // relative resolves against the app origin
  });

  it("never caches POST or other writes", () => {
    for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
      expect(routeRequest({ method, url: "https://api.threshold.example/api/v1/funding/rounds/1/contribute" }, cfg)).toBe("passthrough");
    }
  });

  it("never caches admin, alerts, Solana Pay or payment endpoints", () => {
    for (const path of [
      "/api/v1/admin/data-sources",
      "/api/v1/alerts/status",
      "/api/v1/alerts/unsubscribe/abc",
      "/api/v1/funding/solana-pay/REF123",
      "/api/v1/funding/rounds/1/solana-pay",
      "/api/v1/stripe/config",
      "/api/v1/payments/intent",
    ]) {
      expect(route(`https://api.threshold.example${path}`)).toBe("passthrough");
    }
  });

  it("never caches a URL or request that carries a token or credential", () => {
    expect(route("https://api.threshold.example/api/v1/regions?token=abc")).toBe("passthrough");
    expect(route("https://api.threshold.example/api/v1/regions?access_token=abc")).toBe("passthrough");
    expect(route("https://api.threshold.example/api/v1/regions?unsubscribe_token=x")).toBe("passthrough");
    expect(route("https://api.threshold.example/api/v1/regions?key=sk_test_123")).toBe("passthrough");
    expect(route("https://api.threshold.example/api/v1/regions", { headers: { Authorization: "Bearer x" } })).toBe("passthrough");
    expect(route("https://api.threshold.example/api/v1/regions", { headers: new Headers({ "X-Admin-Token": "s" }) })).toBe("passthrough");
    expect(hasSecret(new URL("https://u:p@api.threshold.example/api/v1/regions"), {})).toBe(true);
    expect(hasSecret(new URL("https://api.threshold.example/api/v1/regions?limit=5"), {})).toBe(false);
  });

  it("leaves other origins alone, including an API path on an unknown host", () => {
    expect(route("https://evil.example/api/v1/regions")).toBe("passthrough");
    expect(route("https://fonts.googleapis.com/css2?family=Inter")).toBe("passthrough");
    expect(route("https://raw.githubusercontent.com/x/earth.jpg")).toBe("passthrough");
    expect(routeRequest({ url: "https://other.example/api/v1/regions" }, { origin: cfg.origin, apiOrigin: null })).toBe("passthrough");
  });

  it("serves the SPA shell for navigations, but not for /embed/ (framed by other sites)", () => {
    expect(route("https://threshold.example/region/great_barrier_reef", { mode: "navigate" })).toBe("navigate");
    expect(route("https://threshold.example/", { mode: "navigate" })).toBe("navigate");
    expect(route("https://threshold.example/embed/great_barrier_reef", { mode: "navigate" })).toBe("passthrough");
  });

  it("cache-first for build output; sw.js, its manifest and /health go to the network", () => {
    expect(route("https://threshold.example/assets/index-abc.js")).toBe("static");
    expect(route("https://threshold.example/icons/icon-192.png")).toBe("static");
    expect(route("https://threshold.example/sw.js")).toBe("passthrough");
    expect(route("https://threshold.example/sw-manifest.json?v=1")).toBe("passthrough");
    expect(route("https://threshold.example/health")).toBe("passthrough");
    expect(route("chrome-extension://abc/x.js")).toBe("passthrough");
  });

  it("only stores 200 JSON responses the server allows to be stored", () => {
    const res = (status, headers) => ({ status, type: "cors", headers: new Headers(headers) });
    expect(isCacheableApiResponse(res(200, { "content-type": "application/json" }))).toBe(true);
    expect(isCacheableApiResponse(res(200, { "content-type": "text/html" }))).toBe(false);
    expect(isCacheableApiResponse(res(404, { "content-type": "application/json" }))).toBe(false);
    expect(isCacheableApiResponse(res(200, { "content-type": "application/json", "cache-control": "no-store" }))).toBe(false);
    expect(isCacheableApiResponse(res(200, { "content-type": "application/json", "cache-control": "private, max-age=0" }))).toBe(false);
    expect(isCacheableApiResponse({ status: 0, type: "opaque", headers: new Headers() })).toBe(false);
  });

  it("deletes only older versions of our caches on activate", () => {
    const names = ["threshold-shell-old", "threshold-shell-new", "threshold-assets-old", "threshold-assets-new", API_CACHE, "threshold-api-v0", "someone-else"];
    expect(staleCaches(names, "new")).toEqual(["threshold-shell-old", "threshold-assets-old", "threshold-api-v0"]);
  });

  it("helpers: origins, cache keys, precache list", () => {
    expect(originOf("https://api.example.com/base/")).toBe("https://api.example.com");
    expect(originOf("")).toBeNull();
    expect(originOf("/relative")).toBeNull();
    expect(originOf("ftp://x")).toBeNull();
    expect(apiCacheKey("https://a.example/api/v1/regions?x=1#frag")).toBe("https://a.example/api/v1/regions?x=1");
    expect(precacheUrls({ precache: ["/index.html", "/index.html", "//evil.example/x", "https://evil.example/y", 5, "/assets/a.js"] })).toEqual([
      "/index.html",
      "/assets/a.js",
    ]);
    expect(precacheUrls(null)).toEqual([]);
  });
});
