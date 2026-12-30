import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import {
    createGuidedDashboard,
    getGuidedDashboardOptions,
} from "../api/analysis";
import {
    GuidedComparisonHeaderStep,
    GuidedComparisonProvider,
    GuidedComparisonSteps,
} from "./GuidedComparisonBuilder";
import GuidedDashboardResultsPage from "../pages/GuidedDashboardResultsPage";

jest.mock("../api/analysis", () => ({
    createGuidedDashboard: jest.fn(),
    getGuidedDashboardOptions: jest.fn(),
}));

const options = {
    default_outcome_column: "Depression",
    analysis_scope: {
        method: "full",
        total_rows: 120,
        rows_analyzed: 120,
        sampled: false,
    },
    columns: [
        {
            name: "Depression",
            kind: "boolean",
            can_be_outcome: true,
            can_be_topic: true,
            values: ["No", "Yes"],
            default_value: "Yes",
        },
        {
            name: "Relationship_status",
            kind: "categorical",
            can_be_outcome: true,
            can_be_topic: true,
            values: ["Complicated", "In a Relationship", "Single"],
            default_value: "Complicated",
        },
        {
            name: "friend_circle",
            kind: "boolean",
            can_be_outcome: true,
            can_be_topic: true,
            values: ["No", "Yes"],
            default_value: "Yes",
        },
        {
            name: "Age",
            kind: "numeric",
            can_be_outcome: true,
            can_be_topic: true,
            values: [],
            default_value: null,
        },
    ],
};

const dashboard = {
    outcome_column: "Depression",
    outcome_value: "Yes",
    outcome_kind: "boolean",
    metric: "percentage",
    chart_type: "circle",
    topic_columns: ["Relationship_status", "friend_circle"],
    classification_model: {
        available: true,
        target_column: "Depression",
        accuracy: 0.8,
        precision_weighted: 0.78,
        recall_weighted: 0.8,
        train_records: 90,
        test_records: 30,
        feature_columns: ["Relationship_status", "friend_circle"],
        classes: ["No", "Yes"],
        confusion_matrix: [[23, 0], [6, 1]],
        feature_importance: [{ column: "Relationship_status", importance: 1 }],
    },
    minimum_group_size: 30,
    analysis_scope: options.analysis_scope,
    comparisons: [
        {
            title: "Relationship_status and the selected outcome",
            topic_columns: ["Relationship_status"],
            points: [{ label: "Single", value: 36, records: 50, outcome_count: 18 }],
            omitted_small_groups: 0,
        },
        {
            title: "friend_circle and the selected outcome",
            topic_columns: ["friend_circle"],
            points: [{ label: "No", value: 34, records: 60, outcome_count: 20 }],
            omitted_small_groups: 0,
        },
        {
            title: "Both topics together",
            topic_columns: ["Relationship_status", "friend_circle"],
            points: [{ label: "Single + No", value: 44, records: 30, outcome_count: 13 }],
            omitted_small_groups: 2,
        },
    ],
    reverse_comparisons: [
        {
            topic_columns: ["Relationship_status"],
            outcome_groups: [{
                outcome_value: "No",
                records: 60,
                points: [
                    { label: "Complicated", value: 33.3, records: 20 },
                    { label: "In a Relationship", value: 16.7, records: 10 },
                    { label: "Single", value: 50, records: 30 },
                ],
            }],
            omitted_small_groups: 0,
        },
        {
            topic_columns: ["friend_circle"],
            outcome_groups: [{
                outcome_value: "No",
                records: 60,
                points: [
                    { label: "No", value: 50, records: 30 },
                    { label: "Yes", value: 50, records: 30 },
                ],
            }],
            omitted_small_groups: 0,
        },
        {
            topic_columns: ["Relationship_status", "friend_circle"],
            outcome_groups: [{
                outcome_value: "No",
                records: 30,
                points: [{ label: "Single + No", value: 100, records: 30 }],
            }],
            omitted_small_groups: 0,
        },
    ],
};

