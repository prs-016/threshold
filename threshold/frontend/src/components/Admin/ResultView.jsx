import { isExplorerUrl } from "../../utils/ledger";

/** Shows the API answer to an admin write: status, record type, explorer link, fallback reason, raw JSON. */
export default function ResultView({ entry }) {
  if (!entry) return null;
  const { action, target, result, error } = entry;
  if (error) {
    return (
      <div role="alert" className="mt-4 rounded-md border border-red-500/40 bg-red-500/10 p-3 text-sm text-red-200">
        <div className="font-semibold">
          {action} failed{error.status ? ` (HTTP ${error.status})` : ""}
        </div>
        <div className="mt-1">{error.message}</div>
      </div>
    );
  }
  if (!result || typeof result !== "object") return null;
  const tx = result.tx_hash || result.solana_tx || result.signature || null;
  const explorer = isExplorerUrl(result.explorer_url) ? result.explorer_url : null;
  return (
    <div data-testid="admin-result" className="mt-4 rounded-md border border-teal/40 bg-teal/10 p-3 text-sm text-grey-light">
      <div className="font-semibold text-white">
        {action} done{target ? ` · ${target}` : ""}
      </div>
      <dl className="mt-2 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        {result.status != null ? (
          <>
            <dt className="text-grey-mid">Status</dt>
            <dd>{String(result.status)}</dd>
          </>
        ) : null}
        {result.message ? (
          <>
            <dt className="text-grey-mid">Message</dt>
            <dd>{result.message}</dd>
          </>
        ) : null}
        <dt className="text-grey-mid">Record type</dt>
        <dd data-testid="admin-result-record-type">{result.record_type ?? "Not given"}</dd>
        {tx ? (
          <>
            <dt className="text-grey-mid">Transaction</dt>
            <dd className="break-all font-mono text-xs">{tx}</dd>
          </>
        ) : null}
        <dt className="text-grey-mid">Explorer</dt>
        <dd>
          {explorer ? (
            <a href={explorer} target="_blank" rel="noopener noreferrer" className="text-teal-light underline">
              View on Solana Explorer (devnet)
            </a>
          ) : (
            "No on-chain link"
          )}
        </dd>
        {result.fallback_reason ? (
          <>
            <dt className="text-grey-mid">Fallback reason</dt>
            <dd data-testid="admin-result-fallback">{result.fallback_reason}</dd>
          </>
        ) : null}
      </dl>
      <details className="mt-2">
        <summary className="cursor-pointer text-xs text-grey-mid">Full response</summary>
        <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all text-xs">{JSON.stringify(result, null, 2)}</pre>
      </details>
    </div>
  );
}
