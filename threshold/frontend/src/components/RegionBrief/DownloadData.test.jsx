import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";

import { API_URL } from "../../config";
import DownloadData from "./DownloadData";

describe("DownloadData", () => {
  it("links the region's CSV, JSON and column notes", () => {
    render(<DownloadData regionId="great_barrier_reef" regionName="Great Barrier Reef" />);
    const csv = screen.getByRole("link", { name: "Download Great Barrier Reef data as CSV" });
    expect(csv).toHaveAttribute("href", `${API_URL}/api/v1/export/regions/great_barrier_reef.csv`);
    expect(csv).toHaveAttribute("download");
    expect(screen.getByRole("link", { name: "Download Great Barrier Reef data as JSON" })).toHaveAttribute(
      "href",
      `${API_URL}/api/v1/export/regions/great_barrier_reef.json`
    );
    expect(screen.getByRole("link", { name: "Columns, sources and licences" })).toHaveAttribute(
      "href",
      `${API_URL}/api/v1/export/regions/great_barrier_reef/meta.json`
    );
    expect(screen.getByTestId("download-data")).toHaveTextContent("Empty cells mean the value was not measured");
  });

  it("renders nothing without a region id", () => {
    const { container } = render(<DownloadData regionId="" />);
    expect(container).toBeEmptyDOMElement();
  });
});
