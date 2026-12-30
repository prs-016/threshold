// Tiny Vite plugin for the hand-written service worker (no vite-plugin-pwa).
//
// On `vite build` it:
//   1. bundles src/sw/sw.js into dist/sw.js as one self-contained script,
//   2. writes dist/sw-manifest.json: { version, apiOrigin, precache: [...] }
//      listing index.html, the emitted chunks/CSS and the public icons,
//   3. stamps the version into sw.js, so each new build is a byte-different
//      worker and the browser offers the update,
//   4. adds <link rel="preconnect"> for the API origin when VITE_API_URL is
//      another origin.
// Only Node built-ins are used.

import { createHash } from "node:crypto";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative, resolve, sep } from "node:path";

export const VERSION_PLACEHOLDER = "__THRESHOLD_SW_VERSION__";
export const API_URL_PLACEHOLDER = "__THRESHOLD_API_URL__";
// Larger files (the 1.8 MB globe.gl chunk) are cached on first use instead.
export const DEFAULT_MAX_PRECACHE_BYTES = 600 * 1024;

/** Origin of an absolute http(s) URL, else null. */
export function apiOriginFrom(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  try {
    const u = new URL(value.trim());
    return u.protocol === "http:" || u.protocol === "https:" ? u.origin : null;
  } catch {
    return null;
  }
}

/** Insert a preconnect hint for the API origin right after <head>. No-op for same-origin/empty. */
export function injectPreconnect(html, apiOrigin) {
  if (!apiOrigin || html.includes(`rel="preconnect" href="${apiOrigin}"`)) return html;
  // fetch() is a CORS request without credentials, so the hint needs crossorigin.
  const tag = `<link rel="preconnect" href="${apiOrigin}" crossorigin />`;
  return html.replace(/<head>/i, (m) => `${m}\n    ${tag}`);
}

function sizeOf(item) {
  if (item.type === "chunk") return Buffer.byteLength(item.code);
  return typeof item.source === "string" ? Buffer.byteLength(item.source) : item.source.byteLength;
}

/** Public files worth precaching: everything except host config files (_headers, _redirects) and dotfiles. */
export function listPublicFiles(publicDir) {
  if (!publicDir || !existsSync(publicDir)) return [];
  const out = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir)) {
      if (name.startsWith("_") || name.startsWith(".")) continue;
      const full = join(dir, name);
      const st = statSync(full);
      if (st.isDirectory()) walk(full);
      else out.push({ path: relative(publicDir, full).split(sep).join("/"), size: st.size, full });
    }
  };
  walk(publicDir);
  return out.sort((a, b) => a.path.localeCompare(b.path));
}

/**
 * Precache list from the Rollup bundle and public files.
 * @param {Record<string, {type: string, code?: string, source?: string|Uint8Array}>} bundle
 * @param {{path: string, size: number}[]} publicFiles
 */
export function computePrecache(bundle, publicFiles = [], { base = "/", maxBytes = DEFAULT_MAX_PRECACHE_BYTES } = {}) {
  const skip = (name) => name === "sw.js" || name === "sw-manifest.json" || name.endsWith(".map");
  const files = Object.entries(bundle)
    .filter(([name, item]) => !skip(name) && (name === "index.html" || sizeOf(item) <= maxBytes))
    .map(([name]) => name);
  for (const f of publicFiles) {
    if (!skip(f.path) && f.size <= maxBytes) files.push(f.path);
  }
  return [...new Set(files)].map((f) => `${base}${f}`).sort((a, b) => (a === `${base}index.html` ? -1 : b === `${base}index.html` ? 1 : a.localeCompare(b)));
}

/** Content hash over every output file (except sw.js itself), 12 hex chars. */
export function buildVersion(bundle, publicFiles = []) {
  const h = createHash("sha256");
  for (const name of Object.keys(bundle).sort()) {
    if (name === "sw.js" || name === "sw-manifest.json") continue;
    const item = bundle[name];
    h.update(name);
    h.update(item.type === "chunk" ? item.code : item.source);
  }
  for (const f of publicFiles) {
    h.update(f.path);
    if (f.full) h.update(readFileSync(f.full));
  }
  return h.digest("hex").slice(0, 12);
}

export default function thresholdPwa({ swEntry = "src/sw/sw.js", maxPrecacheBytes = DEFAULT_MAX_PRECACHE_BYTES } = {}) {
  let config;
  let apiUrl = "";
  let swId = null;

  return {
    name: "threshold-pwa",
    apply: "build",
    enforce: "post",

    configResolved(resolved) {
      config = resolved;
      apiUrl = String(resolved.env?.VITE_API_URL ?? "").trim();
      swId = resolve(resolved.root, swEntry);
    },

    buildStart() {
      if (config.build.ssr || config.build.lib) return;
      this.emitFile({ type: "chunk", id: swId, fileName: "sw.js" });
    },

    transform(code, id) {
      if (id !== swId || !code.includes(API_URL_PLACEHOLDER)) return null;
      // Known before bundling, so it is replaced in source (safe from minifier constant folding).
      return { code: code.split(API_URL_PLACEHOLDER).join(apiUrl.replace(/["\\]/g, "")), map: null };
    },

    transformIndexHtml(html) {
      return injectPreconnect(html, apiOriginFrom(apiUrl));
    },

    generateBundle(_options, bundle) {
      const sw = bundle["sw.js"];
      if (!sw || sw.type !== "chunk") {
        this.error("threshold-pwa: sw.js was not emitted");
        return;
      }
      if (sw.imports.length || sw.dynamicImports.length) {
        // A classic service worker cannot import chunks: keep src/sw/* out of the app's imports.
        this.error(`threshold-pwa: sw.js must be self-contained but imports ${[...sw.imports, ...sw.dynamicImports].join(", ")}`);
        return;
      }
      if (!bundle["index.html"]) this.warn("threshold-pwa: index.html is not in the bundle yet; precaching it by name");

      const publicFiles = config.publicDir ? listPublicFiles(config.publicDir) : [];
      const precache = computePrecache(bundle, publicFiles, { base: config.base, maxBytes: maxPrecacheBytes });
      if (!precache.includes(`${config.base}index.html`)) precache.unshift(`${config.base}index.html`);
      const version = buildVersion(bundle, publicFiles);

      if (!sw.code.includes(VERSION_PLACEHOLDER)) {
        this.error("threshold-pwa: version placeholder missing from the built sw.js");
        return;
      }
      sw.code = sw.code.split(VERSION_PLACEHOLDER).join(version);

      this.emitFile({
        type: "asset",
        fileName: "sw-manifest.json",
        source: `${JSON.stringify({ version, apiOrigin: apiOriginFrom(apiUrl), precache }, null, 2)}\n`,
      });
    },
  };
}
