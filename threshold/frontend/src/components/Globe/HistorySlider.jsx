import React, { useEffect, useId, useRef, useState } from "react";

import { formatDate, isNum } from "../../utils/format";
import { addDays, daysBetween } from "../../utils/mapLayers";

export const HISTORY_DEBOUNCE_MS = 250;

/**
 * Score history on the globe (region_history, stored by the backtest ingest).
 * Off by default; when on, the region rings show each region's stored score
 * on the chosen day. It is a native range input: arrow keys move one day,
 * Home/End jump to the first and last stored day.
 *
 * history: { start, end, days, source }  (from /map/layers)
 * day:     the loaded /map/history answer, or null
 * onDay:   called with "YYYY-MM-DD" (debounced), or null when switched off
 */
export default function HistorySlider({ history, day, onDay, debounceMs = HISTORY_DEBOUNCE_MS }) {
  const span = daysBetween(history.start, history.end);
  const [on, setOn] = useState(false);
  const [index, setIndex] = useState(span);
  const timer = useRef(null);
  const id = useId();
  const date = addDays(history.start, index);

  useEffect(() => {
    clearTimeout(timer.current);
    if (!on) {
      onDay?.(null);
      return undefined;
    }
    timer.current = setTimeout(() => onDay?.(date), debounceMs);
    return () => clearTimeout(timer.current);
  }, [on, date]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = day && day.date === date ? day : null;
  const scored = shown ? shown.regions.filter((r) => isNum(r.score)).length : 0;

  return (
    <div className="mt-4 border-t border-grey-dark/60 pt-3" data-testid="history-slider">
      <div className="flex items-center gap-2">
        <input id={`${id}-on`} type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} className="accent-teal-light" />
        <label htmlFor={`${id}-on`} className="text-[12px] text-white">Show score history on the globe</label>
      </div>
      {on && (
        <div className="mt-2">
          <label htmlFor={`${id}-range`} className="block text-[11px] text-grey-mid">
            Day: <span className="font-mono text-white">{formatDate(date)}</span>
          </label>
          <input
            id={`${id}-range`}
            type="range"
            min={0}
            max={span}
            step={1}
            value={index}
            onChange={(e) => setIndex(Number(e.target.value))}
            aria-valuetext={formatDate(date)}
            className="mt-1 w-full accent-teal-light"
          />
          <div className="flex justify-between font-mono text-[10px] text-grey-mid">
            <span>{formatDate(history.start)}</span>
            <span>{formatDate(history.end)}</span>
          </div>
          <p role="status" aria-live="polite" className="mt-1 text-[11px] text-grey-mid">
            {shown?.error
              ? "No data: the history for this day could not be loaded."
              : shown
              ? scored > 0
                ? `${formatDate(date)}: ${scored} of ${shown.regions.length} regions have a stored score.`
                : `${formatDate(date)}: No data for this day.`
              : "Loading…"}
          </p>
          <p className="mt-1 text-[10px] text-grey-mid">{history.source}</p>
        </div>
      )}
    </div>
  );
}
