// @vitest-environment node
// Runs the real service worker code (src/sw/sw.js and strategies.js) in node
// with an in-memory CacheStorage and a fake network: no browser, no sockets.
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FakeCacheStorage } from "../test/fakeCaches";
import { API_CACHE, CACHED_AT_HEADER, CACHE_HEADER, OFFLINE_MESSAGE, SHELL_CACHE_PREFIX } from "./routing.js";
import { apiNetworkFirst, handleFetch, navigateNetworkFirst, staticCacheFirst } from "./strategies.js";

const ORIGIN = "https://threshold.example";
const API = "https://api.threshold.example";
const json = (body, init = {}) =>
  new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" }, ...init });

function makeDeps(overrides = {}) {
  return {
    caches: new FakeCacheStorage(),
    fetch: vi.fn(async () => json({ ok: true })),
    version: "v1",
    origin: ORIGIN,
    apiOrigin: API,
    now: () => new Date("2026-12-30T12:00:00Z"),
    notify: vi.fn(),
    ...overrides,
  };
}

describe("API: network first with an offline copy", () => {
  it("returns the network response and stores a stamped copy", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => json([{ id: "gbr" }])) });
    const res = await apiNetworkFirst(new Request(`${API}/api/v1/regions`), deps);
    expect(await res.json()).toEqual([{ id: "gbr" }]);
    expect(res.headers.get(CACHE_HEADER)).toBeNull();
    const stored = await (await deps.caches.open(API_CACHE)).match(`${API}/api/v1/regions`);
    expect(stored.headers.get(CACHED_AT_HEADER)).toBe("2026-12-30T12:00:00.000Z");
  });

  it("serves the stored copy flagged offline when the network fails, and tells open pages", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => json([{ id: "gbr", score: 8.4 }])) });
    await apiNetworkFirst(new Request(`${API}/api/v1/regions`), deps);

    deps.fetch = vi.fn(async () => { throw new TypeError("Failed to fetch"); });
    const res = await apiNetworkFirst(new Request(`${API}/api/v1/regions`), deps);
    expect(res.status).toBe(200);
    expect(res.headers.get(CACHE_HEADER)).toBe("offline");
    expect(res.headers.get(CACHED_AT_HEADER)).toBe("2026-12-30T12:00:00.000Z");
    expect(await res.json()).toEqual([{ id: "gbr", score: 8.4 }]);
    expect(deps.notify).toHaveBeenCalledWith({ type: OFFLINE_MESSAGE, url: `${API}/api/v1/regions`, cachedAt: "2026-12-30T12:00:00.000Z" });
  });

  it("falls back to the copy on a 5xx, but passes a 4xx through", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => json({ v: 1 })) });
    await apiNetworkFirst(new Request(`${API}/api/v1/triage`), deps);
    deps.fetch = vi.fn(async () => new Response("bad gateway", { status: 502 }));
    expect((await apiNetworkFirst(new Request(`${API}/api/v1/triage`), deps)).headers.get(CACHE_HEADER)).toBe("offline");
    deps.fetch = vi.fn(async () => json({ detail: "not found" }, { status: 404 }));
    const res = await apiNetworkFirst(new Request(`${API}/api/v1/triage`), deps);
    expect(res.status).toBe(404);
    expect(res.headers.get(CACHE_HEADER)).toBeNull();
  });

  it("answers 503 JSON flagged 'miss' when offline with nothing saved", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => { throw new TypeError("offline"); }) });
    const res = await apiNetworkFirst(new Request(`${API}/api/v1/funding/gap`), deps);
    expect(res.status).toBe(503);
    expect(res.headers.get(CACHE_HEADER)).toBe("miss");
    expect((await res.json()).offline).toBe(true);
  });

  it("does not store non-JSON or no-store responses", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => new Response("<html>", { status: 200, headers: { "Content-Type": "text/html" } })) });
    await apiNetworkFirst(new Request(`${API}/api/v1/regions`), deps);
    deps.fetch = vi.fn(async () => json({}, { headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } }));
    await apiNetworkFirst(new Request(`${API}/api/v1/health`), deps);
    expect(await (await deps.caches.open(API_CACHE)).keys()).toHaveLength(0);
  });
});

