import React from "react";
import { ExternalLink } from "lucide-react";

import { isSolanaSignature, solanaExplorerTxUrl } from "../../config";
import { formatMoney, formatMultiplier, isNum } from "../../utils/format";
import CharityCard from "../shared/CharityCard";
import SourceLink from "../shared/SourceLink";

// Transactions follow FundTransaction (backend/models/transaction.py):
// tx_hash, round_id, tranche, amount_usdc, timestamp, status, memo.
function txKey(tx, index) {
  return tx.tx_hash || `${tx.round_id ?? "round"}-${tx.tranche ?? 0}-${tx.timestamp ?? index}`;
}

function shortHash(hash) {
  if (!hash) return "—";
  return hash.length > 20 ? `${hash.slice(0, 8)}…${hash.slice(-8)}` : hash;
}

function isOnChain(tx) {
  return isSolanaSignature(tx.tx_hash) && !/mock|local|simulat|demo|fail/i.test(String(tx.status ?? ""));
}

export default function ImpactRegistry({ impact = [], transactions = [], charities = [] }) {
  return (
    <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Impact registry</div>
          <h3 className="mt-2 text-2xl font-semibold text-white">Post-round transparency</h3>
        </div>
        <div className="text-sm text-grey-mid">{transactions.length} recent ledger records</div>
      </div>

      <div className="mt-6 grid gap-4 xl:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
        <div className="space-y-3">
          {impact.length === 0 && <div className="text-sm text-grey-mid">No historical cases yet.</div>}
          {impact.map((item, index) => (
            <div key={item.case_id ?? index} className="rounded-[22px] border border-grey-dark/70 bg-black/20 p-4">
              <div className="flex items-center justify-between gap-4">
                <div>
                  <div className="text-lg text-white">{item.event ?? item.event_name}</div>
                  <div className="mt-1 text-sm text-grey-mid">{item.region}</div>
                </div>
                {isNum(item.cost_multiplier) && (
                  <div className="font-mono text-xl text-teal-light">{formatMultiplier(item.cost_multiplier)}</div>
                )}
              </div>
              {isNum(item.recovery_cost_usd ?? item.recovery_cost) || isNum(item.prevention_cost_usd ?? item.prevention_cost) ? (
                <div className="mt-3 text-sm text-grey-light">
                  Recovery cost: {formatMoney(item.recovery_cost_usd ?? item.recovery_cost)} vs prevention:{" "}
                  {formatMoney(item.prevention_cost_usd ?? item.prevention_cost)}
                </div>
              ) : (
                <div className="mt-3 text-sm text-grey-mid">Cost estimates not sourced yet</div>
              )}
              <SourceLink url={item.source_url} className="mt-2" />
            </div>
          ))}
        </div>

        <div className="rounded-[22px] border border-grey-dark/70 bg-black/20 p-4">
          <div className="text-xs uppercase tracking-[0.2em] text-grey-mid">Recent transactions</div>
          <div className="mt-4 space-y-3">
            {transactions.length === 0 && <div className="text-sm text-grey-mid">No transactions recorded yet.</div>}
            {transactions.map((tx, index) => (
              <div key={txKey(tx, index)} className="rounded-[18px] border border-grey-dark/60 bg-white/[0.03] p-3" data-testid="tx-row">
                <div className="flex items-center justify-between gap-4 text-sm">
                  {isOnChain(tx) ? (
                    <a
                      href={solanaExplorerTxUrl(tx.tx_hash)}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 font-mono text-white hover:text-teal-light"
                      title={tx.tx_hash}
                    >
                      {shortHash(tx.tx_hash)}
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  ) : (
                    <span className="font-mono text-white" title={tx.tx_hash}>
                      {shortHash(tx.tx_hash)}
                    </span>
                  )}
                  <span className="text-teal-light">{formatMoney(tx.amount_usdc)} USDC</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-x-3 text-xs uppercase tracking-[0.16em] text-grey-mid">
                  <span>{tx.timestamp}</span>
                  {tx.status && <span>{tx.status}</span>}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {charities.length > 0 && (
        <div className="mt-8">
          <div className="text-xs uppercase tracking-[0.28em] text-teal-light">Verified Partners</div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {charities.map((c, index) => (
              <CharityCard key={c.ein ?? c.name ?? index} charity={c} compact />
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
