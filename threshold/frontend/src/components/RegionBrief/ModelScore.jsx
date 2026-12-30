import React from "react";

import { coverageLabel, formatScore, isNum } from "../../utils/format";

// Shape: RegionScore in backend/models/region.py
// { threshold_proximity_score (nullable), method, method_note, model_available, as_of,
//   window_days, alert_level, data_coverage, missing_inputs: [], components: [] }

export function scoreMethodLabel(method) {
  if (method === "threshold_net") return "ThresholdNet";
  if (method === "heuristic") return "Heuristic";
  return method ? String(method) : "Unknown method";
}

/** Tooltip text: what scored it, coverage, why the model was not used, and what is missing. */
export function scoreNote(score) {
  if (!score) return "";
  const parts = [];
  parts.push(
    score.method === "threshold_net"
      ? "Scored by the ThresholdNet model."
      : "Scored by the rule-based heuristic (IPCC/NOAA thresholds)."
  );
  const coverage = coverageLabel(score.data_coverage);
  if (coverage) parts.push(`${coverage}.`);
  if (score.method_note) parts.push(String(score.method_note).replace(/\.?$/, "."));
  const missing = Array.isArray(score.missing_inputs) ? score.missing_inputs.filter(Boolean) : [];
  if (missing.length) parts.push(`Missing inputs: ${missing.join(", ")}.`);
  return parts.join(" ");
}

export default function ModelScore({ score, loading = false }) {
  if (loading && !score) {
    return (
      <div className="mt-2 text-[11px] uppercase tracking-[0.18em] text-grey-mid" data-testid="model-score-loading">
        Scoring…
      </div>
    );
  }

  if (!score) {
    return (
      <div className="mt-2 text-[11px] text-grey-mid" data-testid="model-score-unavailable">
        Live model score unavailable
      </div>
    );
  }

  const hasValue = isNum(score.threshold_proximity_score);
  const isNet = score.method === "threshold_net";
  const note = scoreNote(score);
  const missing = Array.isArray(score.missing_inputs) ? score.missing_inputs.filter(Boolean) : [];

  return (
    <div className="mt-2 max-w-xs text-right" data-testid="model-score" title={note}>
      <div className="flex items-center justify-end gap-2 text-xs">
        <span className="text-grey-mid">Model score</span>
        <span className={`font-mono ${hasValue ? "text-white" : "text-grey-mid"}`} data-testid="model-score-value">
          {formatScore(score.threshold_proximity_score)}
        </span>
        {hasValue && (
          <span
            data-testid="model-score-method"
            className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
              isNet ? "border-teal-light/50 bg-teal/20 text-teal-light" : "border-grey-mid/30 bg-white/5 text-grey-mid"
            }`}
          >
            {scoreMethodLabel(score.method)}
          </span>
        )}
      </div>
      {(coverageLabel(score.data_coverage) || score.method_note || missing.length > 0) && (
        <div className="mt-1 text-[10px] leading-snug text-grey-mid" data-testid="model-score-note">
          {hasValue && coverageLabel(score.data_coverage)}
          {score.method_note && <div>{score.method_note}</div>}
          {missing.length > 0 && <div data-testid="model-score-missing">Missing: {missing.join(", ")}</div>}
        </div>
      )}
    </div>
  );
}
