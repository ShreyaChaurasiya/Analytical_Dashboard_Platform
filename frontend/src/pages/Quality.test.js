import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { analyzeDatasetInBackground } from "../api/analysis";
import { apiRequest } from "../api/client";
import Quality from "./Quality";

jest.mock("../api/analysis", () => ({
    analyzeDatasetInBackground: jest.fn(),
}));

jest.mock("../api/client", () => ({
    apiRequest: jest.fn(),
}));

test("shows unreadable values and runs analysis after numeric conversion is confirmed", async () => {
    const dataset = { id: 5, name: "Monthly data", row_count: 3 };
    const issue = {
        id: 23,
        issue_type: "inconsistent_numeric_values",
        column_name: "amount",
        severity: "medium",
        affected_rows: 1,
        description: "1 of 3 values could not be read as numbers.",
        details: { unparsed_values: 1, unreadable_examples: ["mystery"] },
    };
    const categoricalAnalysis = {
        id: 12,
        created_at: "2026-11-04T12:30:00Z",
        results: {
            row_count: 3,
            column_count: 2,
            missing_cells: 1,
            duplicate_rows: 1,
            columns: [{ name: "amount", inferred_type: "categorical" }],
        },
    };
    const numericAnalysis = {
        ...categoricalAnalysis,
        results: { columns: [{ name: "amount", inferred_type: "numeric" }] },
    };
    apiRequest.mockImplementation((path, options = {}) => {
        if (path === "/api/datasets") return Promise.resolve([dataset]);
        if (path === "/api/analysis/datasets/5/analysis") {
            return Promise.resolve(categoricalAnalysis);
        }
        if (path === "/api/quality/datasets/5/issues") return Promise.resolve([issue]);
        if (path === "/api/analysis/datasets/5/types" && options.method === "PUT") {
            return Promise.resolve({ amount: "numeric" });
        }
        return Promise.resolve(null);
    });
    analyzeDatasetInBackground.mockResolvedValue({
        analysis: numericAnalysis,
        issues: [issue],
    });
    window.localStorage.setItem("adp-access-token", "test-token");

    render(
        <MemoryRouter initialEntries={["/quality"]}>
            <Quality />
        </MemoryRouter>,
    );

    expect(await screen.findByText(/Unreadable examples: "mystery"/)).toBeInTheDocument();
    expect(screen.getByText("Data quality score")).toBeInTheDocument();
    expect(screen.getByText(/Missing: 1 \(16.7 points\).*Duplicates: 1 \(33.3 points\).*Invalid values: 1 \(16.7 points\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm numeric conversion for amount" }));

    expect(await screen.findByText(/is now analyzed as numeric/)).toBeInTheDocument();
    expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/5/types",
        expect.objectContaining({
            method: "PUT",
            body: JSON.stringify({ overrides: { amount: "numeric" } }),
        }),
    );
    expect(analyzeDatasetInBackground).toHaveBeenCalledWith("5", "test-token");
    expect(
        screen.queryByRole("button", { name: "Confirm numeric conversion for amount" }),
    ).not.toBeInTheDocument();
    window.localStorage.clear();
});
