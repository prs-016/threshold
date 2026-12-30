import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { API_URL } from "../../config";
import DataFeeds from "./DataFeeds";

describe("DataFeeds", () => {
  it("links both feeds and the export-all zip", () => {
    render(<DataFeeds />);
    expect(screen.getByRole("heading", { name: "Data & feeds" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "RSS" })).toHaveAttribute("href", `${API_URL}/api/v1/feeds/status.rss`);
    expect(screen.getByRole("link", { name: "JSON Feed" })).toHaveAttribute("href", `${API_URL}/api/v1/feeds/status.json`);
    const zip = screen.getByRole("link", { name: "Download all (zip)" });
    expect(zip).toHaveAttribute("href", `${API_URL}/api/v1/export/all.zip`);
    expect(zip).toHaveAttribute("download");
    expect(screen.getByTestId("data-feeds")).toHaveTextContent("not measured");
  });
});
