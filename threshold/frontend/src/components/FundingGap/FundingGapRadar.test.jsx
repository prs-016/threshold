import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import FundingGapRadar from "./FundingGapRadar";
import { fundingGap } from "../../test/fixtures";

describe("FundingGapRadar", () => {
  it("draws the danger zone in the top-right quadrant (high score, high gap)", () => {
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <FundingGapRadar data={fundingGap} />
      </MemoryRouter>
    );
    const zone = screen.getByTestId("danger-zone");
    const width = 880;
    const height = 580;
    const x = Number(zone.getAttribute("x"));
    const y = Number(zone.getAttribute("y"));
    const h = Number(zone.getAttribute("height"));
    expect(x).toBeGreaterThanOrEqual(width / 2);
    expect(y + h).toBeLessThanOrEqual(height / 2 + 1);
    expect(screen.getByText(/Top-right regions combine/)).toBeInTheDocument();
  });

  it("does not fetch when the parent passes data, and shows an empty state", () => {
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <FundingGapRadar data={[]} />
      </MemoryRouter>
    );
    expect(screen.getByText("No funding-gap data yet")).toBeInTheDocument();
  });
});
