import { isNum } from "./format";

export const MIN_COMPARE = 2;
export const MAX_COMPARE = 4;

/**
 * Colour-blind-safe series colours, fixed order (validated against the navy
 * #0A1628 surface: CVD ΔE >= 11 for adjacent pairs, contrast >= 3:1). A region
 * keeps its colour by its position in the selection; dash patterns add a
 * second, non-colour cue.
 */
export const COMPARE_SERIES = [
  { color: "#338ced", dash: "", name: "blue, solid" },
  { color: "#e76624", dash: "8 4", name: "orange, dashed" },
  { color: "#00a888", dash: "2 4", name: "green, dotted" },
  { color: "#d28e05", dash: "10 4 2 4", name: "amber, dash-dot" },
];

export const COMPARE_METRICS = [
  { key: "threshold_proximity_score", label: "Threshold score", unit: "", digits: 1 },
  { key: "sst_anomaly", label: "SST anomaly", unit: " °C", digits: 2 },
  { key: "dhw_current", label: "Degree heating weeks", unit: " °C-wks", digits: 1 },
];

/** "a,b,,a,c" -> ["a","b","c"]: trimmed, de-duplicated, at most MAX_COMPARE. */
export function parseRegionIds(value) {
  if (!value) return [];
  const seen = [];
  for (const part of String(value).split(",")) {
    const id = part.trim();
    if (id && !seen.includes(id)) seen.push(id);
    if (seen.length === MAX_COMPARE) break;
  }
  return seen;
}

export function serializeRegionIds(ids) {
  return parseRegionIds((ids ?? []).join(","));
}

/** "2026-12-30" or ISO timestamp -> epoch ms (UTC), or null. */
export function dateValue(value) {
  if (value == null || value === "") return null;
  const text = String(value);
  const t = Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(text) ? `${text}T00:00:00Z` : text);
  return Number.isFinite(t) ? t : null;
}

/** Measured points only (null readings are dropped, never drawn as 0), oldest first. */
export function seriesPoints(rows, key) {
  if (!Array.isArray(rows)) return [];
  return rows
    .map((row) => ({ date: row?.date, t: dateValue(row?.date), value: isNum(row?.[key]) ? Number(row[key]) : null }))
    .filter((p) => p.t != null && p.value != null)
    .sort((a, b) => a.t - b.t);
}

/** Keep at most `max` points (evenly strided, always keeping the newest). */
export function downsample(points, max = 300) {
  if (points.length <= max) return points;
  const step = points.length / max;
  const out = [];
  for (let i = 0; i < max; i += 1) out.push(points[Math.floor(i * step)]);
  out[out.length - 1] = points[points.length - 1];
  return out;
}

/**
 * Shared scales and SVG paths for overlaid series.
 * series: [{ id, points:[{t,value}] }]. Returns null when no series has a point.
 */
export function buildChart(series, { width = 720, height = 280, pad = { top: 16, right: 16, bottom: 32, left: 48 } } = {}) {
  const all = series.flatMap((s) => s.points);
  if (!all.length) return null;
  let tMin = Math.min(...all.map((p) => p.t));
  let tMax = Math.max(...all.map((p) => p.t));
  let vMin = Math.min(...all.map((p) => p.value));
  let vMax = Math.max(...all.map((p) => p.value));
  if (tMin === tMax) {
    tMin -= 86_400_000;
    tMax += 86_400_000;
  }
  if (Math.abs(vMax - vMin) < 1e-9) {
    vMin -= 1;
    vMax += 1;
  } else {
    const margin = (vMax - vMin) * 0.08;
    vMin -= margin;
    vMax += margin;
  }
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;
  const x = (t) => pad.left + ((t - tMin) / (tMax - tMin)) * innerW;
  const y = (v) => pad.top + innerH - ((v - vMin) / (vMax - vMin)) * innerH;

  const lines = series.map((s) => {
    const pts = downsample(s.points);
    const path = pts.map((p, i) => `${i === 0 ? "M" : "L"}${x(p.t).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
    const last = pts[pts.length - 1];
    return { id: s.id, path, count: s.points.length, last: last ? { cx: x(last.t), cy: y(last.value) } : null };
  });

  const yTicks = Array.from({ length: 5 }, (_, i) => vMin + ((vMax - vMin) * i) / 4).map((v) => ({ value: v, y: y(v) }));
  const xTicks = [tMin, (tMin + tMax) / 2, tMax].map((t) => ({ t, x: x(t) }));
  return { width, height, pad, innerW, innerH, x, y, tMin, tMax, vMin, vMax, lines, yTicks, xTicks };
}

/** Rows for the accessible data table: one per date, a value (or null) per region. */
export function seriesTable(series) {
  const byDate = new Map();
  series.forEach((s) => {
    s.points.forEach((p) => {
      if (!byDate.has(p.t)) byDate.set(p.t, { t: p.t, date: p.date, values: {} });
      byDate.get(p.t).values[s.id] = p.value;
    });
  });
  return [...byDate.values()].sort((a, b) => a.t - b.t);
}

/** For the hover readout: each series' value on the date nearest to `t` (null if that series has none). */
export function nearestValues(series, t) {
  return series.map((s) => {
    if (!s.points.length) return { id: s.id, point: null };
    let best = s.points[0];
    for (const p of s.points) if (Math.abs(p.t - t) < Math.abs(best.t - t)) best = p;
    return { id: s.id, point: best };
  });
}
