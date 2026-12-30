import { describe, expect, it } from "vitest";

import {
  formatTimeLeft,
  livePools,
  matchAmount,
  matchMoney,
  matchSentence,
  phaseLabel,
  poolProgress,
  poolTimeText,
  poolsForRound,
  poolsQuery,
  quoteMatch,
  scopeLabel,
  secondsUntil,
} from "./matching";

const pool = (over = {}) => ({
  id: "pool_a",
  sponsor_name: "Reef Sponsor",
  scope: "round",
  round_id: "round_gbr_1",
  region_id: "great_barrier_reef",
  ratio: 1,
  ratio_label: "1:1",
  cap_usd: 100,
  matched_usd: 25,
  remaining_usd: 75,
  phase: "active",
  starts_at: "2026-12-01T00:00:00+00:00",
  ends_at: "2027-01-06T00:00:00+00:00",
  ...over,
});

describe("matching helpers", () => {
  it("formats exact money", () => {
    expect(matchMoney(10)).toBe("$10");
    expect(matchMoney(10.5)).toBe("$10.50");
    expect(matchMoney(1250)).toBe("$1,250");
    expect(matchMoney(null)).toBe("No data");
    expect(matchMoney("x")).toBe("No data");
  });

  it("matches like the backend: ratio, then cut to the cap (rounded down)", () => {
    expect(matchAmount(10, 1, 100)).toBe(10);
    expect(matchAmount(10, 2, 100)).toBe(20);
    expect(matchAmount(10, 2, 15)).toBe(15);
    expect(matchAmount(10, 1, 7.999)).toBe(7.99);
    expect(matchAmount(10, 1, 0)).toBe(0);
    expect(matchAmount(0, 1, 10)).toBe(0);
    expect(matchAmount(null, 1, 10)).toBe(0);
  });

  it("picks the pools that apply to a round", () => {
    const pools = [
      pool(),
      pool({ id: "pool_other_round", round_id: "round_x" }),
      pool({ id: "pool_region", scope: "region", round_id: null }),
      pool({ id: "pool_other_region", scope: "region", round_id: null, region_id: "baltic_sea" }),
    ];
    const ids = poolsForRound(pools, { id: "round_gbr_1", region_id: "great_barrier_reef" }).map((p) => p.id);
    expect(ids).toEqual(["pool_a", "pool_region"]);
    expect(poolsForRound(pools, null)).toEqual([]);
    expect(poolsForRound(null, { id: "round_gbr_1" })).toEqual([]);
  });

  it("keeps only live pools", () => {
    const pools = ["active", "upcoming", "cap_reached", "ended", "closed", "settled"].map((phase) => pool({ id: phase, phase }));
    expect(livePools(pools).map((p) => p.id)).toEqual(["active", "upcoming", "cap_reached"]);
  });

  it("quotes and words the match", () => {
    expect(matchSentence([pool()], "10")).toBe("Your $10 becomes $20 with Reef Sponsor's match.");
    const two = [pool(), pool({ id: "b", sponsor_name: "Blue Fund", ratio: 2, remaining_usd: 5 })];
    expect(quoteMatch(two, 10)).toMatchObject({ matched: 15, total: 25 });
    expect(matchSentence(two, 10)).toBe("Your $10 becomes $25 with Reef Sponsor's and Blue Fund's matches.");
    expect(matchSentence([pool({ phase: "upcoming" })], 10)).toBeNull();
    expect(matchSentence([pool({ remaining_usd: 0, phase: "active" })], 10)).toBeNull();
    expect(matchSentence([], 10)).toBeNull();
  });

  it("counts down", () => {
    const now = Date.parse("2027-01-01T00:00:00Z");
    expect(secondsUntil("2027-01-01T01:00:00Z", now)).toBe(3600);
    expect(secondsUntil("2026-12-01T00:00:00Z", now)).toBe(0);
    expect(secondsUntil("bad", now)).toBeNull();
    expect(formatTimeLeft(5 * 86400 + 3 * 3600)).toBe("5 days 3 h left");
    expect(formatTimeLeft(86400)).toBe("1 day left");
    expect(formatTimeLeft(2 * 3600 + 5 * 60)).toBe("2 h 5 min left");
    expect(formatTimeLeft(9 * 60)).toBe("9 min left");
    expect(formatTimeLeft(20)).toBe("Under a minute left");
    expect(formatTimeLeft(0)).toBe("Ended");
    expect(formatTimeLeft(null)).toBe("No data");
    expect(poolTimeText(pool(), now)).toBe("5 days left");
    expect(poolTimeText(pool({ phase: "upcoming", starts_at: "2027-01-01T03:00:00Z" }), now)).toBe("Starts in 3 h");
    expect(poolTimeText(pool({ phase: "settled" }), now)).toBeNull();
  });

  it("labels phases, scope, progress and the query", () => {
    expect(phaseLabel("active")).toBe("Matching now");
    expect(phaseLabel("weird")).toBe("No data");
    expect(poolProgress(pool())).toBe(0.25);
    expect(poolProgress(pool({ cap_usd: 0 }))).toBeNull();
    expect(scopeLabel(pool({ round_title: "Reef heat response" }))).toBe("Reef heat response");
    expect(scopeLabel(pool({ scope: "region", region_name: "Great Barrier Reef" }))).toBe("All rounds in Great Barrier Reef");
    expect(poolsQuery()).toBe("");
    expect(poolsQuery({ roundId: "r 1" })).toBe("?round_id=r+1");
    expect(poolsQuery({ regionId: "gbr" })).toBe("?region_id=gbr");
  });
});
