import React, { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, Newspaper } from "lucide-react";

import { api } from "../../utils/api";
import { formatDate, safeHttpUrl } from "../../utils/format";

const NOTES = {
  no_gemini_key: "no Gemini key set",
  gemini_failed: "the Gemini call failed",
  gemini_output_rejected: "Gemini's draft failed the fact check",
};

/** How the brief was written, in words. */
export function methodLabel(brief) {
  if (!brief) return "";
  if (brief.method === "gemini") return "Written by Gemini from the cited facts only";
  const key = String(brief.note ?? "").split(";")[0].trim();
  return NOTES[key] ? `Written from a fixed template (${NOTES[key]})` : "Written from a fixed template";
}

/**
 * Number the facts in the order the sentences first cite them.
 * Returns { sources: [{ n, fact }], numberOf: { factId: n } }. Unknown ids are skipped.
 */
export function citationIndex(brief) {
  const facts = new Map((brief?.facts ?? []).map((f) => [f.id, f]));
  const numberOf = {};
  const sources = [];
  for (const s of brief?.sentences ?? []) {
    for (const id of s.cites ?? []) {
      if (numberOf[id] || !facts.has(id)) continue;
      numberOf[id] = sources.length + 1;
      sources.push({ n: numberOf[id], fact: facts.get(id) });
    }
  }
  return { sources, numberOf };
}

export function weekRange(brief) {
  if (!brief?.week_start || !brief?.week_end) return "";
  return `${formatDate(brief.week_start)} to ${formatDate(brief.week_end)}`;
}

/** The brief's sentences with numbered citations. */
export function BriefText({ brief, numberOf }) {
  return (
    <p className="text-sm leading-relaxed text-grey-light" data-testid="weekly-brief-text">
      {(brief.sentences ?? []).map((s, i) => {
        const nums = (s.cites ?? []).map((id) => numberOf[id]).filter(Boolean);
        return (
          <span key={i}>
            {s.text}
            {nums.length > 0 && (
              <sup className="ml-0.5 font-mono text-[10px] text-teal-light">[{nums.join(",")}]</sup>
            )}{" "}
          </span>
        );
      })}
    </p>
  );
}

/** Numbered source list: each cited fact, with a link for GDELT headlines. */
export function BriefSources({ sources }) {
  if (!sources.length) return null;
  return (
    <ol className="mt-3 space-y-1 text-xs text-grey-mid" data-testid="weekly-brief-sources">
      {sources.map(({ n, fact }) => {
        const href = safeHttpUrl(fact.url);
        return (
          <li key={fact.id} className="flex gap-2">
            <span className="font-mono text-teal-light">[{n}]</span>
            <span>
              <span className="text-grey-light">{fact.label}:</span>{" "}
              {href ? (
                <a
                  href={href}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-teal-light hover:text-white"
                >
                  {fact.display}
                  <ExternalLink className="h-3 w-3" aria-hidden="true" />
                </a>
              ) : (
                fact.display
              )}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** One brief: text with citations, method, sources and what was not measured. */
export function BriefBody({ brief }) {
  const { sources, numberOf } = citationIndex(brief);
  return (
    <>
      <BriefText brief={brief} numberOf={numberOf} />
      <p className="mt-2 text-[11px] text-grey-mid" data-testid="weekly-brief-method">
        {methodLabel(brief)}. Every figure comes from data THRESHOLD stored that week.
      </p>
      {brief.not_measured?.length > 0 && (
        <p className="mt-1 text-[11px] text-grey-mid">Not measured that week: {brief.not_measured.join(", ")}.</p>
      )}
      <BriefSources sources={sources} />
    </>
  );
}

function PastBriefs({ regionId, currentWeek }) {
  const [state, setState] = useState({ open: false, loading: false, items: null, error: false });

  async function toggle() {
    if (state.open) return setState((s) => ({ ...s, open: false }));
    if (state.items) return setState((s) => ({ ...s, open: true }));
    setState({ open: true, loading: true, items: null, error: false });
    try {
      const items = await api.getRegionBriefs(regionId, 12);
      setState({ open: true, loading: false, items: items.filter((b) => b.iso_week !== currentWeek), error: false });
    } catch {
      setState({ open: true, loading: false, items: null, error: true });
    }
  }

  return (
    <div className="mt-4">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={state.open}
        className="text-xs text-teal-light underline decoration-dotted hover:text-white"
      >
        {state.open ? "Hide past weeks" : "Past weeks"}
      </button>
      {state.open && (
        <div className="mt-3 space-y-3" data-testid="past-briefs">
          {state.loading && <p className="text-xs text-grey-mid">Loading past briefs…</p>}
          {state.error && <p className="text-xs text-red-300">Past briefs could not be loaded.</p>}
          {state.items && state.items.length === 0 && <p className="text-xs text-grey-mid">No earlier briefs stored.</p>}
          {(state.items ?? []).map((b) => (
            <details key={b.iso_week} className="rounded-[16px] border border-grey-dark/50 bg-black/20 p-3">
              <summary className="cursor-pointer text-xs text-grey-light">
                {b.iso_week} · {weekRange(b)}
              </summary>
              <div className="mt-2">
                <BriefBody brief={b} />
              </div>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}

/** "This week" card on the region page. */
export default function WeeklyBrief({ regionId, brief, loading = false }) {
  return (
    <section
      className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6"
      aria-labelledby="weekly-brief-heading"
      data-testid="weekly-brief"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h3 id="weekly-brief-heading" className="flex items-center gap-2 text-lg font-semibold text-white">
          <Newspaper className="h-5 w-5 text-teal-light" aria-hidden="true" />
          Weekly brief
          {brief && <span className="font-mono text-sm text-grey-mid">{brief.iso_week}</span>}
        </h3>
        <Link to="/brief" className="text-xs text-teal-light hover:text-white">
          All regions this week
        </Link>
      </div>
      {brief && <p className="mt-1 text-xs text-grey-mid">{weekRange(brief)}</p>}
      <div className="mt-4">
        {loading && !brief && <p className="text-sm text-grey-mid">Loading the weekly brief…</p>}
        {!loading && !brief && (
          <p className="text-sm text-grey-mid" data-testid="weekly-brief-empty">
            No weekly brief yet. Briefs are written once a week from the data stored for the region.
          </p>
        )}
        {brief && <BriefBody brief={brief} />}
      </div>
      {brief && regionId && <PastBriefs regionId={regionId} currentWeek={brief.iso_week} />}
    </section>
  );
}
