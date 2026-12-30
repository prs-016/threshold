import React from "react";
import { formatMoney, formatMultiplier, isNum, titleCase } from "../../utils/format";
import MatchingPoolStrip from "../Matching/MatchingPoolStrip";

// Fields come from FundingRoundSummary (backend/models/funding.py).
// partner_name only exists on FundingRoundDetail, so it is optional here.
export default function FundingRound({ round, onContribute, pools = [] }) {
  const raised = Number(round.raised_amount) || 0;
  const target = Number(round.target_amount) || 0;
  const progress = Math.min(100, (raised / Math.max(target, 1)) * 100);

  return (
    <article className="relative flex h-full flex-col overflow-hidden rounded-[28px] border border-grey-dark/80 bg-[linear-gradient(180deg,rgba(255,255,255,0.03),rgba(255,255,255,0.015))] p-5">
      <div className="absolute inset-x-0 top-0 h-1 bg-gradient-to-r from-orange via-red-alert to-teal-light" />
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">{titleCase(round.threat_type)}</div>
          <h3 className="mt-2 text-2xl font-semibold text-white">{round.title || round.region_name}</h3>
          {round.title && round.region_name && <div className="mt-1 text-sm text-grey-mid">{round.region_name}</div>}
        </div>
        {isNum(round.cost_multiplier) && (
          <div
            className="whitespace-nowrap rounded-full border border-orange/30 bg-orange/10 px-3 py-1 text-sm text-orange"
            title="Modeled recovery cost divided by prevention cost"
          >
            {formatMultiplier(round.cost_multiplier)} cost multiplier
          </div>
        )}
      </div>

      <div className="mt-5 grid gap-3 md:grid-cols-2">
        <div className="rounded-[20px] border border-grey-dark/70 bg-black/20 p-4">
          <div className="text-xs uppercase tracking-[0.2em] text-grey-mid">Raised</div>
          <div className="mt-2 font-mono text-2xl text-white">{formatMoney(raised)}</div>
        </div>
        <div className="rounded-[20px] border border-grey-dark/70 bg-black/20 p-4">
          <div className="text-xs uppercase tracking-[0.2em] text-grey-mid">Target</div>
          <div className="mt-2 font-mono text-2xl text-white">{formatMoney(target)}</div>
        </div>
      </div>

      <div className="mt-5 h-3 overflow-hidden rounded-full bg-grey-dark/70" aria-label={`${Math.round(progress)}% funded`}>
        <div className="h-full rounded-full bg-gradient-to-r from-teal-light to-orange" style={{ width: `${Math.max(progress, 4)}%` }} />
      </div>

      <div className="mt-5 flex flex-wrap gap-3 text-sm text-grey-light">
        {round.deadline && (
          <div className="rounded-[16px] border border-grey-dark/70 bg-black/20 px-3 py-2">
            <span className="text-xs uppercase tracking-[0.2em] text-grey-mid">Deadline</span>
            <span className="ml-2 font-mono text-white">{String(round.deadline).slice(0, 10)}</span>
          </div>
        )}
        {round.partner_name && (
          <div className="rounded-[16px] border border-grey-dark/70 bg-black/20 px-3 py-2">
            <span className="text-xs uppercase tracking-[0.2em] text-grey-mid">Partner</span>
            <span className="ml-2 text-white">{round.partner_name}</span>
          </div>
        )}
      </div>

      {pools.length > 0 && (
        <div className="mt-5">
          <MatchingPoolStrip pools={pools} compact />
        </div>
      )}

      <div className="mt-auto pt-5">
        <button
          type="button"
          onClick={() => onContribute?.(round)}
          className="w-full rounded-full bg-teal px-4 py-3 text-sm font-semibold uppercase tracking-[0.22em] text-navy transition hover:bg-teal-light"
        >
          Contribute
        </button>
      </div>
    </article>
  );
}
