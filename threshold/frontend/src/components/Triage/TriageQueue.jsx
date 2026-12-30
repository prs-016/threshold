import React, { useMemo, useState } from "react";
import useTriageQueue from "../../hooks/useTriageQueue";
import { titleCase } from "../../utils/format";
import TriageRow from "./TriageRow";
import AlertSignup from "../Alerts/AlertSignup";

const QUERY = { sort_by: "days_to_threshold", order: "asc" };

const CSV_COLUMNS = [
  ["id", "Region ID"],
  ["name", "Region"],
  ["threat_type", "Threat"],
  ["days_to_threshold", "Days to threshold"],
  ["current_score", "Proximity score"],
  ["funding_gap", "Funding gap (USD)"],
  ["population_affected", "Population affected"],
  ["primary_driver", "Primary driver"],
  ["alert_level", "Alert level"],
  ["data_coverage", "Data coverage (0-1)"],
];

function csvCell(value) {
  if (value == null) return "";
  let text = String(value);
  // Stop spreadsheet apps from treating a text cell as a formula.
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(rows) {
  const header = CSV_COLUMNS.map(([, label]) => csvCell(label)).join(",");
  const lines = rows.map((row) => CSV_COLUMNS.map(([key]) => csvCell(row[key])).join(","));
  return [header, ...lines].join("\n");
}

function downloadCsv(rows) {
  const blob = new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `threshold-triage-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export default function TriageQueue() {
  const { queue, loading, error } = useTriageQueue(QUERY);
  const [threat, setThreat] = useState("all");

  const threatOptions = useMemo(
    () => [...new Set(queue.map((r) => r.threat_type).filter(Boolean))].sort(),
    [queue]
  );
  const rows = useMemo(
    () => (threat === "all" ? queue : queue.filter((r) => r.threat_type === threat)),
    [queue, threat]
  );

  if (loading) return <div className="animate-pulse text-teal-light" role="status">Loading intelligence feed...</div>;

  return (
    <div className="overflow-hidden rounded-xl border border-grey-dark bg-navy shadow-2xl">
      <div className="flex items-center justify-between border-b border-grey-dark bg-grey-dark/30 p-4">
        <div className="flex space-x-4 text-sm">
          <label className="sr-only" htmlFor="threat-filter">
            Filter by threat
          </label>
          <select
            id="threat-filter"
            value={threat}
            onChange={(e) => setThreat(e.target.value)}
            className="rounded border border-grey-dark bg-navy px-2 py-1 text-white"
          >
            <option value="all">All Threats</option>
            {threatOptions.map((t) => (
              <option key={t} value={t}>
                {titleCase(t)}
              </option>
            ))}
          </select>
          <div className="px-2 py-1 text-grey-mid">{rows.length} Regions</div>
        </div>
        <div className="flex items-center gap-3">
          <AlertSignup regionId="all" compact />
          <button
            type="button"
            onClick={() => downloadCsv(rows)}
            disabled={rows.length === 0}
            className="rounded bg-teal/20 px-4 py-1 text-teal-light transition hover:bg-teal/40 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Export CSV
          </button>
        </div>
      </div>

      {error && queue.length === 0 ? (
        <div role="alert" className="p-6 text-sm text-red-300">
          Couldn&apos;t load the triage queue: {error.message}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-grey-dark bg-navy text-xs uppercase tracking-wider text-grey-mid">
                <th className="p-4 font-medium">Region</th>
                <th className="p-4 font-medium">Threat</th>
                <th className="p-4 font-medium">Days to Threshold</th>
                <th className="w-48 p-4 font-medium">Proximity Score</th>
                <th className="p-4 text-right font-medium">Funding Gap</th>
                <th className="p-4 text-center font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-grey-dark/50">
              {rows.map((r) => (
                <TriageRow key={r.id} region={r} />
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={6} className="p-6 text-center text-sm text-grey-mid">
                    No regions match this filter.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
