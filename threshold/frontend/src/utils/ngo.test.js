import { describe, expect, it, vi } from "vitest";

import {
  NGO_SESSION_KEY,
  buildRegistrationMessage,
  buildSignInMessage,
  clearNgoSession,
  downloadDonationsCsv,
  getNgoSession,
  isHttpUrl,
  ngoApi,
  normalizeEin,
  setNgoSession,
  validateNgoForm,
} from "./ngo";

const future = () => new Date(Date.now() + 10 * 60_000).toISOString();

describe("ngo utils", () => {
  it("builds the exact messages the backend checks", () => {
    expect(buildRegistrationMessage({ ein: "52-1693387", wallet: "W", nonce: "n1", issued: "2026-12-30T10:00:00.000Z" })).toBe(
      "THRESHOLD NGO registration\nein:52-1693387\nwallet:W\nnonce:n1\nissued:2026-12-30T10:00:00.000Z"
    );
    expect(buildSignInMessage({ wallet: "W", nonce: "n1", issued: "t" })).toBe("THRESHOLD NGO sign-in\nwallet:W\nnonce:n1\nissued:t");
    expect(() => buildSignInMessage({ wallet: "W\nX", nonce: "n", issued: "t" })).toThrow(/single line/);
  });

  it("normalises EINs and checks the form like the server", () => {
    expect(normalizeEin("521693387")).toBe("52-1693387");
    expect(normalizeEin("52-1693387")).toBe("52-1693387");
    expect(normalizeEin("12-345")).toBeNull();
    expect(isHttpUrl("https://www.worldwildlife.org")).toBe(true);
    for (const bad of ["ftp://x.org", "https://localhost", "not a url", ""]) expect(isHttpUrl(bad)).toBe(false);

    const errors = validateNgoForm({ legal_name: "ab", ein: "1", website: "x", regions: [], contact_email: "nope", description: "x".repeat(1001) });
    expect(Object.keys(errors).sort()).toEqual(["contact_email", "description", "ein", "legal_name", "regions", "website"]);
    expect(
      validateNgoForm({ legal_name: "World Wildlife Fund", ein: "52-1693387", website: "https://www.worldwildlife.org", regions: ["great_barrier_reef"], contact_email: "" })
    ).toEqual({});
  });

  it("keeps the session in sessionStorage only and drops it once expired", () => {
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: "ngo_1" });
    expect(getNgoSession()).toMatchObject({ token: "tok", ngo_id: "ngo_1" });
    expect(window.localStorage.length).toBe(0);
    setNgoSession({ token: "tok", expires_at: "2020-01-01T00:00:00Z", ngo_id: "ngo_1" });
    expect(getNgoSession()).toBeNull();
    expect(window.sessionStorage.getItem(NGO_SESSION_KEY)).toBeNull();
    window.sessionStorage.setItem(NGO_SESSION_KEY, "{not json");
    expect(getNgoSession()).toBeNull();
    setNgoSession({ token: "tok", expires_at: future(), ngo_id: "ngo_1" });
    clearNgoSession();
    expect(getNgoSession()).toBeNull();
  });

  it("sends the session as a bearer header, never in the URL", async () => {
    setNgoSession({ token: "secret-token", expires_at: future(), ngo_id: "ngo_1" });
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    await ngoApi.dashboard();
    await ngoApi.update({ description: "x" });
    for (const [url, init] of fetchMock.mock.calls) {
      expect(url).not.toContain("secret-token");
      expect(init.headers.Authorization).toBe("Bearer secret-token");
    }
    expect(fetchMock.mock.calls[1][1].method).toBe("PATCH");
  });

  it("downloads the CSV with the bearer header and reports errors", async () => {
    const session = { token: "tok", expires_at: future(), ngo_id: "ngo_1" };
    const fetchImpl = vi.fn(async () => new Response("date,kind\n", { status: 200, headers: { "Content-Type": "text/csv" } }));
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const blob = await downloadDonationsCsv(session, { fetchImpl });
    expect(await blob.text()).toBe("date,kind\n");
    expect(fetchImpl.mock.calls[0][0]).toMatch(/\/api\/v1\/ngos\/me\/donations\.csv$/);
    expect(fetchImpl.mock.calls[0][1].headers.Authorization).toBe("Bearer tok");
    expect(click).toHaveBeenCalled();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:x");

    const failing = vi.fn(async () => new Response(JSON.stringify({ detail: "session expired; sign in again" }), { status: 401 }));
    await expect(downloadDonationsCsv(session, { fetchImpl: failing })).rejects.toMatchObject({ status: 401, message: "session expired; sign in again" });
  });
});
