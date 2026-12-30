import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  try {
    window.sessionStorage.clear();
    window.localStorage.clear();
  } catch {
    // ignore
  }
});

// jsdom has no media playback; the tour narrator calls these.
if (typeof window !== "undefined" && window.HTMLMediaElement) {
  Object.defineProperty(window.HTMLMediaElement.prototype, "play", { configurable: true, value: () => Promise.resolve() });
  Object.defineProperty(window.HTMLMediaElement.prototype, "pause", { configurable: true, value: () => {} });
  Object.defineProperty(window.HTMLMediaElement.prototype, "load", { configurable: true, value: () => {} });
}
