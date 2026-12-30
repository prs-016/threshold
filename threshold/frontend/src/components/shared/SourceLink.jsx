import React from "react";
import { ExternalLink } from "lucide-react";

import { safeHttpUrl, urlHost } from "../../utils/format";

/** "Source: noaa.gov ↗" for an http(s) URL; renders nothing for anything else. */
export default function SourceLink({ url, label = "Source", className = "" }) {
  const href = safeHttpUrl(url);
  if (!href) return null;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className={`inline-flex items-center gap-1 text-xs text-teal-light hover:text-white ${className}`}
      data-testid="source-link"
      title={href}
    >
      {label}: {urlHost(href)}
      <ExternalLink className="h-3 w-3" aria-hidden="true" />
    </a>
  );
}
