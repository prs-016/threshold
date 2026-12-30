import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import DonateModal from "../Donate/DonateModal";
import MatchingPoolStrip from "./MatchingPoolStrip";
import MatchQuote from "./MatchQuote";
import PoolProgress from "./PoolProgress";
import { activePool } from "../../test/matchingFixtures";

function wrap(ui) {
  return render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{ui}</MemoryRouter>);
}

describe("PoolProgress", () => {
  it("shows sponsor, ratio, matched of cap and time left", () => {
    wrap(<PoolProgress pool={activePool} />);
    expect(screen.getByRole("link", { name: /Reef Sponsor 1:1 match/ })).toHaveAttribute("href", "/matching/pool_reef");
    expect(screen.getByTestId("pool-matched")).toHaveTextContent("$250 matched of $1,000");
    expect(screen.getByTestId("pool-time-left")).toHaveTextContent(/3 days \d+ h left/);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    expect(screen.getByText("Matching now")).toBeInTheDocument();
    expect(screen.getByText("Reef heat response")).toBeInTheDocument();
  });

  it("shows No data when amounts are missing", () => {
    wrap(<PoolProgress pool={{ ...activePool, matched_usd: null, cap_usd: null }} />);
    expect(screen.getByTestId("pool-matched")).toHaveTextContent("No data matched of No data");
    expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  });
});

describe("MatchingPoolStrip", () => {
  it("lists live pools only", () => {
    wrap(
      <MatchingPoolStrip
        pools={[activePool, { ...activePool, id: "pool_done", sponsor_name: "Old Sponsor", phase: "settled" }]}
      />
    );
    const strip = screen.getByTestId("matching-strip");
    expect(within(strip).getAllByTestId("pool-progress")).toHaveLength(1);
    expect(screen.queryByText(/Old Sponsor/)).not.toBeInTheDocument();
  });

  it("renders nothing without live pools", () => {
    const { container } = wrap(<MatchingPoolStrip pools={[{ ...activePool, phase: "ended" }]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("MatchQuote", () => {
  it("words the match for Solana Pay, and points other methods to it", () => {
    const { rerender } = render(<MatchQuote pools={[activePool]} amount="10" method="solana" />);
    expect(screen.getByTestId("match-quote")).toHaveTextContent("Your $10 becomes $20 with Reef Sponsor's match.");
    rerender(<MatchQuote pools={[activePool]} amount="10" method="usd" />);
    expect(screen.getByTestId("match-quote")).toHaveTextContent(
      "Pay with Solana (devnet USDC) to get Reef Sponsor's match: your $10 becomes $20"
    );
  });

  it("renders nothing when no pool is active", () => {
    const { container } = render(<MatchQuote pools={[{ ...activePool, phase: "upcoming" }]} amount="10" method="solana" />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("DonateModal with a matching pool", () => {
  it("shows the match for the chosen amount without extra requests", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();
    render(<DonateModal open roundId="round_gbr_1" regionName="Great Barrier Reef" matchingPools={[activePool]} onClose={() => {}} />);
    expect(screen.getByTestId("match-quote")).toHaveTextContent("your $50 becomes $100");
    await user.click(screen.getByRole("button", { name: "$25" }));
    await user.click(screen.getByRole("button", { name: /Pay with Solana/ }));
    expect(screen.getByTestId("match-quote")).toHaveTextContent("Your $25 becomes $50 with Reef Sponsor's match.");
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("/matching"))).toHaveLength(0);
  });

  it("shows nothing without pools", () => {
    render(<DonateModal open roundId="round_gbr_1" onClose={() => {}} />);
    expect(screen.queryByTestId("match-quote")).not.toBeInTheDocument();
  });
});
