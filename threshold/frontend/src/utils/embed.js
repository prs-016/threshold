export const EMBED_WIDTH = 360;
export const EMBED_HEIGHT = 230;
export const EMBED_THEMES = ["light", "dark"];

export function normalizeTheme(value) {
  return String(value ?? "").toLowerCase() === "dark" ? "dark" : "light";
}

function escapeAttr(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function siteOrigin(origin) {
  if (origin) return String(origin).replace(/\/+$/, "");
  return typeof window !== "undefined" ? window.location.origin : "";
}

export function embedUrl(regionId, { origin, theme = "light" } = {}) {
  const t = normalizeTheme(theme);
  return `${siteOrigin(origin)}/embed/${encodeURIComponent(regionId)}${t === "dark" ? "?theme=dark" : ""}`;
}

export function regionPageUrl(regionId, { origin } = {}) {
  return `${siteOrigin(origin)}/region/${encodeURIComponent(regionId)}`;
}

/** The copyable <iframe> snippet for NGO sites. All attribute values are escaped. */
export function buildEmbedSnippet({ regionId, regionName, origin, theme = "light", width = EMBED_WIDTH, height = EMBED_HEIGHT }) {
  const title = `THRESHOLD: ${regionName || regionId} ecosystem stress`;
  return (
    `<iframe src="${escapeAttr(embedUrl(regionId, { origin, theme }))}" ` +
    `width="${Number(width) || EMBED_WIDTH}" height="${Number(height) || EMBED_HEIGHT}" ` +
    `title="${escapeAttr(title)}" loading="lazy" style="border:0;max-width:100%;"></iframe>`
  );
}
