// Pure helpers for GET /api/v1/map/layers (backend/services/map_layers.py).
// Nothing here invents a value: a missing number shows as "No data".

import { formatDate, formatMoney, formatNumber, formatPercent, isNum, safeHttpUrl, sourceLabel, titleCase } from "./format";

/** Layer colours (graphics, not text) and the shape the legend draws. */
export const LAYER_STYLES = {
  regions: { color: "#f4f6f8", radius: 0.32, legend: "Region centre (rings show the score)" },
  crw_stations: { color: "#22d3ee", radius: 0.28, legend: "Coral Reef Watch station" },
  funding_rounds: { color: "#4ade80", radius: 0.42, legend: "Open funding round" },
  alerts: { color: "#f87171", radius: 0.5, legend: "Active alert" },
  donations: { color: "#facc15", radius: 0.26, legend: "Paid donation" },
  ocean: { color: "#60a5fa", radius: 0.36, legend: "Ocean readings" },
  bleaching_events: { color: "#e879f9", radius: 0.4, legend: "Past bleaching event" },
  verified_ngos: { color: "#a78bfa", radius: 0.34, legend: "Verified NGO" },
  matching_pools: { color: "#fb923c", radius: 0.4, legend: "Matching pool" },
};
const DEFAULT_STYLE = { color: "#bdc3c7", radius: 0.3, legend: "Map item" };

export function layerStyle(id) {
  return LAYER_STYLES[id] ?? DEFAULT_STYLE;
}

/**
 * Many layers sit at a region's centre (rounds, alerts, donations, ocean
 * readings, events). They are drawn a little apart so they do not hide each
 * other; the details panel still says the position is the region centre.
 * Features with their own stored coordinates (stations) are not moved.
 */
const DISPLAY_OFFSET_DEG = 1.4;
const OFFSET_ORDER = ["regions", "funding_rounds", "alerts", "donations", "ocean", "bleaching_events", "verified_ngos", "matching_pools"];

export function displayOffset(layerId, basis) {
  if (!basis || !/region centre/.test(String(basis))) return [0, 0];
  const i = OFFSET_ORDER.indexOf(layerId);
  if (i <= 0) return [0, 0];
  const angle = ((i - 1) / (OFFSET_ORDER.length - 1)) * 2 * Math.PI;
  return [DISPLAY_OFFSET_DEG * Math.sin(angle), DISPLAY_OFFSET_DEG * Math.cos(angle)];
}

/** Layers from the payload, each with a features array; [] for anything malformed. */
export function normalizeLayers(payload) {
  if (!payload || !Array.isArray(payload.layers)) return [];
  return payload.layers
    .filter((l) => l && typeof l.id === "string")
    .map((l) => ({ ...l, features: Array.isArray(l.features) ? l.features.filter((f) => f && f.properties) : [] }));
}

/** Every layer starts switched on: the globe shows everything by default. */
export function defaultVisibility(layers) {
  return Object.fromEntries((layers || []).map((l) => [l.id, true]));
}

/** [lon, lat] of a Point geometry, or null. */
export function coordinates(feature) {
  const c = feature?.geometry?.type === "Point" ? feature.geometry.coordinates : null;
  if (!Array.isArray(c) || !isNum(c[0]) || !isNum(c[1])) return null;
  return [Number(c[0]), Number(c[1])];
}

/** Globe points for the visible layers (features with no position are skipped). */
export function buildMapPoints(layers, visible = {}) {
  const points = [];
  for (const l of layers || []) {
    if (visible[l.id] === false) continue;
    const style = layerStyle(l.id);
    for (const f of l.features) {
      const c = coordinates(f);
      if (!c) continue;
      const [dLat, dLng] = displayOffset(l.id, f.properties.position_basis);
      points.push({
        lat: c[1] + dLat,
        lng: c[0] + dLng,
        color: style.color,
        radius: style.radius,
        layerId: l.id,
        feature: f,
        label: featureTitle(f),
      });
    }
  }
  return points;
}

const nd = (v, fmt) => (isNum(v) ? fmt(Number(v)) : "No data");

/** Short title for a feature (list entries, panel heading, globe tooltip). */
export function featureTitle(f) {
  const p = f?.properties || {};
  switch (p.kind) {
    case "region": return p.name || p.region_id || "Region";
    case "crw_station": return `${p.name || p.station} (station)`;
    case "funding_round": return p.title || `Funding round ${p.round_id}`;
    case "score_alert": return `${p.region_name || p.region_id}: ${titleCase(p.level)} score`;
    case "bleaching_alert": return `${p.region_name || p.region_id}: ${p.label || "bleaching alert"}`;
    case "donation": return `${nd(p.amount_usd, formatMoney)} donation`;
    case "ocean": return `${p.region_name || p.region_id}: ocean readings`;
    case "bleaching_event": return p.event_name || p.case_id || "Bleaching event";
    default: return p.name || p.title || String(f?.id || "Map item");
  }
}

function trendText(trend) {
  if (!trend || !isNum(trend.delta)) return "No data (needs 60 scored days)";
  const sign = Number(trend.delta) > 0 ? "+" : "";
  return `${titleCase(trend.direction)} (${sign}${Number(trend.delta).toFixed(2)} vs the previous ${trend.window_days} days)`;
}

const when = (v) => (v ? formatDate(v) : "No data");