const chartExampleDashboard = {
    ...dashboard,
    topic_columns: ["friend_circle"],
    classification_model: null,
    comparisons: [{
        title: "friend_circle and the selected outcome",
        topic_columns: ["friend_circle"],
        points: [
            { label: "No", value: 24, records: 80, outcome_count: 19 },
            { label: "Yes", value: 48, records: 60, outcome_count: 29 },
            { label: "Unknown", value: 36, records: 40, outcome_count: 14 },
        ],
        omitted_small_groups: 0,
    }],
    reverse_comparisons: [],
};

const signedAverageDashboard = {
    ...chartExampleDashboard,
    outcome_value: null,
    metric: "average",
    comparisons: [{
        ...chartExampleDashboard.comparisons[0],
        points: [
            { label: "Low", value: -5, records: 20 },
            { label: "Middle", value: 0, records: 30 },
            { label: "High", value: 9, records: 25 },
        ],
    }],
};

function renderGuidedComparison(children) {
    return render(
        <MemoryRouter initialEntries={["/dashboard"]}>
            <Routes>
                <Route path="/dashboard" element={children} />
                <Route path="/dashboard/results" element={<GuidedDashboardResultsPage />} />
            </Routes>
        </MemoryRouter>,
    );
}

function renderDashboardResult(chartType, result = chartExampleDashboard, autoPrint = false) {
    return render(
        <MemoryRouter initialEntries={[{
            pathname: "/dashboard/results",
            state: {
                datasetId: 5,
                datasetName: "Example.csv",
                dashboard: result,
                scope: options.analysis_scope,
                topicOptions: options.columns,
                chartType,
                autoPrint,
            },
        }]}>
            <Routes>
                <Route path="/dashboard/results" element={<GuidedDashboardResultsPage />} />
            </Routes>
        </MemoryRouter>,
    );
}

beforeEach(() => {
    jest.clearAllMocks();
    getGuidedDashboardOptions.mockResolvedValue(options);
    createGuidedDashboard.mockResolvedValue(dashboard);
});

test.each([
    ["bar", ".guided-bar-list"],
    ["column", ".guided-column-chart"],
    ["line", ".guided-line-chart"],
    ["area", ".guided-line-chart"],
    ["pie", ".guided-pie-svg"],
    ["donut", ".guided-pie-svg"],
    ["circle", ".guided-circle-grid"],
    ["table", ".guided-result-table"],
    ["lollipop", ".guided-lollipop-list"],
    ["dot", ".guided-dot-list"],
    ["radar", ".guided-radar-chart"],
    ["waffle", ".guided-waffle-list"],
    ["bubble", ".guided-bubble-grid"],
])("%s chart displays a complete comparison visualization", (chartType, selector) => {
    const { container } = renderDashboardResult(chartType);

    expect(container.querySelector(selector)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Dashboard answer" })).toHaveTextContent(
        "Example.csv",
    );
});

test("keeps download controls off the generated results page", () => {
    renderDashboardResult("bar");

    expect(screen.queryByRole("complementary", { name: "Dashboard sections" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download dashboard" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download dashboard as PDF" })).not.toBeInTheDocument();
});

test("opens the generated dashboard print dialog when requested from the dashboard page", () => {
    const printDashboard = jest.spyOn(window, "print").mockImplementation(() => {});
    renderDashboardResult("bar", chartExampleDashboard, true);

    expect(screen.getByRole("region", { name: "Dashboard answer" })).toHaveTextContent(
        "Example.csv",
    );
    expect(printDashboard).toHaveBeenCalledTimes(1);
    printDashboard.mockRestore();
});

