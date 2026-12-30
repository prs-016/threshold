import { describe, expect, it } from "vitest";

import {
  canonicalRow,
  canonicalSummary,
  checkProof,
  formatNumber,
  fromHex,
  leafHash,
  nodeHash,
  rootFromProof,
  runLeafHash,
  toHex,
} from "./attestation";
import { proofFixture } from "../test/attestationFixtures";

// Same vectors as backend/tests/test_data_attestation.py.
describe("canonical numbers", () => {
  it.each([
    [27.95, "27.950000"],
    [0.0078125, "0.007812"],
    [0.0234375, "0.023438"],
    [-0, "0.000000"],
    [-0.0000001, "0.000000"],
    [-1.5, "-1.500000"],
    [412.34, "412.340000"],
    [3, "3.000000"],
    [424.1, "424.100000"],
    [1e-7, "0.000000"],
    [123456789.123456789, "123456789.123457"],
    [null, "null"],
    [undefined, "null"],
    [Number.NaN, "null"],
    [Number.POSITIVE_INFINITY, "null"],
  ])("formats %s as %s", (value, expected) => {
    expect(formatNumber(value)).toBe(expected);
  });
});

describe("canonical rows and hashes", () => {
  const canon =
    '{"bleaching_alert_level":null,"date":"2026-11-01","dhw_current":1.100000,"hotspot":0.000000,' +
    '"region_id":"great_barrier_reef","source":"noaa_crw","sst_anomaly":0.420000,"sst_c":27.950000}';

  it("builds the same text and leaf as the backend", async () => {
    const row = canonicalRow(
      "noaa_crw",
      "great_barrier_reef",
      "2026-11-01T00:00:00",
      { sst_c: 27.95, sst_anomaly: 0.42, hotspot: 0, dhw_current: 1.1, bleaching_alert_level: null },
      ["sst_c", "sst_anomaly", "hotspot", "dhw_current", "bleaching_alert_level"]
    );
    expect(row).toBe(canon);
    const leaf = toHex(await leafHash(canon));
    expect(leaf).toBe("41513354d666bb39e127b55182dbbc108331faee84a7dcc0a446338f2616ee93");
    const summary = canonicalSummary("noaa_crw", "great_barrier_reef", leaf, 1);
    expect(toHex(await runLeafHash(summary))).toBe("7d544a0d43973da992c52a53a285fcb1f58ba511f54e4383e5f9b5aa87a4edf5");
  });

  it("combines nodes with the 0x01 prefix and carries an odd node up", async () => {
    const [a, b, c] = await Promise.all(["a", "b", "c"].map((x) => leafHash(x)));
    expect(toHex(a)).toBe("022a6979e6dab7aa5ae4c3e5e45f7e977112a7e63593820dbec1ec738a24f93c");
    const root = await nodeHash(await nodeHash(a, b), c);
    expect(toHex(root)).toBe("36642e73c2540ab121e3a6bf9545b0a24982cd830eb13d3cd19de3ce6c021ec1");
    const viaProof = await rootFromProof(b, [
      { side: "left", hash: toHex(a) },
      { side: "right", hash: toHex(c) },
    ]);
    expect(toHex(viaProof)).toBe(toHex(root));
  });

  it("rejects unsafe text and bad proof steps", async () => {
    expect(() => canonicalRow('x"y', "r", "2026-01-01", {}, [])).toThrow();
    expect(() => fromHex("abc")).toThrow();
    await expect(rootFromProof(new Uint8Array(32), [{ side: "up", hash: "00".repeat(32) }])).rejects.toThrow();
  });
});

describe("checkProof", () => {
  it("verifies a backend proof in the browser", async () => {
    const result = await checkProof(proofFixture);
    expect(result).toMatchObject({ valid: true, rootMatches: true, runRootMatches: true, matchesAttested: true });
    expect(result.leaf).toBe(proofFixture.leaf);
    expect(result.canonical).toBe(proofFixture.canonical);
  });

  it("fails when the served reading was edited", async () => {
    const result = await checkProof({ ...proofFixture, current_values: { ppm: 424.11 } });
    expect(result.rootMatches).toBe(false);
    expect(result.matchesAttested).toBe(false);
    expect(result.valid).toBe(false);
    expect(result.runRootMatches).toBe(true);
  });

  it("reports a reading that is no longer stored", async () => {
    const result = await checkProof({ ...proofFixture, current_values: null });
    expect(result.hasCurrent).toBe(false);
    expect(result.valid).toBe(false);
  });
});
