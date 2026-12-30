import React from "react";
import { Link } from "react-router-dom";

import { coverageLabel, formatDate, isNum, sourceLabel } from "../../utils/format";

/**
 * "Data coverage 62% · Data as of Dec 28, 2026 · Source: NOAA Coral Reef Watch"
 * for a region (summary or detail). Says plainly when nothing is measured yet.
 */
export default function DataProvenance({ region, className = "" }) {
  if (!region) return null;
  const coverage = coverageLabel(region.data_coverage);
  const source = sourceLabel(region.data_source);
  const hasAny = coverage || region.data_as_of || source;

  return (
    <div className={`flex flex-wrap items-center gap-2 text-[11px] text-grey-mid ${className}`} data-testid="data-provenance">
      {!hasAny && <span className="rounded-full border border-grey-dark/70 px-2.5 py-0.5">No measured data for this region yet</span>}
      {coverage && (
        <span
          className={`rounded-full border px-2.5 py-0.5 ${
            isNum(region.data_coverage) && Number(region.data_coverage) < 0.5
              ? "border-yellow/40 text-yellow"
              : "border-teal-light/40 text-teal-light"
          }`}
          title="Share of the score's weight backed by measured inputs"
        >
          {coverage}
        </span>
      )}
      {region.data_as_of && <span>Data as of {formatDate(region.data_as_of)}</span>}
      {source && (
        <span title={region.data_source}>
          Source: <span className="text-grey-light">{source}</span>
        </span>
      )}
      {region.fetched_at && <span>Fetched {formatDate(region.fetched_at, { withTime: true })}</span>}
      <Link to="/sources" className="text-teal-light hover:text-white">
        About the data →
      </Link>
    </div>
  );
}
