import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { makeFetch, routes } from "../test/fixtures";

const { AppRoutes } = await import("../App");

beforeEach(() => {
  vi.stubGlobal("fetch", makeFetch(routes));
});

describe("app shell accessibility", () => {
  it("the skip link is the first tab stop and jumps to <main id=main-content>", async () => {
    render(
      <MemoryRouter initialEntries={["/triage"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <AppRoutes />
      </MemoryRouter>
    );
    await screen.findByRole("heading", { name: "Triage Queue" });
    const user = userEvent.setup();
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to content" });
    expect(skip).toHaveFocus();
    await user.keyboard("{Enter}");
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    expect(main).toHaveFocus();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
  });

  it("does not register a service worker outside a production build", async () => {
    const register = vi.fn();
    Object.defineProperty(window.navigator, "serviceWorker", { configurable: true, value: { register, addEventListener: vi.fn() } });
    render(
      <MemoryRouter initialEntries={["/triage"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <AppRoutes />
      </MemoryRouter>
    );
    await screen.findByRole("heading", { name: "Triage Queue" });
    expect(register).not.toHaveBeenCalled();
    delete window.navigator.serviceWorker;
  });
});
