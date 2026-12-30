import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Home from "./Home";

jest.mock("../api/client", () => ({ apiRequest: jest.fn() }));

test("shows a featured dataset preview and lets visitors expand the full directory", () => {
    render(
        <MemoryRouter>
            <Home />
        </MemoryRouter>,
    );

    expect(screen.getByRole("heading", { name: "20 datasets to practise with" })).toBeInTheDocument();
    expect(screen.getByText("Showing 12 featured datasets of 20")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Open source/ })).toHaveLength(12);

    fireEvent.click(screen.getByRole("button", { name: "View full 20-dataset directory" }));

    const sourceLinks = screen.getAllByRole("link", { name: /Open source/ });
    expect(sourceLinks).toHaveLength(20);
    expect(sourceLinks.every((link) => link.href.startsWith("https://archive.ics.uci.edu/dataset/"))).toBe(true);
    expect(screen.getByRole("button", { name: "Show fewer datasets" })).toBeInTheDocument();
});

test("filters dataset examples by area and search text", () => {
    render(
        <MemoryRouter>
            <Home />
        </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole("button", { name: "Education" }));
    expect(screen.getAllByRole("link", { name: /Open source/ })).toHaveLength(2);
    expect(screen.getByText("Showing 2 of 2 matching datasets")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "All (20)" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "Search 20 datasets" }), {
        target: { value: "Student Performance" },
    });

    expect(screen.getAllByRole("link", { name: /Open source/ })).toHaveLength(1);
    expect(screen.getByRole("row", { name: /Student Performance/ })).toBeInTheDocument();
});

test("opens a dataset source when its row is clicked or keyboard-activated", () => {
    render(
        <MemoryRouter>
            <Home />
        </MemoryRouter>,
    );

    const row = screen.getByRole("row", { name: "Open source for Student Performance" });
    const sourceLink = within(row).getByRole("link", { name: /Open source/ });
    const openWindow = jest.spyOn(window, "open").mockImplementation(() => null);

    try {
        fireEvent.click(within(row).getByRole("cell", { name: "Education" }));
        expect(openWindow).toHaveBeenCalledWith(sourceLink.href, "_blank", "noopener,noreferrer");

        openWindow.mockClear();
        fireEvent.keyDown(row, { key: "Enter" });
        expect(openWindow).toHaveBeenCalledWith(sourceLink.href, "_blank", "noopener,noreferrer");
    } finally {
        openWindow.mockRestore();
    }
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
