// Helpers for the /backtest page: lead-time wording and SVG chart geometry.
// Shapes follow backend/services/backtest.py.

const DAY_MS = 86_400_000;

export function dayNumber(iso) {
  const t = Date.parse(`${String(iso).slice(0, 10)}T00:00:00Z`);
  return Number.isNaN(t) ? null : Math.round(t / DAY_MS);
}

const isNum = (v) => v != null && v !== "" && Number.isFinite(Number(v));

/** "51 days before onset", "At least 180 days …", "Not reached before onset", or "No data". */
export function leadText(crossing, status) {
  if (status === "no_history" || status === "no_scores" || !crossing) return "No data";
  if (!crossing.crossed) return "Not reached before onset";
  const n = crossing.lead_days;
  if (n === 0) return "On the onset day";
  const days = `${n} day${n === 1 ? "" : "s"}`;
  return crossing.above_at_window_start ? `At least ${days} before onset (already above at window start)` : `${days} before onset`;
}

export const STATUS_LABELS = {
  ok: "Computed",
  partial: "Partial data",
  no_history: "No history",
  no_scores: "No scores",
};

/**
 * SVG geometry for one case: score (0-10, left axis) and DHW (right axis,
 * 0 to at least 16) over window_start .. event_end_date. Missing days and
 * null values break the lines instead of being bridged.
 */
export function chartGeometry(caseData, { width = 640, height = 220, pad = { l: 36, r: 40, t: 12, b: 26 } } = {}) {
  const series = Array.isArray(caseData?.series) ? caseData.series : [];
  const start = dayNumber(caseData?.window_start);
  const end = dayNumber(caseData?.event_end_date);
  if (start == null || end == null || end <= start) return null;
  const innerW = width - pad.l - pad.r;
  const innerH = height - pad.t - pad.b;
  const peakDhw = Math.max(0, ...series.filter((p) => isNum(p.dhw)).map((p) => Number(p.dhw)));
  const dhwMax = Math.max(16, Math.ceil(peakDhw / 4) * 4);
  const x = (iso) => pad.l + ((dayNumber(iso) - start) / (end - start)) * innerW;
  const yScore = (v) => pad.t + (1 - Number(v) / 10) * innerH;
  const yDhw = (v) => pad.t + (1 - Number(v) / dhwMax) * innerH;

  function path(key, y) {
    let d = "";
    let prev = null;
    for (const p of series) {
      const day = dayNumber(p.date);
      if (!isNum(p[key]) || day == null) {
        prev = null;
        continue;
      }
      const cmd = prev != null && day - prev === 1 ? "L" : "M";
      d += `${d ? " " : ""}${cmd}${x(p.date).toFixed(1)},${y(p[key]).toFixed(1)}`;
      prev = day;
    }
    return d;
  }

  const scoreOn = (iso) => series.find((p) => p.date === iso)?.score;
  const markers = [];
  for (const [kind, c] of [["watch", caseData.watch], ["critical", caseData.critical]]) {
    if (c?.crossed && c.first_crossed && isNum(scoreOn(c.first_crossed))) {
      markers.push({ kind, date: c.first_crossed, threshold: c.threshold, cx: x(c.first_crossed), cy: yScore(scoreOn(c.first_crossed)) });
    }
  }
  const levels = [caseData?.watch?.threshold, caseData?.critical?.threshold]
    .filter(isNum)
    .map((v) => ({ value: Number(v), y: yScore(v) }));

  return {
    width,
    height,
    pad,
    dhwMax,
    scorePath: path("score", yScore),
    dhwPath: path("dhw", yDhw),
    onsetX: x(caseData.onset_date),
    markers,
    levels,
    scoreTicks: [0, 5, 10].map((v) => ({ value: v, y: yScore(v) })),
    dhwTicks: [0, dhwMax / 2, dhwMax].map((v) => ({ value: v, y: yDhw(v) })),
    startLabel: caseData.window_start,
    endLabel: caseData.event_end_date,
    points: series.length,
  };
}
