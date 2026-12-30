import React, { useMemo, useState } from "react";
import { formatNumber, isNum, sourceLabel } from "../../utils/format";

const METRICS = [
  { key: "threshold_proximity_score", label: "Threshold score", color: "#C0392B" },
  { key: "sst_anomaly", label: "SST anomaly", color: "#E67E22" },
  { key: "sst_c", label: "SST °C", color: "#F39C12" },
  { key: "hotspot", label: "HotSpot", color: "#D35400" },
  { key: "o2_current", label: "Dissolved oxygen", color: "#14BDAC" },
  { key: "chlorophyll_anomaly", label: "Chlorophyll anomaly", color: "#8B5CF6" },
  { key: "co2_regional_ppm", label: "Regional CO₂ proxy", color: "#F1C40F" },
  { key: "nitrate_anomaly", label: "Nitrate anomaly", color: "#27AE60" },
  { key: "chlorophyll_mg_m3", label: "Chlorophyll mg/m³", color: "#A78BFA" },
  { key: "o2_ml_l", label: "O₂ ml/L (CalCOFI)", color: "#2DD4BF" },
  { key: "nitrate_umol_l", label: "Nitrate µmol/L", color: "#4ADE80" },
  { key: "dhw_current", label: "Degree heating weeks", color: "#E74C3C" },
  { key: "conflict_index", label: "News-tone proxy", color: "#95A5A6" },
];

// Raw ocean chemistry, measured on cruise or composite dates only.
export const OCEAN_MEASUREMENTS = [
  { key: "chlorophyll_mg_m3", label: "Chlorophyll-a", unit: "mg/m³", digits: 2, source: "NOAA CoastWatch satellite" },
  { key: "o2_ml_l", label: "Dissolved O₂", unit: "ml/L", digits: 2, source: "CalCOFI bottles, 0-50 m" },
  { key: "nitrate_umol_l", label: "Nitrate", unit: "µmol/L", digits: 2, source: "CalCOFI bottles, 0-50 m" },
];

/** Newest measured value of `key` and its date, or null. Never carried from another key. */
export function latestMeasurement(rows, key) {
  let best = null;
  for (const row of rows) {
    if (isNum(row[key]) && (best === null || String(row.date) > String(best.date))) {
      best = { value: Number(row[key]), date: String(row.date).slice(0, 10) };
    }
  }
  return best;
}

