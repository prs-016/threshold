import React from "react";
import { Database, ExternalLink, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";

import { formatCount, formatDate, safeHttpUrl, urlHost } from "../../utils/format";

// Status values from backend/routers/admin.py::_source_status.
export const SOURCE_STATUS = {
  live: { label: "Live", badge: "border-teal-light/50 bg-teal/20 text-teal-light", dot: "bg-teal-light animate-pulse" },
  partial: { label: "Partial", badge: "border-yellow/40 bg-yellow/10 text-yellow", dot: "bg-yellow" },
  snapshot: { label: "Snapshot", badge: "border-blue-400/40 bg-blue-400/10 text-blue-300", dot: "bg-blue-400" },
  stale: { label: "Stale", badge: "border-orange/40 bg-orange/10 text-orange", dot: "bg-orange" },
  error: { label: "Error", badge: "border-red-alert/50 bg-red-alert/10 text-red-300", dot: "bg-red-alert" },
  never_run: { label: "Not fetched yet", badge: "border-grey-mid/30 bg-white/5 text-grey-mid", dot: "bg-grey-dark" },
};

export function statusInfo(status) {
  return SOURCE_STATUS[status] ?? { label: status ? String(status) : "Unknown", badge: SOURCE_STATUS.never_run.badge, dot: "bg-grey-mid" };
}

export function SourceStatusBadge({ status }) {
  const info = statusInfo(status);
  return (
    <span
      data-testid="source-status"
      className={`inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider ${info.badge}`}
    >
      {info.label}
    </span>
  );
}

const MODE_TEXT = {
  live: "Live: refreshed within the last 2 days",
  stale: "Stale: last refresh is more than 2 days old",
  empty: "Not loaded yet: no source has been fetched",
};

/** Full table: one row per real ingestion source, with a link to the provider. */
export function DataSourcesPanel({ sources = [], dataMode, lastRefresh, ingestRunning = false, loading = false, error = null }) {
  return (
    <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03]" data-testid="data-sources-panel">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-grey-dark/60 px-5 py-4 text-xs text-grey-mid">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-teal-light" aria-hidden="true" />
          <span data-testid="data-mode">{MODE_TEXT[dataMode] ?? (dataMode ? `Mode: ${dataMode}` : "Mode unknown")}</span>
        </div>
        <div className="flex items-center gap-3">
          {ingestRunning && (
            <span className="inline-flex items-center gap-1 text-teal-light" data-testid="ingest-running">
              <RefreshCw className="h-3 w-3 animate-spin" aria-hidden="true" /> Refresh running
            </span>
          )}
          <span>Last refresh: {formatDate(lastRefresh, { withTime: true, empty: "never" })}</span>
        </div>
      </div>

      {loading && sources.length === 0 && (
        <div className="p-8 text-center text-sm text-grey-mid" role="status">
          Loading data sources…
        </div>
      )}
      {!loading && error && sources.length === 0 && (
        <div className="p-8 text-center text-sm text-red-300" role="alert">
          Couldn&apos;t load the data source list. Check that the backend is running.
        </div>
      )}
      {!loading && !error && sources.length === 0 && (
        <div className="p-8 text-center text-sm text-grey-mid">No data sources are registered on this backend.</div>
      )}

      {sources.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase tracking-[0.16em] text-grey-mid">
              <tr>
                <th className="px-5 py-3 font-medium">Source</th>
                <th className="px-5 py-3 font-medium">Metrics</th>
                <th className="px-5 py-3 font-medium">Status</th>
                <th className="px-5 py-3 font-medium">Last success</th>
                <th className="px-5 py-3 text-right font-medium">Rows</th>
              </tr>
            </thead>
            <tbody>
              {sources.map((src, index) => {
                const href = safeHttpUrl(src.url);
                return (
                  <tr key={src.source ?? src.name ?? index} className="border-t border-grey-dark/60 align-top" data-testid="source-row">
                    <td className="px-5 py-3">
                      <div className="font-medium text-white">{src.name ?? src.source ?? "Unnamed source"}</div>
                      {src.provider && <div className="mt-0.5 text-xs text-grey-mid">{src.provider}</div>}
                      {href && (
                        <a
                          href={href}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="mt-1 inline-flex items-center gap-1 font-mono text-[11px] text-teal-light hover:text-white"
                        >
                          {urlHost(href)}
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </a>
                      )}
                    </td>
                    <td className="px-5 py-3 text-xs text-grey-light">{src.metrics ?? "—"}</td>
                    <td className="px-5 py-3">
                      <SourceStatusBadge status={src.status} />
                      {src.last_error && (
                        <div className="mt-1 max-w-[16rem] truncate text-[11px] text-red-300/80" title={String(src.last_error)}>
                          {String(src.last_error)}
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-3 font-mono text-xs text-grey-light">
                      {formatDate(src.last_success, { withTime: true, empty: "never" })}
                    </td>
                    <td className="px-5 py-3 text-right font-mono text-xs text-white">{formatCount(src.rows)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** Compact list for the War Room HUD; links to the full /sources page. */
export function DataSourcesHud({ sources = [], regionCount = 0, scoredCount = 0, lastRefresh }) {
  return (
    <div className="space-y-1.5" data-testid="data-sources-hud">
      {sources.map((src, i) => {
        const info = statusInfo(src.status);
        return (
          <div key={src.source ?? src.name ?? i} className="flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-1.5">
              <div className={`h-1.5 w-1.5 shrink-0 rounded-full ${info.dot}`} />
              <span className="truncate font-mono text-[10px] text-white">{src.name ?? src.source}</span>
            </div>
            <span className="shrink-0 font-mono text-[10px] text-grey-mid">
              {src.rows != null && Number.isFinite(Number(src.rows)) ? formatCount(src.rows) : info.label}
            </span>
          </div>
        );
      })}
      <div className="mt-2 border-t border-grey-dark/50 pt-2 font-mono text-[9px] text-grey-mid">
        {scoredCount} of {regionCount} regions scored · refreshed {formatDate(lastRefresh, { empty: "never" })}
      </div>
      <Link to="/sources" className="pointer-events-auto block font-mono text-[10px] text-teal-light hover:text-white">
        All sources and links →
      </Link>
    </div>
  );
}
