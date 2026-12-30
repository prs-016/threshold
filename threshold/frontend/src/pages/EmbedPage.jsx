import React, { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";

import { api } from "../utils/api";
import { normalizeTheme, regionPageUrl } from "../utils/embed";
import { coverageLabel, formatAlertLevel, formatDate, formatScore, isNoData, isNum } from "../utils/format";

const THEMES = {
  light: {
    page: "bg-white text-slate-900",
    card: "border-slate-200 bg-white",
    muted: "text-slate-500",
    strong: "text-slate-900",
    link: "text-teal hover:text-slate-900",
  },
  dark: {
    page: "bg-navy text-white",
    card: "border-grey-dark/80 bg-white/[0.03]",
    muted: "text-grey-mid",
    strong: "text-white",
    link: "text-teal-light hover:text-white",
  },
};

const ALERT_TONE = {
  critical: "bg-red-600 text-white",
  high: "bg-orange text-navy",
  watch: "bg-yellow text-navy",
  normal: "bg-emerald-700 text-white",
};

/**
 * Standalone widget for NGO sites (rendered inside an <iframe>): no navbar,
 * banner, tour or globe. Reads the public summary endpoint only.
 */
export default function EmbedPage() {
  const { regionId } = useParams();
  const [searchParams] = useSearchParams();
  const theme = normalizeTheme(searchParams.get("theme"));
  const t = THEMES[theme];
  const [state, setState] = useState({ loading: true, data: null, error: null });

  useEffect(() => {
    let active = true;
    setState({ loading: true, data: null, error: null });
    api
      .getRegionSummary(regionId)
      .then((data) => active && setState({ loading: false, data, error: null }))
      .catch((error) => active && setState({ loading: false, data: null, error }));
    return () => {
      active = false;
    };
  }, [regionId]);

  useEffect(() => {
    // The app's global body style is navy; match the chosen theme inside the frame.
    const prev = document.body.style.background;
    document.body.style.background = theme === "light" ? "#ffffff" : "#0A1628";
    return () => {
      document.body.style.background = prev;
    };
  }, [theme]);

  const { data, loading, error } = state;
  const score = data && isNum(data.threshold_proximity_score) ? Number(data.threshold_proximity_score) : null;
  const alertText = data ? formatAlertLevel(data.alert_level).replace(/^—$/, "No data") : null;
  const alertKey = String(data?.alert_level ?? "").toLowerCase();
  const coverage = data ? coverageLabel(data.data_coverage) : null;

  return (
    <div className={`min-h-screen p-2 font-sans ${t.page}`} data-testid="embed-page" data-theme={theme}>
      <section className={`flex flex-col gap-2 rounded-2xl border p-4 ${t.card}`} aria-live="polite" aria-busy={loading}>
        <div className={`text-[10px] font-semibold uppercase tracking-[0.25em] ${t.muted}`}>THRESHOLD · ecosystem stress</div>
        {loading ? (
          <p className={`text-sm ${t.muted}`} role="status">Loading…</p>
        ) : error || !data ? (
          <p className={`text-sm ${t.muted}`} data-testid="embed-error">
            {error?.status === 404 ? "Region not found." : "Couldn't load this region right now."}
          </p>
        ) : (
          <>
            <h1 className={`text-lg font-semibold leading-tight ${t.strong}`}>{data.name}</h1>
            <div className="flex items-end justify-between gap-3">
              <div>
                <div className={`text-[10px] uppercase tracking-[0.2em] ${t.muted}`}>Threshold score</div>
                <div className={`font-mono text-3xl ${score == null ? t.muted : t.strong}`} data-testid="embed-score">
                  {formatScore(score)}
                  {score != null && <span className={`ml-1 text-sm ${t.muted}`}>/ 10</span>}
                </div>
              </div>
              <span
                className={`rounded-full px-3 py-1 text-xs font-semibold ${
                  isNoData(data.alert_level) || !ALERT_TONE[alertKey] ? `border ${t.card} ${t.muted}` : ALERT_TONE[alertKey]
                }`}
                data-testid="embed-alert"
              >
                Alert: {alertText}
              </span>
            </div>
            <div className={`flex flex-wrap gap-x-3 gap-y-1 text-[11px] ${t.muted}`} data-testid="embed-provenance">
              <span>{coverage ?? "Data coverage: No data"}</span>
              <span>Data as of {formatDate(data.data_as_of, { empty: "No data" })}</span>
            </div>
          </>
        )}
        <a
          href={regionPageUrl(regionId)}
          target="_blank"
          rel="noopener noreferrer"
          className={`text-xs font-medium ${t.link}`}
        >
          View on Threshold ↗
        </a>
      </section>
    </div>
  );
}
