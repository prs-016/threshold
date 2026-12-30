import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import RegionBrief from "./RegionBrief";
import { makeFetch, regionScore, routes, sourcedEstimate } from "../../test/fixtures";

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

describe("RegionBrief with real-data fields", () => {
  const scoreRoute = "/api/v1/regions/great_barrier_reef/score";

  it("shows data coverage, data-as-of date and the source", async () => {
    renderBrief("great_barrier_reef");
    const prov = await screen.findByTestId("data-provenance");
    expect(prov).toHaveTextContent("Data coverage 62%");
    expect(prov).toHaveTextContent("Data as of Dec 28, 2026");
    expect(prov).toHaveTextContent("Source: NOAA Coral Reef Watch");
    expect(screen.getByRole("link", { name: /About the data/ })).toHaveAttribute("href", "/sources");
  });

  it("lists missing inputs and the method note under the model score", async () => {
    renderBrief("great_barrier_reef", { ...routes, [scoreRoute]: regionScore });
    const note = await screen.findByTestId("model-score-note");
    expect(note).toHaveTextContent("Data coverage 62%");
    expect(screen.getByTestId("model-score-missing")).toHaveTextContent("Missing: dissolved oxygen, chlorophyll anomaly, nitrate anomaly");
    expect(screen.getByTestId("model-score")).toHaveAttribute("title", expect.stringContaining("Missing inputs: dissolved oxygen"));
    // Breakdown uses /score components: a null component reads "No data", not 0.
    const items = await screen.findAllByTestId("breakdown-item");
    expect(items).toHaveLength(2);
    expect(items[1]).toHaveTextContent("No data");
  });

  it("shows No data for a null model score with the backend's note", async () => {
    renderBrief("great_barrier_reef", {
      ...routes,
      [scoreRoute]: {
        ...regionScore,
        threshold_proximity_score: null,
        alert_level: "no_data",
        data_coverage: 0,
        method_note: "No measured regional inputs stored for this region yet",
      },
    });
    expect(await screen.findByTestId("model-score-value")).toHaveTextContent("No data");
    expect(screen.queryByTestId("model-score-method")).not.toBeInTheDocument();
    expect(screen.getByTestId("model-score-note")).toHaveTextContent("No measured regional inputs");
  });

  it('shows "Cost estimates not sourced yet" when the estimate is unavailable', async () => {
    renderBrief("great_barrier_reef");
    expect(await screen.findByTestId("costs-unsourced")).toHaveTextContent("No sourced prevention or recovery costs");
    expect(screen.getByTestId("prevention-unsourced")).toHaveTextContent("Cost estimates not sourced yet");
    expect(document.body.textContent).not.toMatch(/\$0(?![.\d])|NaN|0x/);
  });

  it("shows sourced costs with a link to source_url", async () => {
    renderBrief("great_barrier_reef", { ...routes, "/api/v1/counterfactual/estimate/great_barrier_reef": sourcedEstimate });
    expect(await screen.findByText("$90.0M")).toBeInTheDocument();
    expect(screen.getByText("7.5x")).toBeInTheDocument();
    expect(screen.getAllByTestId("source-link")[0]).toHaveAttribute("href", "https://www.example.org/costs");
  });

  it("shows ProPublica-verified charity details and round coverage", async () => {
    renderBrief("great_barrier_reef");
    const card = await screen.findByTestId("charity-card");
    expect(card).toHaveTextContent("REEF TRUST INC");
    expect(card).toHaveTextContent("Arlington, VA");
    expect(card).toHaveTextContent("Tax-exempt since 1985");
    expect(card).toHaveTextContent("Latest revenue: $1.3M (2023)");
    expect(screen.getByRole("link", { name: /Verified via ProPublica/ })).toHaveAttribute(
      "href",
      "https://projects.propublica.org/nonprofits/organizations/530242652"
    );
    expect(await screen.findByTestId("funding-coverage")).toHaveTextContent("25%");
  });

  it("does not request unverified charity leads by default", async () => {
    const fetchMock = renderBrief("great_barrier_reef");
    await screen.findByTestId("charity-card");
    const charityCalls = fetchMock.mock.calls.map(([u]) => String(u)).filter((u) => u.includes("/api/v1/charities"));
    expect(charityCalls.length).toBeGreaterThan(0);
    charityCalls.forEach((u) => expect(u).not.toContain("include_leads"));
  });

  it("skips null readings in the stress chart and links GDELT headlines", async () => {
    renderBrief("great_barrier_reef");
    expect(await screen.findByText(/2 daily records · Source: NOAA Coral Reef Watch/)).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Dissolved oxygen" }));
    expect(screen.getByTestId("metric-no-data")).toHaveTextContent("No data for dissolved oxygen");
    const item = await screen.findByTestId("news-item");
    expect(item.querySelector("a")).toHaveAttribute("href", "https://www.abc.net.au/news/reef");
    expect(item.textContent).not.toMatch(/null|undefined/);
  });
});
