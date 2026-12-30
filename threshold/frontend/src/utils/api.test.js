import { describe, expect, it, vi } from "vitest";
import { api, request } from "./api";

describe("request", () => {
  it("keeps Content-Type when the caller passes its own headers", async () => {
    const fetchMock = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await request("/api/v1/x", { method: "POST", body: "{}", headers: { "X-Trace": "1" } });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8000/api/v1/x");
    expect(init.method).toBe("POST");
    expect(init.headers).toMatchObject({ "Content-Type": "application/json", "X-Trace": "1" });
  });

  it("surfaces the API's detail message and status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ detail: "Funding round not found" }), { status: 404 }))
    );
    await expect(api.getFundingRound("nope")).rejects.toMatchObject({ message: "Funding round not found", status: 404 });
  });

  it("calls list routes without a trailing slash", async () => {
    const fetchMock = vi.fn(async () => new Response("[]", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    await api.getRegions();
    await api.getTriage("sort_by=current_score");
    await api.getTsunamis();
    expect(fetchMock.mock.calls.map(([u]) => u)).toEqual([
      "http://localhost:8000/api/v1/regions",
      "http://localhost:8000/api/v1/triage?sort_by=current_score",
      "http://localhost:8000/api/v1/tsunamis",
    ]);
  });
});
