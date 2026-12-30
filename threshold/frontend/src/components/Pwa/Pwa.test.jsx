import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CACHED_AT_HEADER, CACHE_HEADER, reportApiResponse, resetOfflineState } from "../../pwa/offlineState";
import OfflineBanner, { offlineMessage } from "./OfflineBanner";
import SkipLink from "./SkipLink";
import UpdateToast from "./UpdateToast";

function setOnline(value) {
  Object.defineProperty(window.navigator, "onLine", { configurable: true, get: () => value });
}

afterEach(() => {
  setOnline(true);
  act(() => resetOfflineState());
});

describe("OfflineBanner", () => {
  it("shows nothing while online with live data", () => {
    render(<OfflineBanner />);
    expect(screen.queryByTestId("offline-banner")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toBeInTheDocument(); // live region is always present
  });

  it("appears when the browser goes offline and leaves when it is back", () => {
    render(<OfflineBanner />);
    act(() => {
      setOnline(false);
      window.dispatchEvent(new Event("offline"));
    });
    expect(screen.getByTestId("offline-banner")).toHaveTextContent(/^Offline:/);
    act(() => {
      setOnline(true);
      window.dispatchEvent(new Event("online"));
    });
    expect(screen.queryByTestId("offline-banner")).not.toBeInTheDocument();
  });

  it("names the time of the saved copy the service worker served", () => {
    setOnline(false);
    render(<OfflineBanner />);
    act(() =>
      reportApiResponse(
        "/api/v1/regions",
        new Response("[]", { headers: { [CACHE_HEADER]: "offline", [CACHED_AT_HEADER]: "2026-12-29T18:30:00Z" } })
      )
    );
    const text = screen.getByTestId("offline-banner").textContent;
    expect(text).toMatch(/^Offline: showing data from /);
    expect(text).toContain("2026");
  });

  it("says live data is unavailable when online but the API answered from the saved copy", () => {
    expect(offlineMessage({ online: true, fromCache: true, cachedAt: "2026-12-29T18:30:00Z" }, "en-US")).toMatch(
      /^Live data unavailable: showing data from Dec 29, 2026/
    );
    expect(offlineMessage({ online: true, fromCache: false, cachedAt: null })).toBeNull();
    expect(offlineMessage({ online: false, fromCache: true, cachedAt: "not a date" })).toBe("Offline: showing saved data.");
  });
});

describe("SkipLink", () => {
  it("is a link to #main-content that moves focus to the main region", async () => {
    render(
      <>
        <SkipLink />
        <nav>
          <a href="/x">Nav link</a>
        </nav>
        <main id="main-content" tabIndex={-1}>Content</main>
      </>
    );
    const link = screen.getByRole("link", { name: "Skip to content" });
    expect(link).toHaveAttribute("href", "#main-content");
    await userEvent.setup().tab();
    expect(link).toHaveFocus(); // first stop on the page
    await userEvent.setup().click(link);
    expect(screen.getByRole("main")).toHaveFocus();
  });
});

describe("UpdateToast", () => {
  it("renders nothing until a new worker is waiting, then reloads through applyUpdate", async () => {
    let onUpdate;
    const register = vi.fn((opts) => { onUpdate = opts.onUpdate; return Promise.resolve(null); });
    const apply = vi.fn();
    render(<UpdateToast register={register} apply={apply} />);
    expect(register).toHaveBeenCalled();
    expect(screen.queryByTestId("update-toast")).not.toBeInTheDocument();

    const worker = { postMessage: vi.fn() };
    act(() => onUpdate(worker));
    expect(screen.getByTestId("update-toast")).toHaveTextContent("Update available");
    await userEvent.setup().click(screen.getByRole("button", { name: "Reload" }));
    expect(apply).toHaveBeenCalledWith(worker);

    await userEvent.setup().click(screen.getByRole("button", { name: "Dismiss update notice" }));
    expect(screen.queryByTestId("update-toast")).not.toBeInTheDocument();
  });
});
