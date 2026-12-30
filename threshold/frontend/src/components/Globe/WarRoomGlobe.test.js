import { describe, expect, it } from "vitest";

import { NO_DATA_COLOR, bioPointColor, buildRegionRings, landColor, regionArcs, regionLabels } from "./WarRoomGlobe";
import { regions } from "../../test/fixtures";

describe("globe helpers with null scores", () => {
  const rings = buildRegionRings(regions);

  it("keeps a null score null, labels it 'No data' and draws it grey", () => {
    const baltic = rings.find((r) => r.id === "baltic_sea");
    expect(baltic.hasScore).toBe(false);
    expect(baltic.threshold_proximity_score).toBeNull();
    expect(baltic.label).toBe("Baltic Sea · No data");
    expect(baltic.color(0)).toMatch(/^rgba\(170, 178, 189/);
    expect(NO_DATA_COLOR).toMatch(/^rgba\(170, 178, 189/);
  });

  it("labels no-data regions and high scorers; arcs skip no-data regions", () => {
    expect(regionLabels(rings).map((r) => r.id)).toEqual(["great_barrier_reef", "gulf_of_mexico", "baltic_sea"]);
    const arcs = regionArcs(rings);
    expect(arcs).toHaveLength(1);
    expect(arcs[0].endLat).toBe(27.0);
    expect(arcs.some((a) => Number.isNaN(a.stroke))).toBe(false);
  });

  it("does not tint land from a no-data region", () => {
    const feature = { geometry: { coordinates: [[[19, 57], [21, 57], [21, 59], [19, 59]]] } };
    const onlyBaltic = rings.filter((r) => r.id === "baltic_sea");
    expect(landColor(feature, onlyBaltic)).toBe("rgba(20, 189, 172, 0.15)");
  });

  it("colours bio points by SST anomaly when chlorophyll is null, grey when both are null", () => {
    expect(bioPointColor({ chlorophyll_anomaly: null, sst_anomaly: 1.6 })).toBe("rgba(255, 195, 40, 0.70)");
    expect(bioPointColor({ chlorophyll_anomaly: 0.3, sst_anomaly: null })).toBe("rgba(110, 230, 80, 0.60)");
    expect(bioPointColor({ chlorophyll_anomaly: null, sst_anomaly: null })).toMatch(/^rgba\(170, 178, 189/);
  });
});
