import { describe, expect, it } from "vitest";

import {
  coverageLabel,
  formatAlertLevel,
  formatCount,
  formatDate,
  formatMoney,
  formatMultiplier,
  formatPercent,
  formatScore,
  isNum,
  numOrNull,
  safeHttpUrl,
  sourceLabel,
  urlHost,
} from "./format";

describe("null-safe formatters", () => {
  it("never turn a missing value into NaN, 'null' or $0", () => {
    for (const v of [null, undefined, "", NaN, "abc"]) {
      expect(formatScore(v)).toBe("No data");
      expect(formatMoney(v)).toBe("—");
      expect(formatPercent(v)).toBe("—");
      expect(formatCount(v)).toBe("—");
      expect(formatMultiplier(v)).toBe("—");
      expect(coverageLabel(v)).toBeNull();
      expect(numOrNull(v)).toBeNull();
    }
  });

  it("formats real values, including 0", () => {
    expect(formatScore(0)).toBe("0.0");
    expect(formatScore(8.44)).toBe("8.4");
    expect(formatPercent(0.62)).toBe("62%");
    expect(coverageLabel(0.62)).toBe("Data coverage 62%");
    expect(formatMultiplier(7.5)).toBe("7.5x");
    expect(formatMultiplier(15)).toBe("15x");
    expect(formatCount(1200)).toBe("1,200");
    expect(isNum(0)).toBe(true);
    expect(isNum(false)).toBe(false);
  });

  it("maps alert_level no_data to 'No data'", () => {
    expect(formatAlertLevel("no_data")).toBe("No data");
    expect(formatAlertLevel("critical")).toBe("Critical");
    expect(formatAlertLevel(null, null)).toBe("—");
  });

  it("formats dates in UTC so the day never shifts", () => {
    expect(formatDate("2026-12-28")).toBe("Dec 28, 2026");
    expect(formatDate("2026-12-29T06:00:00Z")).toBe("Dec 29, 2026");
    expect(formatDate("2026-12-29T06:00:00")).toBe("Dec 29, 2026");
    expect(formatDate(null)).toBe("—");
    expect(formatDate("not a date")).toBe("—");
  });
});

describe("links", () => {
  it("only allows http(s) URLs", () => {
    expect(safeHttpUrl("https://coralreefwatch.noaa.gov/x")).toBe("https://coralreefwatch.noaa.gov/x");
    expect(safeHttpUrl("http://example.org")).toBe("http://example.org/");
    expect(safeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(safeHttpUrl("data:text/html,hi")).toBeNull();
    expect(safeHttpUrl("ftp://x.org")).toBeNull();
    expect(safeHttpUrl(null)).toBeNull();
    expect(urlHost("https://www.abc.net.au/news")).toBe("abc.net.au");
  });

  it("names stored source keys", () => {
    expect(sourceLabel("noaa_crw:gbr_north,gbr_south")).toBe("NOAA Coral Reef Watch");
    expect(sourceLabel("snapshot:open_meteo_marine")).toBe("Open-Meteo Marine (snapshot)");
    expect(sourceLabel("something_new")).toBe("something_new");
    expect(sourceLabel(null)).toBeNull();
  });
});
