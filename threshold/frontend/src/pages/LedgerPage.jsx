import { ExternalLink, RefreshCw } from "lucide-react";

import useLedger from "../hooks/useLedger";
import { formatMoney, titleCase } from "../utils/format";
import { formatLedgerTime, ledgerExplorerUrl, recordTypeLabel } from "../utils/ledger";

const BADGE_CLASSES = {
  program: "border-teal-light/50 bg-teal/20 text-teal-light",
  memo: "border-yellow/40 bg-yellow/10 text-yellow",
  onchain: "border-teal-light/40 bg-teal/10 text-teal-light",
  mock: "border-grey-mid/30 bg-white/5 text-grey-mid",
};

function shortHash(hash) {
  if (!hash) return "—";
  return hash.length > 20 ? `${hash.slice(0, 8)}…${hash.slice(-8)}` : hash;
}

export function RecordTypeBadge({ recordType }) {
  return (
    <span
      data-testid="record-type-badge"
      className={`inline-block rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${
        BADGE_CLASSES[recordType] ?? BADGE_CLASSES.mock
      }`}
    >
      {recordTypeLabel(recordType)}
    </span>
  );
}

export function LedgerRow({ row }) {
  const explorer = ledgerExplorerUrl(row);
  return (
    <tr className="border-t border-grey-dark/60" data-testid="ledger-row">
      <td className="px-4 py-3 capitalize text-white">{row.kind}</td>
      <td className="px-4 py-3 font-mono text-xs text-grey-light">{row.round_id ? titleCase(row.round_id) : "—"}</td>
      <td className="px-4 py-3 font-mono text-teal-light">
        {formatMoney(row.amount)} <span className="text-xs text-grey-mid">{row.currency}</span>
      </td>
      <td className="px-4 py-3">
        <RecordTypeBadge recordType={row.record_type} />
      </td>
      <td className="px-4 py-3 font-mono text-xs">
        {explorer ? (
          <a
            href={explorer}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-white hover:text-teal-light"
            title={row.tx_hash}
          >
            {shortHash(row.tx_hash)}
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
            <span className="sr-only">View on Solana Explorer</span>
          </a>
        ) : (
          <span className="text-grey-mid" title={row.tx_hash}>
            {shortHash(row.tx_hash)}
          </span>
        )}
      </td>
      <td className="px-4 py-3 font-mono text-xs text-grey-mid">{formatLedgerTime(row.timestamp)}</td>
    </tr>
  );
}

export default function LedgerPage() {
  const { rows, status, source, reload } = useLedger();

  return (
    <div className="mx-auto w-full max-w-7xl p-6 md:p-8">
      <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Threshold Fund</div>
      <h1 className="mt-2 text-3xl font-bold text-white">Transparency ledger</h1>
      <p className="mt-3 max-w-3xl text-sm text-grey-mid">
        Each contribution and disbursement is written to Solana devnet, either through the Threshold program or as a
        memo transaction, and links to Solana Explorer so anyone can check it. Rows marked "Local demo" were recorded
        only in this app's database because no devnet signer is set up.
      </p>
      {source === "transactions" && (
        <p className="mt-2 text-xs text-grey-mid" data-testid="ledger-fallback-note">
          This backend has no ledger endpoint yet, so these rows come from the recent transactions list.
        </p>
      )}

      <section className="mt-6 overflow-hidden rounded-[24px] border border-grey-dark/80 bg-white/[0.03]">
        {status === "loading" && (
          <div className="p-8 text-center text-sm text-grey-mid" role="status">
            Loading ledger…
          </div>
        )}

        {status === "error" && (
          <div className="p-8 text-center" role="alert" data-testid="ledger-error">
            <p className="text-sm text-white">Couldn't load the ledger.</p>
            <p className="mt-1 text-xs text-grey-mid">Check that the backend is running and VITE_API_URL points at it.</p>
            <button
              type="button"
              onClick={reload}
              className="mt-4 inline-flex items-center gap-2 rounded-full border border-teal-light/40 px-4 py-1.5 text-sm text-teal-light hover:bg-teal/10"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Try again
            </button>
          </div>
        )}

        {status === "ready" && rows.length === 0 && (
          <div className="p-8 text-center text-sm text-grey-mid" data-testid="ledger-empty">
            No ledger records yet. Contributions and disbursements will show up here once they are made.
          </div>
        )}

        {status === "ready" && rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs uppercase tracking-[0.16em] text-grey-mid">
                <tr>
                  <th className="px-4 py-3 font-medium">Kind</th>
                  <th className="px-4 py-3 font-medium">Round</th>
                  <th className="px-4 py-3 font-medium">Amount</th>
                  <th className="px-4 py-3 font-medium">Record</th>
                  <th className="px-4 py-3 font-medium">Transaction</th>
                  <th className="px-4 py-3 font-medium">Time</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <LedgerRow key={row.tx_hash || `${row.round_id}-${row.timestamp}-${index}`} row={row} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
