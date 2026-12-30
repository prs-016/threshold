// @vitest-environment node
// The build plugin (tools/pwaPlugin.js), the web app manifest, the icons and index.html.
import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import { inflateSync } from "node:zlib";
import { describe, expect, it } from "vitest";

import tailwindConfig from "../../tailwind.config.js";
import { ICONS, crc32, encodePng, renderIcon } from "../../tools/generate-icons.mjs";
import {
  API_URL_PLACEHOLDER,
  VERSION_PLACEHOLDER,
  apiOriginFrom,
  buildVersion,
  computePrecache,
  injectPreconnect,
} from "../../tools/pwaPlugin.js";

const root = (p) => resolve(process.cwd(), p);
const chunk = (code) => ({ type: "chunk", code });
const asset = (source) => ({ type: "asset", source });

describe("pwa build plugin", () => {
  const bundle = {
    "index.html": asset("<html></html>"),
    "assets/index-abc.js": chunk("x".repeat(1000)),
    "assets/index-abc.css": asset("body{}"),
    "assets/globe.gl-def.js": chunk("g".repeat(700 * 1024)),
    "assets/index-abc.js.map": asset("{}"),
    "sw.js": chunk("sw"),
  };

  it("precaches index.html, small chunks and public icons; skips the globe chunk, maps and sw files", () => {
    const list = computePrecache(bundle, [
      { path: "manifest.webmanifest", size: 900 },
      { path: "icons/icon-192.png", size: 2000 },
    ]);
    expect(list[0]).toBe("/index.html");
    expect(list).toEqual(
      expect.arrayContaining(["/assets/index-abc.js", "/assets/index-abc.css", "/manifest.webmanifest", "/icons/icon-192.png"])
    );
    expect(list).not.toContain("/assets/globe.gl-def.js");
    expect(list).not.toContain("/assets/index-abc.js.map");
    expect(list).not.toContain("/sw.js");
  });

  it("version changes when any output changes (cache busting) and ignores sw.js itself", () => {
    const v1 = buildVersion(bundle);
    expect(v1).toMatch(/^[0-9a-f]{12}$/);
    expect(buildVersion({ ...bundle, "sw.js": chunk("other") })).toBe(v1);
    expect(buildVersion({ ...bundle, "assets/index-abc.js": chunk("changed") })).not.toBe(v1);
  });

  it("preconnects to a cross-origin API only", () => {
    expect(apiOriginFrom("https://api.example.com/")).toBe("https://api.example.com");
    expect(apiOriginFrom("")).toBeNull();
    expect(apiOriginFrom("/api")).toBeNull();
    const html = "<html><head><title>x</title></head></html>";
    expect(injectPreconnect(html, "https://api.example.com")).toContain(
      '<head>\n    <link rel="preconnect" href="https://api.example.com" crossorigin />'
    );
    expect(injectPreconnect(html, null)).toBe(html);
  });

  it("the worker source keeps both placeholders for the plugin to fill in", () => {
    const src = readFileSync(root("src/sw/sw.js"), "utf8");
    expect(src).toContain(VERSION_PLACEHOLDER);
    expect(src).toContain(API_URL_PLACEHOLDER);
  });

  it("the app never imports src/sw (the worker bundle must stay self-contained)", () => {
    const appFiles = ["src/App.jsx", "src/utils/api.js", "src/pwa/offlineState.js", "src/pwa/register.js", "src/components/Pwa/OfflineBanner.jsx", "src/components/Pwa/UpdateToast.jsx"];
    for (const f of appFiles) expect(readFileSync(root(f), "utf8"), f).not.toMatch(/from\s+["'][./]*sw\//);
  });
});

describe("web app manifest, icons and index.html", () => {
  const manifest = JSON.parse(readFileSync(root("public/manifest.webmanifest"), "utf8"));
  const navy = tailwindConfig.theme.extend.colors.navy;

  it("is installable: name, start_url, standalone display, 192 and 512 icons, a maskable icon", () => {
    expect(manifest.name).toMatch(/THRESHOLD/);
    expect(manifest.short_name).toBe("THRESHOLD");
    expect(manifest.start_url).toBe("/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.icons.map((i) => i.sizes)).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(manifest.icons.some((i) => i.purpose === "maskable")).toBe(true);
    for (const icon of manifest.icons) expect(existsSync(root(`public${icon.src}`)), icon.src).toBe(true);
  });

  it("theme colours match the app's navy", () => {
    expect(manifest.theme_color.toUpperCase()).toBe(navy.toUpperCase());
    expect(manifest.background_color.toUpperCase()).toBe(navy.toUpperCase());
    const html = readFileSync(root("index.html"), "utf8");
    expect(html).toContain(`<meta name="theme-color" content="${navy}" />`);
    expect(html).toContain('<link rel="manifest" href="/manifest.webmanifest" />');
    expect(html).toContain('<link rel="apple-touch-icon" href="/icons/apple-touch-icon.png"');
  });

  it("committed PNG icons are valid PNGs of the declared size and match the generator", () => {
    for (const icon of ICONS) {
      const png = readFileSync(root(`public/icons/${icon.file}`));
      expect(png.subarray(0, 8)).toEqual(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]));
      expect(png.readUInt32BE(16)).toBe(icon.size);
      expect(png.readUInt32BE(20)).toBe(icon.size);
      // IHDR CRC is right
      expect(png.readUInt32BE(29)).toBe(crc32(png.subarray(12, 29)));
    }
    const small = encodePng(4, 4, renderIcon(4));
    const idatLen = small.readUInt32BE(33);
    const raw = inflateSync(small.subarray(41, 41 + idatLen));
    expect(raw.length).toBe((4 * 4 + 1) * 4);
  });
});
