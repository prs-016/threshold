import { describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import TourNarrator from "./TourNarrator";

describe("TourNarrator", () => {
  it("keeps one audio element and refetches narration after the tour is replayed", async () => {
    let n = 0;
    const created = [];
    const revoked = [];
    vi.stubGlobal("URL", Object.assign(globalThis.URL, {
      createObjectURL: vi.fn(() => { const u = `blob:mock/${++n}`; created.push(u); return u; }),
      revokeObjectURL: vi.fn((u) => revoked.push(u)),
    }));
    const fetchMock = vi.fn(async () => new Response(new Blob(["mp3"]), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const user = userEvent.setup();

    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TourNarrator />
      </MemoryRouter>
    );
    const audio = screen.getByTestId("tour-audio");

    await user.click(screen.getByRole("button", { name: /Start/ }));
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/api/v1/tour/narration?step=0")));
    await vi.waitFor(() => expect(audio.getAttribute("src")).toBe("blob:mock/1"));

    await user.click(screen.getByRole("button", { name: "Skip" }));
    expect(revoked).toEqual(expect.arrayContaining(created));
    expect(screen.getByTestId("tour-audio")).toBe(audio); // same element after hiding

    const callsBefore = fetchMock.mock.calls.length;
    act(() => window.dispatchEvent(new CustomEvent("restart-tour")));
    await user.click(screen.getByRole("button", { name: /Start/ }));
    await vi.waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(callsBefore));
    await vi.waitFor(() => expect(revoked).not.toContain(audio.getAttribute("src")));
    expect(screen.getByTestId("tour-audio")).toBe(audio);
  });

  it("shows a readable message when narration is unavailable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "ElevenLabs key not set" }), { status: 503 })));
    const user = userEvent.setup();
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TourNarrator />
      </MemoryRouter>
    );
    await user.click(screen.getByRole("button", { name: /Start/ }));
    expect(await screen.findByText(/Narration unavailable: ElevenLabs key not set/)).toBeInTheDocument();
  });
});
