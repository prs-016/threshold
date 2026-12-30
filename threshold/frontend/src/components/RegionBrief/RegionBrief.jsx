import React from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Clock3, Radar } from "lucide-react";
import { formatAlertLevel, formatNumber, formatScore, isNum, numOrNull } from "../../utils/format";
import useRegionBrief from "../../hooks/useRegionBrief";

import BranchingPaths from "./BranchingPaths";
import DataProvenance from "./DataProvenance";
import EmbedButton from "./EmbedButton";
import DownloadData from "./DownloadData";
import ModelScore from "./ModelScore";
import FundingIntelligence from "./FundingIntelligence";
import NewsFeed from "./NewsFeed";
import StressSignalDashboard from "./StressSignalDashboard";
import ThresholdScoreBreakdown from "./ThresholdScoreBreakdown";
import AlertSignup from "../Alerts/AlertSignup";
import WeeklyBrief from "../WeeklyBrief/WeeklyBrief";

export default function RegionBrief({
  regionId,
  data,
  signals,
  news,
  estimate,
  charities,
  breakdown,
  roundId,
  loading: loadingOverride,
}) {
  const brief = useRegionBrief(regionId);
  const region = data ?? brief.region;
  const regionSignals = signals ?? brief.signals;
  const regionNews = news ?? brief.news;
  const regionEstimate = estimate ?? brief.estimate;
  const scoreBreakdown = breakdown ?? brief.scoreBreakdown;
  const partnerCharities = charities ?? brief.charities ?? [];
  const loading = loadingOverride ?? brief.loading;
  const score = numOrNull(region?.current_score ?? region?.threshold_proximity_score);

  const regionLoading = data ? false : loadingOverride ?? brief.regionLoading;

  if (!region && regionLoading) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <div className="text-center">
          <div className="mx-auto h-12 w-12 animate-spin rounded-full border-4 border-teal/30 border-t-teal-light" />
          <p className="mt-4 text-sm uppercase tracking-[0.25em] text-grey-mid">Syncing intelligence feed…</p>
        </div>
      </div>
    );
  }

  if (!region) {
    const notFound = !brief.regionError || brief.regionError.status === 404;
    return (
      <div className="flex min-h-[60vh] items-center justify-center" data-testid="region-not-found">
        <div className="max-w-md rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-8 text-center">
          <h2 className="text-2xl font-semibold text-white">{notFound ? "Region not found" : "Couldn't load this region"}</h2>
          <p className="mt-3 text-sm text-grey-mid">
            {notFound
              ? `There is no monitored region with the id "${regionId}".`
              : "The API did not respond. Check that the backend is running and VITE_API_URL points at it."}
          </p>
          <Link
            to="/triage"
            className="mt-6 inline-block rounded-full border border-teal-light/40 px-4 py-2 text-sm text-teal-light hover:bg-teal/10"
          >
            Back to the triage queue
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6 p-6">
      <section className="rounded-[32px] border border-grey-dark/80 bg-[radial-gradient(circle_at_top_left,rgba(230,126,34,0.16),transparent_28%),linear-gradient(160deg,rgba(10,22,40,0.98),rgba(14,28,51,0.95))] p-7 shadow-[0_24px_80px_rgba(0,0,0,0.45)]">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="text-xs uppercase tracking-[0.32em] text-grey-mid">Region intelligence brief</div>
            <h2 className="mt-3 text-4xl font-semibold text-white">{region.name}</h2>
            <p className="mt-2 max-w-2xl text-sm text-grey-mid">
              {region.primary_driver ?? (score == null ? "No measured inputs yet for this region." : "")}
            </p>
            {region.trend_summary && (
              <p className="mt-3 max-w-2xl rounded-[12px] border border-grey-dark/50 bg-black/20 px-3 py-2 text-xs text-grey-light">
                {region.trend_summary}
              </p>
            )}
            <DataProvenance region={region} className="mt-3" />
            <AlertSignup regionId={region.id ?? regionId} regionName={region.name} className="mt-4" />

            <EmbedButton regionId={region.id ?? regionId} regionName={region.name} />
            <DownloadData regionId={region.id ?? regionId} regionName={region.name} />
          </div>
          <div className="rounded-[24px] border border-white/10 bg-black/20 px-5 py-4 text-right">
            <div className="text-xs uppercase tracking-[0.2em] text-grey-mid">{loading ? "Syncing" : brief.source}</div>
            <div className={`mt-1 font-mono text-4xl ${score == null ? "text-grey-mid" : "text-white"}`} data-testid="region-score">
              {formatScore(score)}
            </div>
            <ModelScore score={brief.modelScore} loading={brief.modelScoreLoading} />
          </div>
        </div>

        <div className="mt-6 grid gap-4 md:grid-cols-3">
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-grey-mid">
              <Clock3 className="h-4 w-4 text-orange" />
              Days to threshold
            </div>
            <div className="mt-2 font-mono text-3xl text-white">{isNum(region.days_to_threshold) ? region.days_to_threshold : "—"}</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-grey-mid">
              <AlertTriangle className="h-4 w-4 text-red-alert" />
              Alert level
            </div>
            <div className="mt-2 font-mono text-3xl capitalize text-white">{formatAlertLevel(region.alert_level, region.latest_bleaching_alert)}</div>
          </div>
          <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-4">
            <div className="flex items-center gap-2 text-xs uppercase tracking-[0.2em] text-grey-mid">
              <Radar className="h-4 w-4 text-teal-light" />
              Primary threat
            </div>
            <div className="mt-2 text-2xl font-medium capitalize text-white">{region.primary_threat ?? "—"}</div>
          </div>
        </div>

        <LatestReadings region={region} />
      </section>

      <WeeklyBrief regionId={region.id ?? regionId} brief={brief.weeklyBrief} loading={brief.weeklyBriefLoading} />

      <ThresholdScoreBreakdown score={score} primaryDriver={region.primary_driver} breakdown={scoreBreakdown} />
      <StressSignalDashboard signals={regionSignals} regionName={region.name} />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <FundingIntelligence
          region={region}
          activeRound={brief.activeRound}
          estimate={regionEstimate}
          charities={partnerCharities}
          roundId={roundId ?? brief.activeRound?.id}
        />
        <BranchingPaths estimate={regionEstimate} region={region} />
      </div>

      <NewsFeed items={regionNews} />
    </div>
  );
}

