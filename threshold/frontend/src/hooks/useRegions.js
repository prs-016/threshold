import { useApiResource } from "./useApiResource";
import { numOrNull } from "../utils/format";

/**
 * Region rows from /regions and /regions/{id}. Scores, gaps and drivers stay
 * null when the backend has no measured data: never coerce them to 0 or text.
 */
export function normalizeRegion(region) {
  if (!region) return null;
  const score = numOrNull(region.threshold_proximity_score ?? region.current_score);
  return {
    ...region,
    id: region.id ?? region.region_id,
    current_score: score,
    threshold_proximity_score: score,
    primary_threat: region.primary_threat ?? region.threat_type ?? null,
    threat_type: region.threat_type ?? region.primary_threat ?? null,
    primary_driver: region.primary_driver ?? null,
    committed_funding_usd: numOrNull(region.committed_funding_usd),
  };
}

export function useRegions() {
  const state = useApiResource({
    endpoint: "/api/v1/regions",
    transform: (rows) => rows.map(normalizeRegion),
  });
  return { ...state, regions: state.data ?? [] };
}

export function useRegion(regionId) {
  const state = useApiResource({
    endpoint: regionId ? `/api/v1/regions/${regionId}` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
    transform: normalizeRegion,
  });
  return { ...state, region: state.data };
}

export function useRegionTrajectory(regionId) {
  const state = useApiResource({
    endpoint: regionId ? `/api/v1/regions/${regionId}/trajectory` : null,
    enabled: Boolean(regionId),
    dependencies: [regionId],
  });
  return {
    ...state,
    trajectory: state.data?.trajectory ?? [],
    daysToThreshold: state.data?.days_to_threshold ?? null,
  };
}
