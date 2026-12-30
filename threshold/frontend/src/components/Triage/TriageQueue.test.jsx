import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import TriageQueue, { toCsv } from "./TriageQueue";
import { makeFetch, routes, triage } from "../../test/fixtures";

describe("TriageQueue", () => {
  it("filters rows by threat type on the client", async () => {
    vi.stubGlobal("fetch", makeFetch(routes));
    const user = userEvent.setup();
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TriageQueue />
      </MemoryRouter>
    );
    expect(await screen.findByText("Great Barrier Reef")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Filter by threat"), "hypoxia");
    expect(screen.queryByText("Great Barrier Reef")).not.toBeInTheDocument();
    expect(screen.getByText("Gulf of Mexico")).toBeInTheDocument();
    expect(screen.getByText("1 Regions")).toBeInTheDocument();
  });

  it("exports the visible rows as CSV", () => {
    const csv = toCsv([...triage, { id: "x", name: 'Bad "name", =cmd', threat_type: "thermal" }]);
    const lines = csv.split("\n");
    expect(lines[0]).toBe("Region ID,Region,Threat,Days to threshold,Proximity score,Funding gap (USD),Population affected,Primary driver");
    expect(lines[1]).toContain("great_barrier_reef,Great Barrier Reef,thermal,120,8.4,9000000,1000000");
    expect(lines[3]).toBe('x,"Bad ""name"", =cmd",thermal,,,,,');
  });
});
