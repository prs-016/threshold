import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, within } from "@testing-library/react";

import { makeFetch } from "../../test/fixtures";
import { latestRunFixture, proofFixture, runsFixture } from "../../test/attestationFixtures";
import VerifyData from "./VerifyData";

const routes = {
  "/api/v1/attestations/runs": runsFixture,
  "/api/v1/attestations/runs/latest": latestRunFixture,
  "/api/v1/attestations/proof": proofFixture,
};

describe("VerifyData", () => {
  it("lists recent runs with a devnet link or Not on chain", async () => {
    vi.stubGlobal("fetch", makeFetch(routes));
    render(<VerifyData />);
    const rows = await screen.findAllByTestId("attestation-run");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Not on chain");
    expect(rows[0]).toHaveTextContent("ead6b9a844");
    expect(within(rows[1]).getByRole("link", { name: /Devnet memo/ })).toHaveAttribute(
      "href",
      `https://explorer.solana.com/tx/${"5".repeat(88)}?cluster=devnet`
    );
  });

  it("checks a reading's proof in the browser", async () => {
    const fetchMock = makeFetch(routes);
    vi.stubGlobal("fetch", fetchMock);
    render(<VerifyData />);
    const button = await screen.findByRole("button", { name: "Check proof" });
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "2026-11-28" } });
    fireEvent.click(button);
    const result = await screen.findByTestId("verify-result");
    expect(result).toHaveTextContent("Verified: this reading is exactly what was fetched.");
    expect(result).toHaveTextContent('"ppm":424.100000');
    const call = fetchMock.mock.calls.map(([u]) => String(u)).find((u) => u.includes("/proof?"));
    expect(call).toContain("source=noaa_gml_co2");
    expect(call).toContain("region=global");
    expect(call).toContain("date=2026-11-28");
  });

  it("says Not verified when the served reading changed", async () => {
    vi.stubGlobal("fetch", makeFetch({ ...routes, "/api/v1/attestations/proof": { ...proofFixture, current_values: { ppm: 500 } } }));
    render(<VerifyData />);
    fireEvent.click(await screen.findByRole("button", { name: "Check proof" }));
    expect(await screen.findByTestId("verify-result")).toHaveTextContent("Not verified");
  });

  it("shows No data when nothing has been attested", async () => {
    vi.stubGlobal("fetch", makeFetch({ "/api/v1/attestations/runs": { items: [] } }));
    render(<VerifyData />);
    expect(await screen.findByTestId("verify-empty")).toHaveTextContent("No data");
    expect(screen.queryByRole("button", { name: "Check proof" })).not.toBeInTheDocument();
  });
});
