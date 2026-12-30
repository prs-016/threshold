import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, ExternalLink } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import PoolProgress from "../components/Matching/PoolProgress";
import { api } from "../utils/api";
import { formatDate } from "../utils/format";
import { isExplorerUrl } from "../utils/ledger";
import { matchMoney, scopeLabel } from "../utils/matching";

function usePool(poolId) {
  const [state, setState] = useState({ pool: null, status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  useEffect(() => {
    let active = true;
    setState({ pool: null, status: "loading" });
    api.getMatchingPool(poolId).then(
      (pool) => active && setState({ pool, status: "ready" }),
      (err) => active && setState({ pool: null, status: err?.status === 404 ? "not_found" : "error" })
    );
    return () => {
      active = false;
    };
  }, [poolId, attempt]);
  return { ...state, reload };
}

function TxLink({ href, children }) {
  if (!isExplorerUrl(href)) return <span className="font-mono">{children}</span>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-mono hover:text-teal-light">
      {children}
      <ExternalLink className="h-3 w-3" aria-hidden="true" />
    </a>
  );
}

function short(value) {
  const text = String(value ?? "");
  return text.length > 16 ? `${text.slice(0, 8)}…${text.slice(-6)}` : text;
}

function Section({ title, children }) {
  return (
    <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-5">
      <h2 className="mb-3 text-xs uppercase tracking-[0.16em] text-grey-mid">{title}</h2>
      {children}
    </section>
  );
}

/** /matching/:poolId: one pool's terms, every match and the settlement. */
export default function MatchingPoolPage() {
  const { poolId } = useParams();
  const { pool, status, reload } = usePool(poolId);

  return (
    <div className="mx-auto w-full max-w-5xl p-6 md:p-8">
      <Link to="/matching" className="inline-flex items-center gap-1 text-xs text-grey-mid hover:text-white">
        <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All matching pools
      </Link>
      {status === "loading" && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading pool…
        </div>
      )}
      {status === "not_found" && (
        <div className="mt-6 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid" data-testid="pool-not-found">
          No matching pool with this id.
        </div>
      )}
      {status === "error" && (
        <div role="alert" className="mt-6 rounded-[24px] border border-red-alert/30 bg-red-alert/10 p-6 text-sm text-red-300">
          Couldn't load this pool.
          <button type="button" onClick={reload} className="ml-3 underline">
            Retry
          </button>
        </div>
      )}
      {status === "ready" && pool && (
        <div className="mt-4 flex flex-col gap-5">
          <header>
            <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">{scopeLabel(pool)}</div>
            <h1 className="mt-2 text-3xl font-bold text-white">
              {pool.sponsor_name}: {pool.ratio_label} match up to {matchMoney(pool.cap_usd)}
            </h1>
            <div className="mt-1 text-xs text-grey-mid">
              {formatDate(pool.starts_at, { withTime: true })} to {formatDate(pool.ends_at, { withTime: true })}
              {pool.closed_at && ` · closed ${formatDate(pool.closed_at, { withTime: true })}`}
            </div>
            {pool.note && <p className="mt-2 text-sm text-grey-light">{pool.note}</p>}
          </header>

          <PoolProgress pool={pool} link={false} />

          <Section title="Pledge">
            <dl className="grid gap-2 text-xs sm:grid-cols-[12rem_1fr]">
              <dt className="text-grey-mid">Matched so far</dt>
              <dd className="font-mono text-grey-light">{matchMoney(pool.matched_usd)} on {matchMoney(pool.donated_usd)} donated</dd>
              <dt className="text-grey-mid">Paid to the NGO</dt>
              <dd className="font-mono text-grey-light">{matchMoney(pool.paid_usd)}</dd>
              <dt className="text-grey-mid">Still pledged</dt>
              <dd className="font-mono text-grey-light">{matchMoney(pool.pledged_usd)}</dd>
              <dt className="text-grey-mid">Sponsor wallet</dt>
              <dd className="break-all font-mono text-grey-light">{pool.sponsor_wallet}</dd>
              <dt className="text-grey-mid">NGO wallet</dt>
              <dd className="break-all font-mono text-grey-light">{pool.ngo_wallet || "No data"}</dd>
            </dl>
            {pool.rule && <p className="mt-3 text-[11px] text-grey-mid">{pool.rule}</p>}
          </Section>

          <Section title="Settlement">
            {pool.settlement ? (
              <dl className="grid gap-2 text-xs sm:grid-cols-[12rem_1fr]" data-testid="pool-settlement">
                <dt className="text-grey-mid">Sponsor transfer (devnet USDC)</dt>
                <dd className="break-all text-grey-light">
                  <TxLink href={pool.settlement.explorer_url}>{pool.settlement.tx_signature}</TxLink>
                </dd>
                <dt className="text-grey-mid">Amount received by the NGO</dt>
                <dd className="font-mono text-grey-light">{matchMoney(pool.settlement.settled_usd)}</dd>
                <dt className="text-grey-mid">Checked on</dt>
                <dd className="text-grey-light">{formatDate(pool.settlement.settled_at, { withTime: true })}</dd>
                <dt className="text-grey-mid">Settlement record</dt>
                <dd className="break-all text-grey-light">
                  {pool.settlement.record_on_chain ? (
                    <TxLink href={pool.settlement.record_explorer_url}>{short(pool.settlement.record_tx_hash)}</TxLink>
                  ) : (
                    "Not on chain"
                  )}
                </dd>
              </dl>
            ) : (
              <p className="text-sm text-grey-mid">Not settled yet. The sponsor pays the pledge to the NGO once the pool ends.</p>
            )}
          </Section>

          <Section title={`Matches (${pool.matches?.length ?? 0})`}>
            {pool.matches?.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="uppercase tracking-[0.14em] text-grey-mid">
                    <tr>
                      <th className="px-3 py-2 font-medium">Donation</th>
                      <th className="px-3 py-2 font-medium">Matched</th>
                      <th className="px-3 py-2 font-medium">Status</th>
                      <th className="px-3 py-2 font-medium">Donor transfer</th>
                      <th className="px-3 py-2 font-medium">Match record</th>
                      <th className="px-3 py-2 font-medium">Receipt</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pool.matches.map((m) => (
                      <tr key={m.donation_signature} className="border-t border-white/5 text-grey-light" data-testid="pool-match-row">
                        <td className="px-3 py-2 font-mono">{matchMoney(m.donation_usd)}</td>
                        <td className="px-3 py-2 font-mono text-white">{matchMoney(m.matched_usd)}</td>
                        <td className="px-3 py-2">{m.status === "paid" ? "Paid" : "Pledged"}</td>
                        <td className="px-3 py-2">
                          <TxLink href={m.donation_explorer_url}>{short(m.donation_signature)}</TxLink>
                        </td>
                        <td className="px-3 py-2">
                          {m.on_chain ? <TxLink href={m.record_explorer_url}>{short(m.record_tx_hash)}</TxLink> : "Not on chain"}
                        </td>
                        <td className="px-3 py-2">
                          {m.contribution_id ? (
                            <Link to={`/receipt/${encodeURIComponent(m.contribution_id)}`} className="hover:text-teal-light">
                              View
                            </Link>
                          ) : (
                            "No data"
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="text-sm text-grey-mid" data-testid="pool-no-matches">
                No donations matched yet.
              </p>
            )}
          </Section>
        </div>
      )}
    </div>
  );
}
