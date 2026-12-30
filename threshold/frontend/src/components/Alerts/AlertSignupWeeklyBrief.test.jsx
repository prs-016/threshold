import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import AlertSignup from "./AlertSignup";

function json(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function mockFetch(briefEnabled) {
  const bodies = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input, init = {}) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/api/v1/alerts/status") {
        return json({ email_enabled: true, webhook_enabled: true, send_enabled: true, default_threshold: 7,
          weekly_brief_email_enabled: briefEnabled });
      }
      if (url.pathname === "/api/v1/alerts/subscribe") {
        bodies.push(JSON.parse(init.body));
        return json({ id: "x", status: "pending_verification", channel: "email", region_id: "baltic_sea", threshold: 7,
          message: "Check your inbox." });
      }
      return json({ detail: "Not found" }, 404);
    })
  );
  return bodies;
}

async function fillEmail(user) {
  await user.click(screen.getByRole("button", { name: /Get alerts/ }));
  await user.click(await screen.findByRole("radio", { name: "Email" }));
  await user.type(screen.getByLabelText("Email address"), "a@example.org");
}

describe("AlertSignup weekly brief opt-in", () => {
  it("offers the weekly brief for email when the server has it on, unchecked by default", async () => {
    const bodies = mockFetch(true);
    const user = userEvent.setup();
    render(<AlertSignup regionId="baltic_sea" regionName="Baltic Sea" />);
    await fillEmail(user);
    const box = await screen.findByRole("checkbox", { name: /weekly brief/ });
    expect(box).not.toBeChecked();
    await user.click(box);
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    await screen.findByTestId("alert-success");
    expect(bodies[0]).toMatchObject({ channel: "email", weekly_brief: true });
  });

  it("does not offer it when the server has it off, and sends no flag", async () => {
    const bodies = mockFetch(false);
    const user = userEvent.setup();
    render(<AlertSignup regionId="baltic_sea" regionName="Baltic Sea" />);
    await fillEmail(user);
    expect(screen.queryByRole("checkbox", { name: /weekly brief/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    await screen.findByTestId("alert-success");
    expect(bodies[0]).not.toHaveProperty("weekly_brief");
  });
});
