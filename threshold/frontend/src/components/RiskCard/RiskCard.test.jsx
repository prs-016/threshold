import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import RiskCard, { nearestRegion } from "./RiskCard";
import { regions } from "../../test/fixtures";

const quick = {
  region_name: "Townsville",
  country: "Australia",
  lat: -19.3,
  lon: 146.8,
  weather: { rainfall_mm_last_48h: 3.2, soil_moisture_pct: 0.31, wind_speed_gust_ms: 8, temperature_c: 30.1 },
  disaster: { disaster_type: "none", risk_level: "low", trigger_factors: [], pin_color: "#14BDAC" },
};

function renderCard(props) {
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <RiskCard quick={quick} enrich={{ headlines: [], charities: [], errors: {} }} onClose={() => {}} {...props} />
    </MemoryRouter>
  );
}

describe("RiskCard", () => {
  it("names the weather source and the nearest region's coverage and data date", () => {
    renderCard({ regions });
    const sources = screen.getByTestId("risk-card-sources");
    expect(sources).toHaveTextContent("Open-Meteo");
    const nearest = screen.getByTestId("risk-card-nearest");
    expect(nearest).toHaveTextContent("Great Barrier Reef");
    expect(nearest).toHaveTextContent("Data coverage 62%");
    expect(nearest).toHaveTextContent("Data as of Dec 28, 2026");
    expect(screen.getByRole("link", { name: "Great Barrier Reef" })).toHaveAttribute("href", "/region/great_barrier_reef");
  });

  it("says No data for a nearby region without a score", () => {
    renderCard({ regions, quick: { ...quick, lat: 57.5, lon: 19.5 } });
    const nearest = screen.getByTestId("risk-card-nearest");
    expect(nearest).toHaveTextContent("Baltic Sea");
    expect(nearest).toHaveTextContent("score No data");
    expect(nearest.textContent).not.toMatch(/null|NaN|coverage/);
  });

  it("nearestRegion returns null when nothing is within range", () => {
    expect(nearestRegion(regions, 0, -140)).toBeNull();
  });
});
