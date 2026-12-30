// Shape of GET /api/v1/briefs/regions/{id}/latest (backend/models/brief.py). Test data only.
export const gbrBrief = {
  region_id: "great_barrier_reef",
  region_name: "Great Barrier Reef",
  iso_week: "2026-W52",
  week_start: "2026-12-21",
  week_end: "2026-12-27",
  text: "Score was 6.42. Headline about the reef.",
  method: "template",
  model: null,
  note: "no_gemini_key",
  created_at: "2026-12-28T07:00:00+00:00",
  sentences: [
    { text: "The daily threshold score was 6.42 of 10 (high) on 2026-12-27.", cites: ["score", "week"] },
    { text: "Degree Heating Weeks stood at 4.1 °C-weeks.", cites: ["dhw"] },
    { text: 'The newest headline is "Reef heat stress grows".', cites: ["news1", "ghost"] },
  ],
  facts: [
    { id: "week", label: "Week", display: "2026-W52 (2026-12-21 to 2026-12-27)" },
    { id: "score", label: "Daily threshold score", display: "6.42 of 10 (high) on 2026-12-27", value: 6.42 },
    { id: "dhw", label: "Degree Heating Weeks", display: "4.1 °C-weeks on 2026-12-27", value: 4.1 },
    { id: "news1", label: "GDELT headline", display: '"Reef heat stress grows" (example.org, 2026-12-26)', url: "https://example.org/a" },
    { id: "news2", label: "GDELT headline", display: '"Bad link" (example.org, 2026-12-25)', url: "javascript:alert(1)" },
  ],
  not_measured: ["chlorophyll"],
};

export const olderBrief = { ...gbrBrief, iso_week: "2026-W51", week_start: "2026-12-14", week_end: "2026-12-20" };
