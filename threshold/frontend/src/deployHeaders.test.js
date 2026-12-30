// Framing headers: only /embed/* may be framed by other sites.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

// vitest runs from threshold/frontend (where vite.config.js lives).
const root = (p) => resolve(process.cwd(), p);

describe("deploy framing headers", () => {
  it("vercel.json: frame-ancestors * on /embed only, 'self' + SAMEORIGIN elsewhere, no overlap", () => {
    const config = JSON.parse(readFileSync(root("vercel.json"), "utf8"));
    const rules = config.headers;
    const embed = rules.find((r) => r.source === "/embed/(.*)");
    const rest = rules.find((r) => r.source === "/((?!embed/).*)");
    expect(embed.headers).toEqual([{ key: "Content-Security-Policy", value: "frame-ancestors *" }]);
    expect(rest.headers).toEqual(
      expect.arrayContaining([
        { key: "Content-Security-Policy", value: "frame-ancestors 'self'" },
        { key: "X-Frame-Options", value: "SAMEORIGIN" },
      ])
    );
    // The two Vercel patterns must not both match a path (JS regex equivalent of path-to-regexp here).
    const restRe = /^\/((?!embed\/).*)$/;
    const embedRe = /^\/embed\/(.*)$/;
    for (const path of ["/embed/great_barrier_reef", "/embed/x?theme=dark"]) {
      expect(embedRe.test(path)).toBe(true);
      expect(restRe.test(path)).toBe(false);
    }
    for (const path of ["/", "/region/gbr", "/compare", "/embedded", "/assets/index.js"]) {
      expect(restRe.test(path)).toBe(true);
      expect(embedRe.test(path)).toBe(false);
    }
    expect(config.rewrites).toEqual([{ source: "/(.*)", destination: "/index.html" }]);
  });

  it("public/_headers: SAMEORIGIN everywhere, CSP * only for /embed/*", () => {
    const text = readFileSync(root("public/_headers"), "utf8");
    const blocks = {};
    let current = null;
    for (const line of text.split("\n")) {
      if (!line.trim() || line.startsWith("#")) continue;
      if (!line.startsWith(" ")) {
        current = line.trim();
        blocks[current] = [];
      } else blocks[current].push(line.trim());
    }
    expect(blocks["/*"]).toEqual(["X-Frame-Options: SAMEORIGIN"]);
    expect(blocks["/embed/*"]).toEqual(["Content-Security-Policy: frame-ancestors *"]);
    for (const path of ["/", "/region/*", "/compare", "/fund"]) {
      expect(blocks[path]).toEqual(["Content-Security-Policy: frame-ancestors 'self'"]);
    }
    const starCsp = Object.entries(blocks).filter(([, lines]) => lines.includes("Content-Security-Policy: frame-ancestors *"));
    expect(starCsp.map(([p]) => p)).toEqual(["/embed/*"]);
  });

  it("nginx template: /embed/ frameable, everything else SAMEORIGIN", () => {
    const text = readFileSync(root("nginx.conf.template"), "utf8");
    const embed = text.slice(text.indexOf("location /embed/"), text.indexOf("}", text.indexOf("location /embed/")));
    expect(embed).toContain(`add_header Content-Security-Policy "frame-ancestors *" always;`);
    expect(embed).not.toContain("X-Frame-Options");
    const rootLoc = text.slice(text.indexOf("location / {"), text.indexOf("}", text.indexOf("location / {")));
    expect(rootLoc).toContain(`add_header Content-Security-Policy "frame-ancestors 'self'" always;`);
    expect(rootLoc).toContain(`add_header X-Frame-Options "SAMEORIGIN" always;`);
  });
});
