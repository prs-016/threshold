import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import WeeklyBrief, { citationIndex, methodLabel } from "./WeeklyBrief";
import RegionBrief from "../RegionBrief/RegionBrief";
import { gbrBrief, olderBrief } from "./briefFixture";
import { makeFetch, routes } from "../../test/fixtures";

const ROUTER = { v7_startTransition: true, v7_relativeSplatPath: true };

function renderCard(props) {
  return render(
    <MemoryRouter future={ROUTER}>
      <WeeklyBrief regionId="great_barrier_reef" {...props} />
    </MemoryRouter>
  );
}

describe("weekly brief helpers", () => {
  it("numbers facts in first-cited order and skips unknown ids", () => {
    const { sources, numberOf } = citationIndex(gbrBrief);
    expect(sources.map((s) => s.fact.id)).toEqual(["score", "week", "dhw", "news1"]);
    expect(numberOf).toEqual({ score: 1, week: 2, dhw: 3, news1: 4 });
  });

  it("says how the brief was written", () => {
    expect(methodLabel(gbrBrief)).toBe("Written from a fixed template (no Gemini key set)");
    expect(methodLabel({ method: "template", note: "gemini_output_rejected; dropped 2 sentence(s)" })).toContain(
      "failed the fact check"
    );
    expect(methodLabel({ method: "gemini" })).toBe("Written by Gemini from the cited facts only");
  });
});

describe("WeeklyBrief", () => {
  it("shows the text with citations, the method and clickable news sources", () => {
    renderCard({ brief: gbrBrief });
    expect(screen.getByText("2026-W52")).toBeInTheDocument();
    const text = screen.getByTestId("weekly-brief-text");
    expect(text).toHaveTextContent("6.42 of 10 (high) on 2026-12-27.[1,2]");
    expect(screen.getByTestId("weekly-brief-method")).toHaveTextContent("fixed template (no Gemini key set)");
    const sources = screen.getByTestId("weekly-brief-sources");
    expect(within(sources).getAllByRole("listitem")).toHaveLength(4);
    const link = within(sources).getByRole("link", { name: /Reef heat stress grows/ });
    expect(link).toHaveAttribute("href", "https://example.org/a");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByText(/Bad link/)).not.toBeInTheDocument(); // uncited fact
    expect(screen.getByText("Not measured that week: chlorophyll.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "All regions this week" })).toHaveAttribute("href", "/brief");
  });

  it("never renders a non-http link", () => {
    const brief = { ...gbrBrief, sentences: [{ text: "x", cites: ["news2"] }] };
    renderCard({ brief });
    expect(screen.getByTestId("weekly-brief-sources")).toHaveTextContent("Bad link");
    expect(screen.queryByRole("link", { name: /Bad link/ })).not.toBeInTheDocument();
  });

  it("says when there is no brief yet", () => {
    renderCard({ brief: null });
    expect(screen.getByTestId("weekly-brief-empty")).toHaveTextContent("No weekly brief yet");
  });

  it("loads past weeks on demand", async () => {
    const fetchMock = makeFetch({ "/api/v1/briefs/regions/great_barrier_reef": [gbrBrief, olderBrief] });
    vi.stubGlobal("fetch", fetchMock);
    renderCard({ brief: gbrBrief });
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Past weeks" }));
    const past = await screen.findByTestId("past-briefs");
    await within(past).findByText(/^2026-W51 ·/);
    // The current week is not repeated in the list.
    expect([...past.querySelectorAll("summary")].map((el) => el.textContent.split(" ·")[0])).toEqual(["2026-W51"]);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/api/v1/briefs/regions/great_barrier_reef?limit=12");
  });
});

describe("RegionBrief with a weekly brief", () => {
  it("shows the stored brief on the region page", async () => {
    vi.stubGlobal("fetch", makeFetch({ ...routes, "/api/v1/briefs/regions/great_barrier_reef/latest": gbrBrief }));
    render(
      <MemoryRouter future={ROUTER}>
        <RegionBrief regionId="great_barrier_reef" />
      </MemoryRouter>
    );
    expect(await screen.findByTestId("weekly-brief-text")).toHaveTextContent("6.42 of 10");
  });

  it("shows the empty state when the API has no brief (404)", async () => {
    vi.stubGlobal("fetch", makeFetch(routes));
    render(
      <MemoryRouter future={ROUTER}>
        <RegionBrief regionId="great_barrier_reef" />
      </MemoryRouter>
    );
    expect(await screen.findByTestId("weekly-brief-empty")).toBeInTheDocument();
  });
});
