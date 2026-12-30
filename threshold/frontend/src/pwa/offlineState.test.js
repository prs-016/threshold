import { afterEach, describe, expect, it, vi } from "vitest";

import * as routing from "../sw/routing.js";
import { request } from "../utils/api";
import {
  CACHED_AT_HEADER,
  CACHE_HEADER,
  OFFLINE_MESSAGE,
  getOfflineSnapshot,
  handleWorkerMessage,
  reportApiResponse,
  resetOfflineState,
} from "./offlineState";

afterEach(() => resetOfflineState());

const res = (headers = {}, status = 200) =>
  new Response("{}", { status, headers: { "Content-Type": "application/json", ...headers } });

describe("offline state", () => {
  it("uses the same header and message names as the service worker", () => {
    expect(CACHE_HEADER).toBe(routing.CACHE_HEADER);
    expect(CACHED_AT_HEADER).toBe(routing.CACHED_AT_HEADER);
    expect(OFFLINE_MESSAGE).toBe(routing.OFFLINE_MESSAGE);
  });

  it("tracks saved copies per URL and reports the oldest one on screen", () => {
    reportApiResponse("/api/v1/regions", res({ [CACHE_HEADER]: "offline", [CACHED_AT_HEADER]: "2026-12-29T10:00:00Z" }));
    reportApiResponse("/api/v1/triage", res({ [CACHE_HEADER]: "offline", [CACHED_AT_HEADER]: "2026-12-28T09:00:00Z" }));
    expect(getOfflineSnapshot()).toEqual({ fromCache: true, cachedAt: "2026-12-28T09:00:00Z" });
    reportApiResponse("/api/v1/triage", res());
    expect(getOfflineSnapshot()).toEqual({ fromCache: true, cachedAt: "2026-12-29T10:00:00Z" });
    reportApiResponse("/api/v1/regions", res());
    expect(getOfflineSnapshot()).toEqual({ fromCache: false, cachedAt: null });
  });

  it("a 'miss' (offline, nothing saved) does not count as saved data", () => {
    reportApiResponse("/api/v1/regions", res({ [CACHE_HEADER]: "miss" }, 503));
    expect(getOfflineSnapshot().fromCache).toBe(false);
  });

  it("accepts the worker's postMessage for cross-origin API responses", () => {
    handleWorkerMessage({ data: { type: OFFLINE_MESSAGE, url: "https://api.example/api/v1/regions", cachedAt: "2026-12-30T08:00:00Z" } });
    handleWorkerMessage({ data: { type: "something-else", url: "/x" } });
    expect(getOfflineSnapshot()).toEqual({ fromCache: true, cachedAt: "2026-12-30T08:00:00Z" });
  });

  it("utils/api.js request() reports each response", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => res({ [CACHE_HEADER]: "offline", [CACHED_AT_HEADER]: "2026-12-27T00:00:00Z" })));
    await request("/api/v1/regions");
    expect(getOfflineSnapshot()).toEqual({ fromCache: true, cachedAt: "2026-12-27T00:00:00Z" });
  });
});
