import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import TriggerPanel from "./TriggerPanel";
import ImpactRoundPage from "../../pages/ImpactRoundPage";
import { makeFetch, routes, SIG } from "../../test/fixtures";
import { formatMetricValue, formatUsd, readingProgress, safeExplorer, triggerSentence } from "../../utils/triggers";

const NGO = "GmaDrppBC7P5ARKV8g3djiwP89vz1jLK23V2GBjuAEGB";
const TX = `https://explorer.solana.com/tx/${SIG}?cluster=devnet`;

// Shapes follow backend/services/oracle.py (trigger_view, list_checks).
const trigger = {
  round_id: "round_gbr",
  trigger_index: 0,
  region_id: "great_barrier_reef",
  metric: "dhw",
  metric_id: 0,
  metric_unit: "°C-weeks",
  threshold: 8,
  tranche_usdc: 2500,
  tranche_base_units: 2500000000,
  mint: "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
  ngo_wallet: NGO,
  ngo_name: "Reef Response NGO",
  oracle_authority: null,
  created_at: "2026-12-01T00:00:00+00:00",
  on_chain: true,
  set_tx: SIG,
  set_explorer_url: TX,
  trigger_pda: "BNqg9KgaDB3scvnBpVxiyvRHjNk7JXD7ZTchwfpGVfo2",
  trigger_explorer_url: "https://explorer.solana.com/address/BNqg9KgaDB3scvnBpVxiyvRHjNk7JXD7ZTchwfpGVfo2?cluster=devnet",
  escrow: "7C1Kz5UqeQQubPA84ZvQC4QcqeQBX7YoGDAqorbUYyc2",
  escrow_explorer_url: "https://explorer.solana.com/address/7C1Kz5UqeQQubPA84ZvQC4QcqeQBX7YoGDAqorbUYyc2?cluster=devnet",
  released: false,
  release_tx: null,
  release_explorer_url: null,
  released_at: null,
  latest_reading: { region_id: "great_barrier_reef", metric: "dhw", date: "2026-12-28", value: 6.2, source: "noaa_crw:gbr_north", data_hash: "ab".repeat(32) },
  crossed: false,
};

const checks = [
  {
    id: "chk_2", round_id: "round_gbr", trigger_index: 0, metric: "dhw", observed_value: 8.4, observation_date: "2026-12-29",
    threshold: 8, decision: "released", reason: null, tx_signature: SIG, explorer_url: TX, data_hash: "cd".repeat(32), created_at: "2026-12-30T06:00:00+00:00",
  },
  {
    id: "chk_1", round_id: "round_gbr", trigger_index: 0, metric: "dhw", observed_value: 6.2, observation_date: "2026-12-28",
    threshold: 8, decision: "below_threshold", reason: null, tx_signature: null, explorer_url: null, data_hash: "ab".repeat(32), created_at: "2026-12-29T06:00:00+00:00",
  },
];

const payload = { round_id: "round_gbr", triggers: [trigger], checks, sending_enabled: true, cluster: "devnet" };

function renderPanel(table) {
  vi.stubGlobal("fetch", makeFetch(table));
  return render(<TriggerPanel roundId="round_gbr" />);
}

afterEach(() => vi.unstubAllGlobals());

