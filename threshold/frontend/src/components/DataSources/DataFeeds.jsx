import React from "react";
import { Archive, FileJson, Rss } from "lucide-react";

import { exportAllUrl, feedUrls } from "../../utils/openData";

const ROW = "flex flex-wrap items-start justify-between gap-3 border-t border-grey-dark/60 px-5 py-4 first:border-t-0";
const LINK =
  "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border border-teal-light/40 px-3 py-1 text-xs text-teal-light hover:bg-teal/10";

/** "Data & feeds" on the Sources page: status-change feeds and the full open-data export. */
export default function DataFeeds() {
  const feeds = feedUrls();
  return (
    <section className="rounded-[24px] border border-grey-dark/80 bg-white/[0.03]" data-testid="data-feeds" aria-labelledby="data-feeds-title">
      <div className="border-b border-grey-dark/60 px-5 py-4">
        <h2 id="data-feeds-title" className="text-lg font-semibold text-white">
          Data &amp; feeds
        </h2>
        <p className="mt-1 max-w-3xl text-xs text-grey-mid">
          Free to reuse for NGOs, newsrooms and researchers, and readable from any site. Everything comes from the stored
          measurements: nothing is filled in, and an empty cell or null means the value was not measured. Check each
          provider&apos;s terms before you republish.
        </p>
      </div>
      <div className={ROW}>
        <div className="max-w-2xl text-sm text-grey-light">
          <div className="font-medium text-white">Region status feed</div>
          <p className="mt-1 text-xs text-grey-mid">
            One item per region per day when its measured daily score changes alert level or moves by 0.5 or more. Empty
            until enough data has been measured. Add <code>?region=&lt;id&gt;</code> for one region.
          </p>
        </div>
        <div className="flex gap-2">
          <a href={feeds.rss} className={LINK}>
            <Rss className="h-3.5 w-3.5" aria-hidden="true" />
            RSS
          </a>
          <a href={feeds.json} className={LINK}>
            <FileJson className="h-3.5 w-3.5" aria-hidden="true" />
            JSON Feed
          </a>
        </div>
      </div>
      <div className={ROW}>
        <div className="max-w-2xl text-sm text-grey-light">
          <div className="font-medium text-white">Every region, every measurement</div>
          <p className="mt-1 text-xs text-grey-mid">
            A zip with one CSV per region and a manifest.json naming each column, unit, source and licence note. For one
            region, use &quot;Download data&quot; on its brief (CSV or JSON, with <code>?from=</code> and{" "}
            <code>?to=</code> date filters).
          </p>
        </div>
        <a href={exportAllUrl()} download className={LINK}>
          <Archive className="h-3.5 w-3.5" aria-hidden="true" />
          Download all (zip)
        </a>
      </div>
    </section>
  );
}
