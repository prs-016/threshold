import { Link } from "react-router-dom";

import { formatScore, isNum } from "../../utils/format";

/** Link text for one region: its name and score, or "no data" (never a made-up value). */
export function regionLinkLabel(region) {
  const name = region?.name || region?.id || "Unnamed region";
  if (!isNum(region?.threshold_proximity_score)) return `${name}: no data yet`;
  return `${name}: threshold score ${formatScore(region.threshold_proximity_score)} of 10`;
}

/**
 * Keyboard and screen reader access to the globe's regions. Visually hidden
 * until a link inside it gets focus, then shown as a panel over the globe.
 * Highest score first; regions with no data last.
 */
export default function GlobeRegionList({ regions }) {
  const list = (regions || [])
    .filter((r) => r?.id)
    .slice()
    .sort((a, b) => {
      const sa = isNum(a.threshold_proximity_score) ? Number(a.threshold_proximity_score) : -1;
      const sb = isNum(b.threshold_proximity_score) ? Number(b.threshold_proximity_score) : -1;
      return sb - sa;
    });
  if (list.length === 0) return null;
  return (
    <nav
      aria-label="Regions on the globe"
      data-testid="globe-region-list"
      className="sr-only focus-within:not-sr-only focus-within:absolute focus-within:left-6 focus-within:top-24 focus-within:z-40 focus-within:max-h-[60vh] focus-within:w-80 focus-within:overflow-y-auto focus-within:rounded-xl focus-within:border focus-within:border-teal-light/40 focus-within:bg-navy/95 focus-within:p-4 focus-within:shadow-lg"
    >
      <h2 className="mb-2 font-mono text-[10px] uppercase tracking-[0.25em] text-teal-light">Regions on the globe</h2>
      <ul className="space-y-1">
        {list.map((r) => (
          <li key={r.id}>
            <Link to={`/region/${encodeURIComponent(r.id)}`} className="block rounded px-2 py-1 text-sm text-white hover:bg-white/10">
              {regionLinkLabel(r)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
