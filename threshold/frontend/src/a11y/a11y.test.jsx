import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { MemoryRouter } from "react-router-dom";
import tailwindColors from "tailwindcss/colors";
import { describe, expect, it, vi } from "vitest";

import tailwindConfig from "../../tailwind.config.js";
import GlobeRegionList, { regionLinkLabel } from "../components/Globe/GlobeRegionList";
import { prefersReducedMotion, whenVisible } from "../components/Globe/WarRoomGlobe";
import RiskCard from "../components/RiskCard/RiskCard";
import Navbar from "../components/shared/Navbar";
import { regions } from "../test/fixtures";
import { contrastRatio, over, rgb } from "./contrast";

const theme = tailwindConfig.theme.extend.colors;
const NAVY = rgb(theme.navy);
const wrap = (ui, path = "/") => (
  <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
    {ui}
  </MemoryRouter>
);

describe("colour contrast on the dark theme (WCAG AA: 4.5:1 for text)", () => {
  // Text colours the app uses on navy (and on its translucent tints).
  const textOnNavy = {
    "text-white": "#ffffff",
    "text-grey-light": theme["grey-light"],
    "text-grey-mid": theme["grey-mid"],
    "text-teal-light": theme["teal-light"],
    "text-orange": theme.orange,
    "text-yellow": theme.yellow,
    "text-red-300": tailwindColors.red[300],
    "text-red-400": tailwindColors.red[400],
  };

  it.each(Object.entries(textOnNavy))("%s on navy passes AA", (_name, hex) => {
    expect(contrastRatio(rgb(hex), NAVY)).toBeGreaterThanOrEqual(4.5);
  });

  it("tinted banners and muted text pass AA", () => {
    const pairs = [
      ["orange on orange/15 (offline banner)", rgb(theme.orange), over(rgb(theme.orange), NAVY, 0.15)],
      ["yellow on yellow/10 (demo banner)", rgb(theme.yellow), over(rgb(theme.yellow), NAVY, 0.1)],
      ["red-300 on red-alert/20 (triage thermal tag)", rgb(tailwindColors.red[300]), over(rgb(theme["red-alert"]), NAVY, 0.2)],
      ["grey-mid/70 on navy (switched-off signal)", over(rgb(theme["grey-mid"]), NAVY, 0.7), NAVY],
      ["navy on teal-light (buttons)", NAVY, rgb(theme["teal-light"])],
      ["white on teal (buttons)", rgb("#ffffff"), rgb(theme.teal)],
    ];
    for (const [name, fg, bg] of pairs) {
      expect(contrastRatio(fg, bg), name).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("the low-contrast tokens (teal, grey-dark, red-alert) are not used for text on the dark theme", () => {
    // These fail AA on navy: teal 3.2:1, red-alert 3.3:1, grey-dark 1.7:1.
    expect(contrastRatio(rgb(theme.teal), NAVY)).toBeLessThan(4.5);
    const files = [];
    const walk = (dir) => {
      for (const name of readdirSync(dir)) {
        const full = join(dir, name);
        if (statSync(full).isDirectory()) walk(full);
        else if (/\.jsx$/.test(name) && !/\.test\.jsx$/.test(name)) files.push(full);
      }
    };
    walk(resolve(process.cwd(), "src"));
    const offenders = [];
    for (const file of files) {
      // EmbedPage's light theme puts text-teal on white (5.6:1), which is fine.
      if (file.endsWith("EmbedPage.jsx")) continue;
      readFileSync(file, "utf8").split("\n").forEach((line, i) => {
        if (/\btext-grey-dark\b/.test(line) || /\btext-teal(?![-\w/])/.test(line)) offenders.push(`${file}:${i + 1}`);
        // red-alert is fine for icons (3:1 for graphics) but not for text
        if (/\btext-red-alert\b/.test(line) && !/<(AlertTriangle|Activity|[A-Z]\w*)\s[^>]*text-red-alert/.test(line)) offenders.push(`${file}:${i + 1}`);
      });
    }
    expect(offenders).toEqual([]);
  });
});

describe("aria labels on icon-only buttons and navigation", () => {
  it("navbar: labelled nav, tour button and a mobile menu toggle", async () => {
    render(wrap(<Navbar />));
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).getByRole("button", { name: "Start the guided tour" })).toBeInTheDocument();
    const toggle = within(nav).getByRole("button", { name: "Open menu" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveAttribute("aria-controls", "main-nav-links");
    await userEvent.setup().click(toggle);
    expect(within(nav).getByRole("button", { name: "Close menu" })).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById("main-nav-links").className).toMatch(/^flex /);
  });

  it("risk card close button has a name", () => {
    render(wrap(<RiskCard quick={{ region_name: "Townsville", country: "Australia", lat: -19, lon: 146, weather: {}, disaster: { risk_level: "low", trigger_factors: [] } }} enrich={null} onClose={() => {}} regions={[]} />));
    expect(screen.getByRole("button", { name: "Close risk card" })).toBeInTheDocument();
  });

  it("the button scanner catches an icon-only button", () => {
    const sample = `<button onClick={() => close()} className="x">\n  <X size={16} />\n</button>
<button onClick={() => a > b && go()}>Save</button>
<button aria-label="Close" onClick={() => x()}><X /></button>
<button onClick={() => goTo(i)} className={\`h-1 \${a ? "w-4" : "w-1"}\`} />`;
    expect(unnamedButtons(sample)).toEqual([1, 6]);
  });

  it("every <button> in the source has visible text, an aria-label, or aria-labelledby", () => {
    const unnamed = [];
    for (const file of jsxFiles()) {
      for (const line of unnamedButtons(readFileSync(file, "utf8"))) unnamed.push(`${file}:${line}`);
    }
    expect(unnamed).toEqual([]);
  });
});

function jsxFiles(dir = resolve(process.cwd(), "src")) {
  const out = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) out.push(...jsxFiles(full));
    else if (name.endsWith(".jsx") && !name.endsWith(".test.jsx")) out.push(full);
  }
  return out;
}

