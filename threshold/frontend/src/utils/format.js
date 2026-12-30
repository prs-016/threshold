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

/**
 * RegionSummary.alert_level is a string (e.g. "critical", "warning").
 * Older rows stored a 0-4 bleaching level; show those as "n/4".
 */
export function formatAlertLevel(alertLevel, bleachingAlert) {
  const value = alertLevel ?? bleachingAlert;
  if (value == null || value === "") return "—";
  const n = Number(value);
  if (Number.isFinite(n)) return `${n}/4`;
  return titleCase(value);
}
