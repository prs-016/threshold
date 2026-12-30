import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";

import ImpactRegistry from "./ImpactRegistry";
import { SIG, charities, transactions } from "../../test/fixtures";

describe("ImpactRegistry", () => {
  it("renders FundTransaction rows using tx_hash and amount_usdc with stable keys", () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <ImpactRegistry
        impact={[{ case_id: "c1", event: "2016 bleaching", region: "Great Barrier Reef", recovery_cost_usd: 6e8, prevention_cost_usd: 4e7, cost_multiplier: 15 }]}
        transactions={transactions}
        charities={[{ ein: "12-3456789", name: "Reef Trust", overall_score: 92 }]}
      />
    );

    const rows = screen.getAllByTestId("tx-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("$50 USDC")).toBeInTheDocument();
    expect(within(rows[1]).getByText("$2.5M USDC")).toBeInTheDocument();

    // Real devnet signature links to the explorer; the mock one does not.
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", `https://explorer.solana.com/tx/${SIG}?cluster=devnet`);
    expect(within(rows[1]).queryByRole("link")).toBeNull();

    expect(screen.getByText("2016 bleaching")).toBeInTheDocument();
    expect(screen.getByText(/Recovery cost: \$600.0M vs prevention: \$40.0M/)).toBeInTheDocument();
    expect(screen.getByText("EIN 12-3456789")).toBeInTheDocument();

    const keyWarnings = errorSpy.mock.calls.filter((args) => String(args[0]).includes("unique \"key\""));
    expect(keyWarnings).toHaveLength(0);
  });

  it("shows 'Cost estimates not sourced yet' for null costs, links source_url and verified charities", () => {
    render(
      <ImpactRegistry
        impact={[
          { case_id: "c1", event_name: "Sourced", prevention_cost: 4e7, recovery_cost: 6e8, cost_multiplier: 15, source_url: "https://www.example.org/r" },
          { case_id: "c2", event_name: "Unsourced", prevention_cost: null, recovery_cost: null, cost_multiplier: null, source_url: null },
        ]}
        charities={charities}
      />
    );
    expect(screen.getByText("Cost estimates not sourced yet")).toBeInTheDocument();
    expect(screen.getByTestId("source-link")).toHaveAttribute("href", "https://www.example.org/r");
    expect(screen.queryByText(/\$0/)).toBeNull();
    expect(screen.getByRole("link", { name: /Verified via ProPublica/ })).toHaveAttribute(
      "href",
      "https://projects.propublica.org/nonprofits/organizations/530242652"
    );
    expect(screen.getByText("Arlington, VA")).toBeInTheDocument();
  });

  it("shows empty states", () => {
    render(<ImpactRegistry />);
    expect(screen.getByText("No transactions recorded yet.")).toBeInTheDocument();
    expect(screen.getByText("No historical cases yet.")).toBeInTheDocument();
  });
});
