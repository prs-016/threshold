import { Activity, Database } from "lucide-react";
import React, { useCallback, useEffect, useMemo, useState } from "react";

import { DataSourcesHud } from "../components/DataSources";
import RiskCard from "../components/RiskCard/RiskCard";
import WarRoomGlobe from "../components/Globe/WarRoomGlobe";
import GlobeRegionList from "../components/Globe/GlobeRegionList";
import MapDetailPanel from "../components/Globe/MapDetailPanel";
import MapLayerPanel from "../components/Globe/MapLayerPanel";
import useMapLayers from "../hooks/useMapLayers";
import { useRegions } from "../hooks";
import { useRiskAssessment } from "../hooks/useRiskAssessment";
import { api } from "../utils/api";
import { formatScore, isNum } from "../utils/format";
import { buildMapPoints, defaultVisibility, regionsOnHistoryDay } from "../utils/mapLayers";

/** Highest-scoring region; regions with no data (null score) never count. */
export function mostCritical(regions) {
  return (regions || [])
    .filter((r) => isNum(r.threshold_proximity_score))
    .sort((a, b) => Number(b.threshold_proximity_score) - Number(a.threshold_proximity_score))[0] ?? null;
}

export default function Home() {
  const { regions } = useRegions();
  const { quick, enrich, loadingQuick, loadingEnrich, assess, clear } = useRiskAssessment();
  const [dataSources, setDataSources] = useState(null);
  const map = useMapLayers();
  const [visible, setVisible] = useState({});
  const [selected, setSelected] = useState(null);
  const [historyDate, setHistoryDate] = useState(null);
  const [historyDay, setHistoryDay] = useState(null);

  useEffect(() => { setVisible(defaultVisibility(map.layers)); }, [map.layers]);

  // Score history day for the slider (null = live scores).
  useEffect(() => {
    if (!historyDate) { setHistoryDay(null); return undefined; }
    let active = true;
    api.getMapHistory(historyDate)
      .then((d) => { if (active) setHistoryDay(d && Array.isArray(d.regions) ? d : { date: historyDate, regions: [], error: true }); })
      .catch(() => { if (active) setHistoryDay({ date: historyDate, regions: [], error: true }); });
    return () => { active = false; };
  }, [historyDate]);

  const mapPoints = useMemo(
    () => (map.status === "ok" ? buildMapPoints(map.layers, visible) : undefined),
    [map.status, map.layers, visible]
  );
  // Region rings: hidden with the regions layer; on a history day they show that day's stored scores.
  const globeRegions = useMemo(() => {
    if (map.status === "ok" && visible.regions === false) return [];
    if (historyDate && historyDay?.date === historyDate && !historyDay.error) return regionsOnHistoryDay(regions, historyDay);
    return regions;
  }, [map.status, visible.regions, historyDate, historyDay, regions]);

  const toggleLayer = useCallback((id, on) => setVisible((v) => ({ ...v, [id]: on })), []);
  const closeDetails = useCallback(() => setSelected(null), []);

  useEffect(() => {
    let active = true;
    api.getDataSources()
      .then(d => { if (active && Array.isArray(d?.sources)) setDataSources(d); })
      .catch(() => {});
    return () => { active = false; };
  }, []);

  const critical = mostCritical(regions);
  const scoredCount = regions.filter((r) => isNum(r.threshold_proximity_score)).length;

  const handleAssess = useCallback(
    (lat, lng) => {
      assess(lat, lng);
    },
    [assess]
  );

  const handleClose = useCallback(() => {
    clear();
  }, [clear]);

  const showRiskCard = loadingQuick || quick;

  return (
    <div className="relative h-screen w-full overflow-hidden bg-navy">
      {/* Radial vignette */}
      <div className="pointer-events-none absolute inset-0 z-0 bg-[radial-gradient(ellipse_at_center,rgba(14,28,51,0.2)_0%,rgba(7,14,26,0.85)_100%)]" />

      {/* ── 3D Globe ── */}
      <div className="absolute inset-0 z-10">
        <WarRoomGlobe
          regions={globeRegions}
          onAssess={handleAssess}
          mapPoints={mapPoints}
          onFeatureClick={setSelected}
        />
      </div>

      {/* Keyboard / screen reader list of the globe's regions (shown on focus) */}
      <div className="pointer-events-auto relative z-30">
        <GlobeRegionList regions={regions} />
      </div>

      {/* ── HUD overlay ── pointer-events-none by default, re-enabled on interactive children */}
      <div className="pointer-events-none absolute inset-0 z-20 flex flex-col">

        {/* Top bar */}
        <div className="flex items-start justify-between p-6 pt-24">
          {/* Top-left: branding */}
          <div>
            <h1 className="font-sans text-3xl font-black tracking-[0.15em] text-teal-light">
              THRESHOLD
            </h1>
            <p className="mt-1 text-xs uppercase tracking-[0.3em] text-grey-mid">
              Climate Crisis Intelligence
            </p>
          </div>

          {/* Top-right: Critical anomaly badge */}
          {critical && (
            <div className="rounded-xl border border-red-alert/40 bg-black/50 px-4 py-3 text-right shadow-[0_0_20px_rgba(192,57,43,0.25)] backdrop-blur-md">
              <div className="mb-1 flex items-center justify-end gap-2">
                <Activity className="h-3.5 w-3.5 animate-pulse text-red-alert" aria-hidden="true" />
                <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-red-400">
                  Critical Anomaly
                </span>
              </div>
              <p className="text-sm font-semibold text-white">{critical.name}</p>
              <div className="mt-0.5 font-mono text-2xl font-black text-orange">
                T‑{critical.days_to_threshold ?? "—"}
              </div>
              <p className="text-[10px] text-grey-mid">days to threshold</p>
            </div>
          )}
        </div>

        {/* Spacer */}
        <div className="flex-1" />

        {/* Bottom bar: live stats */}
        <div className="flex items-end justify-between p-6 pb-8">
          {/* Bottom-left: live data sources */}
          <div className="rounded-xl border border-grey-dark/60 bg-black/40 px-4 py-3 backdrop-blur-md min-w-[220px]">
            <div className="flex items-center gap-1.5 mb-2">
              <Database className="w-3 h-3 text-teal-light" aria-hidden="true" />
              <span className="text-[10px] uppercase tracking-[0.25em] text-teal-light font-mono">Data Sources</span>
            </div>
            {dataSources ? (
              <DataSourcesHud
                sources={dataSources.sources}
                regionCount={regions.length}
                scoredCount={scoredCount}
                lastRefresh={dataSources.last_data_refresh}
              />
            ) : (
              <div className="mt-0.5 font-mono text-xl text-white">
                {regions.length} regions
                {regions.length > 0 && <div className="text-[10px] text-grey-mid">{scoredCount} with measured data</div>}
              </div>
            )}
          </div>

          {/* Bottom-right: highest score */}
          {critical && (
            <div className="rounded-xl border border-orange/30 bg-black/40 px-4 py-3 text-right backdrop-blur-md">
              <div className="text-[10px] uppercase tracking-[0.25em] text-grey-mid">Peak score</div>
              <div className="mt-0.5 font-mono text-xl text-orange">
                {formatScore(critical.threshold_proximity_score)}
                <span className="ml-1 text-sm text-grey-mid">/10</span>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── Map layers, legend, history slider and the clicked item's details ── */}
      <div className="pointer-events-none absolute bottom-36 right-6 top-60 z-30 flex w-80 max-w-[calc(100vw-3rem)] flex-col gap-3 overflow-y-auto">
        <MapLayerPanel
          status={map.status}
          layers={map.layers}
          skipped={map.skipped}
          visible={visible}
          onToggle={toggleLayer}
          onSelect={setSelected}
          history={map.history}
          historyDay={historyDay}
          onHistoryDay={setHistoryDate}
        />
        <MapDetailPanel feature={selected} onClose={closeDetails} />
      </div>

      {/* ── Click instruction hint (fades once card appears) ── */}
      {!showRiskCard && (
        <div className="pointer-events-none absolute bottom-20 left-1/2 z-20 -translate-x-1/2">
          <div className="flex items-center gap-2 rounded-full border border-white/10 bg-black/30 px-4 py-2 backdrop-blur-md">
            <div className="h-1.5 w-1.5 animate-ping rounded-full bg-teal-light/60" />
            <span className="text-[11px] uppercase tracking-[0.2em] text-grey-mid">
              Click globe to assess real-time risk
            </span>
          </div>
        </div>
      )}

      {/* ── RiskCard — z-30, left side, clear of top-right HUD ── */}
      {showRiskCard && (
        <div className="pointer-events-auto absolute left-6 top-1/2 z-30 -translate-y-1/2">
          <RiskCard
            quick={quick}
            enrich={enrich}
            loadingQuick={loadingQuick}
            loadingEnrich={loadingEnrich}
            onClose={handleClose}
            regions={regions}
          />
        </div>
      )}

    </div>
  );
}
