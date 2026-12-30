import React, { useState } from "react";
import { Zap } from "lucide-react";
import { formatMoney } from "../../utils/format";
import DonateModal from "../Donate/DonateModal";

export default function FundingIntelligence({
  region,
  estimate,
  charities = [],
  roundId,
}) {
  const [donateOpen, setDonateOpen] = useState(false);

  // CounterfactualEstimate uses *_usd field names (backend/models/counterfactual.py).
  const prevention = estimate?.prevention_cost_usd ?? region?.funding_gap ?? 0;
  const gap = region?.funding_gap ?? Math.max(prevention - (region?.committed_funding_usd || 0), 0);
  const committed = region?.committed_funding_usd ?? 0;
  const coverage = committed / Math.max(committed + gap, 1);

  return (
    <>
      <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Funding intelligence</div>
            <h3 className="mt-2 text-2xl font-semibold text-white">Commitments vs modeled intervention need</h3>
          </div>
          <div className="flex items-center gap-3">
            <div className="rounded-2xl border border-orange/30 bg-orange/10 px-4 py-3">
              <div className="text-xs uppercase tracking-[0.2em] text-orange">Coverage</div>
              <div className="mt-1 font-mono text-3xl text-white">{Math.round(coverage * 100)}%</div>
            </div>
            <div className="flex flex-col items-end gap-1">
              <button
                id="contribute-now-btn"
                type="button"
                onClick={() => setDonateOpen(true)}
                disabled={!roundId}
                aria-describedby={roundId ? undefined : "no-round-note"}
                className="relative flex items-center gap-2 rounded-2xl border border-teal-light/40 bg-teal/10 px-5 py-3 text-sm font-semibold text-teal-light transition-all hover:border-teal-light/70 hover:bg-teal/20 hover:shadow-[0_0_20px_rgba(100,220,200,0.2)] active:scale-95 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-teal/10 disabled:hover:shadow-none disabled:active:scale-100"
              >
                {roundId && (
                  <span className="pointer-events-none absolute -inset-px animate-ping rounded-2xl border border-teal-light/20" />
                )}
                <Zap size={15} className="shrink-0" />
                Contribute Now
              </button>
              {!roundId && (
                <span id="no-round-note" className="max-w-[14rem] text-right text-[11px] text-grey-mid">
                  No funding round is open for this region yet.
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-3">
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Committed</div>
            <div className="mt-2 font-mono text-3xl text-white">{formatMoney(committed)}</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Funding gap</div>
            <div className="mt-2 font-mono text-3xl text-red-alert">{formatMoney(gap)}</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Modeled prevention</div>
            <div className="mt-2 font-mono text-3xl text-teal-light">{formatMoney(prevention)}</div>
          </div>
        </div>

        <div className="mt-6 h-3 overflow-hidden rounded-full bg-grey-dark/60">
          <div className="h-full rounded-full bg-gradient-to-r from-teal-light to-orange" style={{ width: `${Math.max(6, coverage * 100)}%` }} />
        </div>

        <div className="mt-6">
          <div className="mb-3 text-xs uppercase tracking-[0.22em] text-grey-mid">Eligible operators in-region</div>
          <div className="grid gap-3 lg:grid-cols-2">
            {charities.length === 0 && <div className="text-sm text-grey-mid">No verified operators listed for this region yet.</div>}
            {charities.map((charity, index) => (
              <div key={charity.ein || charity.name || index} className="rounded-[20px] border border-grey-dark/70 bg-black/20 p-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="text-lg font-medium text-white">{charity.name}</div>
                    <div className="mt-1 text-xs uppercase tracking-[0.2em] text-grey-mid">{charity.ein || charity.source || "Verified operator"}</div>
                  </div>
                  {(charity.overall_score ?? charity.score) != null && (
                    <div className="rounded-full border border-teal-light/30 bg-teal/10 px-3 py-1 text-sm text-teal-light">
                      {charity.overall_score ?? charity.score}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      <DonateModal
        open={donateOpen && Boolean(roundId)}
        onClose={() => setDonateOpen(false)}
        regionName={region?.name}
        roundId={roundId}
      />
    </>
  );
}

