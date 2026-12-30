import { useMemo, useState } from "react";
import { HeartHandshake, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";

import PoolProgress from "../components/Matching/PoolProgress";
import useMatchingPools from "../hooks/useMatchingPools";
import { LIVE_PHASES, matchMoney } from "../utils/matching";

const FILTERS = [
  ["live", "Live"],
  ["done", "Ended or settled"],
  ["all", "All"],
];

/** /matching: every sponsor matching pool with its live progress. */
export default function MatchingPage() {
  const { pools, status, reload } = useMatchingPools();
  const [filter, setFilter] = useState("live");
  const shown = useMemo(() => {
    if (filter === "all") return pools;
    return pools.filter((p) => (filter === "live" ? LIVE_PHASES.has(p.phase) : !LIVE_PHASES.has(p.phase)));
  }, [pools, filter]);
  const pledged = pools.reduce((sum, p) => sum + (Number(p.matched_usd) || 0), 0);
  const paid = pools.reduce((sum, p) => sum + (Number(p.paid_usd) || 0), 0);

  return (
    <div className="mx-auto w-full max-w-5xl p-6 md:p-8">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs uppercase tracking-[0.28em] text-teal-light">
            <HeartHandshake className="h-4 w-4" aria-hidden="true" /> Matching pools
          </div>
          <h1 className="mt-2 text-3xl font-bold text-white">Sponsors matching donations</h1>
          <p className="mt-2 max-w-2xl text-sm text-grey-mid">
            A sponsor pledges to match Solana Pay (devnet USDC) donations to a region or a funding round, at a set
            ratio, until a cap is used up. Matches go first come, first served, and each one is recorded on Solana
            devnet when the server has a signer. The sponsor then pays the pledge to the NGO in devnet USDC, and that
            transfer is checked on chain.
          </p>
        </div>
        {status === "ready" && pools.length > 0 && (
          <dl className="grid grid-cols-2 gap-3 text-right">
            <div className="rounded-[18px] border border-white/10 bg-black/20 px-4 py-3">
              <dt className="text-[10px] uppercase tracking-[0.2em] text-grey-mid">Matched</dt>
              <dd className="font-mono text-xl text-white" data-testid="matching-total-matched">{matchMoney(pledged)}</dd>
            </div>
            <div className="rounded-[18px] border border-white/10 bg-black/20 px-4 py-3">
              <dt className="text-[10px] uppercase tracking-[0.2em] text-grey-mid">Paid to NGOs</dt>
              <dd className="font-mono text-xl text-white" data-testid="matching-total-paid">{matchMoney(paid)}</dd>
            </div>
          </dl>
        )}
      </header>

      <div className="mt-6 flex flex-wrap gap-2" role="group" aria-label="Filter pools">
        {FILTERS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setFilter(key)}
            aria-pressed={filter === key}
            className={`rounded-full border px-3 py-1.5 text-xs transition-colors ${
              filter === key ? "border-teal-light bg-teal-light/15 text-white" : "border-white/15 text-grey-mid hover:text-white"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {status === "loading" && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading pools…
        </div>
      )}
      {status === "error" && (
        <div role="alert" className="mt-6 rounded-[24px] border border-red-alert/30 bg-red-alert/10 p-6 text-sm text-red-300">
          Couldn't load matching pools.
          <button type="button" onClick={reload} className="ml-3 inline-flex items-center gap-1 underline">
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" /> Retry
          </button>
        </div>
      )}
      {status === "ready" && shown.length === 0 && (
        <div className="mt-6 rounded-[24px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center text-sm text-grey-mid" data-testid="matching-empty">
          {pools.length === 0 ? "No matching pools yet." : "No pools in this view."}
        </div>
      )}
      {status === "ready" && shown.length > 0 && (
        <ul className="mt-6 grid gap-4 md:grid-cols-2">
          {shown.map((pool) => (
            <li key={pool.id}>
              <PoolProgress pool={pool} />
              <div className="mt-1 px-1 text-[11px] text-grey-mid">
                {pool.match_count} match{pool.match_count === 1 ? "" : "es"}
                {pool.region_id && (
                  <>
                    {" · "}
                    <Link to={`/region/${encodeURIComponent(pool.region_id)}`} className="hover:text-white">
                      {pool.region_name || pool.region_id}
                    </Link>
                  </>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
