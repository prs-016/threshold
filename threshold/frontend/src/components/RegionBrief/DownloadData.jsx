import React from "react";
import { Download } from "lucide-react";

import { regionExportUrl, regionMetaUrl } from "../../utils/openData";

const LINK =
  "inline-flex items-center gap-1.5 rounded-full border border-teal-light/40 px-3 py-1 text-xs text-teal-light hover:bg-teal/10";

/** "Download data" links for a region brief: the stored time series as CSV or JSON, plus its column notes. */
export default function DownloadData({ regionId, regionName }) {
  if (!regionId) return null;
  const label = regionName ? `${regionName} data` : "region data";
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2" data-testid="download-data">
      <span className="text-xs uppercase tracking-[0.18em] text-grey-mid">Download data</span>
      <a href={regionExportUrl(regionId, "csv")} download className={LINK} aria-label={`Download ${label} as CSV`}>
        <Download className="h-3.5 w-3.5" aria-hidden="true" />
        CSV
      </a>
      <a href={regionExportUrl(regionId, "json")} download className={LINK} aria-label={`Download ${label} as JSON`}>
        <Download className="h-3.5 w-3.5" aria-hidden="true" />
        JSON
      </a>
      <a
        href={regionMetaUrl(regionId)}
        target="_blank"
        rel="noopener noreferrer"
        className="text-[11px] text-grey-mid underline decoration-dotted hover:text-grey-light"
      >
        Columns, sources and licences
      </a>
      <span className="w-full text-[11px] text-grey-mid">
        Every stored measurement for this region. Empty cells mean the value was not measured.
      </span>
    </div>
  );
}
