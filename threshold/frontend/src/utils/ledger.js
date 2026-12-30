import { isSolanaSignature, solanaExplorerTxUrl } from "../config";

// Rows follow GET /api/v1/fund/ledger:
// { tx_hash, record_type: "program"|"memo"|"mock"|"solana_pay", on_chain, explorer_url,
//   amount_usd | amount_usdc, round_id, kind, timestamp }

export const RECORD_TYPE_LABELS = {
  program: "Solana program",
  memo: "Solana memo",
  mock: "Local demo",
  onchain: "Solana devnet",
  solana_pay: "Solana Pay (devnet USDC)",
};

/** Only link out to the real Solana Explorer, never to an arbitrary URL from the API. */
export function isExplorerUrl(value) {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.hostname === "explorer.solana.com";
  } catch {
    return false;
  }
}

export function ledgerExplorerUrl(row) {
  return row?.on_chain === true && isExplorerUrl(row.explorer_url) ? row.explorer_url : null;
}

export function recordTypeLabel(recordType) {
  return RECORD_TYPE_LABELS[recordType] ?? "Unverified";
}

function pickAmount(row) {
  if (row.amount_usd != null) return { amount: Number(row.amount_usd), currency: "USD" };
  if (row.amount_usdc != null) return { amount: Number(row.amount_usdc), currency: "USDC" };
  return { amount: null, currency: "USD" };
}

function normalizeKind(row) {
  const kind = String(row.kind ?? "").toLowerCase();
  if (kind === "contribution" || kind === "disbursement") return kind;
  if (row.tranche != null) return Number(row.tranche) === 0 ? "contribution" : "disbursement";
  return "contribution";
}

export function normalizeLedgerRow(row = {}) {
  const recordType = ["program", "memo", "mock"].includes(row.record_type) ? row.record_type : row.record_type ?? "mock";
  return {
    ...row,
    ...pickAmount(row),
    record_type: recordType,
    on_chain: row.on_chain === true,
    kind: normalizeKind(row),
  };
}

/**
 * Older backends have no /fund/ledger. Map /fund/transactions rows onto the
 * ledger shape; we can't tell program from memo there, so on-chain rows get
 * the generic "onchain" type.
 */
export function transactionToLedgerRow(tx = {}) {
  const onChain = isSolanaSignature(tx.tx_hash) && !/mock|local|simulat|demo|fail/i.test(String(tx.status ?? ""));
  return normalizeLedgerRow({
    tx_hash: tx.tx_hash,
    record_type: onChain ? "onchain" : "mock",
    on_chain: onChain,
    explorer_url: onChain ? solanaExplorerTxUrl(tx.tx_hash) : null,
    amount_usdc: tx.amount_usdc,
    round_id: tx.round_id,
    tranche: tx.tranche,
    timestamp: tx.timestamp,
  });
}

export function formatLedgerTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toISOString().replace("T", " ").slice(0, 16) + " UTC";
}
