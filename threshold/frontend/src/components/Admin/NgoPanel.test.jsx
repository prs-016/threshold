import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import NgoPanel from "./NgoPanel";
import { ngoPrivate } from "../../test/ngoFixtures";
import { ADMIN_TOKEN_KEY } from "../../utils/adminApi";

const pending = { ...ngoPrivate, id: "ngo_pending", status: "pending", verified_at: null };
const unchecked = { ...pending, id: "ngo_unchecked", ein_check: "unavailable", irs_name: null, ntee_code: null, subsection_code: null };

function setup(list, onPost = () => ({})) {
  window.sessionStorage.setItem(ADMIN_TOKEN_KEY, "admin-tok");
  const posts = [];
  const fetchMock = vi.fn(async (input, init = {}) => {
    const url = new URL(input, "http://localhost");
    if ((init.method || "GET") === "POST") {
      posts.push({ path: url.pathname, body: init.body ? JSON.parse(init.body) : undefined, headers: init.headers });
      return new Response(JSON.stringify(onPost(url.pathname)), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    return new Response(JSON.stringify(list), { status: 200, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchMock);
  // Stands in for the page's confirm dialog: runs the write at once.
  const requestWrite = vi.fn((write) => write.run());
  render(<NgoPanel requestWrite={requestWrite} result={null} refreshKey={0} onAuthError={vi.fn()} />);
  return { fetchMock, posts, requestWrite };
}

describe("NgoPanel", () => {
  it("lists applications with the EIN check and offers only allowed actions", async () => {
    setup([pending, unchecked, ngoPrivate]);
    const rows = await screen.findAllByTestId("admin-ngo-row");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("EIN matched");
    expect(rows[0]).toHaveTextContent("501(c)(3): yes");
    expect(rows[0]).toHaveTextContent("grants@example.org");
    expect(within(rows[0]).getByRole("button", { name: "Approve" })).toBeEnabled();
    expect(rows[1]).toHaveTextContent("ProPublica unreachable");
    expect(rows[1]).toHaveTextContent("501(c)(3): No data");
    expect(within(rows[1]).getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(within(rows[2]).queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(within(rows[2]).getByRole("button", { name: "Revoke" })).toBeInTheDocument();
  });

  it("sends approve, re-check and reject with the admin header and a reason", async () => {
    const { posts, requestWrite } = setup([pending, ngoPrivate]);
    const user = userEvent.setup();
    const [row, verifiedRow] = await screen.findAllByTestId("admin-ngo-row");
    await user.click(within(row).getByRole("button", { name: "Approve" }));
    await user.click(within(row).getByRole("button", { name: "Re-check" }));
    await user.type(screen.getByLabelText(/Reason for reject or revoke/), "Not ocean work");
    await user.click(within(row).getByRole("button", { name: "Reject" }));
    await user.click(within(verifiedRow).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(posts).toHaveLength(4));
    expect(posts.map((p) => p.path)).toEqual([
      "/api/v1/admin/ngos/ngo_pending/approve",
      "/api/v1/admin/ngos/ngo_pending/recheck",
      "/api/v1/admin/ngos/ngo_pending/reject",
      "/api/v1/admin/ngos/ngo_0123456789ab/revoke",
    ]);
    expect(posts[2].body).toEqual({ reason: "Not ocean work" });
    for (const p of posts) expect(p.headers["X-Admin-Token"]).toBe("admin-tok");
    expect(requestWrite.mock.calls[0][0].action).toMatch(/Approve NGO/);
    expect(requestWrite.mock.calls[0][0].target).toContain("EIN 52-1693387");
  });

  it("shows an empty state", async () => {
    setup([]);
    expect(await screen.findByText("No NGO applications yet.")).toBeInTheDocument();
  });
});
