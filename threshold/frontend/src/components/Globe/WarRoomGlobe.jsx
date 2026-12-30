import React, { useEffect, useRef, useState, useMemo, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { useTsunamis } from "../../hooks";
import { api } from "../../utils/api";
import { isNum } from "../../utils/format";

const BASE_LAND = "rgba(20, 189, 172, 0.15)";
/** Regions with no measured data: neutral grey, never a severity colour. */
export const NO_DATA_COLOR = "rgba(170, 178, 189, 0.85)";
const noDataRingColor = (t) => `rgba(170, 178, 189, ${Math.max(0, 0.6 - t * 0.6)})`;

/**
 * Globe ring for each region with valid coordinates. A null score keeps its
 * null (hasScore false) and is drawn grey with a "No data" label.
 */
export function buildRegionRings(regions) {
  return (regions || [])
    .filter((r) => isNum(r.lat) && isNum(r.lon))
    .map((r) => {
      const hasScore = isNum(r.threshold_proximity_score);
      const score = hasScore ? Number(r.threshold_proximity_score) : null;
      const isCritical = hasScore && score >= 7;
      return {
        ...r,
        threshold_proximity_score: score,
        hasScore,
        lat: Number(r.lat),
        lng: Number(r.lon),
        label: hasScore ? r.name : `${r.name} · No data`,
        maxR: hasScore ? Math.max(6, score * 2.4) : 4,
        propagationSpeed: isCritical ? 4 : hasScore ? 1.5 : 0.8,
        repeatPeriod: isCritical ? 350 : hasScore ? 1100 : 2200,
        color: hasScore ? ringColorFn(score) : noDataRingColor,
        isTsunami: false,
      };
    });
}

/** Labels: high-risk scored regions, plus every region with no data so it is never mistaken for "safe". */
export function regionLabels(rings) {
  return rings.filter((r) => !r.hasScore || r.threshold_proximity_score >= 5);
}

/** Arcs run from the highest scored region to the other scored ones; no-data regions get none. */
export function regionArcs(rings) {
  const scored = rings.filter((r) => r.hasScore).sort((a, b) => b.threshold_proximity_score - a.threshold_proximity_score);
  const top = scored[0];
  if (!top || scored.length < 2) return [];
  return scored.slice(1).map((r) => ({
    startLat: top.lat, startLng: top.lng,
    endLat: r.lat, endLng: r.lng,
    color: ["rgba(230,126,34,0.7)", "rgba(20,189,172,0.08)"],
    stroke: 0.25 + r.threshold_proximity_score * 0.04,
  }));
}

/**
 * Run `start` once `el` is on screen and the tab is visible, so the 1.8 MB
 * globe.gl chunk is only fetched when someone can see the globe. Without
 * IntersectionObserver (old browsers, jsdom) it starts at once.
 * Returns a cancel function.
 */
export function whenVisible(el, start, { IO = globalThis.IntersectionObserver, doc = globalThis.document } = {}) {
  let done = false;
  let io = null;
  const fire = () => {
    if (done) return;
    if (doc && doc.visibilityState === "hidden") return; // background tab: wait for visibilitychange
    done = true;
    io?.disconnect();
    doc?.removeEventListener?.("visibilitychange", onVisibility);
    start();
  };
  let inView = typeof IO !== "function";
  const onVisibility = () => { if (inView) fire(); };
  doc?.addEventListener?.("visibilitychange", onVisibility);
  if (typeof IO === "function") {
    io = new IO((entries) => {
      if (entries.some((e) => e.isIntersecting)) { inView = true; fire(); }
    }, { rootMargin: "200px" });
    io.observe(el);
  } else {
    fire();
  }
  return () => {
    done = true;
    io?.disconnect();
    doc?.removeEventListener?.("visibilitychange", onVisibility);
  };
}

/** Users who ask for less motion get a still globe (they can still drag it). */
export function prefersReducedMotion(win = globalThis.window) {
  try {
    return Boolean(win?.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
  } catch {
    return false;
  }
}

/** Globe tooltips are HTML: escape every stored string before it is shown. */
export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

/**
 * mapPoints: points from GET /api/v1/map/layers (utils/mapLayers.buildMapPoints).
 * While it is undefined (loading or API down) the older one-point-per-region
 * bio overlay is shown instead. onFeatureClick gets the clicked point's feature.
 */
export default function WarRoomGlobe({ regions, onAssess, mapPoints, onFeatureClick }) {
  const globeRef     = useRef(null);
  const containerRef = useRef(null);
  const navigate     = useNavigate();
  const { tsunamis } = useTsunamis();
  const [bioPoints, setBioPoints] = useState([]);
  const [globeError, setGlobeError] = useState(null);

  // Stable refs: handlers inside the one-time globe init always see latest values
  const onAssessRef  = useRef(onAssess);
  const navigateRef  = useRef(navigate);
  const onFeatureClickRef = useRef(onFeatureClick);
  useEffect(() => { onAssessRef.current  = onAssess;  }, [onAssess]);
  useEffect(() => { onFeatureClickRef.current = onFeatureClick; }, [onFeatureClick]);
  useEffect(() => { navigateRef.current  = navigate;  }, [navigate]);

  // Latest data ref: the init callback reads this after the globe is created.
  // The animated year lives in a ref too, so the 140 ms tick never re-renders React.
  const dataRef = useRef({ regionRings: [], tsunamis: [], bioPoints: [] });
  const yearRef = useRef(null);

  // ── Fetch the latest-reading overlay (one point per region) once ──────────
  useEffect(() => {
    let active = true;
    api.getBioOverlay()
      .then(raw => {
        if (!active || !Array.isArray(raw)) return;
        setBioPoints(raw
          .filter(p => isNum(p.lat) && isNum(p.lng))
          .map(p => ({ ...p, lat: Number(p.lat), lng: Number(p.lng), color: bioPointColor(p), radius: bioPointRadius(p) })));
      })
      .catch(() => {});
    return () => { active = false; };
  }, []);

  // ── Ring data computation ─────────────────────────────────────────────────
  const regionRings = useMemo(() => buildRegionRings(regions), [regions]);

  const allTsunamiRings = useMemo(() => (tsunamis || [])
    .filter(t => t.lat != null && t.lng != null && t.year != null)
    .map(t => ({
      ...t,
      lat: Number(t.lat),
      lng: Number(t.lng),
      maxR: Math.max(3, (t.magnitude || 5) * 1.6),
      propagationSpeed: 6,
      repeatPeriod: 200,
      isTsunami: true,
    })), [tsunamis]);

  // ── Rings change every animation tick (tsunami year) ──────────────────────
  const pushRings = useCallback((globe) => {
    if (!globe) return;
    const { regionRings: rr, tsunamis: allT } = dataRef.current;
    const cy = yearRef.current;

    const activeTsunamis = cy !== null
      ? allT.filter(t => Math.abs(t.year - cy) <= 1).map(t => ({
          ...t,
          color: (tt) => `rgba(0,210,255,${(1 - tt) * (t.year === cy ? 1 : 0.5)})`,
        }))
      : [];

    // Expand regions with score >= 4 into a cluster of 7 rings
    const clusterRings = [];
    rr.forEach(r => {
      if (!r.hasScore) {
        clusterRings.push({ ...r, color: noDataRingColor });
        return;
      }
      const hue = severityHue(r.threshold_proximity_score);
      const score = clampScore(r.threshold_proximity_score);
      clusterRings.push({ ...r, color: (t) => `hsla(${hue}, 100%, 50%, ${1 - t})` });
      if (score >= 4) {
        const d = 1.6; // distance in degrees
        const lngScale = Math.cos(r.lat * Math.PI / 180) || 1;
        for (let i = 0; i < 6; i++) {
          const angle = (Math.PI / 3) * i;
          clusterRings.push({
            lat: r.lat + d * Math.sin(angle),
            lng: r.lng + (d * Math.cos(angle)) / lngScale,
            maxR: r.maxR * 0.75,
            propagationSpeed: r.propagationSpeed * 0.9,
            repeatPeriod: r.repeatPeriod,
            color: (t) => `hsla(${hue}, 100%, 50%, ${Math.max(0, 0.8 - t)})`,
          });
        }
      }
    });

    globe.ringsData([...clusterRings, ...activeTsunamis]);
  }, []);

  // ── Everything else only changes when regions / overlay data change ───────
  const pushStatic = useCallback((globe) => {
    if (!globe) return;
    const { regionRings: rr, bioPoints: bp } = dataRef.current;

    globe.pointsData(bp || []);

    globe.arcsData(regionArcs(rr));

    // Labels: high-risk regions and regions with no data
    globe.labelsData(regionLabels(rr));

    // Paint land by distance-weighted severity of nearby regions
    globe.hexPolygonColor((d) => landColor(d, rr));
    pushRings(globe);
  }, [pushRings]);

  const shownPoints = Array.isArray(mapPoints) ? mapPoints : bioPoints;

  useEffect(() => {
    dataRef.current = { regionRings, tsunamis: allTsunamiRings, bioPoints: shownPoints };
    pushStatic(globeRef.current);
  }, [regionRings, allTsunamiRings, shownPoints, pushStatic]);

  // ── Tsunami year animation (interval held in a ref-driven loop) ───────────
  useEffect(() => {
    const years = allTsunamiRings.map(t => t.year).filter(y => y >= 1900);
    if (!years.length) return undefined;
    const minYear = Math.min(...years);
    const maxYear = new Date().getFullYear();
    yearRef.current = minYear;
    const id = setInterval(() => {
      const next = (yearRef.current ?? minYear) + 1;
      yearRef.current = next > maxYear ? minYear : next;
      pushRings(globeRef.current);
    }, 140);
    return () => clearInterval(id);
  }, [allTsunamiRings, pushRings]);

  // ── Globe initialisation (once) ───────────────────────────────────────────
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return undefined;
    let cancelled = false;
    let resizeObserver = null;

    const stopWaiting = whenVisible(container, () => import("globe.gl").then(pkg => {
      if (cancelled || !containerRef.current) return;
      const Globe = pkg.default || pkg;

      const globe = Globe()(container)
        .width(container.clientWidth || window.innerWidth)
        .height(container.clientHeight || window.innerHeight)
        .globeImageUrl("https://raw.githubusercontent.com/vasturiano/three-globe/master/example/img/earth-blue-marble.jpg")
        .bumpImageUrl("https://raw.githubusercontent.com/vasturiano/three-globe/master/example/img/earth-topology.png")
        .backgroundImageUrl("https://raw.githubusercontent.com/vasturiano/three-globe/master/example/img/night-sky.png")
        .backgroundColor("rgba(7,14,26,1)")
        .showAtmosphere(true)
        .atmosphereColor("#1a6ebd")
        .atmosphereAltitude(0.20)
        // Hex grid
        .hexPolygonResolution(3)
        .hexPolygonMargin(0.62)
        .hexPolygonColor(() => BASE_LAND)
        // Arcs
        .arcDashLength(0.35)
        .arcDashGap(0.15)
        .arcDashInitialGap(() => Math.random())
        .arcDashAnimateTime(1800)
        .arcColor("color")
        .arcStroke("stroke")
        // Rings
        .ringLat("lat")
        .ringLng("lng")
        .ringColor("color")
        .ringMaxRadius("maxR")
        .ringPropagationSpeed("propagationSpeed")
        .ringRepeatPeriod("repeatPeriod")
        // Latest-reading points (one per region)
        .pointsData([])
        .pointLat("lat")
        .pointLng("lng")
        .pointColor("color")
        .pointRadius("radius")
        .pointAltitude(0.008)
        .pointsMerge(false)
        .pointLabel((d) => escapeHtml(d?.label || d?.region_name || ""))
        .onPointClick((p) => { if (p?.feature) onFeatureClickRef.current?.(p.feature); })
        // Labels
        .labelLat("lat")
        .labelLng("lng")
        .labelText("label")
        .labelSize(0.5)
        .labelColor((d) => (d?.hasScore === false ? NO_DATA_COLOR : "rgba(255,255,255,0.9)"))
        .labelDotRadius(0)
        .labelResolution(2)
        .onLabelClick((label) => { if (label?.id) navigateRef.current?.(`/region/${label.id}`); })
        .onGlobeClick(({ lat, lng }) => {
          globe.controls().autoRotate = false;
          onAssessRef.current?.(lat, lng);
        });

      globe.pointOfView({ lat: 20, lng: 10, altitude: 2.1 });
      globe.controls().autoRotate      = !prefersReducedMotion();
      globe.controls().autoRotateSpeed = 0.9;
      globe.controls().enableDamping   = true;

      // Country hex grid overlay
      fetch("https://raw.githubusercontent.com/vasturiano/globe.gl/master/example/datasets/ne_110m_admin_0_countries.geojson")
        .then(r => r.json())
        .then(geo => { if (!cancelled) globe.hexPolygonsData(geo.features).hexPolygonTransitionDuration(1000); })
        .catch(() => {});

      if (typeof ResizeObserver !== "undefined") {
        resizeObserver = new ResizeObserver(() => {
          if (container.clientWidth && container.clientHeight) {
            globe.width(container.clientWidth).height(container.clientHeight);
          }
        });
        resizeObserver.observe(container);
      }

      globeRef.current = globe;
      pushStatic(globe);
    }).catch(err => {
      console.error("Globe init error:", err);
      if (!cancelled) setGlobeError(err?.message || "WebGL is not available in this browser.");
    }));

    return () => {
      cancelled = true;
      stopWaiting();
      resizeObserver?.disconnect();
      const globe = globeRef.current;
      globeRef.current = null;
      if (globe) {
        try {
          globe.pauseAnimation?.();
          // Frees the WebGL renderer, controls and DOM listeners.
          globe._destructor?.();
        } catch (e) {
          console.warn("Globe cleanup failed:", e);
        }
      }
      container.replaceChildren();
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="relative h-full w-full overflow-hidden">
      {/* Pointer-only canvas; keyboard and screen reader users get GlobeRegionList instead. */}
      <div ref={containerRef} className="h-full w-full" data-testid="globe-container" aria-hidden="true" />
      {globeError && (
        <div
          role="alert"
          className="absolute left-1/2 top-24 z-10 -translate-x-1/2 rounded-xl border border-red-alert/40 bg-black/70 px-4 py-3 text-sm text-red-300"
        >
          The 3D globe could not start: {globeError}
        </div>
      )}
    </div>
  );
}

// ── Color helpers ─────────────────────────────────────────────────────────────
function clampScore(score) {
  return Math.min(10, Math.max(0, Number(score) || 0));
}

/** Score 0 → hue 170 (teal), score 10 → hue 0 (red), spread across the whole 0-10 range. */
export function severityHue(score) {
  return Math.round(170 - clampScore(score) * 17);
}

function ringColorFn(score) {
  const hue = severityHue(score);
  return (t) => `hsla(${hue}, 100%, 50%, ${1 - t})`;
}

/** Land hex colour: alpha grows with severity but stays translucent (max 0.75). */
export function landColor(feature, regionRings) {
  if (!regionRings.length || !feature?.geometry?.coordinates) return BASE_LAND;

  const coords = feature.geometry.coordinates;
  const firstPoly = Array.isArray(coords[0]?.[0]?.[0]) ? coords[0][0] : coords[0];
  if (!Array.isArray(firstPoly) || !firstPoly.length) return BASE_LAND;

  let minX = 180, maxX = -180, minY = 90, maxY = -90;
  const step = Math.max(1, Math.floor(firstPoly.length / 50));
  for (let i = 0; i < firstPoly.length; i += step) {
    const pt = firstPoly[i];
    if (pt[0] < minX) minX = pt[0];
    if (pt[0] > maxX) maxX = pt[0];
    if (pt[1] < minY) minY = pt[1];
    if (pt[1] > maxY) maxY = pt[1];
  }
  const cLng = (minX + maxX) / 2;
  const cLat = (minY + maxY) / 2;

  let maxEffectScore = 0;
  regionRings.forEach(r => {
    if (!isNum(r.threshold_proximity_score)) return; // no data: no severity tint
    const dLat = r.lat - cLat;
    const dLng = r.lng - cLng;
    const dist = Math.sqrt(dLat * dLat + dLng * dLng);
    // Blend radius ~35 degrees (~3500 km); sqrt decay pushes the effect inland
    if (dist < 35) {
      const effect = Number(r.threshold_proximity_score) * Math.sqrt(1 - dist / 35);
      if (effect > maxEffectScore) maxEffectScore = effect;
    }
  });

  if (maxEffectScore < 1.0) return BASE_LAND;
  const score = clampScore(maxEffectScore);
  const alpha = Math.min(0.75, 0.15 + score * 0.06);
  return `hsla(${severityHue(score)}, 85%, 50%, ${alpha.toFixed(2)})`;
}

/**
 * Colour for one bio-overlay point (one per region, latest stored reading).
 * Chlorophyll is not covered by the ingested sources, so it is usually null;
 * then the SST anomaly drives the colour, and with neither the point is grey.
 *   chlorophyll ≤ 0 / SST anomaly ≤ 0.5 °C : teal
 *   chlorophyll ≤ 0.6 / SST ≤ 1 °C         : lime
 *   chlorophyll ≤ 1.4 / SST ≤ 2 °C         : yellow
 *   above                                  : orange-red
 */
export function bioPointColor(point) {
  const chl = point?.chlorophyll_anomaly;
  const sst = point?.sst_anomaly;
  let level;
  if (isNum(chl)) {
    const v = Number(chl);
    level = v <= 0 ? 0 : v <= 0.6 ? 1 : v <= 1.4 ? 2 : 3;
  } else if (isNum(sst)) {
    const v = Number(sst);
    level = v <= 0.5 ? 0 : v <= 1 ? 1 : v <= 2 ? 2 : 3;
  } else {
    return "rgba(170, 178, 189, 0.35)";
  }
  return ["rgba(20, 189, 172, 0.45)", "rgba(110, 230, 80, 0.60)", "rgba(255, 195, 40, 0.70)", "rgba(255, 90, 30, 0.80)"][level];
}

function bioPointRadius(point) {
  const chl = point?.chlorophyll_anomaly;
  const sst = point?.sst_anomaly;
  const magnitude = isNum(chl) ? Math.abs(Number(chl)) * 0.28 : isNum(sst) ? Math.abs(Number(sst)) * 0.15 : 0;
  return Math.max(0.18, Math.min(0.7, 0.18 + magnitude));
}
