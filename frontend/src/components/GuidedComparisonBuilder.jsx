import {
    createContext,
    useContext,
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";
import { Navigate } from "react-router-dom";
import {
    createGuidedDashboard,
    getGuidedDashboardOptions,
} from "../api/analysis";

const CHART_CHOICES = [
    { value: "bar", label: "Bar chart", description: "Recommended. The easiest way to compare groups side by side." },
    { value: "column", label: "Column chart", description: "Compares group results with vertical bars." },
    { value: "line", label: "Line chart", description: "Connects group results. Best for ordered groups; it does not mean time unless the groups are dates." },
    { value: "area", label: "Area chart", description: "Connects and fills results for ordered groups. The groups are not a time sequence unless they are dates." },
    { value: "pie", label: "Pie chart", description: "Compares relative group values. Slices do not represent parts of one total." },
    { value: "donut", label: "Donut chart", description: "Like a pie chart, it compares relative values—not parts of one total." },
    { value: "circle", label: "Circle chart", description: "Shows one circle per group; a fuller circle means a larger result." },
    { value: "table", label: "Number table", description: "Shows exact results and the number of records used for every group." },
    { value: "dot", label: "Dot plot", description: "Uses a dot on a scale to compare each group's result." },
    { value: "bubble", label: "Bubble chart", description: "Larger bubbles show larger relative group values." },
];

const GUIDED_CHART_COLORS = [
    "#5B21B6",
    "#C2410C",
    "#047857",
    "#B91C1C",
    "#0369A1",
    "#A21CAF",
    "#4B5563",
    "#1D4ED8",
    "#92400E",
    "#3F6212",
    "#9D174D",
    "#0F766E",
];

function formatValue(value) {
    return Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function formatAxisValue(value, metric) {
    return metric === "percentage" ? `${formatValue(value)}%` : formatValue(value);
}

function readableColumnName(name) {
    return String(name || "").replace(/[_-]+/g, " ");
}

function defaultValue(option) {
    return option?.default_value || option?.values?.[0] || "";
}

function metricText(value, metric) {
    return metric === "percentage"
        ? `${formatValue(value)}% (${Math.round(value)} out of every 100 records)`
        : `Average ${formatValue(value)}`;
}

function metricDescription(dashboard) {
    if (dashboard.metric === "percentage") {
        return `Percentage of records where ${readableColumnName(dashboard.outcome_column)} = "${dashboard.outcome_value}"`;
    }
    return `Average ${readableColumnName(dashboard.outcome_column)}`;
}

function comparisonGroupLabel(pointLabel, topicOption) {
    if (topicOption?.kind !== "boolean") return pointLabel;
    const columnName = readableColumnName(topicOption.name).toLowerCase();
    const normalizedValue = String(pointLabel).trim().toLowerCase();
    if (["no", "false", "0"].includes(normalizedValue)) return `No ${columnName}`;
    if (["yes", "true", "1"].includes(normalizedValue)) return `Has a ${columnName}`;
    return pointLabel;
}

function displayComparisonLabel(label, topicColumns, topicOptions) {
    if (topicColumns.length !== 1) return label;
    const option = topicOptions.find((column) => column.name === topicColumns[0]);
    return comparisonGroupLabel(label, option);
}

function comparisonSummary(dashboard, comparison, displayPoints) {
    const points = displayPoints || [];
    if (!points.length) return "There are no usable records in the selected groups to compare.";

    const highest = points.reduce((best, point) => point.value > best.value ? point : best);
    const lowest = points.reduce((best, point) => point.value < best.value ? point : best);
    const outcomeName = readableColumnName(dashboard.outcome_column);
    const groupDescription = (point) => (
        `${point.label} (${formatValue(point.value)}${dashboard.metric === "percentage" ? "%" : ""}`
        + `${dashboard.metric === "percentage" && Number.isFinite(point.outcome_count)
            ? `; ${formatValue(point.outcome_count)} of ${formatValue(point.records)} records`
            : `; ${formatValue(point.records)} records`})`
    );

    if (dashboard.metric === "average") {
        if (points.length === 1) {
            return `The average ${outcomeName} was ${formatValue(highest.value)} in ${groupDescription(highest)}.`;
        }
        return `The average ${outcomeName} was highest in ${groupDescription(highest)} and lowest in ${groupDescription(lowest)}.`;
    }

    const resultLabel = `${outcomeName} = "${dashboard.outcome_value}"`;
    if (points.length === 1) {
        return `${resultLabel} was ${groupDescription(highest)}. Only one group has usable records, so a group-to-group comparison is not possible.`;
    }
    if (highest.value === lowest.value) {
        return `${resultLabel} was reported at the same rate in all shown groups: ${formatValue(highest.value)}%.`;
    }
    return `${resultLabel} was most common in ${groupDescription(highest)} and least common in ${groupDescription(lowest)}. The difference is ${Math.abs(highest.value - lowest.value).toFixed(1)} percentage points.`;
}

function reverseComparisonFor(dashboard, comparison) {
    return dashboard.reverse_comparisons?.find(
        (reverse) => reverse.topic_columns.length === comparison.topic_columns.length
            && reverse.topic_columns.every((column, index) => column === comparison.topic_columns[index]),
    );
}

function chartFallbackReason(chartType, dashboard, points) {
    const hasNegativeAverage = dashboard.metric === "average"
        && points.some((point) => point.value < 0);
    if (
        hasNegativeAverage
        && ["pie", "donut", "circle", "radar", "waffle", "bubble"].includes(chartType)
    ) {
        return "signed-values";
    }
    if (
        points.length
        && ["pie", "donut"].includes(chartType)
        && points.every((point) => point.value === 0)
    ) {
        return "zero-only-values";
    }
    if (["pie", "donut"].includes(chartType) && points.length > 6) {
        return "too-many-pie-groups";
    }
    if (chartType === "radar" && (points.length < 3 || points.length > 8)) {
        return "radar-group-count";
    }
    return null;
}

function chartGuide(chartType, comparison, dashboard, usesSignedBarFallback = false) {
    if (usesSignedBarFallback) {
        return (
            <div className="guided-chart-guide">
                <p><strong>Chart adjusted:</strong> {usesSignedBarFallback === "signed-values"
                    ? "This chart style cannot show values below zero. A signed bar chart is used so the direction and distance from zero stay accurate."
                    : usesSignedBarFallback === "too-many-pie-groups"
                        ? "A pie or donut is difficult to compare with more than six groups. A ranked bar chart makes every group easier to read."
                        : usesSignedBarFallback === "zero-only-values"
                            ? "All groups have a result of zero, so pie and donut slices would imply values that are not present. A bar chart shows the zeros accurately."
                        : "A radar chart needs 3 to 8 groups to be readable. A ranked bar chart is clearer for this number of groups."}</p>
                {usesSignedBarFallback === "signed-values" && (
                    <p><strong>How to read it:</strong> The center line is zero. Bars extending left are negative; bars extending right are positive.</p>
                )}
            </div>
        );
    }

    const groupNames = comparison.topic_columns.map(readableColumnName).join(" + ");
    const result = metricDescription(dashboard);
    const axisText = {
        bar: [
            { label: "X-axis (left to right)", value: result },
            { label: "Y-axis (one row per group)", value: groupNames },
        ],
        column: [
            { label: "X-axis (along the bottom)", value: groupNames },
            { label: "Y-axis (bottom to top)", value: result },
        ],
        line: [
            { label: "X-axis (along the bottom)", value: groupNames },
            { label: "Y-axis (bottom to top)", value: result },
        ],
        area: [
            { label: "X-axis (along the bottom)", value: groupNames },
            { label: "Y-axis (bottom to top)", value: result },
        ],
        lollipop: [
            { label: "X-axis (left to right)", value: result },
            { label: "Y-axis (one row per group)", value: groupNames },
        ],
        dot: [
            { label: "X-axis (left to right)", value: result },
            { label: "Y-axis (one row per group)", value: groupNames },
        ],
    }[chartType];
    const noAxisDescription = {
        pie: "No X/Y axes. Each slice is a group; slice size shows its relative result.",
        donut: "No X/Y axes. Each slice is a group; slice size shows its relative result.",
        circle: "No X/Y axes. Each circle is a group; the filled part shows its result.",
        table: "No X/Y axes. Each row is a group; the columns show its result and records used.",
        radar: "No X/Y axes. Each spoke is a group; distance from the center shows its relative result.",
        waffle: "No X/Y axes. Each row is a group; filled squares show its relative result.",
        bubble: "No X/Y axes. Each bubble is a group; its size shows its relative result.",
    }[chartType];
    const instructions = CHART_CHOICES.find((choice) => choice.value === chartType)?.description;

    return (
        <div className="guided-chart-guide">
            {axisText ? axisText.map((axis) => (
                <p key={axis.label}><strong>{axis.label}:</strong> {axis.value}</p>
            )) : <p><strong>Axes:</strong> {noAxisDescription}</p>}
            <p><strong>How to read it:</strong> {instructions}</p>
        </div>
    );
}

function ComparisonDataTable({ points, dashboard }) {
    const resultHeading = dashboard.metric === "percentage"
        ? `% with ${readableColumnName(dashboard.outcome_column)} = "${dashboard.outcome_value}"`
        : `Average ${readableColumnName(dashboard.outcome_column)}`;

    return (
        <div className="guided-exact-values">
            <h4>Exact values</h4>
            <p>Each row shows the group, its result, and how many records were included.</p>
            <div className="guided-table-wrap">
                <table className="guided-result-table" aria-label="Exact comparison values">
                    <thead>
                        <tr><th>Group</th><th>{resultHeading}</th><th>Records used</th></tr>
                    </thead>
                    <tbody>{points.map((point) => (
                        <tr key={point.label}>
                            <th scope="row">{point.label}</th>
                            <td>{metricText(point.value, dashboard.metric)}</td>
                            <td>{formatValue(point.records)}</td>
                        </tr>
                    ))}</tbody>
                </table>
            </div>
        </div>
    );
}

function GuidedClassificationResults({ dashboard }) {
    const model = dashboard.classification_model;
    if (!model) return null;

    const modelFeatures = model.feature_columns || dashboard.topic_columns;
    const usesAllEligibleFeatures = Array.isArray(model.feature_columns);
    const features = modelFeatures.map(readableColumnName).join(", ");

    return (
        <section className="guided-classification-results" aria-label="Classification results">
            <div>
                <h3>Classification for the selected outcome</h3>
                {model.available && (
                    <>
                        <p>
                            Predicting <strong>{readableColumnName(dashboard.outcome_column)}</strong>
                            {" "}{usesAllEligibleFeatures
                                ? `using all ${modelFeatures.length} eligible non-identifier input columns.`
                                : `using only the selected column${modelFeatures.length > 1 ? "s" : ""}: ${features}.`}
                        </p>
                        {usesAllEligibleFeatures && <details className="guided-classification-inputs">
                            <summary>View model input columns</summary>
                            <ul>{modelFeatures.map((column) => (
                                <li key={column}>{readableColumnName(column)}</li>
                            ))}</ul>
                        </details>}
                    </>
                )}
                {model.available && usesAllEligibleFeatures && (
                    <>
                        <p className="guided-classification-note">
                            Exclude fields created after, or directly derived from, the outcome to avoid data leakage.
                        </p>
                    </>
                )}
            </div>
            {!model.available ? (
                <p className="guided-classification-unavailable" role="status">
                    Classification is unavailable: {model.reason}
                </p>
            ) : (
                <>
                    <p className="guided-classification-note">
                        Scores are measured on records held out from training. They describe this dataset, not guaranteed future results.
                    </p>
                    <div className="guided-classification-metrics">
                        <article><span>Accuracy</span><strong>{(Number(model.accuracy) * 100).toFixed(1)}%</strong></article>
                        <article><span>Precision</span><strong>{(Number(model.precision_weighted) * 100).toFixed(1)}%</strong></article>
                        <article><span>Recall</span><strong>{(Number(model.recall_weighted) * 100).toFixed(1)}%</strong></article>
                        <article>
                            <span>Records tested</span>
                            <strong>{formatValue(model.test_records)}</strong>
                            <small>{formatValue(model.train_records)} used to train</small>
                        </article>
                    </div>
                    <div className="guided-classification-details">
                        <article>
                            <h4>Confusion matrix</h4>
                            <p>Rows are the actual result; columns are what the model predicted.</p>
                            <div className="guided-table-wrap">
                                <table className="guided-classification-table" aria-label="Classification confusion matrix">
                                    <thead>
                                        <tr>
                                            <th>Actual / predicted</th>
                                            {model.classes.map((label) => <th key={label}>{label}</th>)}
                                        </tr>
                                    </thead>
                                    <tbody>
                                        {model.classes.map((label, rowIndex) => (
                                            <tr key={label}>
                                                <th scope="row">{label}</th>
                                                {model.confusion_matrix[rowIndex].map((value, columnIndex) => (
                                                    <td key={`${rowIndex}-${columnIndex}`}>{formatValue(value)}</td>
                                                ))}
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        </article>
                        <article>
                            <h4>Predictor importance</h4>
                            <p>Relative influence among model inputs; this does not prove cause.</p>
                            <ul>
                                {model.feature_importance.map((item) => (
                                    <li key={item.column}>
                                        <span>{readableColumnName(item.column)}</span>
                                        <strong>{(Number(item.importance) * 100).toFixed(1)}%</strong>
                                    </li>
                                ))}
                            </ul>
                        </article>
                    </div>
                </>
            )}
        </section>
    );
}

function ReverseComparisonDistribution({ reverse, dashboard, topicOptions }) {
    if (!reverse?.outcome_groups?.length) return null;

    const topicName = reverse.topic_columns.map(readableColumnName).join(" + ");

    return (
        <div className="guided-answer-reverse">
            <h4>The same records, grouped by the result</h4>
            <p>Among records with each result, these are the comparison groups. Percentages use that result group as the total.</p>
            {reverse.outcome_groups.map((group) => (
                <div className="guided-answer-reverse-group" key={group.outcome_value}>
                    <p>
                        <strong>{readableColumnName(dashboard.outcome_column)} = {group.outcome_value}</strong>
                        {" "}({formatValue(group.records)} records):
                    </p>
                    <ul>
                        {group.points.map((point) => (
                            <li key={point.label}>
                                <span>
                                    {reverse.topic_columns.length === 1
                                        && topicOptions.find((option) => option.name === reverse.topic_columns[0])?.kind === "boolean"
                                        ? displayComparisonLabel(
                                            point.label,
                                            reverse.topic_columns,
                                            topicOptions,
                                        )
                                        : `${topicName} = ${displayComparisonLabel(
                                        point.label,
                                        reverse.topic_columns,
                                        topicOptions,
                                        )}`}
                                </span>
                                <strong>{formatValue(point.records)} records ({formatValue(point.value)}%)</strong>
                            </li>
                        ))}
                    </ul>
                </div>
            ))}
            {reverse.omitted_small_groups > 0 && (
                <p className="guided-answer-reverse-note">
                    {reverse.omitted_small_groups} small combined groups were omitted from this view.
                </p>
            )}
        </div>
    );
}

export function GuidedComparisonAnswers({ datasetName, scope, dashboard, topicOptions, chartType }) {
    const chart = CHART_CHOICES.find((choice) => choice.value === chartType);
    const resultLabel = dashboard.outcome_value === null
        ? `Average ${readableColumnName(dashboard.outcome_column)}`
        : `${readableColumnName(dashboard.outcome_column)} = ${dashboard.outcome_value}`;
    const comparedBy = dashboard.topic_columns.map(readableColumnName).join(", ");
    const rowSummary = scope?.sampled
        ? `${formatValue(scope.rows_analyzed)} sampled from ${formatValue(scope.total_rows)} rows`
        : `${formatValue(scope?.total_rows || scope?.rows_analyzed || 0)} rows`;

    return (
        <section className="guided-answer-panel" aria-label="Dashboard answer">
            <p className="guided-answer-dataset">{datasetName || "Selected dataset"} · {rowSummary}</p>
            <div className="guided-answer-selections">
                <span>Result: {resultLabel}</span>
                <span>Compare by: {comparedBy}</span>
                <span>{chart?.label}</span>
            </div>
            {dashboard.comparisons.map((comparison, index) => {
                const points = [...comparison.points]
                    .sort((left, right) => right.value - left.value)
                    .map((point) => ({
                        ...point,
                        label: displayComparisonLabel(
                            point.label,
                            comparison.topic_columns,
                            topicOptions,
                        ),
                    }));
                const displayComparison = { ...comparison, points };
                const comparisonName = comparison.topic_columns
                    .map(readableColumnName)
                    .join(" + ");
                const isCombinedComparison = comparison.topic_columns.length > 1;
                const fallbackReason = chartFallbackReason(chartType, dashboard, points);

                return (
                    <article
                        className={`guided-answer-comparison${isCombinedComparison ? " guided-combined-comparison" : ""}`}
                        key={`${comparison.title}-${index}`}
                    >
                        <header className="guided-comparison-heading">
                            <span className="guided-comparison-kicker">
                                {isCombinedComparison ? "COMBINED VIEW" : "SINGLE-COLUMN VIEW"}
                            </span>
                            <h3>
                                {isCombinedComparison
                                    ? `Combined comparison: ${comparisonName}`
                                    : `Comparison by ${comparisonName}`}
                            </h3>
                        </header>
                        <div className="guided-answer-summary-card">
                            <span>What the data shows</span>
                            <p className="guided-answer-summary">
                                {comparisonSummary(dashboard, comparison, points)}
                            </p>
                        </div>
                        <ComparisonChart
                            comparison={displayComparison}
                            dashboard={dashboard}
                            chartType={chartType}
                            fallbackReason={fallbackReason}
                        />
                        <div className="guided-chart-reading">
                            {chartGuide(chartType, displayComparison, dashboard, fallbackReason)}
                        </div>
                        {chartType !== "bar" && chartType !== "table" && (
                            <ComparisonDataTable points={points} dashboard={dashboard} />
                        )}
                        <ReverseComparisonDistribution
                            reverse={reverseComparisonFor(dashboard, comparison)}
                            dashboard={dashboard}
                            topicOptions={topicOptions}
                        />
                        <p className="guided-answer-reading">
                            <strong>Important:</strong> This describes a pattern in these records. It does not prove what caused it.
                        </p>
                        {comparison.topic_columns.length > 1 && comparison.omitted_small_groups > 0 && (
                            <p className="guided-combined-note">
                                {comparison.omitted_small_groups} combined groups with fewer than {dashboard.minimum_group_size} records were omitted.
                            </p>
                        )}
                    </article>
                );
            })}
            {dashboard.classification_model && (
                <details className="guided-classification-details-collapsible">
                    <summary>View classification model results</summary>
                    <GuidedClassificationResults dashboard={dashboard} />
                </details>
            )}
        </section>
    );
}

function ComparisonChart({ comparison, dashboard, chartType, fallbackReason }) {
    const points = comparison.points || [];
    const minimum = dashboard.metric === "percentage"
        ? 0
        : Math.min(0, ...points.map((point) => point.value));
    const maximum = dashboard.metric === "percentage"
        ? 100
        : Math.max(0, ...points.map((point) => point.value));
    const range = maximum - minimum || 1;
    const zeroPosition = (0 - minimum) / range * 100;
    const position = (value) => Math.max(0, Math.min(100, (value - minimum) / range * 100));
    const magnitude = (value) => Math.abs(value) / range * 100;
    const scaleTicks = [0, 0.25, 0.5, 0.75, 1].map((fraction) => (
        formatAxisValue(minimum + range * fraction, dashboard.metric)
    ));

    const barChart = (
        <div className="guided-bar-list">
            {points.map((point) => {
                const pointPosition = position(point.value);
                const start = point.value < 0 ? pointPosition : zeroPosition;
                return (
                    <div className="guided-bar-row" key={point.label}>
                        <div className="guided-bar-label">
                            <span>{point.label}</span>
                            <strong>{dashboard.metric === "percentage"
                                ? `${formatValue(point.value)}%`
                                : metricText(point.value, dashboard.metric)}</strong>
                        </div>
                        <div
                            className={`guided-bar-track${minimum < 0 ? " is-signed" : ""}`}
                            style={{ "--guided-zero-position": `${zeroPosition}%` }}
                            aria-hidden="true"
                        >
                            <span style={{
                                left: `${start}%`,
                                width: `${magnitude(point.value)}%`,
                            }} />
                        </div>
                        <small>
                            {dashboard.metric === "percentage" && Number.isFinite(point.outcome_count)
                                ? `${formatValue(point.outcome_count)} of ${formatValue(point.records)} records`
                                : `${formatValue(point.records)} records`}
                        </small>
                    </div>
                );
            })}
            <div className="guided-chart-scale" aria-hidden="true">
                {scaleTicks.map((tick, index) => <span key={`${index}-${tick}`}>{tick}</span>)}
            </div>
        </div>
    );

    const groupLegend = (
        <ul className="guided-chart-legend">
            {points.map((point, index) => (
                <li key={point.label}>
                    <span
                        className="guided-chart-legend-swatch"
                        style={{ backgroundColor: GUIDED_CHART_COLORS[index % GUIDED_CHART_COLORS.length] }}
                    />
                    <span>{point.label}</span>
                    <strong>{metricText(point.value, dashboard.metric)} · {formatValue(point.records)} records</strong>
                </li>
            ))}
        </ul>
    );

    if (!points.length) {
        return <p className="guided-chart-empty">There are no groups with usable values to display.</p>;
    }

    if (fallbackReason) {
        return <div className="guided-chart-fallback">{barChart}</div>;
    }

    if (chartType === "table") {
        return <ComparisonDataTable points={points} dashboard={dashboard} />;
    }

    if (chartType === "column") {
        return (
            <div className="guided-column-chart" role="img" aria-label="Column chart comparing group values">
                {points.map((point, index) => (
                    <div className="guided-column-item" key={point.label}>
                        <strong>{dashboard.metric === "percentage"
                            ? `${formatValue(point.value)}%`
                            : metricText(point.value, dashboard.metric)}</strong>
                        <span
                            className={`guided-column-track${minimum < 0 ? " is-signed" : ""}`}
                            style={{ "--guided-zero-position": `${zeroPosition}%` }}
                        >
                            <span
                                style={{
                                    "--guided-bar-height": `${magnitude(point.value)}%`,
                                    "--guided-bar-bottom": `${point.value < 0
                                        ? zeroPosition - magnitude(point.value)
                                        : zeroPosition}%`,
                                    backgroundColor: GUIDED_CHART_COLORS[index % GUIDED_CHART_COLORS.length],
                                }}
                            />
                        </span>
                        <span className="guided-column-label">{point.label}</span>
                    </div>
                ))}
            </div>
        );
    }

    if (chartType === "line" || chartType === "area") {
        const width = 700;
        const height = 250;
        const left = 64;
        const right = width - 20;
        const top = 20;
        const bottom = height - 24;
        const minValue = minimum;
        const maxValue = maximum;
        const valueRange = range;
        const xPosition = (index) => points.length === 1
            ? width / 2
            : left + (right - left) * index / (points.length - 1);
        const yPosition = (value) => bottom - ((value - minValue) / valueRange) * (bottom - top);
        const coordinates = points.map((point, index) => ({
            x: xPosition(index),
            y: yPosition(point.value),
        }));
        const linePoints = coordinates.map(({ x, y }) => `${x},${y}`).join(" ");
        const baseline = yPosition(0);
        const areaPoints = `${linePoints} ${coordinates[coordinates.length - 1].x},${baseline} ${coordinates[0].x},${baseline}`;

        return (
            <div className="guided-line-chart">
                <svg
                    className="guided-chart-svg"
                    viewBox={`0 0 ${width} ${height}`}
                    role="img"
                    aria-label={`${chartType === "area" ? "Area" : "Line"} chart comparing group values`}
                >
                    {[0, 0.5, 1].map((fraction) => {
                        const y = top + (bottom - top) * fraction;
                        const value = maxValue - valueRange * fraction;
                        return <g key={fraction}>
                            <line className="guided-chart-gridline" x1={left} x2={right} y1={y} y2={y} />
                            <text className="guided-chart-axis-label" x={left - 8} y={y + 4} textAnchor="end">
                                {formatAxisValue(value, dashboard.metric)}
                            </text>
                        </g>;
                    })}
                    {chartType === "area" && <polygon className="guided-area-fill" points={areaPoints} />}
                    <polyline className="guided-line-stroke" points={linePoints} />
                    {coordinates.map(({ x, y }, index) => (
                        <circle
                            className="guided-line-point"
                            key={points[index].label}
                            cx={x}
                            cy={y}
                            r="5"
                        />
                    ))}
                </svg>
                {points.length <= 6 && (
                    <div
                        className={`guided-line-category-labels${points.length === 1 ? " is-single" : ""}`}
                        style={{
                            gridTemplateColumns: points.length === 1
                                ? "1fr"
                                : points.length === 2
                                    ? "0.5fr 0.5fr"
                                    : `0.5fr repeat(${points.length - 2}, minmax(0, 1fr)) 0.5fr`,
                        }}
                    >
                        {points.map((point) => <span key={point.label}>{point.label}</span>)}
                    </div>
                )}
                {groupLegend}
            </div>
        );
    }

    if (chartType === "pie" || chartType === "donut") {
        const radius = chartType === "donut" ? 38 : 25;
        const strokeWidth = chartType === "donut" ? 24 : 50;
        const circumference = 2 * Math.PI * radius;
        const totalMagnitude = points.reduce((total, point) => total + Math.abs(point.value), 0);
        let strokeOffset = 0;
        const slices = points.map((point) => {
            const share = totalMagnitude
                ? Math.abs(point.value) / totalMagnitude
                : 1 / points.length;
            const dashLength = share * circumference;
            const slice = { point, dashLength, strokeOffset };
            strokeOffset += dashLength;
            return slice;
        });

        return (
            <div className="guided-pie-chart">
                <svg
                    className="guided-pie-svg"
                    viewBox="0 0 120 120"
                    role="img"
                    aria-label={`${chartType === "donut" ? "Donut" : "Pie"} chart showing relative group values`}
                >
                    <circle
                        className="guided-pie-background"
                        cx="60"
                        cy="60"
                        r={radius}
                        fill="none"
                        strokeWidth={strokeWidth}
                    />
                    <g transform="rotate(-90 60 60)">
                        {slices.map(({ point, dashLength, strokeOffset }, index) => (
                            <circle
                                key={point.label}
                                cx="60"
                                cy="60"
                                r={radius}
                                fill="none"
                                stroke={GUIDED_CHART_COLORS[index % GUIDED_CHART_COLORS.length]}
                                strokeWidth={strokeWidth}
                                strokeDasharray={`${dashLength} ${circumference - dashLength}`}
                                strokeDashoffset={-strokeOffset}
                            />
                        ))}
                    </g>
                    {chartType === "donut" && <text className="guided-donut-label" x="60" y="64" textAnchor="middle">Relative</text>}
                </svg>
                {groupLegend}
            </div>
        );
    }

    if (chartType === "circle") {
        return (
            <div className="guided-circle-grid">
                {points.map((point, index) => (
                    <div className="guided-circle-item" key={point.label}>
                        <span
                            className="guided-circle"
                            style={{
                                "--guided-amount": `${position(point.value)}%`,
                                "--guided-series-color": GUIDED_CHART_COLORS[index % GUIDED_CHART_COLORS.length],
                            }}
                            role="img"
                            aria-label={`${point.label}: ${metricText(point.value, dashboard.metric)}`}
                        >
                            <strong>{formatValue(point.value)}</strong>
                        </span>
                        <strong>{point.label}</strong>
                        <span>{metricText(point.value, dashboard.metric)}</span>
                        <small>
                            {dashboard.metric === "percentage" && Number.isFinite(point.outcome_count)
                                ? `${formatValue(point.outcome_count)} of ${formatValue(point.records)} records`
                                : `${formatValue(point.records)} records`}
                        </small>
                    </div>
                ))}
            </div>
        );
    }

    if (chartType === "lollipop" || chartType === "dot") {
        return (
            <div className={chartType === "lollipop" ? "guided-lollipop-list" : "guided-dot-list"}>
                {points.map((point) => (
                    <div className="guided-position-row" key={point.label}>
                        <span className="guided-position-label">{point.label}</span>
                        <span
                            className={`guided-position-track${minimum < 0 ? " is-signed" : ""}`}
                            style={{
                                "--guided-position": `${position(point.value)}%`,
                                "--guided-zero-position": `${zeroPosition}%`,
                                "--guided-stem-start": `${Math.min(position(point.value), zeroPosition)}%`,
                                "--guided-stem-size": `${magnitude(point.value)}%`,
                            }}
                        >
                            {chartType === "lollipop" && <span className="guided-position-stem" />}
                            <span className="guided-position-marker" />
                        </span>
                        <strong>{metricText(point.value, dashboard.metric)}</strong>
                    </div>
                ))}
                <div className="guided-position-scale" aria-hidden="true">
                    {scaleTicks.map((tick, index) => <span key={`${index}-${tick}`}>{tick}</span>)}
                </div>
            </div>
        );
    }

    if (chartType === "radar") {
        const center = 110;
        const radius = 78;
        const coordinates = points.map((point, index) => {
            const angle = -Math.PI / 2 + (2 * Math.PI * index / points.length);
            const pointRadius = radius * position(point.value) / 100;
            return {
                x: center + Math.cos(angle) * pointRadius,
                y: center + Math.sin(angle) * pointRadius,
                axisX: center + Math.cos(angle) * radius,
                axisY: center + Math.sin(angle) * radius,
            };
        });

        return (
            <div className="guided-radar-chart">
                <svg className="guided-radar-svg" viewBox="0 0 220 220" role="img" aria-label="Radar chart comparing relative group values">
                    {[0.33, 0.66, 1].map((scale) => (
                        <circle className="guided-radar-grid" key={scale} cx={center} cy={center} r={radius * scale} />
                    ))}
                    <text className="guided-radar-scale-label" x={center} y={center - radius - 4} textAnchor="middle">
                        {formatAxisValue(maximum, dashboard.metric)}
                    </text>
                    <text className="guided-radar-scale-label" x={center} y={center - radius * 0.66 - 4} textAnchor="middle">
                        {formatAxisValue(maximum * 0.66, dashboard.metric)}
                    </text>
                    {coordinates.map(({ axisX, axisY }, index) => (
                        <line className="guided-radar-axis" key={points[index].label} x1={center} y1={center} x2={axisX} y2={axisY} />
                    ))}
                    {coordinates.length > 2 && (
                        <polygon
                            className="guided-radar-shape"
                            points={coordinates.map(({ x, y }) => `${x},${y}`).join(" ")}
                        />
                    )}
                    {coordinates.map(({ x, y }, index) => (
                        <circle className="guided-radar-point" key={points[index].label} cx={x} cy={y} r="4" />
                    ))}
                </svg>
                {groupLegend}
            </div>
        );
    }

    if (chartType === "waffle") {
        return (
            <div className="guided-waffle-list">
                {points.map((point, index) => {
                    const filledSquares = Math.round(position(point.value) / 10);
                    return (
                        <div className="guided-waffle-row" key={point.label}>
                            <strong>{point.label}</strong>
                            <span className="guided-waffle-squares" aria-label={`${filledSquares} of 10 squares`}>
                                {Array.from({ length: 10 }, (_, square) => (
                                    <span
                                        className={square < filledSquares ? "is-filled" : ""}
                                        key={square}
                                        style={{ "--guided-series-color": GUIDED_CHART_COLORS[index % GUIDED_CHART_COLORS.length] }}
                                    />
                                ))}
                            </span>
                            <span>{metricText(point.value, dashboard.metric)}</span>
                        </div>
                    );
                })}
            </div>
        );
    }

    if (chartType === "bubble") {
        return (
            <div className="guided-bubble-grid">
                {points.map((point, index) => {
                    const diameter = Math.max(14, Math.sqrt(position(point.value) / 100) * 112);
                    return (
                        <div className="guided-bubble-item" key={point.label}>
                            <span
                                className="guided-bubble"
                                role="img"
                                aria-label={`${point.label}: ${metricText(point.value, dashboard.metric)}`}
                                style={{
                                    width: `${diameter}px`,
                                    height: `${diameter}px`,
                                    backgroundColor: GUIDED_CHART_COLORS[index % GUIDED_CHART_COLORS.length],
                                }}
                            >
                                {formatValue(point.value)}
                            </span>
                            <strong>{point.label}</strong>
                            <small>{metricText(point.value, dashboard.metric)}</small>
                        </div>
                    );
                })}
            </div>
        );
    }

    return barChart;
}

const GuidedComparisonContext = createContext(null);

export function GuidedComparisonProvider({
    datasetId,
    datasetName,
    children,
}) {
    const [options, setOptions] = useState(null);
    const [outcomeColumn, setOutcomeColumn] = useState("");
    const [outcomeValue, setOutcomeValue] = useState("");
    const [topicColumns, setTopicColumns] = useState([]);
    const [chartType, setChartType] = useState("bar");
    const [dashboard, setDashboard] = useState(null);
    const [isLoading, setIsLoading] = useState(true);
    const [isGenerating, setIsGenerating] = useState(false);
    const [error, setError] = useState("");
    const requestVersion = useRef(0);

    useEffect(() => {
        let isCurrent = true;
        const currentRequestVersion = ++requestVersion.current;
        setOptions(null);
        setDashboard(null);
        setOutcomeColumn("");
        setOutcomeValue("");
        setTopicColumns([]);
        setError("");
        setIsGenerating(false);

        if (!datasetId) {
            setIsLoading(false);
            return () => {
                isCurrent = false;
                requestVersion.current += 1;
            };
        }

        setIsLoading(true);

        getGuidedDashboardOptions(
            datasetId,
            window.localStorage.getItem("adp-access-token"),
        ).then((result) => {
            if (!isCurrent) return;
            setOptions(result);
            const initialOutcome = result.columns.find(
                (column) => column.name === result.default_outcome_column,
            ) || result.columns.find((column) => column.can_be_outcome);
            setOutcomeColumn(initialOutcome?.name || "");
            setOutcomeValue(defaultValue(initialOutcome));
        }).catch((loadError) => {
            if (isCurrent) {
                setError(loadError.message || "The guided dashboard options could not be loaded.");
            }
        }).finally(() => {
            if (isCurrent) setIsLoading(false);
        });

        return () => {
            isCurrent = false;
            requestVersion.current = Math.max(
                requestVersion.current,
                currentRequestVersion + 1,
            );
        };
    }, [datasetId]);

    const outcomeOptions = useMemo(
        () => options?.columns.filter((column) => column.can_be_outcome) || [],
        [options],
    );
    const selectedOutcome = outcomeOptions.find((column) => column.name === outcomeColumn);
    const topicOptions = useMemo(
        () => options?.columns.filter(
            (column) => column.can_be_topic && column.name !== outcomeColumn,
        ) || [],
        [options, outcomeColumn],
    );

    const selectOutcome = (event) => {
        const next = outcomeOptions.find((column) => column.name === event.target.value);
        setOutcomeColumn(event.target.value);
        setOutcomeValue(defaultValue(next));
        setTopicColumns([]);
        setDashboard(null);
    };

    const generateDashboard = async () => {
        if (topicColumns.length < 1 || topicColumns.length > 2 || !outcomeColumn) return;
        const currentRequestVersion = requestVersion.current;
        setIsGenerating(true);
        setError("");
        try {
            const result = await createGuidedDashboard(
                datasetId,
                {
                    outcome_column: outcomeColumn,
                    outcome_value: selectedOutcome?.values.length ? outcomeValue : null,
                    topic_columns: topicColumns,
                    chart_type: chartType,
                },
                window.localStorage.getItem("adp-access-token"),
            );
            if (requestVersion.current === currentRequestVersion) {
                setDashboard(result);
            }
        } catch (generationError) {
            if (requestVersion.current === currentRequestVersion) {
                setError(generationError.message || "The dashboard could not be generated.");
            }
        } finally {
            if (requestVersion.current === currentRequestVersion) setIsGenerating(false);
        }
    };

    const hasEnoughChoices = outcomeOptions.length > 0 && topicOptions.length >= 1;
    const scope = options?.analysis_scope;

    return (
        <GuidedComparisonContext.Provider value={{
            datasetId,
            datasetName,
            options,
            outcomeOptions,
            selectedOutcome,
            outcomeColumn,
            outcomeValue,
            topicOptions,
            topicColumns,
            chartType,
            dashboard,
            isLoading,
            isGenerating,
            error,
            scope,
            hasEnoughChoices,
            selectOutcome,
            setOutcomeValue,
            setTopicColumns,
            setDashboard,
            setChartType,
            generateDashboard,
        }}>
            {dashboard ? (
                <Navigate
                    to="/dashboard/results"
                    state={{
                        datasetId,
                        datasetName,
                        dashboard,
                        scope: dashboard.analysis_scope || options?.analysis_scope,
                        topicOptions,
                        chartType,
                    }}
                />
            ) : children}
        </GuidedComparisonContext.Provider>
    );
}

function useGuidedComparison() {
    return useContext(GuidedComparisonContext);
}

export function GuidedComparisonHeaderStep() {
    const guided = useGuidedComparison();
    if (!guided) return null;

    return (
        <section className="guided-dashboard-builder guided-intro-step" aria-labelledby="guided-dashboard-title">
            <header className="guided-dashboard-heading">
                <div>
                    <p className="guided-eyebrow">GUIDED COMPARISON</p>
                    <h2 id="guided-dashboard-title">Turn your file into a simple dashboard</h2>
                    <p>Choose an outcome, compare two topics, and see what the numbers show.</p>
                </div>
            </header>
        </section>
    );
}

export function GuidedComparisonSteps() {
    const guided = useGuidedComparison();
    if (!guided?.datasetId) return null;
    const selectedChart = CHART_CHOICES.find((choice) => choice.value === guided.chartType);

    return (
        <>
            <section className="guided-step guided-step-one">
                <span className="guided-step-number">Step 1</span>
                <h3>Choose the result you want to understand</h3>
                <p className="guided-helper">The result (outcome) is the answer or number you want to compare between groups.</p>
                <label htmlFor={`guided-outcome-${guided.datasetId}`}>Result column</label>
                <select
                    id={`guided-outcome-${guided.datasetId}`}
                    value={guided.outcomeColumn}
                    onChange={guided.selectOutcome}
                    disabled={guided.isLoading || guided.outcomeOptions.length === 0}
                >
                    {guided.outcomeOptions.map((column) => (
                        <option key={column.name} value={column.name}>{column.name}</option>
                    ))}
                </select>
                {guided.selectedOutcome?.values.length > 0 && (
                    <>
                        <label htmlFor={`guided-value-${guided.datasetId}`}>Which answer should be counted?</label>
                        <select
                            id={`guided-value-${guided.datasetId}`}
                            value={guided.outcomeValue}
                            onChange={(event) => {
                                guided.setOutcomeValue(event.target.value);
                                guided.setDashboard(null);
                            }}
                            disabled={guided.isLoading || !guided.selectedOutcome?.values.length}
                        >
                            {guided.selectedOutcome.values.map((value) => (
                                <option key={value} value={value}>Count “{value}”</option>
                            ))}
                        </select>
                        <p className="guided-helper">For each group, the chart shows the percentage of records with this answer. For example, 36% means 36 out of every 100 records.</p>
                    </>
                )}
                {guided.selectedOutcome && guided.selectedOutcome.values.length === 0 && (
                    <p className="guided-helper">This is a number, so the chart compares the average value in each group.</p>
                )}
            </section>

            <section className="guided-step guided-step-two">
                <span className="guided-step-number">Step 2</span>
                <h3>Choose column to compare</h3>
                <p className="guided-helper">Choose one column for a simple comparison, or a second column to also compare combinations of both.</p>
                <p className="guided-helper">For column, line, and area charts, groups are on the X-axis and the result is on the Y-axis. Horizontal charts put the result on X and groups on Y.</p>
                <p className="guided-helper">{guided.topicColumns.length} of 2 columns selected; one is enough.</p>
                <div className="guided-topic-list">
                    {guided.topicOptions.map((column) => (
                        <label key={column.name}>
                            <input
                                type="checkbox"
                                checked={guided.topicColumns.includes(column.name)}
                                disabled={!guided.topicColumns.includes(column.name) && guided.topicColumns.length >= 2}
                                onChange={() => {
                                    guided.setDashboard(null);
                                    guided.setTopicColumns((selected) => {
                                        if (selected.includes(column.name)) {
                                            return selected.filter((item) => item !== column.name);
                                        }
                                        return selected.length < 2
                                            ? [...selected, column.name]
                                            : selected;
                                    });
                                }}
                            />
                            {column.name}
                        </label>
                    ))}
                </div>
            </section>

            <section className="guided-step guided-step-three">
                <span className="guided-step-number">Step 3</span>
                <h3>Choose a chart style</h3>
                <p className="guided-helper">The chart style changes how the same results look, not how they are calculated. Bar chart is recommended for the easiest comparison.</p>
                <div className="guided-chart-choices" role="group" aria-label="Chart style">
                    {CHART_CHOICES.map((choice) => (
                        <button
                            type="button"
                            key={choice.value}
                            aria-pressed={guided.chartType === choice.value}
                            aria-describedby={`guided-chart-description-${guided.datasetId}`}
                            onClick={() => guided.setChartType(choice.value)}
                        >
                            {choice.label}
                        </button>
                    ))}
                </div>
                <p className="guided-chart-choice-note" id={`guided-chart-description-${guided.datasetId}`} aria-live="polite">
                    <strong>{selectedChart?.label}:</strong> {selectedChart?.description}
                </p>
                <button
                    className="guided-generate-button"
                    type="button"
                    onClick={guided.generateDashboard}
                    disabled={guided.isLoading || guided.isGenerating || !guided.hasEnoughChoices || guided.topicColumns.length < 1}
                >
                    {guided.isGenerating ? "Making your dashboard…" : "Show my chart"}
                </button>
            </section>

            <div className="guided-results" aria-live="polite">
                {guided.isLoading && <p className="guided-status" role="status">Loading choices for this dataset…</p>}
                {!guided.isLoading && !guided.error && !guided.hasEnoughChoices && (
                    <p className="guided-status" role="status">
                        This file needs an outcome and at least one usable topic. Choose a dataset with more groupable columns.
                    </p>
                )}
                {guided.error && <p className="guided-error" role="alert">{guided.error}</p>}
                {guided.scope && !guided.dashboard && (
                    <p className="guided-scope-note" role="note">
                        {guided.scope.sampled
                            ? `Using a ${formatValue(guided.scope.rows_analyzed)}-row sample from ${formatValue(guided.scope.total_rows)} rows. Results may differ from the full file.`
                            : `Loaded ${formatValue(guided.scope.rows_analyzed)} rows. This dashboard uses the full file.`}
                    </p>
                )}
                {guided.dashboard && (
                    <GuidedComparisonAnswers
                        datasetName={guided.datasetName}
                        scope={guided.scope}
                        dashboard={guided.dashboard}
                        topicOptions={guided.topicOptions}
                        chartType={guided.chartType}
                    />
                )}
            </div>
        </>
    );
}
