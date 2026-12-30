import React, { useState } from "react";
import { Zap } from "lucide-react";
import { formatMoney, formatPercent, isNum } from "../../utils/format";
import DonateModal from "../Donate/DonateModal";
import MatchingPoolStrip from "../Matching/MatchingPoolStrip";
import useMatchingPools from "../../hooks/useMatchingPools";
import { poolsForRound } from "../../utils/matching";
import CharityCard from "../shared/CharityCard";

export default function FundingIntelligence({
  region,
  estimate,
  charities = [],
  roundId,
  activeRound = null,
}) {
  const [donateOpen, setDonateOpen] = useState(false);
  const { pools: matchingPools } = useMatchingPools({ regionId: region?.id, enabled: Boolean(region?.id) });
  const roundPools = roundId ? poolsForRound(matchingPools, { id: roundId, region_id: activeRound?.region_id ?? region?.id }) : [];

  // Committed and coverage come from the region's open THRESHOLD round (raised vs
  // target). The modeled prevention cost is only shown when the estimate is
  // sourced (available !== false); nothing falls back to 0 or to the gap.
  const prevention = estimate?.available === false ? null : estimate?.prevention_cost_usd ?? null;
  const gap = isNum(region?.funding_gap) ? Number(region.funding_gap) : null;
  const raised = isNum(activeRound?.raised_amount) ? Number(activeRound.raised_amount) : null;
  const target = isNum(activeRound?.target_amount) ? Number(activeRound.target_amount) : null;
  const committed = raised ?? (isNum(region?.committed_funding_usd) ? Number(region.committed_funding_usd) : null);
  const coverage = raised != null && target ? raised / target : null;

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
              <div className="mt-1 font-mono text-3xl text-white" data-testid="funding-coverage">{formatPercent(coverage)}</div>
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
            {target != null && <div className="mt-1 text-xs text-grey-mid">of {formatMoney(target)} round target</div>}
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Funding gap</div>
            <div className="mt-2 font-mono text-3xl text-red-400">{formatMoney(gap)}</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Modeled prevention</div>
            {prevention != null ? (
              <div className="mt-2 font-mono text-3xl text-teal-light">{formatMoney(prevention)}</div>
            ) : (
              <div className="mt-2 text-sm text-grey-mid" data-testid="prevention-unsourced">Cost estimates not sourced yet</div>
            )}
          </div>
        </div>

        <div className="mt-6 h-3 overflow-hidden rounded-full bg-grey-dark/60">
          {coverage != null && (
            <div
              className="h-full rounded-full bg-gradient-to-r from-teal-light to-orange"
              style={{ width: `${Math.min(100, Math.max(2, coverage * 100))}%` }}
            />
          )}
        </div>

        {matchingPools.length > 0 && (
          <div className="mt-6">
            <MatchingPoolStrip pools={matchingPools} title="Sponsor matching" />
          </div>
        )}

        <div className="mt-6">
          <div className="mb-3 text-xs uppercase tracking-[0.22em] text-grey-mid">EIN-verified operators in region</div>
          <div className="grid gap-3 lg:grid-cols-2">
            {charities.length === 0 && <div className="text-sm text-grey-mid">No verified operators listed for this region yet.</div>}
            {charities.map((charity, index) => (
              <CharityCard key={charity.ein || charity.name || index} charity={charity} />
            ))}
          </div>
        </div>
      </section>

      <DonateModal
        open={donateOpen && Boolean(roundId)}
        onClose={() => setDonateOpen(false)}
        regionName={region?.name}
        roundId={roundId}
        matchingPools={roundPools}
      />
    </>
  );
}

