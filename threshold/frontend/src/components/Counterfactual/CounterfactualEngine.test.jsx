import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import CounterfactualEngine, { caseCosts } from "./CounterfactualEngine";
import { estimate, makeFetch, routes } from "../../test/fixtures";

describe("CounterfactualEngine", () => {
  it("shows sourced costs and a source link, then 'not sourced' and an empty timeline for a case without costs", async () => {
    vi.stubGlobal("fetch", makeFetch(routes));
    render(<CounterfactualEngine />);
    expect((await screen.findAllByText("$40.0M")).length).toBeGreaterThan(0);
    expect(screen.getAllByTestId("source-link")[0]).toHaveAttribute("href", "https://www.example.org/reef-report");
    // Timeline events carry no score: none is shown.
    expect(await screen.findByText("Threshold crossed")).toBeInTheDocument();
    expect(screen.queryByText(/Score/)).toBeNull();

    await userEvent.setup().click(screen.getByRole("button", { name: "2017 dead zone record" }));
    expect(await screen.findByTestId("case-costs-unsourced")).toHaveTextContent("Cost estimates not sourced yet");
    expect(await screen.findByTestId("timeline-empty")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\$0(?![.\d])|NaN|undefined|nullx/);
  });

  it("caseCosts ignores an unavailable estimate", () => {
    expect(caseCosts({ prevention_cost_usd: null, recovery_cost_usd: null }, estimate)).toEqual({
      prevention: null,
      recovery: null,
      multiplier: null,
      sourceUrl: null,
    });
  });
});