test("line charts show full category names beneath the plot", () => {
    const longLabelsDashboard = {
        ...chartExampleDashboard,
        comparisons: [{
            ...chartExampleDashboard.comparisons[0],
            points: [
                { label: "Graduate degree", value: 24, records: 30 },
                { label: "Some college or associate degree", value: 36, records: 40 },
                { label: "High school diploma or equivalent", value: 48, records: 60 },
            ],
        }],
    };
    const { container } = renderDashboardResult("line", longLabelsDashboard);

    expect(container.querySelector(".guided-line-category-labels")).toHaveTextContent(
        "Some college or associate degree",
    );
    expect(container.querySelectorAll(".guided-line-category-labels span")).toHaveLength(3);
});

test("pie chart arcs fit inside the chart canvas", () => {
    const { container } = renderDashboardResult("pie");
    const backgroundCircle = container.querySelector(".guided-pie-background");

    expect(backgroundCircle).toHaveAttribute("r", "25");
    expect(backgroundCircle).toHaveAttribute("stroke-width", "50");
});

test("charts that cannot represent negative averages use a signed bar scale", () => {
    const { container } = renderDashboardResult("bubble", signedAverageDashboard);

    expect(container.querySelector(".guided-chart-fallback .guided-bar-track.is-signed")).toBeInTheDocument();
    expect(screen.getByText(/This chart style cannot show values below zero/)).toBeInTheDocument();
    expect(container.querySelector(".guided-bubble-grid")).not.toBeInTheDocument();
});

test.each([
    ["bar", ".guided-bar-track.is-signed"],
    ["column", ".guided-column-track.is-signed"],
    ["line", ".guided-chart-axis-label"],
    ["area", ".guided-chart-axis-label"],
    ["lollipop", ".guided-position-track.is-signed"],
    ["dot", ".guided-position-track.is-signed"],
])("%s charts preserve the sign of negative average values", (chartType, selector) => {
    const { container } = renderDashboardResult(chartType, signedAverageDashboard);

    expect(container.querySelector(selector)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Dashboard answer" })).toHaveTextContent(
        "Average",
    );
});

test.each(["pie", "donut", "circle", "radar", "waffle", "bubble"])(
    "%s charts do not portray negative averages as positive values",
    (chartType) => {
        const { container } = renderDashboardResult(chartType, signedAverageDashboard);

        expect(container.querySelector(".guided-chart-fallback .guided-bar-list")).toBeInTheDocument();
        expect(screen.getByText(/This chart style cannot show values below zero/)).toBeInTheDocument();
    },
);

test("pie charts use ranked bars when too many groups make slices hard to compare", () => {
    const crowdedDashboard = {
        ...chartExampleDashboard,
        comparisons: [{
            ...chartExampleDashboard.comparisons[0],
            points: Array.from({ length: 7 }, (_, index) => ({
                label: `Group ${index + 1}`,
                value: index * 10,
                records: 20,
                outcome_count: index * 2,
            })),
        }],
    };
    const { container } = renderDashboardResult("pie", crowdedDashboard);

    expect(container.querySelector(".guided-chart-fallback .guided-bar-list")).toBeInTheDocument();
    expect(screen.getByText(/difficult to compare with more than six groups/)).toBeInTheDocument();
    expect(container.querySelector(".guided-pie-svg")).not.toBeInTheDocument();
});

