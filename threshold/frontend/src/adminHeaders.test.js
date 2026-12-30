// /admin: framed only by the app itself and marked noindex on every host config.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const root = (p) => resolve(process.cwd(), p);

describe("/admin deploy headers", () => {
  it("public/_headers lists /admin with frame-ancestors 'self' and noindex", () => {
    const text = readFileSync(root("public/_headers"), "utf8");
    const block = text.slice(text.indexOf("\n/admin\n")).split("\n\n")[0];
    expect(block).toContain("Content-Security-Policy: frame-ancestors 'self'");
    expect(block).toContain("X-Robots-Tag: noindex");
  });

  it("vercel.json sends X-Robots-Tag: noindex on /admin", () => {
    const config = JSON.parse(readFileSync(root("vercel.json"), "utf8"));
    const rule = config.headers.find((r) => r.source === "/admin");
    expect(rule.headers).toEqual([{ key: "X-Robots-Tag", value: "noindex" }]);
  });

  it("nginx template: /admin keeps the framing headers and adds noindex", () => {
    const text = readFileSync(root("nginx.conf.template"), "utf8");
    const start = text.indexOf("location = /admin {");
    expect(start).toBeGreaterThan(-1);
    const block = text.slice(start, text.indexOf("}", start));
    expect(block).toContain(`add_header X-Robots-Tag "noindex" always;`);
    expect(block).toContain(`add_header Content-Security-Policy "frame-ancestors 'self'" always;`);
    expect(block).toContain(`add_header X-Frame-Options "SAMEORIGIN" always;`);
    expect(block).toContain("try_files /index.html");
  });
});
