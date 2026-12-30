import { describe, expect, it, vi } from "vitest";

import { applyUpdate, registerServiceWorker, shouldRegisterSW } from "./register";

const base = { prod: true, hasServiceWorker: true, protocol: "https:", hostname: "threshold.example", pathname: "/" };

describe("service worker registration conditions", () => {
  it("registers only in production builds with service worker support", () => {
    expect(shouldRegisterSW(base)).toBe(true);
    expect(shouldRegisterSW({ ...base, prod: false })).toBe(false);
    expect(shouldRegisterSW({ ...base, hasServiceWorker: false })).toBe(false);
  });

  it("registers only on https, or on http for localhost", () => {
    expect(shouldRegisterSW({ ...base, protocol: "http:" })).toBe(false);
    for (const hostname of ["localhost", "127.0.0.1", "[::1]", "app.localhost"]) {
      expect(shouldRegisterSW({ ...base, protocol: "http:", hostname })).toBe(true);
    }
    expect(shouldRegisterSW({ ...base, protocol: "file:", hostname: "" })).toBe(false);
  });

  it("never registers from the embeddable widget", () => {
    expect(shouldRegisterSW({ ...base, pathname: "/embed/great_barrier_reef" })).toBe(false);
  });
});

function fakeNav({ controller = {}, waiting = null } = {}) {
  const listeners = {};
  const regListeners = {};
  const reg = {
    waiting,
    installing: null,
    update: vi.fn(async () => {}),
    addEventListener: (t, fn) => { regListeners[t] = fn; },
  };
  const sw = {
    controller,
    register: vi.fn(async () => reg),
    addEventListener: (t, fn) => { (listeners[t] ||= []).push(fn); },
  };
  return { nav: { serviceWorker: sw }, sw, reg, regListeners, listeners };
}

const httpsLoc = { protocol: "https:", hostname: "threshold.example", pathname: "/" };

describe("registerServiceWorker", () => {
  it("does nothing in a dev build", async () => {
    const { nav, sw } = fakeNav();
    expect(await registerServiceWorker({ env: { PROD: false }, nav, loc: httpsLoc })).toBeNull();
    expect(sw.register).not.toHaveBeenCalled();
  });

  it("registers /sw.js and reports a waiting update", async () => {
    const waiting = { postMessage: vi.fn() };
    const { nav, sw } = fakeNav({ waiting });
    const onUpdate = vi.fn();
    const reg = await registerServiceWorker({ env: { PROD: true, BASE_URL: "/" }, nav, loc: httpsLoc, onUpdate, setIntervalFn: () => {} });
    expect(sw.register).toHaveBeenCalledWith("/sw.js", { scope: "/" });
    expect(reg).toBeTruthy();
    expect(onUpdate).toHaveBeenCalledWith(waiting);
  });

  it("reports a newly installed worker only when an older one controls the page", async () => {
    const { nav, reg, regListeners } = fakeNav({ controller: null });
    const onUpdate = vi.fn();
    await registerServiceWorker({ env: { PROD: true }, nav, loc: httpsLoc, onUpdate, setIntervalFn: () => {} });
    const worker = { state: "installing", addEventListener: (t, fn) => { worker.onstate = fn; } };
    reg.installing = worker;
    regListeners.updatefound();
    worker.state = "installed";
    worker.onstate();
    expect(onUpdate).not.toHaveBeenCalled(); // first install: nothing to update

    nav.serviceWorker.controller = {};
    const second = { state: "installing", addEventListener: (t, fn) => { second.onstate = fn; } };
    reg.installing = second;
    regListeners.updatefound();
    second.state = "installed";
    second.onstate();
    expect(onUpdate).toHaveBeenCalledWith(second);
  });

  it("applyUpdate asks the waiting worker to skip waiting and reloads once", () => {
    const { nav, listeners } = fakeNav();
    const worker = { postMessage: vi.fn() };
    const reload = vi.fn();
    applyUpdate(worker, { nav, reload });
    expect(worker.postMessage).toHaveBeenCalledWith({ type: "SKIP_WAITING" });
    listeners.controllerchange.forEach((fn) => fn());
    listeners.controllerchange.forEach((fn) => fn());
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