/** Line numbers of <button> elements with no accessible name (JSX-aware enough for this codebase). */
function unnamedButtons(text) {
  const lines = [];
  let from = 0;
  for (;;) {
    const open = text.indexOf("<button", from);
    if (open < 0) break;
    // End of the opening tag: the first ">" outside {...} and quotes.
    let i = open + 7;
    let depth = 0;
    let quote = null;
    for (; i < text.length; i += 1) {
      const c = text[i];
      if (quote) { if (c === quote) quote = null; continue; }
      if (c === '"' || c === "'" || c === "`") { if (depth === 0) quote = c; continue; }
      if (c === "{") depth += 1;
      else if (c === "}") depth -= 1;
      else if (c === ">" && depth === 0) break;
    }
    const attrs = text.slice(open, i);
    const selfClosing = attrs.endsWith("/");
    const close = selfClosing ? i : text.indexOf("</button>", i);
    const body = selfClosing ? "" : text.slice(i + 1, close);
    from = close + 1;
    if (/aria-label(ledby)?=/.test(attrs)) continue;
    const visible = body
      .replace(/<span[^>]*aria-hidden="true"[^>]*>[\s\S]*?<\/span>/g, "")
      .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
      .replace(/<[A-Z][\w.]*[^>]*\/>/g, "") // icon components
      .replace(/<[^>]+>/g, "")
      .replace(/[\s×✕←→⏸▶]/g, "");
    if (!visible) lines.push(text.slice(0, open).split("\n").length);
  }
  return lines;
}

describe("globe keyboard access", () => {
  it("lists every region as a link, highest score first, no-data regions labelled", () => {
    render(wrap(<GlobeRegionList regions={regions} />));
    const nav = screen.getByRole("navigation", { name: "Regions on the globe" });
    const links = within(nav).getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual([
      "/region/great_barrier_reef",
      "/region/gulf_of_mexico",
      "/region/baltic_sea",
    ]);
    expect(links[2]).toHaveTextContent("Baltic Sea: no data yet");
    expect(regionLinkLabel({ name: "X", threshold_proximity_score: 7.25 })).toBe("X: threshold score 7.3 of 10");
  });

  it("the list is visually hidden until focused, then reachable with Tab", async () => {
    render(wrap(<GlobeRegionList regions={regions} />));
    const nav = screen.getByTestId("globe-region-list");
    expect(nav.className).toMatch(/\bsr-only\b/);
    expect(nav.className).toMatch(/focus-within:not-sr-only/);
    await userEvent.setup().tab();
    expect(within(nav).getAllByRole("link")[0]).toHaveFocus();
  });

  it("renders nothing without regions", () => {
    const { container } = render(wrap(<GlobeRegionList regions={[]} />));
    expect(container).toBeEmptyDOMElement();
  });
});

describe("globe lazy loading", () => {
  function fakeIO() {
    const instances = [];
    class IO {
      constructor(cb) { this.cb = cb; this.disconnect = vi.fn(); instances.push(this); }
      observe(el) { this.el = el; }
    }
    return { IO, instances };
  }

  it("waits until the globe is on screen before loading", () => {
    const { IO, instances } = fakeIO();
    const start = vi.fn();
    whenVisible(document.createElement("div"), start, { IO, doc: document });
    expect(start).not.toHaveBeenCalled();
    instances[0].cb([{ isIntersecting: false }]);
    expect(start).not.toHaveBeenCalled();
    instances[0].cb([{ isIntersecting: true }]);
    instances[0].cb([{ isIntersecting: true }]);
    expect(start).toHaveBeenCalledTimes(1);
    expect(instances[0].disconnect).toHaveBeenCalled();
  });

  it("waits for a hidden tab to become visible", () => {
    const { IO, instances } = fakeIO();
    const listeners = {};
    const doc = { visibilityState: "hidden", addEventListener: (t, fn) => { listeners[t] = fn; }, removeEventListener: vi.fn() };
    const start = vi.fn();
    whenVisible({}, start, { IO, doc });
    instances[0].cb([{ isIntersecting: true }]);
    expect(start).not.toHaveBeenCalled();
    doc.visibilityState = "visible";
    listeners.visibilitychange();
    expect(start).toHaveBeenCalledTimes(1);
  });

  it("starts at once without IntersectionObserver, and cancel stops a pending load", () => {
    const start = vi.fn();
    whenVisible({}, start, { IO: undefined, doc: document });
    expect(start).toHaveBeenCalledTimes(1);

    const { IO, instances } = fakeIO();
    const later = vi.fn();
    const cancel = whenVisible({}, later, { IO, doc: document });
    cancel();
    instances[0].cb([{ isIntersecting: true }]);
    expect(later).not.toHaveBeenCalled();
  });

  it("reduced motion turns off auto-rotation", () => {
    expect(prefersReducedMotion({ matchMedia: () => ({ matches: true }) })).toBe(true);
    expect(prefersReducedMotion({ matchMedia: () => ({ matches: false }) })).toBe(false);
    expect(prefersReducedMotion({})).toBe(false);
  });
});
