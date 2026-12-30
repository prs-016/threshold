import React from "react";

import { formatScore, isNum } from "../../utils/format";

// Bar scale per component key: [low, high] maps to 0-100% of the bar.
const SCALES = {
  thermal: [0, 3],
  heat_stress: [0, 16],
  bleaching_alert: [0, 5],
  oxygen: [0, 8],
  acidification: [280, 560],
  productivity: [0, 2],
  nutrients: [0, 7.5],
  pressure: [0, 1],
  stability: [0, 5],
};

export function barPercent(key, value) {
  if (!isNum(value)) return 0;
  const [lo, hi] = SCALES[key] ?? [0, 5];
  const v = key === "acidification" ? Number(value) : Math.abs(Number(value));
  return Math.max(0, Math.min(100, ((v - lo) / (hi - lo)) * 100));
}

function formatValue(value) {
  if (!isNum(value)) return "No data";
  const n = Number(value);
  return n.toFixed(Math.abs(n) >= 10 ? 1 : 2);
}

export default function ThresholdScoreBreakdown({ score = null, primaryDriver = "", breakdown = [] }) {
  const hasScore = isNum(score);
  const measured = breakdown.filter((item) => isNum(item.value)).length;

  return (
    <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Threshold score</div>
          <h3 className="mt-2 text-2xl font-semibold text-white">Primary drivers of escalation</h3>
        </div>
        <div className="rounded-2xl border border-red-alert/30 bg-red-alert/10 px-4 py-3 text-right">
          <div className="text-xs uppercase tracking-[0.2em] text-red-200">Current score</div>
          <div className={`mt-1 font-mono text-3xl ${hasScore ? "text-white" : "text-grey-mid"}`} data-testid="breakdown-score">
            {hasScore ? `${formatScore(score)} / 10` : "No data"}
          </div>
        </div>
      </div>

      <p className="mt-4 max-w-2xl text-sm text-grey-mid">
        {primaryDriver || (hasScore ? "" : "No measured inputs are stored for this region yet, so it has no score.")}
      </p>
      {breakdown.length > 0 && (
        <p className="mt-1 text-xs text-grey-mid">
          {measured} of {breakdown.length} inputs measured
        </p>
      )}

      <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {breakdown.map((item) => {
          const has = isNum(item.value);
          return (
            <div key={item.key} className="rounded-[22px] border border-grey-dark/70 bg-black/20 p-4" data-testid="breakdown-item">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="text-sm text-grey-light">{item.label}</div>
                  {item.detail && !/^no data$/i.test(String(item.detail)) && (
                    <div className="mt-1 text-xs uppercase tracking-[0.2em] text-grey-mid">{item.detail}</div>
                  )}
                </div>
                <div className={`font-mono text-lg ${has ? "text-white" : "text-sm text-grey-mid"}`}>{formatValue(item.value)}</div>
              </div>
              <div className="mt-4 h-2 overflow-hidden rounded-full bg-grey-dark/70">
                {has && (
                  <div
                    className={`h-full rounded-full ${
                      item.key === "stability" ? "bg-teal" : "bg-gradient-to-r from-teal-light via-orange to-red-alert"
                    }`}
                    style={{ width: `${barPercent(item.key, item.value)}%` }}
                  />
                )}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
