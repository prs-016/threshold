import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import TriageQueue, { toCsv } from "./TriageQueue";
import { sortNullScoresLast } from "../../hooks/useTriageQueue";
import { makeFetch, routes, triage } from "../../test/fixtures";

function renderQueue(table = routes) {
  vi.stubGlobal("fetch", makeFetch(table));
  return render(
    <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <TriageQueue />
    </MemoryRouter>
  );
}

describe("TriageQueue", () => {
  it("filters rows by threat type on the client", async () => {
    const user = userEvent.setup();
    renderQueue();
    expect(await screen.findByText("Great Barrier Reef")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Filter by threat"), "hypoxia");
    expect(screen.queryByText("Great Barrier Reef")).not.toBeInTheDocument();
    expect(screen.getByText("Gulf of Mexico")).toBeInTheDocument();
    expect(screen.getByText("Baltic Sea")).toBeInTheDocument();
    expect(screen.getByText("2 Regions")).toBeInTheDocument();
  });

  it("shows No data / — for a region with no measured data and sorts it last", async () => {
    // API order puts the no-data region first; the UI must still list it last.
    renderQueue({ ...routes, "/api/v1/triage": [triage[2], triage[0], triage[1]] });
    await screen.findByText("Baltic Sea");
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows.map((r) => within(r).getAllByRole("cell")[0].textContent)).toEqual([
      expect.stringContaining("Great Barrier Reef"),
      expect.stringContaining("Gulf of Mexico"),
      expect.stringContaining("Baltic Sea"),
    ]);
    const last = rows[2];
    expect(within(last).getByTestId("triage-score")).toHaveTextContent("No data");
    expect(within(last).getAllByText("—").length).toBeGreaterThan(0);
    expect(last.textContent).not.toMatch(/NaN|null|undefined/);
    expect(within(rows[0]).getByText("Data coverage 62%")).toBeInTheDocument();
    expect(within(rows[1]).getByText("$4.0M")).toBeInTheDocument();
  });

  it("sortNullScoresLast keeps the API order otherwise", () => {
    const out = sortNullScoresLast([{ id: "a", current_score: null }, { id: "b", current_score: 2 }, { id: "c", current_score: 9 }]);
    expect(out.map((r) => r.id)).toEqual(["b", "c", "a"]);
  });

  it("exports the visible rows as CSV", () => {
    const csv = toCsv([...triage, { id: "x", name: 'Bad "name", =cmd', threat_type: "thermal" }]);
    const lines = csv.split("\n");
    expect(lines[0]).toBe(
      "Region ID,Region,Threat,Days to threshold,Proximity score,Funding gap (USD),Population affected,Primary driver,Alert level,Data coverage (0-1)"
    );
    expect(lines[1]).toContain("great_barrier_reef,Great Barrier Reef,thermal,120,8.4,9000000,1000000");
    // Nulls export as empty cells, never "null".
    expect(lines[3]).toBe("baltic_sea,Baltic Sea,hypoxia,,,3000000,,,no_data,");
    expect(lines[4]).toBe('x,"Bad ""name"", =cmd",thermal,,,,,,,');
  });
});