export function OceanChemistry({ rows = [] }) {
  return (
    <div className="mt-6 grid gap-3 sm:grid-cols-3" data-testid="ocean-chemistry">
      {OCEAN_MEASUREMENTS.map((m) => {
        const latest = latestMeasurement(rows, m.key);
        return (
          <div key={m.key} className="rounded-[20px] border border-grey-dark/70 bg-black/20 p-4" data-testid={`ocean-${m.key}`}>
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">{m.label}</div>
            {latest ? (
              <>
                <div className="mt-2 font-mono text-2xl text-white">
                  {formatNumber(latest.value, m.digits)} <span className="text-sm text-grey-mid">{m.unit}</span>
                </div>
                <div className="mt-1 text-xs text-grey-mid">as of {latest.date} · {m.source}</div>
              </>
            ) : (
              <div className="mt-2 font-mono text-2xl text-grey-mid">No data</div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Only measured values: null readings are dropped, never drawn as 0. */
export function metricPoints(rows, key) {
  return rows.filter((row) => isNum(row[key])).map((row) => ({ date: row.date, value: Number(row[key]) }));
}

function makePath(points, width, height, padding) {
  if (!points.length) {
    return "";
  }

  const values = points.map((point) => point.value);
  const minValue = Math.min(...values);
  const maxValue = Math.max(...values);
  const xStep = (width - padding * 2) / Math.max(points.length - 1, 1);

  return points
    .map((point, index) => {
      const x = padding + index * xStep;
      let y;
      if (Math.abs(maxValue - minValue) < 0.0001) {
        y = height / 2;
      } else {
        y = height - padding - ((point.value - minValue) / (maxValue - minValue)) * (height - padding * 2);
      }
      return `${index === 0 ? "M" : "L"} ${x} ${y}`;
    })
    .join(" ");
}

export default function StressSignalDashboard({ signals = [], regionName = "Region" }) {
  const [chosenKey, setMetricKey] = useState(null);
  const width = 940;
  const height = 320;
  const padding = 36;

  const sortedSignals = useMemo(
    () => [...signals].sort((a, b) => new Date(a.date) - new Date(b.date)),
    [signals]
  );

  const sampled = useMemo(() => {
    if (sortedSignals.length <= 120) {
      return sortedSignals;
    }
    const step = Math.ceil(sortedSignals.length / 120);
    return sortedSignals.filter((_, index) => index % step === 0);
  }, [sortedSignals]);

  const available = useMemo(
    () => new Set(METRICS.filter((m) => sortedSignals.some((row) => isNum(row[m.key]))).map((m) => m.key)),
    [sortedSignals]
  );
  // Until the user picks one, show the first signal that has data.
  const metricKey = chosenKey ?? METRICS.find((m) => available.has(m.key))?.key ?? METRICS[0].key;
  const metric = METRICS.find((item) => item.key === metricKey) ?? METRICS[0];
  const points = metricPoints(sampled, metric.key);
  const path = makePath(points, width, height, padding);
  const current = points.length ? points[points.length - 1].value : null;
  const historicalHigh = points.length ? Math.max(...points.map((point) => point.value)) : null;
  const sources = useMemo(
    () => [...new Set(sortedSignals.map((row) => sourceLabel(row.source)).filter(Boolean))],
    [sortedSignals]
  );

  if (sortedSignals.length === 0) {
    return (
      <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6" data-testid="stress-signals-empty">
        <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Stress signals</div>
        <h3 className="mt-2 text-2xl font-semibold text-white">{regionName} historical dashboard</h3>
        <p className="mt-3 text-sm text-grey-mid">
          No measurements have been ingested for this region yet. Signals appear here once a data source covers it.
        </p>
        <OceanChemistry rows={[]} />
      </section>
    );
  }

  return (
    <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">Stress signals</div>
          <h3 className="mt-2 text-2xl font-semibold text-white">{regionName} historical dashboard</h3>
          <p className="mt-1 text-sm text-grey-mid">
            {sortedSignals.length.toLocaleString("en-US")} daily records
            {sources.length > 0 && <> · Source: {sources.join(", ")}</>}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {METRICS.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => setMetricKey(item.key)}
              title={available.has(item.key) ? undefined : "No data for this signal"}
              className={`rounded-full px-3 py-2 text-xs uppercase tracking-[0.22em] transition ${
                item.key === metricKey
                  ? "bg-white text-navy"
                  : available.has(item.key)
                  ? "border border-grey-dark text-grey-mid hover:text-white"
                  : "border border-grey-dark/50 text-grey-mid/70 line-through hover:text-grey-mid"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      <OceanChemistry rows={sortedSignals} />

      <div className="mt-6 grid gap-4 lg:grid-cols-[minmax(0,1fr)_240px]">
        <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
          <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full">
            {[0, 1, 2, 3].map((row) => (
              <line
                key={row}
                x1={padding}
                y1={padding + row * ((height - padding * 2) / 3)}
                x2={width - padding}
                y2={padding + row * ((height - padding * 2) / 3)}
                stroke="rgba(189,195,199,0.12)"
                strokeDasharray="6 8"
              />
            ))}
            {points.length > 0 ? (
              <path d={path} fill="none" stroke={metric.color} strokeWidth="4" strokeLinecap="round" />
            ) : (
              <text x={width / 2} y={height / 2} fill="#BDC3C7" fontSize="16" textAnchor="middle" data-testid="metric-no-data">
                No data for {metric.label.toLowerCase()} in this region
              </text>
            )}
            <text x={padding} y={height - 8} fill="#BDC3C7" fontSize="12">{points[0]?.date || "start"}</text>
            <text x={width - padding} y={height - 8} fill="#BDC3C7" fontSize="12" textAnchor="end">{points[points.length - 1]?.date || "now"}</text>
          </svg>
        </div>

        <div className="space-y-4">
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Current</div>
            <div className="mt-2 font-mono text-3xl text-white">{formatNumber(current, 2, { empty: "No data" })}</div>
            <div className="mt-2 text-sm text-grey-mid">{metric.label}</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Historical high</div>
            <div className="mt-2 font-mono text-3xl text-white">{formatNumber(historicalHigh, 2)}</div>
            <div className="mt-2 text-sm text-grey-mid">Across the loaded time range</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4 text-sm text-grey-light">
            <div className="text-xs uppercase tracking-[0.22em] text-grey-mid">Sampling</div>
            <p className="mt-2">
              Long histories are down-sampled to about 120 points. Days with no reading for this signal are left out, not drawn as zero.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
