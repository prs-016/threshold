import { useApiResource } from "./useApiResource";
import { useRegion, useRegionTrajectory } from "./useRegions";
import { isRoundOpen, numOrNull } from "../utils/format";

/**
 * Score components. Prefer the /score endpoint's components (they name the
 * exact inputs the score used); otherwise build them from the region's latest
 * readings. Missing readings stay null so the UI shows "No data", never 0.
 */
export function summarizeDrivers(region, modelScore) {
  if (Array.isArray(modelScore?.components) && modelScore.components.length) {
    return modelScore.components.map((c) => ({ ...c, value: numOrNull(c.value) }));
  }
  if (Array.isArray(region?.breakdown)) return region.breakdown;
  return [
    { key: "thermal", label: "SST anomaly", value: numOrNull(region?.latest_sst_anomaly), detail: "°C above baseline" },
    { key: "heat_stress", label: "Degree heating weeks", value: numOrNull(region?.latest_dhw), detail: "°C-weeks" },
    { key: "oxygen", label: "Dissolved oxygen", value: numOrNull(region?.latest_o2_current), detail: "ml/L" },
    { key: "acidification", label: "CO₂", value: numOrNull(region?.latest_co2_ppm), detail: "ppm" },
    { key: "productivity", label: "Chlorophyll anomaly", value: numOrNull(region?.latest_chlorophyll_anomaly), detail: "mg/m³" },
    { key: "pressure", label: "News-tone proxy", value: numOrNull(region?.latest_conflict_index), detail: "0-1, GDELT" },
  ];
}

export default function useRegionBrief(regionId) {
  const { region, ...regionState } = useRegion(regionId);
  const trajectoryState = useRegionTrajectory(regionId);

  const signalsState = useApiResource({
    endpoint: regionId ? `/api/v1/regions/${regionId}/stress-signals` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });

  const newsState = useApiResource({
    endpoint: regionId ? `/api/v1/news/${regionId}` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
    transform: (rows) =>
      rows.map((item) => {
        const type = String(item.source_type ?? "").toLowerCase();
        const isIntel = type === 'gemini' || type === 'curated' || item.source_org?.toLowerCase().includes('relief');
        return {
          ...item,
          signal_type: item.signal_type ?? (isIntel ? 'intelligence' : 'gdelt'),
        };
      }),
  });

  const estimateState = useApiResource({
    endpoint: regionId ? `/api/v1/counterfactual/estimate/${regionId}` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });

  const charitiesState = useApiResource({
    endpoint: regionId ? `/api/v1/charities?region_id=${regionId}` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });

  // Live model score: ThresholdNet when the backend has torch + a checkpoint,
  // otherwise the heuristic. Kept out of `loading` so a failure never blocks the brief.
  const scoreState = useApiResource({
    endpoint: regionId ? `/api/v1/regions/${encodeURIComponent(regionId)}/score` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });

  const roundsState = useApiResource({
    endpoint: regionId ? `/api/v1/funding/rounds` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });

  // Stored weekly brief (404 until one is written). Kept out of `loading` like the model score.
  const weeklyBriefState = useApiResource({
    endpoint: regionId ? `/api/v1/briefs/regions/${encodeURIComponent(regionId)}/latest` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });

  const loading =
    regionState.loading ||
    trajectoryState.loading ||
    signalsState.loading ||
    newsState.loading ||
    estimateState.loading ||
    charitiesState.loading;

  return {
    region,
    trajectory: trajectoryState.trajectory,
    signals: signalsState.data ?? [],
    news: newsState.data ?? [],
    estimate: estimateState.data ?? null,
    charities: charitiesState.data ?? [],
    rounds: roundsState.data ?? [],
    activeRound: (roundsState.data ?? []).find((r) => r.region_id === regionId && isRoundOpen(r)) ?? null,
    scoreBreakdown: region ? summarizeDrivers(region, scoreState.error ? null : scoreState.data) : [],
    modelScore: scoreState.error ? null : scoreState.data ?? null,
    modelScoreLoading: scoreState.loading,
    weeklyBrief: weeklyBriefState.error ? null : weeklyBriefState.data ?? null,
    weeklyBriefLoading: weeklyBriefState.loading,
    regionLoading: regionState.loading,
    regionError: regionState.error,
    loading,
    source: [
      regionState.source,
      trajectoryState.source,
      signalsState.source,
      newsState.source,
      estimateState.source,
    ].includes("live")
      ? "live"
      : loading
      ? "loading"
      : "error",
  };
}
