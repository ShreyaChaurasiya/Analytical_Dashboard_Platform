import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { apiRequest } from "../api/client";
import Dashboard from "./Dashboard";

jest.mock("../api/client", () => ({
    API_BASE_URL: "",
    apiRequest: jest.fn(),
}));

test("uses dataset features for a non-outcome dashboard and keeps controls available", async () => {
    const dataset = {
        id: 5,
        name: "Monthly sales",
        original_filename: "sales.csv",
        file_type: "csv",
        file_size: 128,
        status: "uploaded",
        created_at: "2026-11-05T00:00:00Z",
        row_count: 3,
        column_count: 3,
        missing_cells: 1,
        version_number: 1,
        headers: ["region", "revenue", "KaggleTeamId"],
        preview_rows: [["North", "12", "101"]],
    };
    const analysis = {
        id: 9,
        dataset_id: 5,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 1,
        results: {
            row_count: 3,
            column_count: 3,
            missing_cells: 1,
            duplicate_rows: 0,
            columns: [
                {
                    name: "region",
                    inferred_type: "categorical",
                    missing_count: 0,
                    unique_count: 2,
                    statistics: null,
                    top_values: [{ value: "North", count: 2 }, { value: "South", count: 1 }],
                },
                {
                    name: "revenue",
                    inferred_type: "numeric",
                    missing_count: 1,
                    unique_count: 2,
                    statistics: { mean: 15, median: 15, minimum: 12, maximum: 18 },
                    histogram: [{ start: 12, end: 15, count: 2 }, { start: 15, end: 18, count: 1 }],
                    top_values: [],
                },
                {
                    name: "KaggleTeamId",
                    inferred_type: "categorical",
                    classification: "identifier",
                    missing_count: 0,
                    unique_count: 3,
                    statistics: null,
                    top_values: [{ value: "101", count: 1 }, { value: "102", count: 1 }, { value: "103", count: 1 }],
                },
            ],
            correlations: {
                revenue: { revenue: 1, cost: -0.5 },
                cost: { revenue: -0.5, cost: 1 },
            },
            chart_recommendations: [{
                chart_type: "correlation_matrix",
                title: "Relationships between numeric measures",
                measures: ["revenue", "cost"],
            }],
            measure_summary: {
                column: "revenue",
                count: 2,
                mean: 15,
                median: 15,
                minimum: 12,
                maximum: 18,
                sum: 30,
            },
            measure_segment_charts: [{
                dimension: "region",
                title: "Region",
                subtitle: "Average revenue by group",
                dimension_type: "categorical",
                measure_column: "revenue",
                aggregation: "mean",
                points: [
                    { label: "North", value: 12, count: 1 },
                    { label: "South", value: 18, count: 1 },
                ],
            }, {
                dimension: "age",
                title: "Age",
                subtitle: "Average revenue across age ranges",
                dimension_type: "numeric_range",
                measure_column: "revenue",
                aggregation: "mean",
                points: [
                    { label: "(18, 30]", value: 12, count: 1 },
                    { label: "(30, 45]", value: 18, count: 1 },
                ],
            }],
        },
    };
    apiRequest.mockImplementation(async (path, options = {}) => {
        if (path === "/api/datasets") return [dataset];
        if (path === "/api/reports" || path === "/api/dashboard/exports") return [];
        if (path === "/api/settings") {
            return {
                dashboard_default_dataset_id: 5,
                dashboard_analysis_view: "overview",
                dashboard_time_range: "all",
            };
        }
        if (path.endsWith("/layout")) {
            if (options.method === "PUT") return JSON.parse(options.body);
            return {
                title: "Monthly sales",
                visible_widgets: ["value-distribution", "numeric-profile", "missing-values", "column-overview", "insights", "correlations"],
                category_column: "KaggleTeamId",
                numeric_column: "revenue",
                distribution_chart: "bar",
            };
        }
        if (path.endsWith("/dashboard")) return dataset;
        if (path.endsWith("/analysis")) return analysis;
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    const { container } = render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Dashboard />
        </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Monthly sales" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Data catalogue" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Dataset overview dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Monthly sales dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Dataset feature overview", level: 3 })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Revenue distribution" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Revenue summary", level: 3 })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Region" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Age" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Findings and suggested actions" })).toBeInTheDocument();
    expect(screen.getByText(/Each bar compares the average Revenue for a Region group/)).toBeInTheDocument();
    expect(screen.getByText(/Source context and measurement units should be confirmed/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Outcome dashboard" })).not.toBeInTheDocument();
    const dashboardControls = container.querySelector(".dashboard-controls-grid");
    const firstFeatureCard = container.querySelector(".generic-measure-segment-grid .outcome-segment-card");
    expect(dashboardControls.compareDocumentPosition(firstFeatureCard) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const closingSections = container.querySelector(".outcome-closing-grid");
    expect(container.querySelector(".generic-data-dashboard").lastElementChild).toBe(closingSections);
    expect(screen.getByRole("heading", { name: "Dashboard filters" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Build a chart" })).toBeInTheDocument();
    const regionChartType = screen.getByLabelText("Region chart type");
    expect(regionChartType).toHaveValue("bar");
    expect(regionChartType.querySelector('option[value="column"]')).toBeInTheDocument();
    fireEvent.change(regionChartType, { target: { value: "column" } });
    expect(screen.getByRole("img", { name: "Region column chart of average Revenue" })).toBeInTheDocument();
    const ageChartType = screen.getByLabelText("Age chart type");
    expect(ageChartType.querySelector('option[value="line"]')).toBeInTheDocument();
    fireEvent.change(ageChartType, { target: { value: "line" } });
    expect(screen.getByRole("img", { name: "Age line chart of average Revenue" })).toBeInTheDocument();
    expect(screen.getByText(/The line connects ranges to show a pattern/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Category breakdown" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Numeric summary" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Relationships between measures" })).not.toBeInTheDocument();
    expect(screen.queryByText("Relationships between numeric measures")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "About this data" })).toBeInTheDocument();
    expect(screen.getByText(/3 rows · 3 columns/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Customize dashboard" })).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Customize dashboard" })).not.toBeInTheDocument();
});

test("renders field-specific cards for a categorical-only dataset", async () => {
    const dataset = {
        id: 8,
        name: "Regional plans",
        original_filename: "plans.csv",
        file_type: "csv",
        file_size: 128,
        status: "uploaded",
        created_at: "2026-11-05T00:00:00Z",
        row_count: 4,
        column_count: 3,
        missing_cells: 0,
        version_number: 1,
        headers: ["CustomerID", "Region", "Plan"],
        preview_rows: [],
    };
    const analysis = {
        id: 10,
        dataset_id: 8,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 0,
        results: {
            row_count: 4,
            column_count: 3,
            missing_cells: 0,
            duplicate_rows: 0,
            columns: [
                { name: "CustomerID", inferred_type: "numeric", classification: "identifier", missing_count: 0, unique_count: 4, top_values: [] },
                { name: "Region", inferred_type: "categorical", classification: "categorical", missing_count: 0, unique_count: 2, top_values: [{ value: "North", count: 2 }, { value: "South", count: 2 }] },
                { name: "Plan", inferred_type: "categorical", classification: "categorical", missing_count: 0, unique_count: 2, top_values: [{ value: "Basic", count: 3 }, { value: "Premium", count: 1 }] },
            ],
            feature_distribution_charts: [
                { dimension: "Region", title: "Region", subtitle: "Records by Region", points: [{ label: "North", count: 2 }, { label: "South", count: 2 }] },
                { dimension: "Plan", title: "Plan", subtitle: "Records by Plan", points: [{ label: "Basic", count: 3 }, { label: "Premium", count: 1 }] },
            ],
        },
    };
    apiRequest.mockImplementation(async (path) => {
        if (path === "/api/datasets") return [dataset];
        if (path === "/api/reports" || path === "/api/dashboard/exports") return [];
        if (path === "/api/settings") return { dashboard_default_dataset_id: 8, dashboard_analysis_view: "overview", dashboard_time_range: "all" };
        if (path.endsWith("/layout")) return { title: "Regional plans", visible_widgets: [], category_column: null, numeric_column: null };
        if (path.endsWith("/dashboard")) return dataset;
        if (path.endsWith("/analysis")) return analysis;
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    const { container } = render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Dashboard />
        </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Regional plans dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Region" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Plan" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Category breakdown" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Numeric summary" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Dashboard filters" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Build a chart" })).toBeInTheDocument();
    expect(screen.getByLabelText("Dimension")).toHaveValue("Region");
    expect(screen.queryByRole("option", { name: "CustomerID" })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Findings and suggested actions" })).toBeInTheDocument();
    expect(container.querySelector(".outcome-finding-action").textContent).toMatch(/most frequent displayed value in Plan/);
    const regionChartType = screen.getByLabelText("Region chart type");
    expect(regionChartType.querySelector('option[value="pie"]')).toBeInTheDocument();
    fireEvent.change(regionChartType, { target: { value: "pie" } });
    expect(screen.getByRole("img", { name: "Pie chart showing category shares for Region" })).toBeInTheDocument();
    expect(screen.getByText(/Slices show each displayed value's share/)).toBeInTheDocument();
    fireEvent.change(regionChartType, { target: { value: "donut" } });
    expect(screen.getByRole("img", { name: "Donut chart showing category shares for Region" })).toBeInTheDocument();
});

test("builds a target-feature dashboard for multiclass attack labels", async () => {
    const dataset = {
        id: 18,
        name: "Network traffic",
        original_filename: "traffic.csv",
        file_type: "csv",
        file_size: 128,
        status: "uploaded",
        created_at: "2026-11-05T00:00:00Z",
        row_count: 6,
        column_count: 4,
        missing_cells: 0,
        version_number: 1,
        headers: ["Source IP", "Protocol", "Flow Duration", "Label"],
        preview_rows: [],
    };
    const analysis = {
        id: 11,
        dataset_id: 18,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 0,
        results: {
            row_count: 6,
            column_count: 4,
            missing_cells: 0,
            duplicate_rows: 0,
            columns: [
                { name: "Source IP", inferred_type: "categorical", classification: "identifier", missing_count: 0, unique_count: 6, top_values: [] },
                { name: "Protocol", inferred_type: "numeric", classification: "numeric", missing_count: 0, unique_count: 2, statistics: { mean: 11, median: 11, minimum: 6, maximum: 17 }, top_values: [] },
                { name: "Flow Duration", inferred_type: "numeric", classification: "numeric", missing_count: 0, unique_count: 6, statistics: { mean: 3.5, median: 3.5, minimum: 1, maximum: 6 }, top_values: [] },
                { name: "Label", inferred_type: "categorical", classification: "categorical", missing_count: 0, unique_count: 3, top_values: [] },
            ],
            target: { column: "Label", class_counts: { BENIGN: 2, DDoS: 2, PortScan: 2 }, class_count: 3 },
            class_feature_charts: [
                {
                    dimension: "Protocol",
                    title: "Protocol",
                    subtitle: "Label class mix by Protocol",
                    dimension_type: "category",
                    target_column: "Label",
                    classes: ["BENIGN", "DDoS", "PortScan"],
                    points: [
                        { label: "6", count: 4, class_counts: { BENIGN: 2, DDoS: 0, PortScan: 2 } },
                        { label: "17", count: 2, class_counts: { BENIGN: 0, DDoS: 2, PortScan: 0 } },
                    ],
                },
                {
                    dimension: "Flow Duration",
                    title: "Flow Duration",
                    subtitle: "Label class mix by Flow Duration",
                    dimension_type: "numeric_range",
                    target_column: "Label",
                    classes: ["BENIGN", "DDoS", "PortScan"],
                    points: [
                        { label: "(1, 2]", count: 2, class_counts: { BENIGN: 2, DDoS: 0, PortScan: 0 } },
                    ],
                },
            ],
        },
    };
    apiRequest.mockImplementation(async (path) => {
        if (path === "/api/datasets") return [dataset];
        if (path === "/api/reports" || path === "/api/dashboard/exports") return [];
        if (path === "/api/settings") return { dashboard_default_dataset_id: 18, dashboard_analysis_view: "overview", dashboard_time_range: "all" };
        if (path.endsWith("/layout")) return { title: "Network traffic", visible_widgets: [], category_column: null, numeric_column: null };
        if (path.endsWith("/dashboard")) return dataset;
        if (path.endsWith("/analysis")) return analysis;
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Dashboard />
        </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Network traffic dashboard" })).toBeInTheDocument();
    expect(screen.getByText("Classes in Label")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Label class distribution by Label" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Label class distribution by Protocol" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Label class distribution by Flow Duration" })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "Label class distribution by Source IP" })).not.toBeInTheDocument();
    expect(screen.getAllByText(/colored sections show how records in that group split across Label classes/)).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Findings and suggested actions" })).toBeInTheDocument();
});

test("shows a bounded exact-value chart when an older analysis has no histogram bins", async () => {
    const dataset = {
        id: 18,
        name: "Legacy metrics",
        original_filename: "legacy.csv",
        file_type: "csv",
        file_size: 32,
        status: "uploaded",
        created_at: "2026-11-05T00:00:00Z",
        row_count: 2,
        column_count: 1,
        missing_cells: 0,
        version_number: 1,
        headers: ["release_year"],
        preview_rows: [["2021"]],
    };
    const analysis = {
        id: 19,
        dataset_id: 18,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 0,
        results: {
            row_count: 2,
            column_count: 1,
            missing_cells: 0,
            duplicate_rows: 0,
            columns: [{
                name: "release_year",
                inferred_type: "numeric",
                missing_count: 0,
                unique_count: 2,
                statistics: { mean: 2021.5, median: 2021.5, minimum: 2021, maximum: 2022 },
                histogram: null,
                top_values: [{ value: "2021", count: 1 }, { value: "2022", count: 1 }],
            }],
            correlations: {},
        },
    };
    apiRequest.mockImplementation(async (path) => {
        if (path === "/api/datasets") return [dataset];
        if (path === "/api/reports" || path === "/api/dashboard/exports") return [];
        if (path === "/api/settings") return { dashboard_default_dataset_id: 18, dashboard_analysis_view: "overview" };
        if (path.endsWith("/layout")) return { title: "Legacy metrics", visible_widgets: ["numeric-profile"], numeric_column: "release_year" };
        if (path.endsWith("/dashboard")) return dataset;
        if (path.endsWith("/analysis")) return analysis;
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Dashboard />
        </MemoryRouter>,
    );

    expect(await screen.findByRole("img", { name: "Most common values in release_year" })).toBeInTheDocument();
    expect(screen.getByText(/saved analysis has no numeric bins/i)).toBeInTheDocument();
});
});


test("keeps dashboard controls available and applies filters and custom charts", async () => {
    const dataset = {
        id: 21,
        name: "Student records",
        original_filename: "students.csv",
        file_type: "csv",
        file_size: 128,
        status: "uploaded",
        created_at: "2026-11-05T00:00:00Z",
        row_count: 4,
        column_count: 2,
        missing_cells: 0,
        version_number: 1,
        headers: ["group", "age"],
        preview_rows: [],
    };
    const results = {
        row_count: 4,
        column_count: 2,
        missing_cells: 0,
        duplicate_rows: 0,
        columns: [
            {
                name: "group",
                inferred_type: "categorical",
                missing_count: 0,
                unique_count: 2,
                statistics: null,
                top_values: [{ value: "A", count: 2 }, { value: "B", count: 2 }],
            },
            {
                name: "age",
                inferred_type: "numeric",
                missing_count: 0,
                unique_count: 4,
                statistics: { mean: 20, median: 20, minimum: 18, maximum: 22 },
                histogram: [{ start: 18, end: 22, count: 4 }],
                top_values: [],
            },
        ],
        correlations: {},
        target: {
            column: "wellbeing",
            positive_label: "Yes",
            positive_count: 2,
            positive_rate: 50,
            class_counts: { Yes: 2, No: 2 },
        },
        segment_charts: [{
            dimension: "group",
            title: "Group",
            subtitle: "Yes rate",
            points: [{ label: "A", rate: 50, count: 2 }, { label: "B", rate: 50, count: 2 }],
        }],
        filters: [
            { column: "group", type: "multiselect", options: ["A", "B"] },
            { column: "age", type: "numeric_range", minimum: 18, maximum: 22 },
        ],
        insights: [],
    };
    const analysis = {
        id: 22,
        dataset_id: 21,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 0,
        results,
    };
    apiRequest.mockImplementation(async (path, options = {}) => {
        if (path === "/api/datasets") return [dataset];
        if (path === "/api/reports" || path === "/api/dashboard/exports") return [];
        if (path === "/api/settings") return { dashboard_default_dataset_id: 21, dashboard_analysis_view: "overview", dashboard_time_range: "all" };
        if (path.endsWith("/layout")) return {
            title: "Student records",
            visible_widgets: ["value-distribution", "numeric-profile", "insights"],
            category_column: "group",
            numeric_column: "age",
            distribution_chart: "bar",
        };
        if (path.endsWith("/dashboard")) return dataset;
        if (path.endsWith("/analysis/query")) return {
            ...results,
            row_count: 2,
            target: { ...results.target, positive_count: 1, positive_rate: 50, class_counts: { Yes: 1, No: 1 } },
            segment_charts: [{
                dimension: "group",
                title: "Group",
                subtitle: "Yes rate",
                points: [{ label: "A", rate: 50, count: 2 }],
            }],
        };
        if (path.endsWith("/analysis/chart")) {
            const chartRequest = JSON.parse(options.body);
            return {
                chart_type: chartRequest.chart_type,
                dimension: chartRequest.dimension,
                measure: chartRequest.measure,
                aggregation: chartRequest.aggregation,
                points: [{ label: "A", value: 2 }, { label: "B", value: 3 }],
            };
        }
        if (path.endsWith("/analysis")) return analysis;
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    const { container } = render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Dashboard />
        </MemoryRouter>,
    );

    expect(await screen.findByRole("heading", { name: "Student records" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Wellbeing outcome dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Findings and suggested actions" })).toBeInTheDocument();
    expect(screen.getByText(/Each bar shows the share of records marked Yes within that Group group/)).toBeInTheDocument();
    expect(screen.getByText(/These are descriptive patterns, not proof of cause/)).toBeInTheDocument();
    expect(container.querySelector(".outcome-dashboard").lastElementChild).toHaveClass("outcome-closing-grid");
    expect(screen.queryByRole("heading", { name: "Category breakdown" })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Analysis view"), { target: { value: "activity" } });
    expect(screen.getByRole("heading", { name: "Dashboard filters" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Build a chart" })).toBeInTheDocument();
    expect(screen.getByLabelText("Dimension")).toHaveValue("group");
    const createChartButton = screen.getByRole("button", { name: "Create chart" });
    expect(createChartButton).toBeEnabled();
    fireEvent.click(createChartButton);
    expect(await screen.findByRole("img", { name: "Custom bar chart" })).toBeInTheDocument();
    expect(screen.getByText(/Each bar counts records for a Group value/)).toBeInTheDocument();
    expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/21/analysis/chart",
        expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ dimension: "group", measure: null, aggregation: "sum", chart_type: "bar" }),
        }),
    );

    fireEvent.change(screen.getByLabelText("Age minimum"), { target: { value: "20" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply filters" }));
    await waitFor(() => expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/21/analysis/query",
        expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ filters: { age: { min: "20" } } }),
        }),
    ));
    expect(await screen.findByText("Filters applied to the dashboard.")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Dimension"), { target: { value: "group" } });
    fireEvent.change(screen.getByLabelText("Chart type"), { target: { value: "line" } });
    fireEvent.click(createChartButton);
    expect(await screen.findByRole("img", { name: "Custom line chart" })).toBeInTheDocument();
    expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/21/analysis/chart",
        expect.objectContaining({
            method: "POST",
            body: JSON.stringify({ dimension: "group", measure: null, aggregation: "sum", chart_type: "line" }),
        }),
    );
});

test("generates a dashboard in a background job after the user clicks Generate dashboard", async () => {
    const dataset = {
        id: 12,
        name: "New upload",
        original_filename: "new.csv",
        file_type: "csv",
        file_size: 12,
        status: "uploaded",
        created_at: "2026-11-05T00:00:00Z",
        row_count: null,
        column_count: null,
        missing_cells: null,
        version_number: 1,
        headers: [],
        preview_rows: [],
    };
    const analysis = {
        id: 13,
        dataset_id: 12,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 0,
        results: {
            row_count: 1,
            column_count: 1,
            missing_cells: 0,
            duplicate_rows: 0,
            columns: [],
            correlations: {},
        },
    };

    let jobStarted = false;
    apiRequest.mockImplementation(async (path, options = {}) => {
        if (path === "/api/datasets") return [dataset];
        if (path === "/api/reports" || path === "/api/dashboard/exports") return [];
        if (path === "/api/settings") {
            return {
                dashboard_default_dataset_id: 12,
                dashboard_analysis_view: "overview",
                dashboard_time_range: "all",
            };
        }
        if (path.endsWith("/layout")) return {
            title: "New upload",
            visible_widgets: ["value-distribution", "numeric-profile", "missing-values", "column-overview", "insights"],
            category_column: null,
            numeric_column: null,
            distribution_chart: "bar",
        };
        if (path.endsWith("/dashboard")) return dataset;
        if (path.endsWith("/analysis/jobs")) {
            jobStarted = true;
            return { id: "job-12", dataset_id: 12, status: "queued" };
        }
        if (path === "/api/jobs/job-12") return { status: "completed" };
        if (path.endsWith("/analysis")) return jobStarted ? analysis : null;
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Dashboard />
        </MemoryRouter>,
    );

    await screen.findByRole("heading", { name: "Your dataset is ready" });
    const generateButtons = await screen.findAllByRole("button", { name: "Generate dashboard" });
    expect(apiRequest.mock.calls.some(([path, options]) => path.endsWith("/analysis") && options?.method === "POST")).toBe(false);
    fireEvent.click(generateButtons[0]);

    expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/12/analysis/jobs",
        expect.objectContaining({ method: "POST" }),
    );
    expect(apiRequest).toHaveBeenCalledWith("/api/jobs/job-12", expect.objectContaining({ token: null }));
    await waitFor(() => {
        expect(screen.getByRole("button", { name: "Regenerate dashboard" })).toBeInTheDocument();
    }, { timeout: 3000 });
});

test("generates folder dashboards in background without showing processing details", async () => {
    const datasets = [
        { id: 31, name: "customers.csv", file_type: "csv", file_size: 100, status: "uploaded" },
        { id: 32, name: "orders.csv", file_type: "csv", file_size: 200, status: "uploaded" },
    ];
    const makeAnalysis = (datasetId, category) => ({
        id: datasetId + 100,
        dataset_id: datasetId,
        created_at: "2026-11-05T00:01:00Z",
        quality_issue_count: 0,
        results: {
            row_count: 2,
            column_count: 2,
            missing_cells: 0,
            duplicate_rows: 0,
            columns: [
                {
                    name: "category",
                    inferred_type: "categorical",
                    missing_count: 0,
                    unique_count: 1,
                    statistics: null,
                    histogram: null,
                    top_values: [{ value: category, count: 2 }],
                },
                {
                    name: "amount",
                    inferred_type: "numeric",
                    missing_count: 0,
                    unique_count: 2,
                    statistics: { mean: 15, median: 15, minimum: 10, maximum: 20 },
                    histogram: [{ start: 10, end: 15, count: 1 }, { start: 15, end: 20, count: 1 }],
                    top_values: [{ value: "10", count: 1 }, { value: "20", count: 1 }],
                },
            ],
            correlations: {},
        },
    });

    const startedJobs = new Set();
    apiRequest.mockImplementation(async (path, options = {}) => {
        if (path === "/api/datasets") return datasets;
        if (path.endsWith("/analysis/jobs")) {
            const datasetId = Number(path.match(/datasets\/(\d+)\//)[1]);
            startedJobs.add(datasetId);
            return {
                id: `job-${datasetId}`,
                dataset_id: datasetId,
                status: "completed",
            };
        }
        if (path.endsWith("/analysis")) {
            const datasetId = Number(path.match(/datasets\/(\d+)\//)[1]);
            return startedJobs.has(datasetId)
                ? makeAnalysis(datasetId, datasetId === 31 ? "North" : "Paid")
                : null;
        }
        if (path.endsWith("/issues")) return [];
        throw new Error(`Unexpected request: ${path}`);
    });

    render(
        <MemoryRouter initialEntries={[{
            pathname: "/dashboard",
            search: "?datasets=31,32",
            state: { autoGenerateDashboard: true },
        }]}>
            <Dashboard />
        </MemoryRouter>,
    );

    expect(screen.queryByRole("link", { name: "Data catalogue" })).not.toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "customers.csv" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "orders.csv" })).toBeInTheDocument();
    expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/31/analysis/jobs",
        expect.objectContaining({ method: "POST" }),
    );
    expect(apiRequest).toHaveBeenCalledWith(
        "/api/analysis/datasets/32/analysis/jobs",
        expect.objectContaining({ method: "POST" }),
    );
    expect(screen.getAllByText("North").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Paid").length).toBeGreaterThan(0);
    expect(screen.queryByText(/Processing folder|Dashboard generated|Analyzing /)).not.toBeInTheDocument();
});
