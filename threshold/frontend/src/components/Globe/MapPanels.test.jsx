import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React, { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { historyDay, mapLayersPayload } from "../../test/mapFixtures";
import { defaultVisibility, normalizeLayers } from "../../utils/mapLayers";
import HistorySlider from "./HistorySlider";
import MapDetailPanel from "./MapDetailPanel";
import MapLayerPanel from "./MapLayerPanel";

const wrap = (ui) => (
  <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{ui}</MemoryRouter>
);
const layers = normalizeLayers(mapLayersPayload);

function Panel(props) {
  const [visible, setVisible] = useState(defaultVisibility(layers));
  return (
    <MapLayerPanel
      status="ok"
      layers={layers}
      skipped={mapLayersPayload.skipped}
      visible={visible}
      onToggle={(id, on) => { setVisible((v) => ({ ...v, [id]: on })); props.onToggle?.(id, on); }}
      onSelect={props.onSelect || (() => {})}
      history={null}
      {...props.extra}
    />
  );
}

describe("map layer panel", () => {
  it("has a labelled switch per layer with its count, legend and skipped layers", () => {
    render(wrap(<Panel />));
    const panel = screen.getByRole("region", { name: "Map layers" });
    const boxes = within(panel).getAllByRole("checkbox");
    expect(boxes).toHaveLength(5);
    expect(within(panel).getByRole("checkbox", { name: /Coral Reef Watch stations/ })).toBeChecked();
    expect(within(panel).getByText(/1 without a stored position/)).toBeInTheDocument();
    expect(within(panel).getByText("Not installed yet: Verified NGOs.")).toBeInTheDocument();
    expect(screen.getByTestId("score-legend")).toHaveTextContent("Grey ring: no data");
    // An empty layer says so.
    expect(within(panel).getAllByText("No data").length).toBeGreaterThan(0);
  });

  it("toggles layers from the keyboard and collapses with its button", async () => {
    const onToggle = vi.fn();
    const user = userEvent.setup();
    render(wrap(<Panel onToggle={onToggle} />));
    const box = screen.getByRole("checkbox", { name: /Recent donations/ });
    box.focus();
    await user.keyboard(" ");
    expect(onToggle).toHaveBeenCalledWith("donations", false);
    expect(box).not.toBeChecked();
    const toggle = screen.getByRole("button", { name: /Map layers/ });
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("lists items as buttons that open their details (the keyboard route to every globe item)", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(wrap(<Panel onSelect={onSelect} />));
    await user.click(screen.getAllByText("List 2 items")[1]);
    const item = screen.getByRole("button", { name: /no_position \(station\) · not on the globe/ });
    await user.click(item);
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: "station:no_position" }));
  });

  it("says No data when the API is down", () => {
    render(wrap(<MapLayerPanel status="error" layers={[]} skipped={[]} visible={{}} onToggle={() => {}} onSelect={() => {}} history={null} />));
    expect(screen.getByRole("status")).toHaveTextContent(/^No data: the map layers could not be loaded/);
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });
});

describe("map detail panel", () => {
  const feature = layers[3].features[0]; // the donation

  it("focuses its heading, shows details and links, and closes with Escape", async () => {
    const onClose = vi.fn();
    render(wrap(<MapDetailPanel feature={feature} onClose={onClose} />));
    const heading = screen.getByRole("heading", { name: "$25 donation" });
    expect(heading).toHaveFocus();
    const panel = screen.getByRole("region", { name: "$25 donation" });
    expect(within(panel).getByText("Solana Pay (devnet USDC)")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: "Receipt" })).toHaveAttribute("href", "/receipt/ctb_1");
    expect(within(panel).getByRole("link", { name: "Funding round" })).toHaveAttribute("href", "/impact/round_gbr");
    await userEvent.setup().keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
    await userEvent.setup().click(screen.getByRole("button", { name: "Close details" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("opens external sources in a new tab with a warning for screen readers", () => {
    render(wrap(<MapDetailPanel feature={layers[1].features[0]} onClose={() => {}} />));
    const link = screen.getByRole("link", { name: /Source \(opens in a new tab\)/ });
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(link).toHaveAttribute("href", "https://coralreefwatch.noaa.gov/product/vs/data/northern_gbr.txt");
  });

  it("renders nothing without a feature", () => {
    const { container } = render(wrap(<MapDetailPanel feature={null} onClose={() => {}} />));
    expect(container).toBeEmptyDOMElement();
  });
});

describe("history slider", () => {
  it("is off by default, then asks for the chosen day after a short pause", async () => {
    vi.useFakeTimers();
    try {
      const onDay = vi.fn();
      const { rerender } = render(<HistorySlider history={mapLayersPayload.history} day={null} onDay={onDay} />);
      expect(onDay).toHaveBeenLastCalledWith(null);
      expect(screen.queryByRole("slider")).not.toBeInTheDocument();
      fireEvent.click(screen.getByRole("checkbox", { name: "Show score history on the globe" }));
      const slider = screen.getByRole("slider");
      expect(slider).toHaveAttribute("aria-valuetext", "Jan 31, 2016");
      fireEvent.change(slider, { target: { value: "4" } });
      expect(slider).toHaveAttribute("aria-valuetext", "Jan 5, 2016");
      expect(onDay).not.toHaveBeenCalledWith("2016-01-05");
      await act(async () => { vi.advanceTimersByTime(300); });
      expect(onDay).toHaveBeenLastCalledWith("2016-01-05");
      rerender(<HistorySlider history={mapLayersPayload.history} day={historyDay("2016-01-05")} onDay={onDay} />);
      expect(screen.getByRole("status")).toHaveTextContent("Jan 5, 2016: 1 of 2 regions have a stored score.");
      rerender(<HistorySlider history={mapLayersPayload.history} day={historyDay("2016-01-05", null)} onDay={onDay} />);
      expect(screen.getByRole("status")).toHaveTextContent("No data for this day.");
      rerender(<HistorySlider history={mapLayersPayload.history} day={{ date: "2016-01-05", regions: [], error: true }} onDay={onDay} />);
      expect(screen.getByRole("status")).toHaveTextContent("No data: the history for this day could not be loaded.");
    } finally {
      vi.useRealTimers();
    }
  });
});
