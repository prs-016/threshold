import { apiUrl } from "../config";

// Public, read-only open-data endpoints (backend/routers/open_data.py).
export const FEED_JSON_PATH = "/api/v1/feeds/status.json";
export const FEED_RSS_PATH = "/api/v1/feeds/status.rss";
export const EXPORT_ALL_PATH = "/api/v1/export/all.zip";
export const EXPORT_FORMATS = ["csv", "json"];

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Status-change feeds: one item per region per day when the alert level changes or the score moves by 0.5+. */
export function feedUrls() {
  return { json: apiUrl(FEED_JSON_PATH), rss: apiUrl(FEED_RSS_PATH) };
}

/** A region's stored time series as CSV or JSON. from/to are optional YYYY-MM-DD dates (others are ignored). */
export function regionExportUrl(regionId, format = "csv", { from, to } = {}) {
  const ext = EXPORT_FORMATS.includes(format) ? format : "csv";
  const params = new URLSearchParams();
  if (ISO_DATE.test(from ?? "")) params.set("from", from);
  if (ISO_DATE.test(to ?? "")) params.set("to", to);
  const query = params.toString();
  return apiUrl(`/api/v1/export/regions/${encodeURIComponent(regionId)}.${ext}${query ? `?${query}` : ""}`);
}

/** Columns, units, sources and licence notes for a region export. */
export function regionMetaUrl(regionId) {
  return apiUrl(`/api/v1/export/regions/${encodeURIComponent(regionId)}/meta.json`);
}

/** Every region's CSV plus manifest.json in one zip. */
export function exportAllUrl() {
  return apiUrl(EXPORT_ALL_PATH);
}
