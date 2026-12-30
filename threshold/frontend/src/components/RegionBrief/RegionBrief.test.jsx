import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import RegionBrief from "./RegionBrief";
import { makeFetch, routes } from "../../test/fixtures";

function renderBrief(regionId, table = routes) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <RegionBrief regionId={regionId} />
    </MemoryRouter>
  );
  return fetchMock;
}

describe("RegionBrief", () => {
  it("Contribute Now opens the donate modal for the region's active round", async () => {
    const fetchMock = renderBrief("great_barrier_reef");
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: /Contribute Now/ });
    await screen.findByText(/Coverage/);
    await vi.waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    await user.click(screen.getByRole("button", { name: /demo pledge/ }));
    await screen.findByText("Demo pledge recorded");
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(String(post[0])).toContain("/api/v1/funding/rounds/round_gbr_1/contribute");
  });

  it("disables Contribute Now with a note when the region has no open round", async () => {
    renderBrief("great_barrier_reef", { ...routes, "/api/v1/funding/rounds": [] });
    const button = await screen.findByRole("button", { name: /Contribute Now/ });
    expect(button).toBeDisabled();
    expect(screen.getByText("No funding round is open for this region yet.")).toBeInTheDocument();
  });

  it("shows a not-found state for an unknown region", async () => {
    renderBrief("atlantis");
    expect(await screen.findByTestId("region-not-found")).toHaveTextContent('There is no monitored region with the id "atlantis"');
  });
});

describe("RegionBrief model score", () => {
  const scoreRoute = "/api/v1/regions/great_barrier_reef/score";
  const base = { region_id: "great_barrier_reef", model_available: true, window_days: 30, alert_level: "critical", components: [] };

  it("shows the ThresholdNet score and method", async () => {
    renderBrief("great_barrier_reef", { ...routes, [scoreRoute]: { ...base, threshold_proximity_score: 7.94, method: "threshold_net" } });
    const score = await screen.findByTestId("model-score");
    expect(score).toHaveTextContent("7.9");
    expect(screen.getByTestId("model-score-method")).toHaveTextContent("ThresholdNet");
  });

  it("labels heuristic scores", async () => {
    renderBrief("great_barrier_reef", {
      ...routes,
      [scoreRoute]: { ...base, model_available: false, threshold_proximity_score: 6.2, method: "heuristic" },
    });
    expect(await screen.findByTestId("model-score-method")).toHaveTextContent("Heuristic");
  });

  it("keeps the brief working when the score endpoint fails", async () => {
    renderBrief("great_barrier_reef"); // no score route -> 404
    expect(await screen.findByRole("heading", { name: "Great Barrier Reef" })).toBeInTheDocument();
    expect(await screen.findByTestId("model-score-unavailable")).toBeInTheDocument();
    expect(screen.queryByTestId("model-score")).not.toBeInTheDocument();
  });
});
