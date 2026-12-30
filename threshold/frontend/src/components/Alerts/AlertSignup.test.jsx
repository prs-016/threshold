import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import AlertSignup from "./AlertSignup";
import TriageQueue from "../Triage/TriageQueue";
import RegionBrief from "../RegionBrief/RegionBrief";
import { makeFetch, routes } from "../../test/fixtures";

const STATUS = { email_enabled: true, webhook_enabled: true, send_enabled: false, default_threshold: 7 };

function json(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** fetch mock: /alerts/status answers `status`, /alerts/subscribe answers `subscribe(body)` -> [code, json]. */
function mockFetch({ status = STATUS, subscribe } = {}) {
  const fn = vi.fn(async (input, init = {}) => {
    const url = new URL(String(input), "http://localhost");
    if (url.pathname === "/api/v1/alerts/status") return status ? json(status) : json({ detail: "x" }, 500);
    if (url.pathname === "/api/v1/alerts/subscribe") {
      const [code, body] = subscribe(JSON.parse(init.body));
      return json(body, code);
    }
    return json({ detail: "Not found" }, 404);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

async function openForm(props = { regionId: "baltic_sea", regionName: "Baltic Sea" }) {
  const user = userEvent.setup();
  render(<AlertSignup {...props} />);
  await user.click(screen.getByRole("button", { name: /Get alerts/ }));
  return user;
}

describe("AlertSignup", () => {
  it("opens a form with the privacy note and default threshold 7", async () => {
    mockFetch({ subscribe: () => [200, {}] });
    await openForm();
    expect(screen.getByRole("dialog")).toHaveTextContent("We'll tell you when Baltic Sea reaches");
    expect(screen.getByTestId("alert-privacy")).toHaveTextContent(
      "We store only what you enter; unsubscribe link in every alert."
    );
    expect(screen.getByLabelText(/Alert when the score reaches/)).toHaveValue(7);
  });

  it("submits a webhook subscription and shows the server's message", async () => {
    const fetchMock = mockFetch({
      subscribe: () => [
        200,
        {
          id: "s1",
          status: "stored_inactive",
          channel: "webhook",
          region_id: "baltic_sea",
          threshold: 7.5,
          message: "Webhook saved. Alert sending is turned off on this server.",
          unsubscribe_url: "https://api.example.org/api/v1/alerts/unsubscribe/tok",
        },
      ],
    });
    const user = await openForm();
    await user.type(screen.getByLabelText(/Webhook URL/), "https://hooks.example.org/t");
    const threshold = screen.getByLabelText(/Alert when the score reaches/);
    await user.clear(threshold);
    await user.type(threshold, "7.5");
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    const ok = await screen.findByTestId("alert-success");
    expect(ok).toHaveTextContent("Webhook saved");
    expect(ok).toHaveTextContent("/alerts/unsubscribe/tok");
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST");
    expect(JSON.parse(post[1].body)).toEqual({
      region_id: "baltic_sea",
      channel: "webhook",
      target: "https://hooks.example.org/t",
      threshold: 7.5,
    });
  });

  it("email sign-up says to check the inbox", async () => {
    mockFetch({
      subscribe: (body) => [200, { id: "s2", status: "pending_verification", channel: body.channel, message: "Check your inbox and open the confirmation link." }],
    });
    const user = await openForm();
    await user.click(screen.getByRole("radio", { name: "Email" }));
    expect(screen.getByTestId("alert-privacy")).toHaveTextContent("one confirmation email first");
    await user.type(screen.getByLabelText("Email address"), "reef@example.org");
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    expect(await screen.findByTestId("alert-success")).toHaveTextContent("Check your inbox");
  });

  it("disables email when the server has no SMTP", async () => {
    mockFetch({ status: { ...STATUS, email_enabled: false }, subscribe: () => [200, {}] });
    await openForm();
    expect(await screen.findByTestId("email-off")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Email" })).toBeDisabled();
  });

  it("shows the API's validation error", async () => {
    mockFetch({ subscribe: () => [400, { detail: "Webhook host resolves to a private or local address." }] });
    const user = await openForm();
    await user.type(screen.getByLabelText(/Webhook URL/), "https://internal.example.org/x");
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    expect(await screen.findByTestId("alert-error")).toHaveTextContent("private or local address");
    expect(screen.queryByTestId("alert-success")).not.toBeInTheDocument();
  });

  it("maps 409 on email to a clear message", async () => {
    mockFetch({ status: null, subscribe: () => [409, { detail: "email alerts not configured" }] });
    const user = await openForm();
    await user.click(screen.getByRole("radio", { name: "Email" }));
    await user.type(screen.getByLabelText("Email address"), "reef@example.org");
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    expect(await screen.findByTestId("alert-error")).toHaveTextContent("Email alerts aren't set up on this server yet");
  });

  it("checks the form before calling the API", async () => {
    const fetchMock = mockFetch({ subscribe: () => [200, {}] });
    const user = await openForm();
    await user.type(screen.getByLabelText(/Webhook URL/), "http://hooks.example.org/x");
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    expect(screen.getByTestId("alert-error")).toHaveTextContent("must start with https://");
    const threshold = screen.getByLabelText(/Alert when the score reaches/);
    await user.clear(threshold);
    await user.type(threshold, "12");
    await user.click(screen.getByRole("button", { name: "Save alert" }));
    expect(screen.getByTestId("alert-error")).toHaveTextContent("at most 10");
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
  });

  it("closes with Escape", async () => {
    mockFetch({ subscribe: () => [200, {}] });
    const user = await openForm();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("Get alerts placement", () => {
  it("is on the triage queue for all regions", async () => {
    vi.stubGlobal("fetch", makeFetch({ ...routes, "/api/v1/alerts/status": STATUS }));
    const user = userEvent.setup();
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TriageQueue />
      </MemoryRouter>
    );
    await user.click(await screen.findByRole("button", { name: /Get alerts/ }));
    expect(screen.getByRole("dialog")).toHaveTextContent("any monitored region");
  });

  it("is on the region brief for that region", async () => {
    vi.stubGlobal("fetch", makeFetch({ ...routes, "/api/v1/alerts/status": STATUS }));
    const user = userEvent.setup();
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <RegionBrief regionId="great_barrier_reef" />
      </MemoryRouter>
    );
    await user.click(await screen.findByRole("button", { name: /Get alerts/ }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Great Barrier Reef");
  });
});
