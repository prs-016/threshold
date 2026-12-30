import { formatAlertLevel, formatDate, formatMoney, formatNumber, formatPercent, formatScore, isNum } from "../../utils/format";

const NO_DATA = "No data";

function signed(value, digits, unit) {
  if (!isNum(value)) return NO_DATA;
  const text = formatNumber(value, digits, { suffix: unit });
  return Number(value) > 0 ? `+${text}` : text;
}

/**
 * Card / table rows. `optional` rows (oxygen, chlorophyll) are shown only when
 * at least one selected region has a measured value.
 */
export const COMPARE_ROWS = [
  { key: "threshold_proximity_score", label: "Threshold score", format: (r) => formatScore(r.threshold_proximity_score) },
  { key: "alert_level", label: "Alert level", format: (r) => formatAlertLevel(r.alert_level, r.latest_bleaching_alert).replace(/^—$/, NO_DATA) },
  { key: "data_coverage", label: "Data coverage", format: (r) => formatPercent(r.data_coverage, { empty: NO_DATA }) },
  { key: "data_as_of", label: "Data as of", format: (r) => formatDate(r.data_as_of, { empty: NO_DATA }) },
  {
    key: "days_to_threshold",
    label: "Days to threshold",
    format: (r) => (isNum(r.days_to_threshold) ? `${Math.round(Number(r.days_to_threshold))} days` : NO_DATA),
  },
  { key: "funding_gap", label: "Funding gap", format: (r) => formatMoney(r.funding_gap, { empty: NO_DATA }) },
  { key: "latest_sst_anomaly", label: "SST anomaly", format: (r) => signed(r.latest_sst_anomaly, 2, " °C") },
  { key: "latest_dhw", label: "Degree heating weeks", format: (r) => formatNumber(r.latest_dhw, 1, { empty: NO_DATA, suffix: " °C-wks" }) },
  { key: "latest_co2_ppm", label: "CO₂", format: (r) => formatNumber(r.latest_co2_ppm, 1, { empty: NO_DATA, suffix: " ppm" }) },
  {
    key: "latest_chlorophyll_anomaly",
    label: "Chlorophyll anomaly",
    optional: true,
    format: (r) => signed(r.latest_chlorophyll_anomaly, 2, " mg/m³"),
  },
  {
    key: "latest_o2_current",
    label: "Dissolved oxygen",
    optional: true,
    format: (r) => formatNumber(r.latest_o2_current, 2, { empty: NO_DATA, suffix: " ml/L" }),
  },
];

export function visibleRows(regions) {
  return COMPARE_ROWS.filter((row) => !row.optional || regions.some((r) => r && isNum(r[row.key])));
}
