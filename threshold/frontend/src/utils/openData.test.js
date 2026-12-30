import { describe, expect, it } from "vitest";

import { API_URL } from "../config";
import { exportAllUrl, feedUrls, regionExportUrl, regionMetaUrl } from "./openData";

describe("open data URLs", () => {
  it("builds feed and export-all URLs on the API base", () => {
    expect(feedUrls()).toEqual({
      json: `${API_URL}/api/v1/feeds/status.json`,
      rss: `${API_URL}/api/v1/feeds/status.rss`,
    });
    expect(exportAllUrl()).toBe(`${API_URL}/api/v1/export/all.zip`);
  });

  it("encodes the region id and only passes real-looking date filters", () => {
    expect(regionExportUrl("great_barrier_reef")).toBe(`${API_URL}/api/v1/export/regions/great_barrier_reef.csv`);
    expect(regionExportUrl("a/b c", "json")).toBe(`${API_URL}/api/v1/export/regions/a%2Fb%20c.json`);
    expect(regionExportUrl("x", "exe")).toBe(`${API_URL}/api/v1/export/regions/x.csv`);
    expect(regionExportUrl("x", "csv", { from: "2026-01-01", to: "2026-02-01" })).toBe(
      `${API_URL}/api/v1/export/regions/x.csv?from=2026-01-01&to=2026-02-01`
    );
    expect(regionExportUrl("x", "csv", { from: "yesterday&admin=1" })).toBe(`${API_URL}/api/v1/export/regions/x.csv`);
    expect(regionMetaUrl("x")).toBe(`${API_URL}/api/v1/export/regions/x/meta.json`);
  });
});
