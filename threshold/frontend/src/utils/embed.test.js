import { describe, expect, it } from "vitest";
import { buildEmbedSnippet, embedUrl, normalizeTheme, regionPageUrl } from "./embed";

describe("embed helpers", () => {
  const origin = "https://threshold.example.org/";

  it("normalizes the theme", () => {
    expect(normalizeTheme("dark")).toBe("dark");
    expect(normalizeTheme("DARK")).toBe("dark");
    expect(normalizeTheme("neon")).toBe("light");
    expect(normalizeTheme(null)).toBe("light");
  });

  it("builds the widget and region URLs", () => {
    expect(embedUrl("great_barrier_reef", { origin })).toBe("https://threshold.example.org/embed/great_barrier_reef");
    expect(embedUrl("great_barrier_reef", { origin, theme: "dark" })).toBe(
      "https://threshold.example.org/embed/great_barrier_reef?theme=dark"
    );
    expect(regionPageUrl("a b", { origin })).toBe("https://threshold.example.org/region/a%20b");
  });

  it("snippet is an iframe with size, title and lazy loading, attributes escaped", () => {
    const snippet = buildEmbedSnippet({ regionId: "gbr", regionName: 'Reef "A" <b>', origin, theme: "dark" });
    expect(snippet).toMatch(/^<iframe src="https:\/\/threshold\.example\.org\/embed\/gbr\?theme=dark" /);
    expect(snippet).toContain('width="360"');
    expect(snippet).toContain('height="230"');
    expect(snippet).toContain('loading="lazy"');
    expect(snippet).toContain('title="THRESHOLD: Reef &quot;A&quot; &lt;b&gt; ecosystem stress"');
    expect(snippet).not.toContain("<script");
    expect(snippet.endsWith("</iframe>")).toBe(true);
  });
});
