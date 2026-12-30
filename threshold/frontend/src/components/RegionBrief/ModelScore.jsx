import React from "react";

// Shape: RegionScore in backend/models/region.py
// { threshold_proximity_score, method: "threshold_net" | "heuristic", model_available, as_of, window_days, ... }

export function scoreMethodLabel(method) {
  if (method === "threshold_net") return "ThresholdNet";
  if (method === "heuristic") return "Heuristic";
  return method ? String(method) : "Unknown method";
}

export default function ModelScore({ score, loading = false }) {
  const value = Number(score?.threshold_proximity_score);

  if (loading && !score) {
    return (
      <div className="mt-2 text-[11px] uppercase tracking-[0.18em] text-grey-mid" data-testid="model-score-loading">
        Scoring…
      </div>
    );
  }

  if (!score || !Number.isFinite(value)) {
    return (
      <div className="mt-2 text-[11px] text-grey-mid" data-testid="model-score-unavailable">
        Live model score unavailable
      </div>
    );
  }

  const isNet = score.method === "threshold_net";
  return (
    <div className="mt-2 flex items-center justify-end gap-2 text-xs" data-testid="model-score">
      <span className="text-grey-mid">Model score</span>
      <span className="font-mono text-white">{value.toFixed(1)}</span>
      <span
        data-testid="model-score-method"
        title={
          isNet
            ? "Scored by the ThresholdNet model"
            : "Scored by the rule-based heuristic (IPCC/NOAA thresholds) because the model is not loaded"
        }
        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
          isNet ? "border-teal-light/50 bg-teal/20 text-teal-light" : "border-grey-mid/30 bg-white/5 text-grey-mid"
        }`}
      >
        {scoreMethodLabel(score.method)}
      </span>
    </div>
  );
}