test("shows the guided introduction but no Step 1 before a dataset is selected", () => {
    renderGuidedComparison(
        <GuidedComparisonProvider
            datasetId={null}
        >
            <>
                <GuidedComparisonHeaderStep />
                <GuidedComparisonSteps />
            </>
        </GuidedComparisonProvider>,
    );

    expect(screen.getByText("GUIDED COMPARISON")).toBeInTheDocument();
    expect(screen.queryByText("Step 1")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Upload dataset" })).not.toBeInTheDocument();
    expect(screen.queryByText("Step 3")).not.toBeInTheDocument();
    expect(getGuidedDashboardOptions).not.toHaveBeenCalled();
});

test("generates a dashboard when only one comparison column is selected", async () => {
    const singleTopicDashboard = {
        ...dashboard,
        topic_columns: ["friend_circle"],
        classification_model: {
            ...dashboard.classification_model,
            feature_importance: [{ column: "friend_circle", importance: 1 }],
        },
        comparisons: [{
            title: "friend_circle and the selected outcome",
            topic_columns: ["friend_circle"],
            points: [
                { label: "No", value: 34.3, records: 1249, outcome_count: 428 },
                { label: "Yes", value: 24, records: 3215, outcome_count: 773 },
            ],
            omitted_small_groups: 0,
        }],
        reverse_comparisons: [{
            topic_columns: ["friend_circle"],
            outcome_groups: [
                {
                    outcome_value: "No",
                    records: 3263,
                    points: [
                        { label: "No", value: 25.2, records: 821 },
                        { label: "Yes", value: 74.8, records: 2442 },
                    ],
                },
                {
                    outcome_value: "Yes",
                    records: 1201,
                    points: [
                        { label: "No", value: 35.6, records: 428 },
                        { label: "Yes", value: 64.4, records: 773 },
                    ],
                },
            ],
            omitted_small_groups: 0,
        }],
        analysis_scope: { ...options.analysis_scope, total_rows: 4464, rows_analyzed: 4464 },
    };
    getGuidedDashboardOptions.mockResolvedValue({
        ...options,
        analysis_scope: singleTopicDashboard.analysis_scope,
    });
    createGuidedDashboard.mockResolvedValue(singleTopicDashboard);

    const { container } = renderGuidedComparison(
        <GuidedComparisonProvider datasetId={5} datasetName="Student_Depression_Dataset.csv">
            <GuidedComparisonSteps />
        </GuidedComparisonProvider>,
    );

    expect(await screen.findByText("Loaded 4,464 rows. This dashboard uses the full file.")).toBeInTheDocument();
    expect(screen.getByText("Choose column to compare")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "friend_circle" }));

    const generateButton = screen.getByRole("button", { name: "Show my chart" });
    expect(generateButton).toBeEnabled();
    fireEvent.click(generateButton);

    await waitFor(() => {
        expect(createGuidedDashboard).toHaveBeenCalledWith(
            5,
            {
                outcome_column: "Depression",
                outcome_value: "Yes",
                topic_columns: ["friend_circle"],
                chart_type: "bar",
            },
            null,
        );
    });
    expect(await screen.findByRole("heading", { name: "Your dashboard" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Dashboard answer" })).toHaveTextContent(
        "Student_Depression_Dataset.csv · 4,464 rows",
    );
    expect(screen.getByRole("region", { name: "Dashboard answer" })).toHaveTextContent(
        'Depression = "Yes" was most common in No friend circle (34.3%; 428 of 1,249 records)',
    );
    expect(await screen.findByRole("region", { name: "Dashboard answer" })).toHaveTextContent("No friend circle");
    expect(screen.getAllByText("Has a friend circle").length).toBeGreaterThan(0);
    expect(screen.getByText("428 of 1,249 records")).toBeInTheDocument();
    expect(screen.getByText("The same records, grouped by the result")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Dashboard answer" })).toHaveTextContent(
        "Depression = No (3,263 records):",
    );
    expect(screen.getAllByText("Has a friend circle")).toHaveLength(3);
    expect(screen.getByText("2,442 records (74.8%)")).toBeInTheDocument();
    expect(screen.getByText(/difference is 10\.3 percentage points/)).toBeInTheDocument();
    expect(container.querySelectorAll(".guided-answer-comparison")).toHaveLength(1);
    expect(screen.getByText("View classification model results")).toBeInTheDocument();
    expect(screen.getByText(/using all 2 eligible non-identifier input columns/)).toBeInTheDocument();
    expect(screen.queryByText(/Combined groups with fewer than/)).not.toBeInTheDocument();
});

test("generates and explains circle comparisons after choosing an outcome and two topics", async () => {
    const { container } = renderGuidedComparison(
        <GuidedComparisonProvider
            datasetId={5}
        >
            <div className="workspace-main">
                <div className="workspace-topbar" />
                <GuidedComparisonHeaderStep />
                <div className="workspace-filterbar-expanded" />
                <GuidedComparisonSteps />
            </div>
        </GuidedComparisonProvider>,
    );

    const mainChildren = Array.from(container.querySelector(".workspace-main").children);
    const childIndex = (selector) => mainChildren.indexOf(container.querySelector(selector));
    expect(container.querySelectorAll(".guided-chart-choices button")).toHaveLength(10);
    expect(screen.queryByRole("button", { name: "Lollipop chart" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Radar chart" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Waffle chart" })).not.toBeInTheDocument();
    expect(childIndex(".guided-intro-step")).toBeLessThan(childIndex(".workspace-filterbar-expanded"));
    expect(childIndex(".workspace-filterbar-expanded")).toBeLessThan(childIndex(".guided-step-one"));
    expect(childIndex(".guided-step-one")).toBeLessThan(childIndex(".guided-step-two"));
    expect(childIndex(".guided-step-two")).toBeLessThan(childIndex(".guided-step-three"));
    expect(screen.getByText("Step 1")).toBeInTheDocument();
    expect(screen.getByText("Step 2")).toBeInTheDocument();
    expect(screen.getByText("Step 3")).toBeInTheDocument();
    expect(screen.queryByText("Step 4")).not.toBeInTheDocument();

    expect(await screen.findByText("Loaded 120 rows. This dashboard uses the full file.")).toBeInTheDocument();
    expect(screen.getByLabelText("Result column")).toHaveValue("Depression");
    expect(screen.getByLabelText("Which answer should be counted?")).toHaveValue("Yes");
    expect(screen.getByText(/Recommended. The easiest way to compare groups/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("checkbox", { name: "Relationship_status" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "friend_circle" }));
    expect(screen.getByRole("checkbox", { name: "Age" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Show my chart" }));

    await waitFor(() => {
        expect(createGuidedDashboard).toHaveBeenCalledWith(
            5,
            {
                outcome_column: "Depression",
                outcome_value: "Yes",
                topic_columns: ["Relationship_status", "friend_circle"],
                chart_type: "bar",
            },
            null,
        );
    });
    await screen.findByRole("region", { name: "Dashboard answer" });
    expect(screen.getByRole("heading", { name: "Your dashboard" })).toBeInTheDocument();
    const summaries = container.querySelectorAll(".guided-answer-summary");
    expect(summaries).toHaveLength(3);
    expect(summaries[0]).toHaveTextContent(/Depression = "Yes" was Single/);
    expect(screen.getAllByText(/X-axis/, { selector: "strong" })).toHaveLength(3);
    expect(screen.getAllByText(/Y-axis/, { selector: "strong" })).toHaveLength(3);
    expect(container.querySelectorAll(".guided-answer-comparison")).toHaveLength(3);
    expect(screen.getAllByText(/It does not prove what caused it/)).toHaveLength(3);
    expect(screen.getAllByText("The same records, grouped by the result")).toHaveLength(3);
    expect(screen.getByText(/combined groups with fewer than 30 records were omitted/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: "Back to dashboard" }));
    expect(await screen.findByText("Choose a chart style")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Relationship_status" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "friend_circle" }));
    fireEvent.click(screen.getByRole("button", { name: "Circle chart" }));
    fireEvent.click(screen.getByRole("button", { name: "Show my chart" }));
    await waitFor(() => {
        expect(createGuidedDashboard).toHaveBeenLastCalledWith(
            5,
            {
                outcome_column: "Depression",
                outcome_value: "Yes",
                topic_columns: ["Relationship_status", "friend_circle"],
                chart_type: "circle",
            },
            null,
        );
    });
    await screen.findByRole("heading", { name: "Your dashboard" });
    expect(screen.getByRole("img", { name: "Single: 36% (36 out of every 100 records)" })).toBeInTheDocument();
    expect(screen.getAllByRole("table", { name: "Exact comparison values" })).toHaveLength(3);

});
