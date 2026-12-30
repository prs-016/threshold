export function formatMoney(value, { empty = "—" } = {}) {
  const n = Number(value);
  if (value == null || value === "" || !Number.isFinite(n)) {
    return empty;
  }
  const sign = n < 0 ? "-" : "";
  const abs = Math.abs(n);
  if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${sign}$${(abs / 1e3).toFixed(0)}k`;
  return `${sign}$${Math.round(abs * 100) / 100}`;
}

export function titleCase(value) {
  if (value == null) return "";
  return String(value)
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Rounds come back as "active" from the API; older data used "Open". */
export function isRoundOpen(round) {
  const status = String(round?.status ?? "").toLowerCase();
  return status === "active" || status === "open";
}

/** alert_level "no_data": the region has no measured inputs yet. */
export function isNoData(alertLevel) {
  return String(alertLevel ?? "").toLowerCase() === "no_data";
}

/**
 * RegionSummary.alert_level is a string (e.g. "critical", "warning").
 * Older rows stored a 0-4 bleaching level; show those as "n/4".
 */
export function formatAlertLevel(alertLevel, bleachingAlert) {
  if (isNoData(alertLevel)) return "No data";
  const value = alertLevel ?? bleachingAlert;
  if (value == null || value === "") return "—";
  const n = Number(value);
  if (Number.isFinite(n)) return `${n}/4`;
  return titleCase(value);
}

/** True for a real finite number (or numeric string). null/undefined/"" are not numbers here. */
export function isNum(value) {
  if (value == null || value === "" || typeof value === "boolean") return false;
  return Number.isFinite(Number(value));
}

/** Number or null: never NaN, never a made-up 0 for a missing value. */
export function numOrNull(value) {
  return isNum(value) ? Number(value) : null;
}

/** Fixed-decimal number, or `empty` ("—") when the value is missing. */
export function formatNumber(value, digits = 1, { empty = "—", suffix = "" } = {}) {
  if (!isNum(value)) return empty;
  return `${Number(value).toFixed(digits)}${suffix}`;
}

/** 0-10 threshold score, or "No data" when the region has no measured inputs. */
export function formatScore(value, { empty = "No data", digits = 1 } = {}) {
  return formatNumber(value, digits, { empty });
}

/** Whole number with thousands separators, or "—". */
export function formatCount(value, { empty = "—" } = {}) {
  if (!isNum(value)) return empty;
  return Math.round(Number(value)).toLocaleString("en-US");
}

/** 0-1 ratio as a percent ("62%"), or "—". */
export function formatPercent(value, { empty = "—" } = {}) {
  if (!isNum(value)) return empty;
  return `${Math.round(Number(value) * 100)}%`;
}

/** "Data coverage 62%", or null when there is no coverage figure to show. */
export function coverageLabel(coverage) {
  return isNum(coverage) ? `Data coverage ${formatPercent(coverage)}` : null;
}

/** "7.5x", or "—" when the multiplier is not sourced. */
export function formatMultiplier(value, { empty = "—" } = {}) {
  if (!isNum(value)) return empty;
  const n = Number(value);
  return `${Number.isInteger(n) ? n : n.toFixed(1)}x`;
}

/**
 * Date or timestamp as "Dec 30, 2026" (UTC, so the day never shifts with the
 * viewer's zone). Plain dates ("2026-12-30") stay as dates. "—" when missing
 * or unparseable.
 */
export function formatDate(value, { empty = "—", withTime = false } = {}) {
  if (value == null || value === "") return empty;
  const text = String(value);
  const iso = /^\d{4}-\d{2}-\d{2}$/.test(text) ? `${text}T00:00:00Z` : text;
  const d = new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(iso) || iso.length <= 10 ? iso : `${iso}Z`);
  if (Number.isNaN(d.getTime())) return empty;
  const opts = { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" };
  if (withTime) Object.assign(opts, { hour: "2-digit", minute: "2-digit", hour12: false, timeZoneName: "short" });
  return d.toLocaleString("en-US", opts);
}

/** Only http(s) URLs are ever rendered as links; anything else returns null. */
export function safeHttpUrl(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  try {
    const url = new URL(value.trim());
    return url.protocol === "http:" || url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}

/** Short readable host for a link label ("coralreefwatch.noaa.gov"). */
export function urlHost(value) {
  const safe = safeHttpUrl(value);
  if (!safe) return null;
  return new URL(safe).host.replace(/^www\./, "");
}

const SOURCE_NAMES = {
  noaa_crw: "NOAA Coral Reef Watch",
  open_meteo_marine: "Open-Meteo Marine",
  noaa_gml_co2_mlo: "NOAA GML Mauna Loa CO₂",
  gdelt_doc: "GDELT",
  gdelt: "GDELT",
  propublica_nonprofits: "ProPublica Nonprofit Explorer",
};

/**
 * Readable name for a stored source key such as "noaa_crw:gbr_north,gbr_south"
 * or "snapshot:open_meteo_marine". Unknown keys are shown as stored.
 */
export function sourceLabel(source) {
  if (source == null || source === "") return null;
  let key = String(source);
  let snapshot = false;
  if (key.startsWith("snapshot:")) {
    snapshot = true;
    key = key.slice("snapshot:".length);
  }
  const base = key.split(":", 1)[0];
  const name = SOURCE_NAMES[base] ?? key;
  return snapshot ? `${name} (snapshot)` : name;
}
