import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

import AdminPage from "./AdminPage";
import Navbar from "../components/shared/Navbar";
import { dataSources, regions, rounds, SIG } from "../test/fixtures";
import { ADMIN_TOKEN_KEY } from "../utils/adminApi";

const TOKEN = "correct-horse-battery";
const EXPLORER = `https://explorer.solana.com/tx/${SIG}?cluster=devnet`;

const impactRound = {
  round_id: "round_gbr_1",
  tranches: [
    { index: 1, percentage: 40, released: true },
    { index: 2, percentage: 30, released: false },
    { index: 3, percentage: 30, released: false },
  ],
};

const solanaStatus = {
  ready: false,
  sdk_available: true,
  signer_source: "none",
  pubkey: null,
  balance_sol: null,
  fund_command: null,
  ledger_mode: "mock",
  program_id: null,
};

const alerts = {
  send_enabled: false,
  email_configured: false,
  webhook_secret_set: true,
  subscriptions: [
    {
      id: "sub_1",
      region_id: "great_barrier_reef",
      channel: "webhook",
      target: "https://hooks.example.org/…",
      threshold: 7,
      created_at: "2026-12-01T00:00:00Z",
      active: false,
      verified: false,
      last_notified_at: null,
    },
  ],
  events: [],
};

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Answers "METHOD /path" (or "/path" for GET); a [status, body] pair sets the status. */
function adminFetch(overrides = {}) {
  const table = {
    "/api/v1/admin/whoami": (init) => (init.headers?.["X-Admin-Token"] === TOKEN ? [200, { ok: true }] : [403, { detail: "Invalid or missing X-Admin-Token header." }]),
    "/api/v1/admin/data-sources": dataSources,
    "/api/v1/admin/solana-status": solanaStatus,
    "/api/v1/funding/rounds": rounds,
    "/api/v1/regions": regions,
    "/api/v1/impact/rounds/round_gbr_1": impactRound,
    "/api/v1/alerts": alerts,
    "POST /api/v1/admin/ingest": { status: "accepted", message: "Ingestion started in the background." },
    "POST /api/v1/fund/disburse/round_gbr_1/2": {
      status: "released",
      round_id: "round_gbr_1",
      tranche: 2,
      amount_usd: 300,
      solana_tx: SIG,
      blockchain_status: "confirmed",
      on_chain: true,
      explorer_url: EXPLORER,
      record_type: "memo",
      fallback_reason: "Round is not on the program; wrote an SPL Memo",
    },
    ...overrides,
  };
  return vi.fn(async (input, init = {}) => {
    const url = new URL(input, "http://localhost");
    const method = (init.method || "GET").toUpperCase();
    let entry = table[`${method} ${url.pathname}`] ?? (method === "GET" ? table[url.pathname] : undefined);
    if (typeof entry === "function") entry = entry(init, url);
    if (entry === undefined) return json({ detail: "Not found" }, 404);
    if (Array.isArray(entry) && typeof entry[0] === "number") return json(entry[1], entry[0]);
    return json(entry);
  });
}

