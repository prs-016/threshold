import { describe, expect, it } from "vitest";

import { escapeHtml } from "../components/Globe/WarRoomGlobe";
import { mapLayersPayload } from "../test/mapFixtures";
import {
  addDays,
  buildMapPoints,
  coordinates,
  daysBetween,
  defaultVisibility,
  displayOffset,
  featureDetails,
  featureLinks,
  featureTitle,
  normalizeLayers,
  regionsOnHistoryDay,
} from "./mapLayers";

const layers = normalizeLayers(mapLayersPayload);
const byId = (id) => layers.flatMap((l) => l.features).find((f) => f.id === id);

describe("map layer helpers", () => {
  it("normalizes the payload and tolerates junk", () => {
    expect(layers.map((l) => l.id)).toEqual(["regions", "crw_stations", "funding_rounds", "donations", "bleaching_events"]);
    expect(normalizeLayers(null)).toEqual([]);
    expect(normalizeLayers({ layers: [{ id: "x", features: [null, { properties: {} }] }, { nope: 1 }] })[0].features).toHaveLength(1);
    expect(defaultVisibility(layers)).toEqual({ regions: true, crw_stations: true, funding_rounds: true, donations: true, bleaching_events: true });
  });

  it("builds globe points only for visible layers and placed features", () => {
    const all = buildMapPoints(layers, defaultVisibility(layers));
    expect(all).toHaveLength(5); // the station with geometry null is not drawn
    expect(all.every((p) => Number.isFinite(p.lat) && Number.isFinite(p.lng))).toBe(true);
    const hidden = buildMapPoints(layers, { ...defaultVisibility(layers), donations: false, regions: false });
    expect(hidden.map((p) => p.layerId)).toEqual(["crw_stations", "funding_rounds"]);
  });

  it("moves region-centre items a little apart, never stations with their own position", () => {
    const pts = buildMapPoints(layers, {});
    const station = pts.find((p) => p.layerId === "crw_stations");
    expect([station.lng, station.lat]).toEqual([145.3, -14.5]);
    const region = pts.find((p) => p.feature.id === "region:great_barrier_reef");
    expect([region.lng, region.lat]).toEqual([147.7, -18.3]);
    const round = pts.find((p) => p.layerId === "funding_rounds");
    expect(round.lat !== -18.3 || round.lng !== 147.7).toBe(true);
    expect(displayOffset("alerts", null)).toEqual([0, 0]);
    expect(coordinates({ geometry: { type: "Point", coordinates: ["x", 1] } })).toBeNull();
  });

  it("shows No data for every missing value, never a zero", () => {
    const baltic = Object.fromEntries(featureDetails(byId("region:baltic_sea")));
    expect(baltic["Threshold score"]).toBe("No data");
    expect(baltic["Alert level"]).toBe("No data");
    expect(baltic.Trend).toMatch(/^No data/);
    expect(baltic["Data coverage"]).toBe("No data");
    expect(baltic.Date).toBe("No data");
    const station = Object.fromEntries(featureDetails(byId("station:no_position")));
    expect(station["Degree Heating Weeks"]).toBe("No data");
    expect(station.Position).toBe("Not stored");
    expect(JSON.stringify(featureDetails(byId("station:no_position")))).not.toMatch(/NaN|undefined/);
  });

  it("formats present values with their units and source", () => {
    const gbr = Object.fromEntries(featureDetails(byId("region:great_barrier_reef")));
    expect(gbr["Threshold score"]).toBe("8.4 of 10");
    expect(gbr.Trend).toBe("Rising (+0.42 vs the previous 30 days)");
    const station = Object.fromEntries(featureDetails(byId("station:northern_gbr")));
    expect(station["Bleaching alert"]).toBe("Alert Level 1 (level 3)");
    expect(station.Source).toBe("NOAA Coral Reef Watch");
    const round = Object.fromEntries(featureDetails(byId("round:round_gbr")));
    expect(round["Still needed"]).toBe("$75k");
    expect(round["Date (deadline)"]).toBe("Mar 1, 2027");
    expect(featureTitle(byId("donation:solana_pay:ctb_1"))).toBe("$25 donation");
  });

  it("links to the region, round, receipt and https sources only", () => {
    expect(featureLinks(byId("donation:solana_pay:ctb_1"))).toEqual([
      { label: "Region: Great Barrier Reef", to: "/region/great_barrier_reef" },
      { label: "Funding round", to: "/impact/round_gbr" },
      { label: "Receipt", to: "/receipt/ctb_1" },
    ]);
    expect(featureLinks(byId("station:northern_gbr")).at(-1)).toEqual({
      label: "Source", href: "https://coralreefwatch.noaa.gov/product/vs/data/northern_gbr.txt",
    });
    expect(featureLinks(byId("station:no_position")).some((l) => l.href)).toBe(false); // javascript: dropped
  });

  it("links NGO and matching pool items to their pages", () => {
    expect(featureLinks({ properties: { kind: "ngo", id: "ngo 1" } })).toEqual([
      { label: "NGO profile", to: "/ngos/ngo%201" },
    ]);
    expect(featureLinks({ properties: { kind: "matching_pool", id: "mp1" } })).toEqual([
      { label: "Matching pool", to: "/matching/mp1" },
    ]);
  });

  it("history helpers: day arithmetic and per-day scores", () => {
    expect(addDays("2016-01-01", 31)).toBe("2016-02-01");
    expect(daysBetween("2016-01-01", "2016-01-31")).toBe(30);
    expect(daysBetween(null, "2016-01-31")).toBe(0);
    const regions = [{ id: "great_barrier_reef", threshold_proximity_score: 8.4 }, { id: "baltic_sea", threshold_proximity_score: 2 }];
    const day = { regions: [{ region_id: "great_barrier_reef", score: 7.4, level: "critical", date: "2016-01-05" }] };
    const out = regionsOnHistoryDay(regions, day);
    expect(out[0]).toMatchObject({ threshold_proximity_score: 7.4, alert_level: "critical", data_as_of: "2016-01-05" });
    expect(out[1]).toMatchObject({ threshold_proximity_score: null, alert_level: "no_data" }); // no row that day
  });

  it("escapes stored strings before globe.gl renders them as HTML tooltips", () => {
    expect(escapeHtml(`<img src=x onerror="alert('x')">&`)).toBe("&lt;img src=x onerror=&quot;alert(&#39;x&#39;)&quot;&gt;&amp;");
    expect(escapeHtml(null)).toBe("");
  });
});
