import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import EmbedButton from "./EmbedButton";

describe("EmbedButton", () => {
  it("shows a copyable iframe snippet and copies it", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    render(<EmbedButton regionId="great_barrier_reef" regionName="Great Barrier Reef" />);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });

    const button = screen.getByRole("button", { name: "Embed" });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");

    const snippet = screen.getByTestId("embed-snippet");
    expect(snippet.value).toBe(
      `<iframe src="${window.location.origin}/embed/great_barrier_reef" width="360" height="230" ` +
        'title="THRESHOLD: Great Barrier Reef ecosystem stress" loading="lazy" style="border:0;max-width:100%;"></iframe>'
    );

    await user.click(screen.getByRole("radio", { name: "Dark" }));
    expect(screen.getByTestId("embed-snippet").value).toContain("/embed/great_barrier_reef?theme=dark");

    await user.click(screen.getByRole("button", { name: "Copy code" }));
    expect(writeText).toHaveBeenCalledWith(screen.getByTestId("embed-snippet").value);
    expect(await screen.findByText("Copied to clipboard")).toBeInTheDocument();
  });
});
