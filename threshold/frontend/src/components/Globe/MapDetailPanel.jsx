import { ExternalLink, X } from "lucide-react";
import React, { useEffect, useId, useRef } from "react";
import { Link } from "react-router-dom";

import { featureDetails, featureLinks, featureTitle } from "../../utils/mapLayers";

/**
 * Details of one map item (opened by a globe click or from the layer lists).
 * Focus moves to its heading when it opens; Escape or the close button closes
 * it and hands focus back to whatever had it before.
 */
export default function MapDetailPanel({ feature, onClose }) {
  const headingId = useId();
  const headingRef = useRef(null);
  const returnTo = useRef(null);

  useEffect(() => {
    if (!feature) return undefined;
    if (!returnTo.current) returnTo.current = document.activeElement;
    headingRef.current?.focus();
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [feature, onClose]);

  useEffect(() => () => {
    const el = returnTo.current;
    returnTo.current = null;
    if (el && typeof el.focus === "function" && document.contains(el)) el.focus();
  }, [feature]);

  if (!feature) return null;
  const rows = featureDetails(feature);
  const links = featureLinks(feature);
  return (
    <section
      aria-labelledby={headingId}
      data-testid="map-detail-panel"
      className="pointer-events-auto rounded-xl border border-teal-light/40 bg-navy/95 p-4 text-sm shadow-lg"
    >
      <div className="flex items-start gap-2">
        <h2 id={headingId} ref={headingRef} tabIndex={-1} className="flex-1 font-semibold text-white outline-none">
          {featureTitle(feature)}
        </h2>
        <button type="button" aria-label="Close details" onClick={onClose} className="rounded p-1 text-grey-mid hover:bg-white/10 hover:text-white">
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      </div>
      <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12px]">
        {rows.map(([label, value], i) => (
          <React.Fragment key={`${label}-${i}`}>
            <dt className="text-grey-mid">{label}</dt>
            <dd className="break-words text-white">{value}</dd>
          </React.Fragment>
        ))}
      </dl>
      {links.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-2 text-[12px]">
          {links.map((l) => (
            <li key={l.label}>
              {l.to ? (
                <Link to={l.to} className="text-teal-light underline-offset-2 hover:underline">{l.label}</Link>
              ) : (
                <a href={l.href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-teal-light underline-offset-2 hover:underline">
                  {l.label}
                  <ExternalLink className="h-3 w-3" aria-hidden="true" />
                  <span className="sr-only">(opens in a new tab)</span>
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
