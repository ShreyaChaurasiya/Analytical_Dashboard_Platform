import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Home from "./Home";

jest.mock("../api/client", () => ({ apiRequest: jest.fn() }));

test("shows twenty linked open dataset examples with an upload and provenance note", () => {
    render(
        <MemoryRouter>
            <Home />
        </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: "20 datasets to practise with" })).toBeInTheDocument();
    const sourceLinks = screen.getAllByRole("link", { name: "UCI page ↗" });
    expect(sourceLinks).toHaveLength(20);
    expect(sourceLinks.every((link) => link.href.startsWith("https://archive.ics.uci.edu/dataset/"))).toBe(true);
    expect(screen.getByText(/External datasets are not loaded into this account/)).toBeInTheDocument();
    expect(screen.getByText(/ADP uploads are limited to 1 GB/)).toBeInTheDocument();
});

test("selecting a topic updates its chart, summary values, and source table", () => {
    render(
        <MemoryRouter>
            <Home />
        </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole("button", { name: /Equity returns across time horizons/ }));

    expect(screen.getByText("Data example · Market returns")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NIFTY 50 returns by horizon" })).toBeInTheDocument();
    expect(screen.getAllByText("−2.02%")).toHaveLength(3);
    expect(screen.getByRole("row", { name: /3 months −8.25%/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open NSE Indices December 2024 report/ })).toHaveAttribute(
        "href",
        "https://www.niftyindices.com/Index_Dashboard/Index_Dashboard_DEC2024.pdf",
    );
});
