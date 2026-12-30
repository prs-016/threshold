import { describe, expect, it, vi } from "vitest";

import {
  ADMIN_TOKEN_KEY,
  adminApi,
  clearAdminToken,
  getAdminToken,
  nextTranche,
  setAdminToken,
  validateImpactScores,
  validateProgressReport,
  validateRoundForm,
} from "./adminApi";

function okFetch(body = { ok: true }) {
  return vi.fn(async () => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } }));
}

describe("admin token storage", () => {
  it("keeps the token in sessionStorage only", () => {
    setAdminToken("s3cret-token");
    expect(window.sessionStorage.getItem(ADMIN_TOKEN_KEY)).toBe("s3cret-token");
    expect(getAdminToken()).toBe("s3cret-token");
    expect(window.localStorage.length).toBe(0);
    expect(document.cookie).not.toContain("s3cret-token");
    clearAdminToken();
    expect(window.sessionStorage.getItem(ADMIN_TOKEN_KEY)).toBeNull();
    expect(getAdminToken()).toBe("");
  });
});

describe("adminApi requests", () => {
  it("sends the stored token as X-Admin-Token and never in the URL", async () => {
    const fetchMock = okFetch({ status: "accepted" });
    vi.stubGlobal("fetch", fetchMock);
    setAdminToken("s3cret-token");
    await adminApi.runIngest({ sync: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/admin\/ingest\?sync=true$/);
    expect(url).not.toContain("s3cret-token");
    expect(init.method).toBe("POST");
    expect(init.headers["X-Admin-Token"]).toBe("s3cret-token");
  });

  it("whoami uses the candidate token, not the stored one", async () => {
    const fetchMock = okFetch();
    vi.stubGlobal("fetch", fetchMock);
    setAdminToken("old");
    await adminApi.whoami("candidate");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/admin\/whoami$/);
    expect(init.headers["X-Admin-Token"]).toBe("candidate");
  });

  it("maps each write to the existing endpoint and encodes path parts", async () => {
    const fetchMock = okFetch();
    vi.stubGlobal("fetch", fetchMock);
    setAdminToken("t");
    await adminApi.disburse("round/x", 2);
    await adminApi.initRoundOnChain("round_1");
    await adminApi.fileProgressReport("round_1", { report_url: "https://example.org/r" });
    await adminApi.recordImpact("round_1", { pre_score: 40, post_score: 70 });
    await adminApi.activateWebhook("sub_1");
    await adminApi.createRound({ region_id: "r" });
    await adminApi.rescore();
    const paths = fetchMock.mock.calls.map(([u]) => new URL(u, "http://localhost").pathname);
    expect(paths).toEqual([
      "/api/v1/fund/disburse/round%2Fx/2",
      "/api/v1/admin/chain/init-round/round_1",
      "/api/v1/impact/rounds/round_1/progress-report",
      "/api/v1/impact/rounds/round_1/impact",
      "/api/v1/alerts/sub_1/activate",
      "/api/v1/fund/rounds",
      "/api/v1/admin/score-update",
    ]);
    for (const [, init] of fetchMock.mock.calls) expect(init.headers["X-Admin-Token"]).toBe("t");
  });

  it("public reads carry no admin header", async () => {
    const fetchMock = okFetch({});
    vi.stubGlobal("fetch", fetchMock);
    setAdminToken("t");
    await adminApi.getSolanaStatus();
    await adminApi.getDataSources();
    for (const [, init] of fetchMock.mock.calls) expect(init.headers["X-Admin-Token"]).toBeUndefined();
  });
});

describe("validators mirror the backend models", () => {
  const now = new Date("2026-12-30T00:00:00Z");
  it("round form", () => {
    expect(validateRoundForm({ region_id: "gbr", title: "Reef", target_amount: "5000", deadline: "2027-06-01" }, now)).toEqual({});
    const bad = validateRoundForm({ region_id: "", title: "ab", target_amount: "0", deadline: "2026-01-01" }, now);
    expect(Object.keys(bad).sort()).toEqual(["deadline", "region_id", "target_amount", "title"]);
    expect(validateRoundForm({ region_id: "g", title: "abc", target_amount: "1000000001", deadline: "2027-01-01" }, now).target_amount).toBeTruthy();
  });

  it("progress report", () => {
    expect(validateProgressReport({ report_url: "", report_hash: "" })).toMatch(/Give/);
    expect(validateProgressReport({ report_url: "ftp://x" })).toMatch(/http/);
    expect(validateProgressReport({ report_hash: "not hex!" })).toMatch(/letters or digits/);
    expect(validateProgressReport({ report_hash: "a".repeat(65) })).toMatch(/1-64/);
    expect(validateProgressReport({ report_url: "https://example.org/report.pdf" })).toBeNull();
    expect(validateProgressReport({ report_hash: "abc123" })).toBeNull();
  });

  it("impact scores", () => {
    expect(validateImpactScores({ pre_score: "40", post_score: "70" })).toBeNull();
    expect(validateImpactScores({ pre_score: "", post_score: "70" })).toMatch(/Before/);
    expect(validateImpactScores({ pre_score: "40", post_score: "101" })).toMatch(/After/);
    expect(validateImpactScores({ pre_score: "4.5", post_score: "7" })).toMatch(/whole number/);
  });

  it("next tranche", () => {
    expect(nextTranche({ tranches: [{ index: 1, released: true }, { index: 2, released: false }, { index: 3, released: false }] })).toBe(2);
    expect(nextTranche({ tranches: [{ index: 1, released: true }, { index: 2, released: true }, { index: 3, released: true }] })).toBeNull();
    expect(nextTranche(null)).toBeNull();
  });
});