describe("navigation and static files", () => {
  it("navigations go to the network, and to the precached index.html when offline", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => { throw new TypeError("offline"); }) });
    const shell = await deps.caches.open(`${SHELL_CACHE_PREFIX}v1`);
    await shell.put(`${ORIGIN}/index.html`, new Response("<div id=root>", { status: 200 }));
    const res = await navigateNetworkFirst(new Request(`${ORIGIN}/region/gbr`), deps);
    expect(await res.text()).toBe("<div id=root>");
  });

  it("static: precache hit first, then runtime-caches hashed /assets/ chunks after first use", async () => {
    const deps = makeDeps({ fetch: vi.fn(async () => new Response("globe-chunk", { status: 200 })) });
    const req = () => new Request(`${ORIGIN}/assets/globe.gl-abc.js`);
    expect(await (await staticCacheFirst(req(), deps)).text()).toBe("globe-chunk");
    expect(await (await staticCacheFirst(req(), deps)).text()).toBe("globe-chunk");
    expect(deps.fetch).toHaveBeenCalledTimes(1);
  });

  it("handleFetch returns null for requests the worker must not touch", () => {
    const deps = makeDeps();
    expect(handleFetch(new Request(`${API}/api/v1/regions`, { method: "POST", body: "{}" }), deps)).toBeNull();
    expect(handleFetch(new Request(`${API}/api/v1/admin/rescore`), deps)).toBeNull();
    expect(handleFetch(new Request(`${API}/api/v1/regions?token=x`), deps)).toBeNull();
    expect(handleFetch(new Request(`${API}/api/v1/regions`), deps)).toBeInstanceOf(Promise);
  });
});

describe("sw.js event wiring", () => {
  let handlers;
  let fakeSelf;

  beforeEach(async () => {
    vi.resetModules();
    handlers = {};
    fakeSelf = {
      location: { origin: ORIGIN },
      addEventListener: (type, fn) => { handlers[type] = fn; },
      skipWaiting: vi.fn(),
      clients: { claim: vi.fn(async () => {}), matchAll: vi.fn(async () => []) },
    };
    vi.stubGlobal("self", fakeSelf);
    vi.stubGlobal("caches", new FakeCacheStorage());
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input) => {
        const url = typeof input === "string" ? input : input.url;
        if (url.includes("sw-manifest.json")) return json({ version: "x", precache: ["/index.html", "/assets/index.js"] });
        return json({ live: true });
      })
    );
    await import("./sw.js");
  });

  const extendable = () => {
    const pending = [];
    return { waitUntil: (p) => pending.push(p), done: () => Promise.all(pending) };
  };

  it("install precaches the manifest list; activate drops old caches and claims pages", async () => {
    await caches.open("threshold-shell-old-version");
    const install = extendable();
    handlers.install(install);
    await install.done();
    const shellName = (await caches.keys()).find((n) => n.startsWith(SHELL_CACHE_PREFIX) && n !== "threshold-shell-old-version");
    const shell = await caches.open(shellName);
    expect((await shell.keys()).map((r) => new URL(r.url).pathname)).toEqual(["/index.html", "/assets/index.js"]);

    const activate = extendable();
    handlers.activate(activate);
    await activate.done();
    expect(await caches.has("threshold-shell-old-version")).toBe(false);
    expect(await caches.has(shellName)).toBe(true);
    expect(fakeSelf.clients.claim).toHaveBeenCalled();
  });

  it("fetch responds for API GETs and stays out of POSTs; SKIP_WAITING activates the new worker", async () => {
    let responded = null;
    handlers.fetch({ request: new Request(`${ORIGIN}/api/v1/regions`), respondWith: (p) => { responded = p; } });
    expect(await (await responded).json()).toEqual({ live: true });

    responded = null;
    handlers.fetch({ request: new Request(`${ORIGIN}/api/v1/regions`, { method: "POST", body: "{}" }), respondWith: (p) => { responded = p; } });
    expect(responded).toBeNull();

    handlers.message({ data: { type: "SKIP_WAITING" } });
    expect(fakeSelf.skipWaiting).toHaveBeenCalled();
  });
});