function renderAdmin(fetchMock = adminFetch()) {
  vi.stubGlobal("fetch", fetchMock);
  render(
    <MemoryRouter initialEntries={["/admin"]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AdminPage />
    </MemoryRouter>
  );
  return fetchMock;
}

async function signIn(user, token = TOKEN) {
  await user.type(screen.getByLabelText("Admin token"), token);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

const posts = (fetchMock) => fetchMock.mock.calls.filter(([, init]) => (init?.method || "GET") === "POST");

describe("AdminPage", () => {
  it("warns that the token gives write access and asks for it in a password field", () => {
    renderAdmin();
    expect(screen.getByRole("note")).toHaveTextContent(/gives write access/);
    expect(screen.getByLabelText("Admin token")).toHaveAttribute("type", "password");
    expect(document.head.querySelector('meta[name="robots"]')).toHaveAttribute("content", "noindex, nofollow");
  });

  it("checks the token with whoami, keeps it in sessionStorage only and sends it as a header", async () => {
    const user = userEvent.setup();
    const fetchMock = renderAdmin();
    await signIn(user);
    expect(await screen.findByRole("heading", { name: "Data ingestion" })).toBeInTheDocument();

    expect(window.sessionStorage.getItem(ADMIN_TOKEN_KEY)).toBe(TOKEN);
    expect(window.localStorage.length).toBe(0);
    expect(document.cookie).not.toContain(TOKEN);
    const whoami = fetchMock.mock.calls.find(([u]) => u.endsWith("/api/v1/admin/whoami"));
    expect(whoami[1].headers["X-Admin-Token"]).toBe(TOKEN);
    // The admin list call carries the header; no request has the token in its URL.
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => u.endsWith("/api/v1/alerts"))).toBe(true));
    const alertsCall = fetchMock.mock.calls.find(([u]) => u.endsWith("/api/v1/alerts"));
    expect(alertsCall[1].headers["X-Admin-Token"]).toBe(TOKEN);
    for (const [u] of fetchMock.mock.calls) expect(u).not.toContain(TOKEN);
    // The input no longer holds the token.
    expect(screen.queryByLabelText("Admin token")).not.toBeInTheDocument();
  });

  it("does not keep a token the server refuses, and shows the error", async () => {
    const user = userEvent.setup();
    renderAdmin();
    await signIn(user, "wrong-token");
    expect(await screen.findByRole("alert")).toHaveTextContent(/refused this token: Invalid or missing X-Admin-Token header/);
    expect(window.sessionStorage.getItem(ADMIN_TOKEN_KEY)).toBeNull();
    expect(screen.queryByRole("heading", { name: "Data ingestion" })).not.toBeInTheDocument();
  });

  it("does not log the token", async () => {
    const spies = ["log", "info", "warn", "error", "debug"].map((m) => vi.spyOn(console, m).mockImplementation(() => {}));
    const user = userEvent.setup();
    renderAdmin();
    await signIn(user);
    await screen.findByRole("heading", { name: "Data ingestion" });
    for (const spy of spies) {
      for (const args of spy.mock.calls) expect(JSON.stringify(args)).not.toContain(TOKEN);
    }
  });

  it("Sign out clears the token from sessionStorage", async () => {
    const user = userEvent.setup();
    renderAdmin();
    await signIn(user);
    await user.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(window.sessionStorage.getItem(ADMIN_TOKEN_KEY)).toBeNull();
    expect(screen.getByLabelText("Admin token")).toBeInTheDocument();
  });

  it("asks for confirmation before a write; Cancel sends nothing", async () => {
    const user = userEvent.setup();
    const fetchMock = renderAdmin();
    await signIn(user);
    await user.click(await screen.findByRole("button", { name: "Run ingestion" }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText(/Run ingestion \(background\)/)).toBeInTheDocument();
    expect(within(dialog).getByText("all data sources")).toBeInTheDocument();
    expect(posts(fetchMock)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(posts(fetchMock)).toHaveLength(0);
  });

  it("disburses the next tranche after confirm and shows record_type, explorer link and fallback_reason", async () => {
    const user = userEvent.setup();
    const fetchMock = renderAdmin();
    await signIn(user);
    await user.selectOptions(await screen.findByLabelText("Round"), "round_gbr_1");
    const disburse = await screen.findByRole("button", { name: "Disburse tranche 2" });
    await user.click(disburse);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Disburse tranche 2");
    expect(dialog).toHaveTextContent("round_gbr_1");
    expect(posts(fetchMock)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "Confirm" }));

    const result = await screen.findByTestId("admin-result");
    expect(within(result).getByTestId("admin-result-record-type")).toHaveTextContent("memo");
    expect(within(result).getByTestId("admin-result-fallback")).toHaveTextContent(/SPL Memo/);
    expect(within(result).getByRole("link", { name: /Solana Explorer/ })).toHaveAttribute("href", EXPLORER);
    const [[url, init]] = posts(fetchMock);
    expect(url).toMatch(/\/api\/v1\/fund\/disburse\/round_gbr_1\/2$/);
    expect(init.headers["X-Admin-Token"]).toBe(TOKEN);
  });

  it("shows the server's error detail when a write fails", async () => {
    const user = userEvent.setup();
    renderAdmin(adminFetch({ "POST /api/v1/admin/ingest": [409, { detail: "Ingestion already running" }] }));
    await signIn(user);
    await user.click(await screen.findByRole("button", { name: "Run ingestion" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Confirm" }));
    const alert = await screen.findByText(/Ingestion already running/);
    expect(alert.closest('[role="alert"]')).toHaveTextContent("HTTP 409");
  });

  it("validates the create-round form before asking to confirm", async () => {
    const user = userEvent.setup();
    const fetchMock = renderAdmin();
    await signIn(user);
    await user.type(await screen.findByLabelText("Title"), "ab");
    await user.click(screen.getByRole("button", { name: "Create round" }));
    expect(screen.getByText("Title must be 3 to 200 characters.")).toBeInTheDocument();
    expect(screen.getByText("Pick a region.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(posts(fetchMock)).toHaveLength(0);
  });

  it("lists masked alert subscriptions and confirms before activating a webhook", async () => {
    const user = userEvent.setup();
    const fetchMock = renderAdmin(adminFetch({ "POST /api/v1/alerts/sub_1/activate": { id: "sub_1", status: "active" } }));
    await signIn(user);
    const row = await screen.findByTestId("admin-sub-row");
    expect(row).toHaveTextContent("https://hooks.example.org/…");
    await user.click(within(row).getByRole("button", { name: "Activate" }));
    expect(screen.getByRole("dialog")).toHaveTextContent("sub_1");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(posts(fetchMock).map(([u]) => u)).toEqual([expect.stringMatching(/\/alerts\/sub_1\/activate$/)]));
  });

  it("shows Solana status with No data for missing values", async () => {
    const user = userEvent.setup();
    renderAdmin();
    await signIn(user);
    const panel = await screen.findByTestId("admin-solana");
    expect(panel).toHaveTextContent("Ledger mode");
    expect(panel).toHaveTextContent("mock");
    expect(within(panel).getAllByText("No data").length).toBeGreaterThanOrEqual(3); // signer, balance, program id
  });

  it("signs out when the server refuses the stored token", async () => {
    window.sessionStorage.setItem(ADMIN_TOKEN_KEY, "stale-token");
    renderAdmin();
    expect(await screen.findByRole("status")).toHaveTextContent(/refused the stored token/);
    expect(window.sessionStorage.getItem(ADMIN_TOKEN_KEY)).toBeNull();
  });

  it("is not linked from the navbar", () => {
    render(
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Navbar />
      </MemoryRouter>
    );
    for (const link of screen.queryAllByRole("link")) expect(link.getAttribute("href")).not.toMatch(/^\/admin/);
  });
});
