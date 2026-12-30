import React, { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import CompareChart from "../components/Compare/CompareChart";
import { visibleRows } from "../components/Compare/compareMetrics";
import DataProvenance from "../components/RegionBrief/DataProvenance";
import useRegionCompare from "../hooks/useRegionCompare";
import { useRegions } from "../hooks/useRegions";
import {
  COMPARE_METRICS,
  COMPARE_SERIES,
  MAX_COMPARE,
  MIN_COMPARE,
  parseRegionIds,
  seriesPoints,
  seriesTable,
} from "../utils/compare";
import { formatDate, formatNumber } from "../utils/format";

const TABLE_ROW_LIMIT = 60;

export default function ComparePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const requested = useMemo(() => parseRegionIds(searchParams.get("regions")), [searchParams]);
  const { regions, isLive } = useRegions();
  const [metricKey, setMetricKey] = useState(COMPARE_METRICS[0].key);
  const [view, setView] = useState("visual");

  // Once the region list is known, drop ids that are not monitored regions.
  const known = useMemo(() => new Set(regions.map((r) => r.id)), [regions]);
  const selected = isLive ? requested.filter((id) => known.has(id)) : requested;
  const unknown = isLive ? requested.filter((id) => !known.has(id)) : [];

  const data = useRegionCompare(selected);
  const metric = COMPARE_METRICS.find((m) => m.key === metricKey) ?? COMPARE_METRICS[0];

  function setSelection(ids) {
    const next = new URLSearchParams(searchParams);
    if (ids.length) next.set("regions", ids.join(","));
    else next.delete("regions");
    setSearchParams(next, { replace: true });
  }

  function toggle(id) {
    if (selected.includes(id)) setSelection(selected.filter((x) => x !== id));
    else if (selected.length < MAX_COMPARE) setSelection([...selected, id]);
  }

  const nameOf = (id) => data[id]?.region?.name ?? regions.find((r) => r.id === id)?.name ?? id;
  const series = selected.map((id, slot) => ({
    id,
    slot,
    name: nameOf(id),
    points: seriesPoints(data[id]?.signals ?? [], metric.key),
  }));
  const loadedRegions = selected.map((id) => data[id]?.region ?? null);
  const rows = visibleRows(loadedRegions);
  const tableRows = seriesTable(series);
  const tableSlice = tableRows.slice(-TABLE_ROW_LIMIT);

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6 p-6" data-testid="compare-page">
      <header>
        <div className="text-xs uppercase tracking-[0.32em] text-grey-mid">Region compare</div>
        <h1 className="mt-2 text-3xl font-semibold text-white">Compare regions side by side</h1>
        <p className="mt-2 max-w-2xl text-sm text-grey-mid">
          Pick {MIN_COMPARE} to {MAX_COMPARE} regions. Values come straight from the stored measurements; anything not
          measured shows as "No data".
        </p>
      </header>

      <fieldset className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
        <legend className="px-2 text-xs uppercase tracking-[0.2em] text-grey-mid">
          Regions ({selected.length}/{MAX_COMPARE} selected)
        </legend>
        {regions.length === 0 ? (
          <p className="text-sm text-grey-mid">Loading the region list…</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {regions.map((r) => {
              const checked = selected.includes(r.id);
              const disabled = !checked && selected.length >= MAX_COMPARE;
              return (
                <label
                  key={r.id}
                  className={`flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1 text-sm ${
                    checked ? "border-teal-light/60 text-white" : "border-grey-dark/70 text-grey-light"
                  } ${disabled ? "cursor-not-allowed opacity-50" : ""}`}
                >
                  <input type="checkbox" checked={checked} disabled={disabled} onChange={() => toggle(r.id)} />
                  {r.name}
                </label>
              );
            })}
          </div>
        )}
        {unknown.length > 0 && (
          <p className="mt-3 text-xs text-yellow" role="status">
            Not a monitored region, left out: {unknown.join(", ")}
          </p>
        )}
      </fieldset>

      {selected.length < MIN_COMPARE ? (
        <p className="rounded-[24px] border border-dashed border-grey-dark/70 p-8 text-center text-sm text-grey-mid" data-testid="compare-hint">
          {selected.length === 0 ? "Pick at least two regions to compare." : "Pick at least one more region to compare."}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-sm text-grey-light">
              Chart metric
              <select
                className="rounded-full border border-grey-dark/70 bg-navy px-3 py-1 text-white"
                value={metric.key}
                onChange={(e) => setMetricKey(e.target.value)}
              >
                {COMPARE_METRICS.map((m) => (
                  <option key={m.key} value={m.key}>
                    {m.label}
                  </option>
                ))}
              </select>
            </label>
            <div className="flex rounded-full border border-grey-dark/70 p-0.5 text-sm" role="group" aria-label="View">
              {["visual", "table"].map((v) => (
                <button
                  key={v}
                  type="button"
                  aria-pressed={view === v}
                  onClick={() => setView(v)}
                  className={`rounded-full px-3 py-1 ${view === v ? "bg-teal/30 text-white" : "text-grey-mid hover:text-white"}`}
                >
                  {v === "visual" ? "Cards and chart" : "Table"}
                </button>
              ))}
            </div>
          </div>

          {view === "visual" ? (
            <>
              <div className={`grid gap-4 ${selected.length >= 3 ? "md:grid-cols-2 xl:grid-cols-4" : "md:grid-cols-2"}`}>
                {selected.map((id, slot) => (
                  <RegionCompareCard key={id} id={id} slot={slot} entry={data[id]} rows={rows} name={nameOf(id)} />
                ))}
              </div>
              <CompareChart series={series} metric={metric} />
            </>
          ) : (
            <>
              <div className="overflow-x-auto rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
                <table className="w-full text-left text-sm" data-testid="compare-table">
                  <caption className="mb-2 text-left text-xs uppercase tracking-[0.2em] text-grey-mid">Latest values</caption>
                  <thead>
                    <tr>
                      <th scope="col" className="py-2 pr-4 text-grey-mid">Measure</th>
                      {selected.map((id) => (
                        <th key={id} scope="col" className="py-2 pr-4 text-white">
                          {nameOf(id)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((row) => (
                      <tr key={row.key} className="border-t border-grey-dark/50">
                        <th scope="row" className="py-2 pr-4 font-normal text-grey-mid">{row.label}</th>
                        {selected.map((id) => (
                          <td key={id} className="py-2 pr-4 font-mono text-grey-light">
                            {cellText(data[id], row)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="overflow-x-auto rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
                <table className="w-full text-left text-sm" data-testid="compare-series-table">
                  <caption className="mb-2 text-left text-xs uppercase tracking-[0.2em] text-grey-mid">
                    {metric.label} by date
                    {tableRows.length > TABLE_ROW_LIMIT && ` (latest ${TABLE_ROW_LIMIT} of ${tableRows.length} dates)`}
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col" className="py-2 pr-4 text-grey-mid">Date</th>
                      {selected.map((id) => (
                        <th key={id} scope="col" className="py-2 pr-4 text-white">
                          {nameOf(id)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {tableSlice.length === 0 ? (
                      <tr>
                        <td colSpan={selected.length + 1} className="py-4 text-grey-mid">
                          No measured history for the selected regions yet.
                        </td>
                      </tr>
                    ) : (
                      tableSlice.map((row) => (
                        <tr key={row.t} className="border-t border-grey-dark/50">
                          <th scope="row" className="py-1 pr-4 font-normal text-grey-mid">{formatDate(row.date)}</th>
                          {selected.map((id) => (
                            <td key={id} className="py-1 pr-4 font-mono text-grey-light">
                              {formatNumber(row.values[id], metric.digits, { empty: "No data", suffix: metric.unit })}
                            </td>
                          ))}
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}

function cellText(entry, row) {
  if (!entry || entry.loading) return "Loading…";
  if (!entry.region) return "Couldn't load";
  return row.format(entry.region);
}

function RegionCompareCard({ id, slot, entry, rows, name }) {
  const style = COMPARE_SERIES[slot];
  return (
    <article
      className="flex flex-col gap-3 rounded-[24px] border border-grey-dark/70 bg-black/20 p-4"
      style={{ borderTopColor: style.color, borderTopWidth: 4 }}
      data-testid={`compare-card-${id}`}
      aria-label={name}
    >
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-lg font-semibold text-white">{name}</h2>
        <svg width="28" height="10" aria-label={`Chart line: ${style.name}`} role="img">
          <line x1="0" y1="5" x2="28" y2="5" stroke={style.color} strokeWidth="2.5" strokeDasharray={style.dash} />
        </svg>
      </div>
      {!entry || entry.loading ? (
        <p className="text-sm text-grey-mid" role="status">Loading…</p>
      ) : !entry.region ? (
        <p className="text-sm text-grey-mid">
          {entry.error?.status === 404 ? "Region not found." : "Couldn't load this region from the API."}
        </p>
      ) : (
        <>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-2 text-sm">
            {rows.map((row) => {
              const text = row.format(entry.region);
              return (
                <React.Fragment key={row.key}>
                  <dt className="text-grey-mid">{row.label}</dt>
                  <dd className={`text-right font-mono ${text === "No data" ? "text-grey-mid" : "text-white"}`}>{text}</dd>
                </React.Fragment>
              );
            })}
          </dl>
          <DataProvenance region={entry.region} />
          <Link to={`/region/${encodeURIComponent(id)}`} className="text-xs text-teal-light hover:text-white">
            Open the full brief →
          </Link>
        </>
      )}
    </article>
  );
}
