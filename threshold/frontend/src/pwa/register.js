// Service worker registration. Production builds only, and only on https or
// localhost (browsers refuse service workers elsewhere anyway). The embeddable
// widget (/embed/*) never registers: it lives inside other sites' iframes.

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]", "::1"]);
const UPDATE_CHECK_MS = 60 * 60 * 1000;

export function isLocalHost(hostname = "") {
  return LOCAL_HOSTS.has(hostname) || hostname.endsWith(".localhost");
}

export function shouldRegisterSW({ prod, hasServiceWorker, protocol, hostname, pathname = "/" }) {
  if (!prod || !hasServiceWorker) return false;
  if (pathname.startsWith("/embed/")) return false;
  return protocol === "https:" || (protocol === "http:" && isLocalHost(hostname));
}

/**
 * Register /sw.js. Calls onUpdate(worker) when a new version is installed and
 * waiting while an older one controls the page. Resolves to the registration or null.
 */
export async function registerServiceWorker({
  env = import.meta.env,
  nav = typeof navigator !== "undefined" ? navigator : undefined,
  loc = typeof window !== "undefined" ? window.location : undefined,
  onUpdate = () => {},
  onMessage = null,
  setIntervalFn = typeof setInterval !== "undefined" ? setInterval : null,
} = {}) {
  const ok = shouldRegisterSW({
    prod: Boolean(env?.PROD),
    hasServiceWorker: Boolean(nav && "serviceWorker" in nav && nav.serviceWorker),
    protocol: loc?.protocol,
    hostname: loc?.hostname,
    pathname: loc?.pathname,
  });
  if (!ok) return null;

  const sw = nav.serviceWorker;
  if (onMessage) sw.addEventListener("message", onMessage);
  try {
    const base = env?.BASE_URL || "/";
    const reg = await sw.register(`${base}sw.js`, { scope: base });
    const notify = (worker) => {
      if (worker && sw.controller) onUpdate(worker);
    };
    if (reg.waiting) notify(reg.waiting);
    reg.addEventListener("updatefound", () => {
      const worker = reg.installing;
      if (!worker) return;
      worker.addEventListener("statechange", () => {
        if (worker.state === "installed") notify(worker);
      });
    });
    // Long-lived tabs (a wall display of the War Room) still pick up new builds.
    setIntervalFn?.(() => reg.update().catch(() => {}), UPDATE_CHECK_MS);
    return reg;
  } catch (err) {
    console.warn("[threshold] service worker registration failed:", err);
    return null;
  }
}

/** Activate a waiting worker and reload once it takes control. */
export function applyUpdate(worker, { nav = navigator, reload = () => window.location.reload() } = {}) {
  let reloaded = false;
  nav.serviceWorker?.addEventListener("controllerchange", () => {
    if (reloaded) return;
    reloaded = true;
    reload();
  });
  worker.postMessage({ type: "SKIP_WAITING" });
}
