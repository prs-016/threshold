import React from "react";
import { ExternalLink } from "lucide-react";

import { formatDate, safeHttpUrl } from "../../utils/format";

function groupItems(items) {
  return {
    intelligence: items.filter((item) => item.signal_type === "intelligence"),
    gdelt: items.filter((item) => item.signal_type !== "intelligence"),
  };
}

function NewsColumn({ title, eyebrow, items, empty }) {
  return (
    <div className="rounded-[24px] border border-grey-dark/70 bg-black/20 p-5">
      <div className="text-xs uppercase tracking-[0.25em] text-grey-mid">{eyebrow}</div>
      <h4 className="mt-2 text-xl font-semibold text-white">{title}</h4>
      <div className="mt-4 space-y-3">
        {items.length === 0 && <p className="text-sm text-grey-mid">{empty}</p>}
        {items.map((item, index) => {
          const href = safeHttpUrl(item.url);
          return (
            <article key={item.id ?? item.url ?? index} className="rounded-[18px] border border-grey-dark/60 bg-white/[0.03] p-4" data-testid="news-item">
              <div className="flex items-start justify-between gap-3">
                {href ? (
                  <a href={href} target="_blank" rel="noopener noreferrer" className="text-sm font-medium text-white hover:text-teal-light">
                    {item.title || "Untitled article"}
                    <ExternalLink className="ml-1 inline h-3 w-3" aria-hidden="true" />
                  </a>
                ) : (
                  <div className="text-sm font-medium text-white">{item.title || "Untitled article"}</div>
                )}
                <div className="shrink-0 text-xs uppercase tracking-[0.16em] text-grey-mid">{formatDate(item.date)}</div>
              </div>
              {item.body_summary && <p className="mt-2 text-sm text-grey-mid">{item.body_summary}</p>}
              {item.source_org && <div className="mt-3 text-xs uppercase tracking-[0.2em] text-teal-light">{item.source_org}</div>}
            </article>
          );
        })}
      </div>
    </div>
  );
}

export default function NewsFeed({ items = [] }) {
  const grouped = groupItems(items);

  return (
    <section className="rounded-[28px] border border-grey-dark/80 bg-white/[0.03] p-6">
      <div>
        <div className="text-xs uppercase tracking-[0.28em] text-grey-mid">News intelligence</div>
        <h3 className="mt-2 text-2xl font-semibold text-white">Live Operations vs Media Attention</h3>
        <p className="mt-1 text-sm text-grey-mid">
          Headlines come from the GDELT news index, linked to the original article. Situation reports appear when an AI
          search is configured on the backend.
        </p>
      </div>

      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        <NewsColumn
          title="Situation reports"
          eyebrow="AI live intelligence"
          items={grouped.intelligence}
          empty="No situation reports for this region."
        />
        <NewsColumn title="Attention signal" eyebrow="GDELT" items={grouped.gdelt} empty="No GDELT headlines in the last 30 days." />
      </div>
    </section>
  );
}
