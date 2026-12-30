import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";

import StressSignalDashboard, { latestMeasurement } from "./StressSignalDashboard";

const rows = [
  { date: "2026-10-16", chlorophyll_mg_m3: 0.41, o2_ml_l: null, nitrate_umol_l: null, sst_c: 15.2 },
  { date: "2026-10-17", chlorophyll_mg_m3: null, o2_ml_l: 5.0, nitrate_umol_l: 4.0, sst_c: null },
  { date: "2026-11-16", chlorophyll_mg_m3: 0.43, o2_ml_l: null, nitrate_umol_l: null, sst_c: null },
  { date: "2026-11-29", chlorophyll_mg_m3: null, o2_ml_l: null, nitrate_umol_l: null, sst_c: 14.9 },
];

describe("latestMeasurement", () => {
  it("returns the newest measured value with its own date", () => {
    expect(latestMeasurement(rows, "chlorophyll_mg_m3")).toEqual({ value: 0.43, date: "2026-11-16" });
    expect(latestMeasurement(rows, "o2_ml_l")).toEqual({ value: 5.0, date: "2026-10-17" });
  });

  it("returns null when nothing was measured (never 0)", () => {
    expect(latestMeasurement([{ date: "2026-01-01", o2_ml_l: null }], "o2_ml_l")).toBeNull();
    expect(latestMeasurement([], "nitrate_umol_l")).toBeNull();
  });
});

describe("StressSignalDashboard ocean chemistry", () => {
  it("shows raw chlorophyll, O2 and nitrate with their measurement dates", () => {
    render(<StressSignalDashboard signals={rows} regionName="California Current" />);
    const chl = screen.getByTestId("ocean-chlorophyll_mg_m3");
    expect(chl).toHaveTextContent("0.43");
    expect(chl).toHaveTextContent("mg/m³");
    expect(chl).toHaveTextContent("as of 2026-11-16");
    const o2 = screen.getByTestId("ocean-o2_ml_l");
    expect(o2).toHaveTextContent("5.00");
    expect(o2).toHaveTextContent("ml/L");
    expect(o2).toHaveTextContent("as of 2026-10-17");
    const no3 = screen.getByTestId("ocean-nitrate_umol_l");
    expect(no3).toHaveTextContent("4.00");
    expect(no3).toHaveTextContent("µmol/L");
    expect(no3).toHaveTextContent("as of 2026-10-17");
  });

  it("shows No data for values no source measured", () => {
    render(
      <StressSignalDashboard
        signals={[{ date: "2026-11-29", sst_c: 27.1, chlorophyll_mg_m3: 0.12 }]}
        regionName="Great Barrier Reef"
      />
    );
    expect(screen.getByTestId("ocean-chlorophyll_mg_m3")).toHaveTextContent("as of 2026-11-29");
    for (const key of ["o2_ml_l", "nitrate_umol_l"]) {
      const card = screen.getByTestId(`ocean-${key}`);
      expect(within(card).getByText("No data")).toBeInTheDocument();
      expect(card).not.toHaveTextContent("as of");
    }
  });

  it("shows No data for every value in the empty state", () => {
    render(<StressSignalDashboard signals={[]} regionName="Baltic Sea" />);
    expect(screen.getByTestId("stress-signals-empty")).toBeInTheDocument();
    expect(within(screen.getByTestId("ocean-chemistry")).getAllByText("No data")).toHaveLength(3);
  });
});
