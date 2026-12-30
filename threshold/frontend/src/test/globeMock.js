import { vi } from "vitest";

/** A chainable stand-in for a globe.gl instance (no WebGL in jsdom). */
export function createGlobeMock() {
  const calls = { destructor: 0 };
  const controls = { autoRotate: false, autoRotateSpeed: 0, enableDamping: false };
  const instance = new Proxy(
    {},
    {
      get(_target, prop) {
        if (prop === "controls") return () => controls;
        if (prop === "_destructor") return () => { calls.destructor += 1; };
        if (prop === "then") return undefined;
        return () => instance;
      },
    }
  );
  const factory = vi.fn(() => () => instance);
  return { factory, instance, calls };
}