const READINGS = [
  { key: "latest_sst_c", label: "SST", digits: 2, unit: " °C" },
  { key: "latest_sst_anomaly", label: "SST Δ", digits: 2, unit: " °C", signed: true },
  { key: "latest_hotspot", label: "HotSpot", digits: 2, unit: " °C" },
  { key: "latest_dhw", label: "DHW", digits: 1, unit: " °C-wks" },
  { key: "latest_bleaching_alert", label: "Bleaching alert", digits: 0, unit: "" },
  { key: "latest_co2_ppm", label: "CO₂", digits: 1, unit: " ppm" },
  { key: "latest_conflict_index", label: "News tone", digits: 2, unit: "" },
  { key: "latest_nitrate_anomaly", label: "Nitrate Δ", digits: 2, unit: " µmol/L" },
];

/** Latest stored readings; only measured values are shown, the count says how many are missing. */
export function LatestReadings({ region }) {
  const measured = READINGS.filter((r) => isNum(region?.[r.key]));
  const missing = READINGS.length - measured.length;
  return (
    <div className="mt-4 flex flex-wrap items-center gap-3" data-testid="latest-readings">
      {measured.map((r) => {
        const v = Number(region[r.key]);
        const text = formatNumber(v, r.digits, { suffix: r.unit });
        return (
          <div key={r.key} className="rounded-[16px] border border-grey-dark/50 bg-black/20 px-4 py-2 text-xs">
            <span className="uppercase tracking-[0.18em] text-grey-mid">{r.label}</span>
            <span className="ml-2 font-mono text-white">{r.signed && v > 0 ? `+${text}` : text}</span>
          </div>
        );
      })}
      {missing > 0 && (
        <span className="text-[11px] text-grey-mid">
          {measured.length === 0 ? "No readings stored yet" : `${missing} other readings: no data`}
        </span>
      )}
    </div>
  );
}
