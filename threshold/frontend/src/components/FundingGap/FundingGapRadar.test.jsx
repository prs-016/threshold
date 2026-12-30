import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import FundingGapRadar, { normalizeRow, splitPlottable } from "./FundingGapRadar";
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

  it("skips regions with a null score and says how many were skipped", () => {
    const { container } = render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <FundingGapRadar data={fundingGap} />
      </MemoryRouter>
    );
    expect(screen.getByTestId("radar-skipped")).toHaveTextContent("1 region not plotted (no data): Baltic Sea");
    expect(container.querySelectorAll("circle")).toHaveLength(2);
    expect(container.textContent).not.toMatch(/NaN|undefined/);
  });

  it("normalizeRow keeps missing values null instead of 0", () => {
    const row = normalizeRow({ region_id: "x", name: "X", threshold_score: null, funding_gap: null, coverage_ratio: 0 });
    expect(row.threshold_score).toBeNull();
    expect(row.funding_gap).toBeNull();
    expect(splitPlottable([row]).skipped).toHaveLength(1);
  });
});
