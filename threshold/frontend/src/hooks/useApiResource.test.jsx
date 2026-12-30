import { describe, expect, it, vi } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import { useApiResource } from "./useApiResource";

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("useApiResource", () => {
  it("loads data and applies the transform", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse([{ v: 1 }, { v: 2 }])));
    const { result } = renderHook(() =>
      useApiResource({ endpoint: "/api/v1/things", transform: (rows) => rows.map((r) => r.v * 10) })
    );
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.data).toEqual([10, 20]);
    expect(result.current.source).toBe("live");
    expect(result.current.error).toBeNull();
  });

  it("reports errors and uses the fallback data", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ detail: "boom" }, 500)));
    const { result } = renderHook(() => useApiResource({ endpoint: "/api/v1/broken", fallbackData: [] }));
    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.error).toBeInstanceOf(Error);
    expect(result.current.error.message).toBe("boom");
    expect(result.current.data).toEqual([]);
    expect(result.current.isFallback).toBe(true);
  });

  it("resets data when the endpoint changes instead of showing the old endpoint's data", async () => {
    let resolveB;
    vi.stubGlobal(
      "fetch",
      vi.fn((url) => {
        if (String(url).endsWith("/a")) return Promise.resolve(jsonResponse({ name: "A" }));
        return new Promise((resolve) => {
          resolveB = () => resolve(jsonResponse({ name: "B" }));
        });
      })
    );

    const { result, rerender } = renderHook(({ endpoint }) => useApiResource({ endpoint }), {
      initialProps: { endpoint: "/api/v1/a" },
    });
    await waitFor(() => expect(result.current.data).toEqual({ name: "A" }));

    rerender({ endpoint: "/api/v1/b" });
    await waitFor(() => expect(result.current.loading).toBe(true));
    expect(result.current.data).toBeUndefined();

    resolveB();
    await waitFor(() => expect(result.current.data).toEqual({ name: "B" }));
  });

  it("does nothing when disabled", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { result } = renderHook(() => useApiResource({ endpoint: "/api/v1/x", enabled: false }));
    await waitFor(() => expect(result.current.source).toBe("disabled"));
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