/** [label, value] rows for the details panel. Missing values read "No data". */
export function featureDetails(f) {
  const p = f?.properties || {};
  const rows = [];
  const add = (label, value) => rows.push([label, value == null || value === "" ? "No data" : String(value)]);
  switch (p.kind) {
    case "region":
      add("Threshold score", nd(p.score, (v) => `${v.toFixed(1)} of 10`));
      add("Alert level", p.level === "no_data" ? "No data" : titleCase(p.level));
      add("Trend", trendText(p.trend));
      add("Data coverage", nd(p.data_coverage, (v) => formatPercent(v)));
      add("Days to threshold", nd(p.days_to_threshold, (v) => String(Math.round(v))));
      add("Primary threat", p.primary_threat && titleCase(p.primary_threat));
      break;
    case "crw_station":
      add("Region", p.region_name || p.region_id);
      add("Degree Heating Weeks", nd(p.dhw, (v) => `${v.toFixed(2)} °C-weeks`));
      add("Bleaching alert", isNum(p.alert_level) ? `${p.alert_label} (level ${p.alert_level})` : "No data");
      add("SST anomaly", nd(p.sst_anomaly, (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)} °C`));
      if (p.values_are_region_combined) add("Note", "Values are the region's combined figures (station position not stored)");
      add("Position", p.position_basis || "Not stored");
      break;
    case "funding_round":
      add("Region", p.region_name || p.region_id);
      add("Raised", nd(p.raised_usd, formatMoney));
      add("Target", nd(p.target_usd, formatMoney));
      add("Still needed", nd(p.gap_usd, formatMoney));
      add("Deadline", when(p.deadline));
      break;
    case "score_alert":
      add("Region", p.region_name || p.region_id);
      add("Alert level", titleCase(p.level));
      add("Threshold score", nd(p.score, (v) => `${v.toFixed(1)} of 10`));
      break;
    case "bleaching_alert":
      add("Region", p.region_name || p.region_id);
      add("Bleaching Alert Area", isNum(p.level) ? `${p.label} (level ${p.level})` : "No data");
      add("Degree Heating Weeks", nd(p.dhw, (v) => `${v.toFixed(2)} °C-weeks`));
      break;
    case "donation":
      add("Amount", nd(p.amount_usd, formatMoney));
      add(p.time_kind === "paid" ? "Paid" : "Created", p.time ? formatDate(p.time, { withTime: true }) : "No data");
      add("Payment", p.rail === "solana_pay" ? "Solana Pay (devnet USDC)" : p.rail === "stripe" ? "Stripe (test mode)" : p.rail);
      add("Region", p.region_name || p.region_id);
      break;
    case "ocean":
      for (const r of Object.values(p.readings || {})) {
        const value = isNum(r.value) ? `${formatNumber(r.value, 2)}${r.unit ? ` ${r.unit}` : ""}` : "No data";
        add(r.label, `${value} · ${when(r.date)} · ${sourceLabel(r.source) || "source not recorded"}`);
      }
      break;
    case "bleaching_event":
      add("Region", p.region_name || p.region_id);
      add("Onset", when(p.onset_date));
      add("End", when(p.event_end_date));
      if (p.date_precision) add("Date precision", p.date_precision);
      break;
    default:
      if (p.region_id) add("Region", p.region_name || p.region_id);
      for (const [k, v] of Object.entries(p)) {
        if (["kind", "name", "region_id", "region_name", "date", "source", "source_url", "position_basis"].includes(k)) continue;
        if (v == null || typeof v === "object") continue;
        add(titleCase(k), v);
      }
  }
  if (p.kind !== "crw_station" && p.position_basis) add("Position", p.position_basis);
  add(p.date_kind === "deadline" ? "Date (deadline)" : "Date", when(p.date));
  add("Source", sourceLabel(p.source) || p.source);
  return rows;
}

/** Links for the panel: internal routes (to) and the source page (href, http(s) only). */
export function featureLinks(f) {
  const p = f?.properties || {};
  const links = [];
  const enc = encodeURIComponent;
  if (p.region_id) links.push({ label: `Region: ${p.region_name || p.region_id}`, to: `/region/${enc(p.region_id)}` });
  if (p.round_id) links.push({ label: "Funding round", to: `/impact/${enc(p.round_id)}` });
  if (p.receipt_id) links.push({ label: "Receipt", to: `/receipt/${enc(p.receipt_id)}` });
  if (p.kind === "ngo" && p.id) links.push({ label: "NGO profile", to: `/ngos/${enc(p.id)}` });
  if (p.kind === "matching_pool" && p.id) links.push({ label: "Matching pool", to: `/matching/${enc(p.id)}` });
  if (p.kind === "bleaching_event") links.push({ label: "Backtest of this event", to: "/backtest" });
  const href = safeHttpUrl(p.source_url);
  if (href && href.startsWith("https://")) links.push({ label: "Source", href });
  return links;
}

/** Day string `days` after ISO date `start` (UTC). */
export function addDays(start, days) {
  const d = new Date(`${start}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + Number(days || 0));
  return d.toISOString().slice(0, 10);
}

/** Whole days between two ISO dates (UTC); 0 when either is missing. */
export function daysBetween(start, end) {
  if (!start || !end) return 0;
  return Math.max(0, Math.round((Date.parse(`${end}T00:00:00Z`) - Date.parse(`${start}T00:00:00Z`)) / 86400000));
}

/** Regions with their score replaced by the history day's score (null when that day has none). */
export function regionsOnHistoryDay(regions, day) {
  const byId = new Map((day?.regions || []).map((r) => [r.region_id, r]));
  return (regions || []).map((r) => {
    const h = byId.get(r.id);
    const score = h && isNum(h.score) ? Number(h.score) : null;
    return { ...r, threshold_proximity_score: score, alert_level: h?.level ?? "no_data", data_as_of: h?.date ?? null };
  });
}
