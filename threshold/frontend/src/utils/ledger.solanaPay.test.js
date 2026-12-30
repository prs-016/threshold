import { describe, expect, it } from "vitest";

import { normalizeLedgerRow, recordTypeLabel } from "./ledger";

describe("ledger: Solana Pay rows", () => {
  it("labels the donor's own devnet USDC transfer", () => {
    expect(recordTypeLabel("solana_pay")).toBe("Solana Pay (devnet USDC)");
    const row = normalizeLedgerRow({ tx_hash: "x", record_type: "solana_pay", on_chain: true, amount_usd: 5, tranche: 0 });
    expect(row).toMatchObject({ record_type: "solana_pay", kind: "contribution", amount: 5, on_chain: true });
  });
});
