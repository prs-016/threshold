import { describe, expect, it } from "vitest";

import { chartGeometry, dayNumber, leadText } from "./backtest";

const crossing = (over) => ({ threshold: 5, crossed: true, first_crossed: "2016-01-10", lead_days: 51, above_at_window_start: false, ...over });

describe("leadText", () => {
  it("words each case", () => {
    expect(leadText(crossing(), "ok")).toBe("51 days before onset");
    expect(leadText(crossing({ lead_days: 1 }), "ok")).toBe("1 day before onset");
    expect(leadText(crossing({ lead_days: 0 }), "ok")).toBe("On the onset day");
    expect(leadText(crossing({ lead_days: 180, above_at_window_start: true }), "ok")).toMatch(/^At least 180 days/);
    expect(leadText(crossing({ crossed: false, lead_days: null }), "ok")).toBe("Not reached before onset");
    expect(leadText(crossing(), "no_history")).toBe("No data");
    expect(leadText(null, "ok")).toBe("No data");
  });
});

describe("chartGeometry", () => {
  const base = {
    window_start: "2016-01-01",
    onset_date: "2016-01-06",
    event_end_date: "2016-01-11",
    watch: crossing({ first_crossed: "2016-01-03", lead_days: 3 }),
    critical: { threshold: 7, crossed: false, first_crossed: null, lead_days: null },
    series: [
      { date: "2016-01-01", score: 2, dhw: 0 },
      { date: "2016-01-02", score: 4, dhw: 2 },
      { date: "2016-01-03", score: 6, dhw: 4 },
      // 2016-01-04 missing: the lines must break here
      { date: "2016-01-05", score: 7, dhw: null },
      { date: "2016-01-06", score: 8, dhw: 20 },
    ],
  };

  it("scales dates and both axes, breaks lines at gaps and nulls", () => {
    const g = chartGeometry(base, { width: 140, height: 120, pad: { l: 20, r: 20, t: 10, b: 10 } });
    // x: 100 px over 10 days; score: 100 px over 0-10; DHW max rounds 20 up to 20 (≥16).
    expect(g.dhwMax).toBe(20);
    expect(g.onsetX).toBe(70);
    expect(g.scorePath).toBe("M20.0,90.0 L30.0,70.0 L40.0,50.0 M60.0,40.0 L70.0,30.0");
    expect(g.dhwPath).toBe("M20.0,110.0 L30.0,100.0 L40.0,90.0 M70.0,10.0");
    expect(g.markers).toEqual([{ kind: "watch", date: "2016-01-03", threshold: 5, cx: 40, cy: 50 }]);
    expect(g.levels.map((l) => l.value)).toEqual([5, 7]);
  });

  it("returns null without a valid window", () => {
    expect(chartGeometry({ ...base, event_end_date: null })).toBeNull();
    expect(chartGeometry(null)).toBeNull();
    expect(dayNumber("nope")).toBeNull();
  });
});