describe("TriggerPanel", () => {
  it("states the trigger, the latest reading against the threshold, and the check history", async () => {
    renderPanel({ "/api/v1/triggers/rounds/round_gbr": payload });
    expect(await screen.findByText("Pays $2,500 to Reef Response NGO if DHW reaches 8")).toBeInTheDocument();
    const reading = screen.getByTestId("trigger-reading");
    expect(reading).toHaveTextContent("Latest DHW: 6.2 °C-weeks on Dec 28, 2026 · threshold 8 °C-weeks");
    expect(within(reading).getByRole("meter")).toHaveAttribute("aria-valuenow", "78");
    expect(screen.getByRole("link", { name: /trigger account/ })).toHaveAttribute("href", trigger.trigger_explorer_url);
    expect(screen.getByRole("link", { name: /escrow/ })).toHaveAttribute("href", trigger.escrow_explorer_url);

    const rows = within(screen.getByTestId("trigger-checks")).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("Released");
    expect(within(rows[1]).getByRole("link")).toHaveAttribute("href", TX);
    expect(rows[2]).toHaveTextContent("Below threshold");
    expect(screen.queryByTestId("trigger-dry-run")).not.toBeInTheDocument();
  });

  it("shows No data, a paid-out state, the dry-run note and never links outside the explorer", async () => {
    const paid = {
      ...trigger, ngo_name: null, latest_reading: null, crossed: null, released: true, release_tx: SIG,
      release_explorer_url: "https://evil.example/tx",
    };
    const badCheck = { ...checks[0], explorer_url: "javascript:alert(1)", reason: "x" };
    renderPanel({ "/api/v1/triggers/rounds/round_gbr": { ...payload, triggers: [paid], checks: [badCheck], sending_enabled: false } });
    expect(await screen.findByText("Pays $2,500 to GmaD…AEGB if DHW reaches 8")).toBeInTheDocument();
    expect(screen.getByTestId("trigger-no-reading")).toHaveTextContent("Latest DHW: No data");
    expect(screen.getByTestId("trigger-released")).toHaveTextContent("Paid out");
    expect(screen.queryByRole("link", { name: /payout transaction/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("trigger-dry-run")).toBeInTheDocument();
    expect(within(screen.getByTestId("trigger-checks")).queryByRole("link")).not.toBeInTheDocument();
  });

  it("renders nothing without triggers or when the API has no trigger data", async () => {
    const { container, unmount } = renderPanel({ "/api/v1/triggers/rounds/round_gbr": { ...payload, triggers: [], checks: [] } });
    await act(() => new Promise((r) => setTimeout(r, 0)));
    expect(container).toBeEmptyDOMElement();
    unmount();
    const second = renderPanel({});
    await act(() => new Promise((r) => setTimeout(r, 0)));
    expect(second.container).toBeEmptyDOMElement();
  });

  it("shows an error with a working retry", async () => {
    let calls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        calls += 1;
        if (calls === 1) return new Response("boom", { status: 500 });
        return new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } });
      })
    );
    render(<TriggerPanel roundId="round_gbr" />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByTestId("trigger-panel")).toBeInTheDocument();
  });

  it("appears on the round page", async () => {
    const detail = {
      round_id: "round_gbr", title: "GBR round", region_id: "great_barrier_reef", region_name: "Great Barrier Reef", status: "active",
      source: "database", note: null, raised_usd: 0, target_usd: 1000, deadline: "2027-03-01", charity_wallets: [],
      tranches: [], progress_reports: { count: 0, reports: [] }, impact: { recorded: false }, chain: null, ledger: [],
    };
    vi.stubGlobal("fetch", makeFetch({ ...routes, "/api/v1/impact/rounds/round_gbr": detail, "/api/v1/triggers/rounds/round_gbr": payload }));
    render(
      <MemoryRouter initialEntries={["/impact/round_gbr"]}>
        <Routes>
          <Route path="/impact/:roundId" element={<ImpactRoundPage />} />
        </Routes>
      </MemoryRouter>
    );
    expect(await screen.findByTestId("trigger-panel")).toHaveTextContent("if DHW reaches 8");
  });
});

describe("trigger formatting", () => {
  it("keeps exact dollars, units and No data", () => {
    expect(formatUsd(2500)).toBe("$2,500");
    expect(formatUsd(12.5)).toBe("$12.50");
    expect(formatUsd(null)).toBe("No data");
    expect(formatMetricValue("dhw", 8.25)).toBe("8.25 °C-weeks");
    expect(formatMetricValue("dhw", 8.5)).toBe("8.5 °C-weeks");
    expect(formatMetricValue("score", 7)).toBe("7");
    expect(formatMetricValue("dhw", null)).toBe("No data");
    expect(triggerSentence({ ...trigger, metric: "score", threshold: 7.5 })).toBe("Pays $2,500 to Reef Response NGO if THRESHOLD score reaches 7.5");
  });

  it("clamps progress and only trusts explorer.solana.com", () => {
    expect(readingProgress(6, 8)).toBe(75);
    expect(readingProgress(12, 8)).toBe(100);
    expect(readingProgress(null, 8)).toBeNull();
    expect(readingProgress(-1, -2)).toBeNull();
    expect(safeExplorer(TX)).toBe(TX);
    expect(safeExplorer("https://evil.example/tx")).toBeNull();
  });
});
