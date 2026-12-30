import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import NgoDirectoryPage from "./NgoDirectoryPage";
import NgoProfilePage from "./NgoProfilePage";
import { makeFetch, regions } from "../test/fixtures";
import { ngoPublic } from "../test/ngoFixtures";

function renderAt(path, table) {
  const fetchMock = makeFetch(table);
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/ngos" element={<NgoDirectoryPage />} />
        <Route path="/ngos/:ngoId" element={<NgoProfilePage />} />
      </Routes>
    </MemoryRouter>
  );
  return fetchMock;
}

describe("NGO directory", () => {
  it("lists verified NGOs and filters by region", async () => {
    const fetchMock = renderAt("/ngos", {
      "/api/v1/regions": regions,
      "/api/v1/ngos": (url) => (url.searchParams.get("region_id") === "baltic_sea" ? [] : [ngoPublic]),
    });
    const card = await screen.findByTestId("ngo-card");
    expect(within(card).getByRole("link", { name: "World Wildlife Fund" })).toHaveAttribute("href", "/ngos/ngo_0123456789ab");
    expect(card).toHaveTextContent("EIN 52-1693387");
    expect(card).toHaveTextContent("Washington, DC");
    expect(card).toHaveTextContent("Great Barrier Reef");
    expect(screen.getByRole("link", { name: "Register your NGO" })).toHaveAttribute("href", "/ngo/register");

    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByRole("option", { name: "Baltic Sea" })).toBeInTheDocument());
    await user.selectOptions(screen.getByLabelText("Filter by region"), "baltic_sea");
    expect(await screen.findByTestId("ngo-empty")).toHaveTextContent("No verified NGOs work in this region yet.");
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("region_id=baltic_sea"))).toBe(true);
  });

  it("shows an empty state", async () => {
    renderAt("/ngos", { "/api/v1/regions": regions, "/api/v1/ngos": [] });
    expect(await screen.findByTestId("ngo-empty")).toHaveTextContent("No verified NGOs yet.");
  });

  it("shows an error state with a retry when the API fails", async () => {
    renderAt("/ngos", { "/api/v1/regions": regions });
    expect(await screen.findByTestId("ngo-load-error")).toHaveTextContent("Couldn't load the NGO directory.");
  });

  it("shows a profile with IRS facts, the wallet and its proof, and no contact email", async () => {
    renderAt("/ngos/ngo_0123456789ab", { "/api/v1/ngos/ngo_0123456789ab": { ...ngoPublic, ntee_code: null } });
    expect(await screen.findByRole("heading", { name: "World Wildlife Fund" })).toBeInTheDocument();
    const facts = screen.getByTestId("ngo-facts");
    expect(facts).toHaveTextContent("WORLD WILDLIFE FUND INC");
    expect(facts).toHaveTextContent("NTEE codeNo data");
    expect(within(facts).getByRole("link", { name: /ProPublica/ })).toHaveAttribute("href", ngoPublic.propublica_url);
    expect(screen.getByTestId("ngo-wallet")).toHaveTextContent(ngoPublic.wallet);
    expect(screen.getByRole("link", { name: "Great Barrier Reef" })).toHaveAttribute("href", "/region/great_barrier_reef");
    expect(document.body.textContent).not.toMatch(/@/);
  });

  it("says when a profile is not public", async () => {
    renderAt("/ngos/ngo_pending", {});
    expect(await screen.findByTestId("ngo-missing")).toHaveTextContent("Only verified NGOs");
  });
});
