import React from "react";

import { formatMoney, formatMultiplier, isNum } from "../../utils/format";
import SourceLink from "../shared/SourceLink";

/** True when the estimate has sourced cost figures to show. */
export function hasSourcedCosts(estimate) {
  if (!estimate || estimate.available === false) return false;
  return isNum(estimate.prevention_cost_usd) || isNum(estimate.recovery_cost_usd);
}

export default function BranchingPaths({ estimate, region }) {
  const sourced = hasSourcedCosts(estimate);
  const breakdown = Object.entries({ ...(estimate?.prevention_breakdown || {}), ...(estimate?.recovery_breakdown || {}) }).filter(
    ([, value]) => isNum(value)
  );

  return (
    <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Branching paths</div>
          <h3 className="mt-2 text-2xl font-semibold text-white">Counterfactual cost curve</h3>
        </div>
        <div className="rounded-2xl border border-red-alert/30 bg-red-alert/10 px-4 py-3 text-right">
          <div className="text-xs uppercase tracking-[0.2em] text-red-200">Multiplier</div>
          <div className="mt-1 font-mono text-3xl text-white">{sourced ? formatMultiplier(estimate.cost_multiplier) : "—"}</div>
        </div>
      </div>

      {!sourced ? (
        <div className="mt-6 rounded-[24px] border border-grey-dark/70 bg-black/20 p-5" data-testid="costs-unsourced">
          <div className="text-lg text-white">Cost estimates not sourced yet</div>
          <p className="mt-2 text-sm text-grey-mid">
            {estimate?.note ||
              `No published prevention or recovery cost figures are on file for ${region?.name ?? "this region"}, so no numbers are shown.`}
          </p>
          <SourceLink url={estimate?.source_url} className="mt-3" />
        </div>
      ) : (
        <>
          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <div className="rounded-[24px] border border-teal-light/30 bg-teal/10 p-5">
              <div className="text-xs uppercase tracking-[0.2em] text-teal-light">Intervene now</div>
              <div className="mt-2 font-mono text-4xl text-white">{formatMoney(estimate.prevention_cost_usd)}</div>
              <p className="mt-3 text-sm text-grey-light">
                Prevention cost for {region?.name}: monitoring, response deployment, and resilience spending before the threshold.
              </p>
            </div>
            <div className="rounded-[24px] border border-red-alert/30 bg-red-alert/10 p-5">
              <div className="text-xs uppercase tracking-[0.2em] text-red-200">Recover later</div>
              <div className="mt-2 font-mono text-4xl text-white">{formatMoney(estimate.recovery_cost_usd)}</div>
              <p className="mt-3 text-sm text-grey-light">
                Recovery costs roll up ecosystem loss, displaced livelihoods, and infrastructure damage after the system tips.
              </p>
            </div>
          </div>
          {estimate.note && <p className="mt-3 text-xs text-grey-mid">{estimate.note}</p>}
          <SourceLink url={estimate.source_url} className="mt-3" />

          {breakdown.length > 0 && (
            <div className="mt-6 grid gap-3 md:grid-cols-3">
              {breakdown.map(([key, value]) => (
                <div key={key} className="rounded-[20px] border border-grey-dark/70 bg-black/20 p-4">
                  <div className="text-xs uppercase tracking-[0.2em] text-grey-mid">{key.replaceAll("_", " ")}</div>
                  <div className="mt-2 font-mono text-2xl text-white">{formatMoney(value)}</div>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
