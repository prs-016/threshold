import React from "react";
import { BadgeCheck, ExternalLink } from "lucide-react";

import { formatMoney, safeHttpUrl } from "../../utils/format";

/**
 * One charity from /charities (CharitySummary). Verified rows carry IRS data
 * from ProPublica: verified_name, city/state, ruling year, latest revenue and
 * a verification_url. Unverified leads (only with include_leads) say so.
 */
export default function CharityCard({ charity, compact = false }) {
  const verifyHref = safeHttpUrl(charity.verification_url);
  const location = [charity.city, charity.state].filter(Boolean).join(", ");
  const showLegalName = charity.verified_name && charity.verified_name.toLowerCase() !== String(charity.name ?? "").toLowerCase();
  const revenue =
    charity.latest_revenue != null && Number.isFinite(Number(charity.latest_revenue))
      ? `${formatMoney(charity.latest_revenue)}${charity.latest_revenue_year ? ` (${charity.latest_revenue_year})` : ""}`
      : null;

  return (
    <div className={`rounded-[20px] border ${charity.verified ? "border-teal/30 bg-teal/5" : "border-grey-dark/70 bg-black/20"} p-4`} data-testid="charity-card">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className={`${compact ? "text-sm font-semibold" : "text-lg font-medium"} text-white`}>
            {charity.verified_name || charity.name}
          </div>
          {showLegalName && <div className="text-xs text-grey-mid">Also known as {charity.name}</div>}
          <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-grey-mid">
            {charity.ein && <span className="font-mono">EIN {charity.ein}</span>}
            {location && <span>{location}</span>}
            {charity.ruling_year && <span>Tax-exempt since {charity.ruling_year}</span>}
          </div>
          {revenue && <div className="mt-1 text-xs text-grey-light">Latest revenue: {revenue}</div>}
        </div>
        {charity.overall_score != null && Number.isFinite(Number(charity.overall_score)) && (
          <div className="shrink-0 rounded-full border border-teal-light/30 bg-teal/10 px-3 py-1 text-sm text-teal-light" title={charity.score_source || "Rating"}>
            {charity.overall_score}
          </div>
        )}
      </div>
      {charity.verified ? (
        verifyHref ? (
          <a
            href={verifyHref}
            target="_blank"
            rel="noopener noreferrer"
            className="mt-2 inline-flex items-center gap-1 text-xs text-teal-light hover:text-white"
          >
            <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" />
            Verified via ProPublica
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </a>
        ) : (
          <div className="mt-2 inline-flex items-center gap-1 text-xs text-teal-light">
            <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" /> EIN verified
          </div>
        )
      ) : (
        <div className="mt-2 text-xs text-yellow">Unverified lead: no EIN check yet</div>
      )}
    </div>
  );
}
