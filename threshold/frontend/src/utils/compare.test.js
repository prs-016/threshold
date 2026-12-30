import { describe, expect, it } from "vitest";
import {
  COMPARE_SERIES,
  MAX_COMPARE,
  buildChart,
  dateValue,
  downsample,
  nearestValues,
  parseRegionIds,
  seriesPoints,
  seriesTable,
} from "./compare";

describe("parseRegionIds", () => {
  it("trims, de-duplicates and caps at four", () => {
    expect(parseRegionIds(" a, b,,a ,c,d,e")).toEqual(["a", "b", "c", "d"]);
    expect(parseRegionIds("")).toEqual([]);
    expect(parseRegionIds(null)).toEqual([]);
    expect(MAX_COMPARE).toBe(4);
  });
});

describe("series helpers", () => {
  const rows = [
    { date: "2026-12-02", threshold_proximity_score: 8 },
    { date: "2026-12-01", threshold_proximity_score: 7.5 },
    { date: "2026-12-03", threshold_proximity_score: null },
    { date: "bad", threshold_proximity_score: 6 },
  ];

  it("keeps only measured, dated points, oldest first (null is never 0)", () => {
    const pts = seriesPoints(rows, "threshold_proximity_score");
    expect(pts.map((p) => p.value)).toEqual([7.5, 8]);
    expect(pts[0].date).toBe("2026-12-01");
    expect(seriesPoints(null, "x")).toEqual([]);
  });

  it("parses plain dates as UTC", () => {
    expect(dateValue("2026-12-01")).toBe(Date.UTC(2026, 11, 1));
    expect(dateValue(null)).toBeNull();
  });

  it("downsamples but keeps the newest point", () => {
    const many = Array.from({ length: 1000 }, (_, i) => ({ t: i, value: i }));
    const out = downsample(many, 100);
    expect(out).toHaveLength(100);
    expect(out.at(-1)).toEqual({ t: 999, value: 999 });
  });

  it("returns null for a chart with no points", () => {
    expect(buildChart([{ id: "a", points: [] }])).toBeNull();
    expect(buildChart([])).toBeNull();
  });

  it("builds shared scales; flat or single-point series do not divide by zero", () => {
    const a = seriesPoints(rows, "threshold_proximity_score");
    const chart = buildChart([
      { id: "a", points: a },
      { id: "b", points: [{ t: dateValue("2026-12-02"), date: "2026-12-02", value: 8 }] },
      { id: "c", points: [] },
    ]);
    expect(chart.lines).toHaveLength(3);
    expect(chart.lines[0].path.startsWith("M")).toBe(true);
    expect(chart.lines[2].count).toBe(0);
    expect(chart.lines[2].last).toBeNull();
    const single = buildChart([{ id: "x", points: [{ t: 0, date: "1970-01-01", value: 5 }] }]);
    expect(Number.isFinite(single.lines[0].last.cx)).toBe(true);
    expect(Number.isFinite(single.lines[0].last.cy)).toBe(true);
  });

  it("table rows join series by date and leave gaps empty", () => {
    const table = seriesTable([
      { id: "a", points: [{ t: 1, date: "d1", value: 1 }, { t: 2, date: "d2", value: 2 }] },
      { id: "b", points: [{ t: 2, date: "d2", value: 5 }] },
    ]);
    expect(table).toEqual([
      { t: 1, date: "d1", values: { a: 1 } },
      { t: 2, date: "d2", values: { a: 2, b: 5 } },
    ]);
  });

  it("nearest values per series for the hover readout", () => {
    const out = nearestValues(
      [
        { id: "a", points: [{ t: 1, value: 1 }, { t: 10, value: 2 }] },
        { id: "b", points: [] },
      ],
      8
    );
    expect(out[0].point.value).toBe(2);
    expect(out[1].point).toBeNull();
  });

  it("has four distinct series styles (colour and dash)", () => {
    expect(new Set(COMPARE_SERIES.map((s) => s.color)).size).toBe(4);
    expect(new Set(COMPARE_SERIES.map((s) => s.dash)).size).toBe(4);
  });
});
