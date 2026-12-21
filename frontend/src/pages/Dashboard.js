import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { analyzeDatasetInBackground } from "../api/analysis";
import { API_BASE_URL, apiRequest } from "../api/client";
import { runAnalysisJob } from "../api/analysis";
import GuidedDashboard from "./GuidedDashboard";

const DASHBOARD_WIDGETS = [
    { id: "custom-chart", label: "Custom X/Y chart" },
    { id: "value-distribution", label: "Category breakdown" },
    { id: "numeric-profile", label: "Numeric distribution" },
    { id: "missing-values", label: "Missing values" },
    { id: "column-overview", label: "Column overview" },
    { id: "insights", label: "Dataset insights" },
    { id: "data-quality", label: "Data quality checks" },
];

function defaultLayout(title = "Dataset dashboard") {
    return {
        title,
        visible_widgets: ["custom-chart", "value-distribution", "numeric-profile"],
        category_column: null,
        numeric_column: null,
        x_axis_column: null,
        y_axis_column: null,
        series_column: null,
        distribution_chart: "bar",
        axis_chart_type: "bar",
        stacked_chart: "none",
        aggregation: "sum",
        axis_aggregation: "sum",
    };
}

function normalizeDashboardLayout(layout) {
    const visibleWidgets = layout.visible_widgets || DASHBOARD_WIDGETS.map((widget) => widget.id);
    return {
        ...layout,
        visible_widgets: [...new Set(visibleWidgets.map((widget) => widget === "correlations" ? "data-quality" : widget))],
    };
}

function getQualityScore(dataset) {
    const cells = (dataset?.row_count || 0) * (dataset?.column_count || 0);
    if (!cells || !Number.isFinite(dataset?.missing_cells)) return null;
    return Math.round(((cells - dataset.missing_cells) / cells) * 100);
}

function formatValue(value) {
    return Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function isChartFriendlyCategory(column, rowCount) {
    const name = String(column?.name || "").toLowerCase();
    const uniqueCount = Number(column?.unique_count || 0);
    const looksLikeIdentifier = /(^|[_\s-])(id|uuid|guid|hash|key|identifier|code)([_\s-]|$)/.test(name)
        || /(id|uuid|guid|hash|key|identifier|code)$/.test(name);
    const tooManyValues = uniqueCount > Math.min(24, Math.max(8, Math.round(rowCount * 0.25)));
    return column?.classification !== "identifier" && !looksLikeIdentifier && !tooManyValues;
}

function isChartFriendlyNumeric(column) {
    const name = String(column?.name || "").trim().toLowerCase();
    return !/^unnamed(:|$)/.test(name)
        && !/^\d+$/.test(name)
        && !/(^|[_\s-])(id|uuid|guid|hash|key|identifier|code)([_\s-]|$)/.test(name)
        && !/(id|uuid|guid|hash|key|identifier|code)$/.test(name);
}

function getPreferredCategoryColumn(columns, rowCount) {
    return columns.find((column) => isChartFriendlyCategory(column, rowCount)) || null;
}

function getChartRecommendations(results) {
    const providedRecommendations = results.chart_recommendations?.filter(
        (recommendation) => recommendation.chart_type !== "correlation_matrix",
    );
    if (providedRecommendations?.length) return providedRecommendations;

    const columns = results.columns || [];
    const rowCount = Number(results.row_count || 0);
    const category = columns.find((column) =>
        ["categorical", "boolean"].includes(column.inferred_type)
        && isChartFriendlyCategory(column, rowCount),
    );
    const numericColumns = columns.filter((column) =>
        column.inferred_type === "numeric" && isChartFriendlyNumeric(column),
    );
    const recommendations = [];

    if (category) {
        recommendations.push({
            chart_type: "bar",
            title: `Record count by ${category.name}`,
            dimension: category.name,
            aggregation: "count",
        });
    }
    if (numericColumns[0]) {
        recommendations.push({
            chart_type: "histogram",
            title: `Distribution of ${numericColumns[0].name}`,
            measure: numericColumns[0].name,
            aggregation: "count",
        });
    }
    return recommendations;
}

function formatColumnName(name) {
    return String(name || "").replace(/[_-]+/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/\s+/g, " ").trim().replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function FindingActionRow({ finding, action }) {
    return <div className="outcome-finding-action">
        <div><span>Finding</span><p>{finding}</p></div>
        <div><span>Suggested action</span><p>{action}</p></div>
    </div>;
}

function getManualChartExplanation(chart) {
    const dimension = formatColumnName(chart.dimension);
    const measure = chart.measure ? formatColumnName(chart.measure) : null;
    if (chart.chart_type === "histogram") {
        return `Each bar counts records in a numeric range of ${measure || dimension}; this shows the distribution of that field.`;
    }
    if (chart.chart_type === "scatter") {
        return `Each point is one record, pairing ${dimension} with ${measure}. A visible pattern is an association in these records, not proof of cause.`;
    }
    if (chart.chart_type === "pie" || chart.chart_type === "donut") {
        return measure
            ? `Slices compare each ${dimension} group's ${chart.aggregation} ${measure} as a share of the displayed total.`
            : `Slices show each ${dimension} group's share of the displayed records.`;
    }
    if (measure) {
        return `${formatColumnName(chart.aggregation)} ${measure} is compared across ${dimension} groups${chart.chart_type === "line" || chart.chart_type === "area" ? "; connecting groups shows a pattern, not causation" : ""}.`;
    }
    if (chart.chart_type === "line" || chart.chart_type === "area") {
        return `The ${chart.chart_type} connects record counts for each ${dimension} value; the groups are categories, not a time sequence.`;
    }
    return `Each bar counts records for a ${dimension} value; compare the group sizes shown.`;
}

const CHART_COLORS = ["#2878b5", "#32a27a", "#e39b3d", "#8d6ac8", "#d56f68", "#4a9da7"];
const MIN_SEGMENT_SAMPLE_SIZE = 30;

function DistributionChart({ column, chartType }) {
    const values = column?.top_values || [];
    const maximum = Math.max(1, ...values.map((item) => item.count));

    if (chartType === "pie" || chartType === "donut") {
        const total = values.reduce((sum, item) => sum + item.count, 0);
        const radius = 62;
        const circumference = 2 * Math.PI * radius;
        let offset = 0;
        return total ? (
            <div className="dataset-pie-layout">
                <svg className={`dataset-pie-chart${chartType === "donut" ? " dataset-donut-chart" : ""}`} viewBox="0 0 160 160" role="img" aria-label={`${chartType === "pie" ? "Pie chart" : "Donut chart"} showing category shares for ${column.name}`}>
                    {values.map((item, index) => {
                        const length = item.count / total * circumference;
                        const color = CHART_COLORS[index % CHART_COLORS.length];
                        let slice;
                        if (chartType === "donut") {
                            slice = <circle
                                key={item.value}
                                cx="80"
                                cy="80"
                                r={radius}
                                fill="none"
                                stroke={color}
                                strokeWidth="27"
                                strokeDasharray={`${length} ${circumference - length}`}
                                strokeDashoffset={-offset}
                                transform="rotate(-90 80 80)"
                            />;
                        } else if (item.count >= total) {
                            slice = <circle key={item.value} cx="80" cy="80" r={radius} fill={color} />;
                        } else if (item.count > 0) {
                            const startAngle = (offset / total) * Math.PI * 2 - Math.PI / 2;
                            const endAngle = ((offset + item.count) / total) * Math.PI * 2 - Math.PI / 2;
                            const startX = 80 + radius * Math.cos(startAngle);
                            const startY = 80 + radius * Math.sin(startAngle);
                            const endX = 80 + radius * Math.cos(endAngle);
                            const endY = 80 + radius * Math.sin(endAngle);
                            const largeArc = item.count / total > 0.5 ? 1 : 0;
                            slice = <path
                                key={item.value}
                                d={`M 80 80 L ${startX} ${startY} A ${radius} ${radius} 0 ${largeArc} 1 ${endX} ${endY} Z`}
                                fill={color}
                                stroke="white"
                                strokeWidth="1"
                            />;
                        }
                        offset += length;
                        return slice || null;
                    })}
                    {chartType === "donut" && <text key="donut-total" x="80" y="77" textAnchor="middle" className="dataset-donut-total">{formatValue(total)}</text>}
                    {chartType === "donut" && <text key="donut-caption" x="80" y="94" textAnchor="middle" className="dataset-donut-caption">records</text>}
                </svg>
                <ul className="dataset-chart-legend">
                    {values.map((item, index) => (
                        <li key={item.value}>
                            <span style={{ backgroundColor: CHART_COLORS[index % CHART_COLORS.length] }} />
                            <span title={item.value}>{item.value || "(blank)"}</span>
                            <strong>{formatValue(item.count)} · {((item.count / total) * 100).toFixed(1)}%</strong>
                        </li>
                    ))}
                </ul>
            </div>
        ) : <p className="dataset-chart-empty">No category counts are available to compare.</p>;
    }

    return values.length ? (
        <div className={`dataset-chart-bars${chartType === "column" ? " dataset-chart-bars-vertical" : ""}`} role="img" aria-label={`${chartType === "column" ? "Column chart" : "Bar chart"} showing the most common values in ${column.name}`}>
            {values.map((item) => (
                <div className="dataset-chart-row" key={item.value}>
                    <span className="dataset-chart-label" title={item.value}>{item.value || "(blank)"}</span>
                    <span className="dataset-chart-track">
                        <span className="dataset-chart-bar" style={chartType === "column"
                            ? { height: `${(item.count / maximum) * 100}%` }
                            : { width: `${(item.count / maximum) * 100}%` }} />
                    </span>
                    <strong>{formatValue(item.count)}</strong>
                </div>
            ))}
        </div>
    ) : <p className="dataset-chart-empty">No category values are available for this column.</p>;
}

function HistogramChart({ column }) {
    const bins = column?.histogram || [];
    const maximum = Math.max(1, ...bins.map((bin) => bin.count));
    if (!bins.length) {
        const values = (column?.top_values || []).filter((item) => Number(item.count) > 0);
        const valueMaximum = Math.max(1, ...values.map((item) => item.count));
        return values.length ? (
            <div className="dataset-histogram-fallback" role="img" aria-label={`Most common values in ${column.name}`}>
                <div className="dataset-chart-bars">
                    {values.slice(0, 6).map((item) => (
                        <div className="dataset-chart-row" key={item.value}>
                            <span className="dataset-chart-label" title={item.value}>{item.value || "(blank)"}</span>
                            <span className="dataset-chart-track">
                                <span className="dataset-chart-bar" style={{ width: `${(item.count / valueMaximum) * 100}%` }} />
                            </span>
                            <strong>{formatValue(item.count)}</strong>
                        </div>
                    ))}
                </div>
                <p className="dataset-chart-caption">This saved analysis has no numeric bins. These bars show common exact values; regenerate the dashboard for a range histogram.</p>
            </div>
        ) : <p className="dataset-chart-empty">No numeric distribution is available for this column. Regenerate the dashboard to rebuild its chart data.</p>;
    }
    return (
        <div className="dataset-histogram" role="img" aria-label={`Histogram showing the frequency distribution of ${column.name}`}>
            <div className="dataset-histogram-bars">
                {bins.map((bin, index) => (
                    <div className="dataset-histogram-bin" key={`${bin.start}-${index}`}>
                        <span className="dataset-histogram-count">{formatValue(bin.count)}</span>
                        <span className="dataset-histogram-track">
                            <span style={{ height: `${(bin.count / maximum) * 100}%` }} />
                        </span>
                        <span className="dataset-histogram-label">{formatValue(bin.start)}</span>
                    </div>
                ))}
            </div>
            <div className="dataset-histogram-axis"><span>{formatValue(bins[0].start)}</span><span>{formatValue(bins[bins.length - 1].end)}</span></div>
            <p className="dataset-chart-caption">Each bar counts records in a numeric range. Taller bars show ranges that occur more often.</p>
        </div>
    );
}

function NumericProfileChart({ column }) {
    const statistics = column?.statistics || {};
    const values = [
        ["Minimum", statistics.minimum],
        ["Mean", statistics.mean],
        ["Median", statistics.median],
        ["Maximum", statistics.maximum],
    ].filter(([, value]) => Number.isFinite(value));
    const minimum = Math.min(0, ...values.map(([, value]) => value));
    const maximum = Math.max(0, ...values.map(([, value]) => value));
    const range = maximum - minimum || 1;
    const zeroPosition = (0 - minimum) / range * 100;

    return values.length ? (
        <div className="dataset-chart-bars dataset-numeric-chart" role="img" aria-label={`Numeric summary statistics for ${column.name}`}>
            {values.map(([label, value]) => {
                const valuePosition = (value - minimum) / range * 100;
                const left = Math.min(zeroPosition, valuePosition);
                const width = Math.max(Math.abs(valuePosition - zeroPosition), 1);
                return (
                    <div className="dataset-chart-row" key={label}>
                        <span className="dataset-chart-label">{label}</span>
                        <span className="dataset-chart-track" style={{ background: `linear-gradient(90deg, #f8eeee 0 ${zeroPosition}%, #edf7f1 ${zeroPosition}% 100%)` }}>
                            <span className="dataset-chart-zero" style={{ left: `${zeroPosition}%` }} />
                            <span className="dataset-chart-bar" style={{ left: `${left}%`, width: `${width}%` }} />
                        </span>
                        <strong>{formatValue(value)}</strong>
                    </div>
                );
            })}
        </div>
    ) : <p className="dataset-chart-empty">No numeric statistics are available for this column.</p>;
}


function DataQualitySummary({ results, issues, datasetId }) {
    const missingCells = Number(results.missing_cells || 0);
    const duplicateRows = Number(results.duplicate_rows || 0);
    const hasFindings = missingCells > 0 || duplicateRows > 0 || issues.length > 0;

    return (
        <div className="dataset-quality-summary">
            <div className="dataset-quality-stats">
                <div><span>Missing cells</span><strong>{formatValue(missingCells)}</strong></div>
                <div><span>Duplicate rows</span><strong>{formatValue(duplicateRows)}</strong></div>
                <div><span>Quality findings</span><strong>{formatValue(issues.length)}</strong></div>
            </div>
            {issues.length > 0 ? (
                <ul className="dataset-quality-findings">
                    {issues.slice(0, 3).map((issue) => (
                        <li key={issue.id || `${issue.issue_type}-${issue.column_name}`}>
                            <span className={`quality-severity severity-${issue.severity.toLowerCase()}`}>{issue.severity}</span>
                            <span>{issue.description}</span>
                        </li>
                    ))}
                </ul>
            ) : (
                <p className={`dataset-quality-status${hasFindings ? " dataset-quality-status-warning" : ""}`}>
                    {hasFindings
                        ? "Review the missing values or duplicate rows before using this data."
                        : "No missing values, duplicate rows, or quality findings were detected."}
                </p>
            )}
            <Link to={datasetId ? `/quality?dataset=${encodeURIComponent(datasetId)}` : "/quality"} className="panel-link">Review quality checks</Link>
        </div>
    );
}

function PreparationSummary({ results }) {
    const summary = results.preparation_summary || {};
    const total = (counts) => Object.values(counts || {}).reduce((sum, value) => sum + Number(value || 0), 0);
    const trimmedHeaders = (summary.trimmed_headers || []).length;
    const trimmedValues = total(summary.trimmed_text_values);
    const normalizedMissing = total(summary.normalized_missing_values);
    const numericColumns = summary.numeric_columns || [];
    const partialNumeric = summary.partially_numeric_columns || [];
    const identifiers = summary.preserved_identifier_columns || [];
    const sampled = Boolean(results.analysis_scope?.sampled);
    return (
        <article className="dashboard-panel dataset-chart-panel dataset-quality-panel">
            <div className="panel-heading"><div><h2>File preparation and issues</h2><p>What the analysis detected while reading your file. The uploaded file remains unchanged.</p></div></div>
            <div className="dataset-quality-stats">
                <div><span>Header names trimmed</span><strong>{formatValue(trimmedHeaders)}</strong></div>
                <div><span>Text values trimmed</span><strong>{formatValue(trimmedValues)}</strong></div>
                <div><span>Missing markers normalized</span><strong>{formatValue(normalizedMissing)}</strong></div>
            </div>
            <ul className="dataset-quality-findings">
                <li><span>Numeric fields</span><span>{numericColumns.length ? numericColumns.map(formatColumnName).join(", ") : "No fields were safely inferred as numeric."}</span></li>
                {partialNumeric.length > 0 && <li><span>Values to review</span><span>{partialNumeric.map((name) => {
                    const valid = Number(summary.numeric_parseable_values?.[name] || 0);
                    const populated = Number(summary.numeric_populated_values?.[name] || 0);
                    return `${formatColumnName(name)}: ${formatValue(populated - valid)} of ${formatValue(populated)} values were not numeric; kept as supplied.`;
                }).join(" ")}</span></li>}
                {identifiers.length > 0 && <li><span>Identifiers preserved</span><span>{identifiers.map(formatColumnName).join(", ")} were not converted to numbers.</span></li>}
                <li><span>Analysis coverage</span><span>{sampled
                    ? `Exact row and missing-value counts cover ${formatValue(results.analysis_scope.total_rows)} rows; detailed statistics use a sample of ${formatValue(results.analysis_scope.rows_analyzed)} rows.`
                    : `Detailed statistics were calculated from all ${formatValue(results.row_count)} rows.`}</span></li>
            </ul>
        </article>
    );
}

function OutcomeRateGauge({ rate, label }) {
    const radius = 44;
    const circumference = 2 * Math.PI * radius;
    const safeRate = Number.isFinite(Number(rate)) ? Number(rate) : 0;
    const progress = Math.min(100, Math.max(0, safeRate));

    return (
        <svg className="outcome-rate-gauge" viewBox="0 0 120 120" role="img" aria-label={`${safeRate}% of records marked ${label}`}>
            <circle className="outcome-rate-gauge-track" cx="60" cy="60" r={radius} />
            <circle
                className="outcome-rate-gauge-value"
                cx="60"
                cy="60"
                r={radius}
                strokeDasharray={`${circumference}`}
                strokeDashoffset={circumference * (1 - progress / 100)}
            />
            <text className="outcome-rate-gauge-number" x="60" y="58" textAnchor="middle">{safeRate}%</text>
            <text className="outcome-rate-gauge-label" x="60" y="75" textAnchor="middle">overall</text>
        </svg>
    );
}

function AxisChart({ records, xAxis, yAxis, chartType }) {
    const values = (records || []).filter((item) => Number.isFinite(Number(item.value)));
    if (!values.length) {
        return <p className="dataset-chart-empty">Choose compatible X and Y fields to build this chart.</p>;
    }

    const width = 760;
    const height = 330;
    const left = 70;
    const right = 744;
    const top = 22;
    const bottom = 246;
    const numericValues = values.map((item) => Number(item.value));
    const minimum = Math.min(0, ...numericValues);
    const maximum = Math.max(0, ...numericValues);
    const span = maximum - minimum || 1;
    const yPosition = (value) => bottom - ((value - minimum) / span) * (bottom - top);
    const zero = yPosition(0);
    const slotWidth = (right - left) / values.length;
    const barWidth = Math.min(44, slotWidth * 0.62);
    const ticks = Array.from({ length: 5 }, (_, index) => minimum + (span * index) / 4);

    return (
        <div className="dashboard-axis-chart-wrap">
            <svg className="dashboard-axis-chart" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${chartType} chart of ${formatColumnName(yAxis)} by ${formatColumnName(xAxis)}`}>
                {ticks.map((tick) => <g key={tick}>
                    <line x1={left} x2={right} y1={yPosition(tick)} y2={yPosition(tick)} className="dashboard-axis-gridline" />
                    <text x={left - 9} y={yPosition(tick) + 4} textAnchor="end" className="dashboard-axis-tick">{formatValue(tick)}</text>
                </g>)}
                <line x1={left} x2={right} y1={zero} y2={zero} className="dashboard-axis-zero" />
                {chartType === "bar" && values.map((item, index) => {
                    const x = left + slotWidth * index + (slotWidth - barWidth) / 2;
                    const valueY = yPosition(Number(item.value));
                    const barY = Math.min(zero, valueY);
                    const barHeight = Math.max(2, Math.abs(zero - valueY));
                    const label = String(item.category);
                    const axisLabel = label.length > 9 ? `${label.slice(0, 8)}…` : label;
                    return <g key={label}>
                        <rect x={x} y={barY} width={barWidth} height={barHeight} rx="3" className="dashboard-axis-bar">
                            <title>{label}: {formatValue(item.value)} · {formatValue(item.records)} records</title>
                        </rect>
                        <text x={x + barWidth / 2} y={bottom + 18} textAnchor="middle" className="dashboard-axis-tick">{axisLabel}</text>
                    </g>;
                })}
                {chartType === "line" && <>
                    <polyline
                        points={values.map((item, index) => `${left + slotWidth * index + slotWidth / 2},${yPosition(Number(item.value))}`).join(" ")}
                        fill="none"
                        stroke="#318b70"
                        strokeWidth="3"
                        strokeLinejoin="round"
                        strokeLinecap="round"
                    />
                    {values.map((item, index) => <circle
                        key={`${item.category}-point`}
                        cx={left + slotWidth * index + slotWidth / 2}
                        cy={yPosition(Number(item.value))}
                        r="5"
                        className="dashboard-axis-bar"
                    ><title>{String(item.category)}: {formatValue(item.value)}</title></circle>)}
                    {values.map((item, index) => {
                        const x = left + slotWidth * index + slotWidth / 2;
                        const label = String(item.category);
                        const axisLabel = label.length > 9 ? `${label.slice(0, 8)}…` : label;
                        return <text key={`${label}-label`} x={x} y={bottom + 18} textAnchor="middle" className="dashboard-axis-tick">{axisLabel}</text>;
                    })}
                </>}
                <text x={(left + right) / 2} y={height - 12} textAnchor="middle" className="dashboard-axis-title">{formatColumnName(xAxis)}</text>
                <text x="16" y={(top + bottom) / 2} textAnchor="middle" className="dashboard-axis-title" transform={`rotate(-90 16 ${(top + bottom) / 2})`}>{formatColumnName(yAxis)}</text>
            </svg>
        </div>
    );
}

function MeasureSegmentChart({ chart, chartType }) {
    const points = chart?.points || [];
    const values = points.map((point) => Number(point.value)).filter(Number.isFinite);
    if (!points.length || !values.length) {
        return <p className="dataset-chart-empty">No feature values are available for this comparison.</p>;
    }

    const minimum = Math.min(...values);
    const maximum = Math.max(...values);
    const range = maximum - minimum || 1;
    const valueFor = (point) => Number(point.value);

    if (chartType === "line" && chart.dimension_type === "numeric_range") {
        const coordinates = points.map((point, index) => {
            const x = points.length === 1 ? 300 : 40 + (index / (points.length - 1)) * 520;
            const y = 150 - ((valueFor(point) - minimum) / range) * 112;
            return { x, y };
        });
        return (
            <div className="generic-line-chart">
                <svg viewBox="0 0 600 180" role="img" aria-label={`${chart.title} line chart of average ${formatColumnName(chart.measure_column)}`}>
                    <line x1="40" y1="150" x2="560" y2="150" className="generic-line-axis" />
                    <polyline points={coordinates.map(({ x, y }) => `${x},${y}`).join(" ")} className="generic-measure-line" />
                    {coordinates.map(({ x, y }, index) => <circle key={points[index].label} cx={x} cy={y} r="4" className="generic-measure-point" />)}
                </svg>
                <div className="generic-line-labels">{points.map((point) => <span key={point.label} title={point.label}>{point.label}</span>)}</div>
            </div>
        );
    }

    if (chartType === "column") {
        return (
            <div className="generic-column-chart" role="img" aria-label={`${chart.title} column chart of average ${formatColumnName(chart.measure_column)}`}>
                {points.map((point) => {
                    const height = maximum === minimum ? 100 : Math.max(3, ((valueFor(point) - minimum) / range) * 100);
                    return <div className="generic-column-item" key={point.label}>
                        <strong>{formatValue(valueFor(point))}</strong>
                        <span className="generic-column-track"><span style={{ height: `${height}%` }} /></span>
                        <span className="generic-column-label" title={point.label}>{point.label}</span>
                        <small>{formatValue(point.count)} records</small>
                    </div>;
                })}
            </div>
        );
    }

    return (
        <div className="outcome-bar-list" role="img" aria-label={`${chart.title} bar chart of average ${formatColumnName(chart.measure_column)}`}>
            {points.map((point) => {
                const value = valueFor(point);
                const width = maximum === minimum ? 100 : Math.max(2, ((value - minimum) / range) * 100);
                return <div className="outcome-bar-row generic-measure-bar-row" key={point.label}>
                    <span className="outcome-label" title={point.label}>{point.label}</span>
                    <span className="outcome-track"><span style={{ width: `${width}%` }} /></span>
                    <strong>{formatValue(value)}</strong>
                    <small>{formatValue(point.count)}{point.count < MIN_SEGMENT_SAMPLE_SIZE ? " · small sample" : ""}</small>
                </div>;
            })}
        </div>
    );
}

function ClassFeatureChart({ chart }) {
    const classes = chart.classes || [];
    return (
        <div className="class-feature-chart" role="img" aria-label={`${chart.target_column} class distribution by ${chart.dimension}`}>
            <div className="class-feature-rows">
                {chart.points.map((point) => (
                    <div className="class-feature-row" key={point.label}>
                        <span className="class-feature-label" title={point.label}>{point.label}</span>
                        <span className="class-feature-track">
                            {classes.map((classLabel, index) => {
                                const count = Number(point.class_counts?.[classLabel] || 0);
                                if (!count) return null;
                                return <span
                                    key={classLabel}
                                    title={`${classLabel}: ${formatValue(count)} records`}
                                    style={{
                                        width: `${count / Math.max(1, point.count) * 100}%`,
                                        backgroundColor: CHART_COLORS[index % CHART_COLORS.length],
                                    }}
                                />;
                            })}
                        </span>
                        <strong>{formatValue(point.count)}</strong>
                    </div>
                ))}
            </div>
            <ul className="class-feature-legend">
                {classes.map((classLabel, index) => <li key={classLabel}>
                    <span style={{ backgroundColor: CHART_COLORS[index % CHART_COLORS.length] }} />
                    {classLabel}
                </li>)}
            </ul>
        </div>
    );
}

function TrendChart({ trend, measureColumn, dateColumn, aggregation, chartType, onSelect }) {
    if (!trend?.length) return <p className="dataset-chart-empty">No usable dates were found for a time comparison.</p>;
    const metricLabel = measureColumn
        ? `${aggregation === "mean" ? "Average" : "Total"} ${formatColumnName(measureColumn)}`
        : "Records";
    const maximum = Math.max(1, ...trend.map((item) => Math.abs(item.value)));
    if (chartType === "area") {
        const points = trend.map((item, index) => `${trend.length === 1 ? 50 : index / (trend.length - 1) * 100},${95 - Math.abs(item.value) / maximum * 80}`).join(" ");
        return <div className="dataset-trend-chart dataset-area-chart" role="img" aria-label={`${metricLabel} by ${formatColumnName(dateColumn)}`}>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none">
                <polygon points={`0,100 ${points} 100,100`} />
                <polyline points={points} />
                {trend.map((item, index) => <circle key={item.period} cx={trend.length === 1 ? 50 : index / (trend.length - 1) * 100} cy={95 - Math.abs(item.value) / maximum * 80} r="1.8" onClick={() => onSelect(item)} />)}
            </svg>
            <div className="dataset-trend-axis">{trend.map((item) => <span key={item.period}>{item.period.slice(0, 7)}</span>)}</div>
            <p className="dataset-chart-caption">Vertical axis: {metricLabel}{measureColumn ? " (dataset units)" : " (row count)"}. Horizontal axis: {formatColumnName(dateColumn)}. Select a point to inspect its value and record count.</p>
        </div>;
    }
    return (
        <div className="dataset-trend-chart" role="img" aria-label={`${metricLabel} by ${formatColumnName(dateColumn)}`}>
            <div className="dataset-trend-bars">
                {trend.map((item) => (
                    <button className="dataset-trend-bar" type="button" key={item.period} onClick={() => onSelect(item)} title={`${item.period}: ${formatValue(item.value)}`}>
                        <span style={{ height: `${Math.max(5, Math.abs(item.value) / maximum * 100)}%` }} />
                        <strong className="dataset-trend-value">{formatValue(item.value)}</strong>
                        <small>{item.period.slice(0, 7)}</small>
                    </button>
                ))}
            </div>
            <p className="dataset-chart-caption">Vertical axis: {metricLabel}{measureColumn ? " (dataset units)" : " (records)"}. Horizontal axis: {formatColumnName(dateColumn)} period. Values are shown above each bar; select a bar for details.</p>
        </div>
    );
}

function StackedChart({ chart, chartType = "bar" }) {
    if (!chart?.points?.length || !chart?.series?.length) {
        return <p className="dataset-chart-empty">A stacked chart needs two category fields and one numeric measure.</p>;
    }
    const maximum = Math.max(1, ...chart.points.map((point) => chart.series.reduce((sum, key) => sum + Number(point.segments?.[key] || 0), 0)));
    return (
        <div className={`dataset-stacked-chart${chartType === "area" ? " dataset-stacked-chart-area" : ""}`} role="img" aria-label={`${formatColumnName(chart.measure_column)} by ${formatColumnName(chart.category_column)}, stacked by ${formatColumnName(chart.series_column)}`}>
            <div className="dataset-stacked-plot">
                {chart.points.map((point) => {
                    const total = chart.series.reduce((sum, key) => sum + Number(point.segments?.[key] || 0), 0);
                    return (
                        <div className="dataset-stacked-column" key={point.category} title={`${point.category}: ${formatValue(total)}`}>
                            <div className="dataset-stacked-stack" style={{ height: `${Math.max(4, total / maximum * 100)}%` }}>
                                {chart.series.map((key, index) => <span key={key} style={{ flex: Math.max(0, Number(point.segments?.[key] || 0)), background: CHART_COLORS[index % CHART_COLORS.length] }} title={`${key}: ${formatValue(point.segments?.[key] || 0)}`} />)}
                            </div>
                            <small>{point.category}</small>
                        </div>
                    );
                })}
            </div>
            <ul className="dataset-stacked-legend">
                {chart.series.map((key, index) => <li key={key}><span style={{ background: CHART_COLORS[index % CHART_COLORS.length] }} /><span>{key}</span></li>)}
            </ul>
        </div>
    );
}

function FolderDashboard({ datasetIds, location }) {
    const datasetKey = datasetIds.join(",");
    const [datasets, setDatasets] = useState([]);
    const [analyses, setAnalyses] = useState({});
    const [qualityIssues, setQualityIssues] = useState({});
    const [loadErrors, setLoadErrors] = useState({});
    const [isLoading, setIsLoading] = useState(true);
    const [isGenerating, setIsGenerating] = useState(false);
    const [chartType, setChartType] = useState("bar");
    const [error, setError] = useState("");
    const autoGenerateStarted = useRef(false);

    useEffect(() => {
        let isCurrent = true;

        async function loadFolderDashboard() {
            setIsLoading(true);
            try {
                const token = window.localStorage.getItem("adp-access-token");
                const allDatasets = await apiRequest("/api/datasets", { token });
                const ids = datasetKey.split(",").filter(Boolean);
                const selectedDatasets = ids
                    .map((id) => allDatasets.find((item) => String(item.id) === String(id)))
                    .filter(Boolean);
                if (!isCurrent) return;
                setDatasets(selectedDatasets);
                if (selectedDatasets.length !== ids.length) {
                    setError("Some uploaded datasets could not be found in your account.");
                }

                const results = await Promise.all(selectedDatasets.map(async (item) => {
                    try {
                        const analysis = await apiRequest(
                            `/api/analysis/datasets/${encodeURIComponent(item.id)}/analysis`,
                            { token },
                        );
                        const issues = analysis
                            ? await apiRequest(
                                `/api/quality/datasets/${encodeURIComponent(item.id)}/issues`,
                                { token },
                            )
                            : [];
                        return { id: item.id, analysis, issues, error: "" };
                    } catch (loadError) {
                        return {
                            id: item.id,
                            analysis: null,
                            issues: [],
                            error: loadError.message || "This dataset could not be loaded.",
                        };
                    }
                }));
                if (!isCurrent) return;
                setAnalyses(Object.fromEntries(results.filter((item) => item.analysis).map((item) => [item.id, item.analysis])));
                setQualityIssues(Object.fromEntries(results.map((item) => [item.id, item.issues])));
                setLoadErrors(Object.fromEntries(results.filter((item) => item.error).map((item) => [item.id, item.error])));
            } catch (loadError) {
                if (isCurrent) setError(loadError.message || "The folder dashboard could not be loaded.");
            } finally {
                if (isCurrent) setIsLoading(false);
            }
        }

        loadFolderDashboard();
        return () => {
            isCurrent = false;
        };
    }, [datasetKey]);

    const generateAllDashboards = useCallback(async () => {
        if (isGenerating) return;
        setIsGenerating(true);
        setError("");
        setLoadErrors({});
        const token = window.localStorage.getItem("adp-access-token");
        const failures = {};
        const completedAnalyses = {};
        const completedIssues = {};

        for (const item of datasets) {
            try {
                const result = await analyzeDatasetInBackground(item.id, token);
                completedAnalyses[item.id] = result.analysis;
                completedIssues[item.id] = result.issues;
            } catch (analysisError) {
                failures[item.id] = analysisError.message || "Analysis failed.";
                if (analysisError.status === 401) break;
            }
        }

        setAnalyses((current) => ({ ...current, ...completedAnalyses }));
        setQualityIssues((current) => ({ ...current, ...completedIssues }));
        setLoadErrors(failures);
        setIsGenerating(false);
    }, [datasets, isGenerating]);

    const analyzedDatasets = datasets.filter((item) => analyses[item.id]);
    const totalRows = analyzedDatasets.reduce(
        (total, item) => total + analyses[item.id].results.row_count,
        0,
    );
    const totalFindings = analyzedDatasets.reduce(
        (total, item) => total + (qualityIssues[item.id]?.length || 0),
        0,
    );
    const needsGeneration = datasets.some((item) => !analyses[item.id]);

    useEffect(() => {
        if (
            !location.state?.autoGenerateDashboard
            || isLoading
            || !datasets.length
            || !needsGeneration
            || autoGenerateStarted.current
        ) return;
        autoGenerateStarted.current = true;
        generateAllDashboards();
    }, [datasets, generateAllDashboards, isLoading, location.state?.autoGenerateDashboard, needsGeneration]);

    return (
        <main className="workspace-page workspace-page-no-sidebar">
            <aside className="workspace-sidebar" aria-label="Dashboard sections">
                <Link className="workspace-nav-link" to="/">Home</Link>
                <Link className="workspace-nav-link active" to="/dashboard" aria-current="page">Dashboard</Link>
                <Link className="workspace-nav-link" to="/upload">Upload data</Link>
                <Link className="workspace-nav-link" to="/reports">Reports</Link>
                <Link className="workspace-nav-link" to="/quality">Quality checks</Link>
                <Link className="workspace-nav-link" to="/settings">Settings</Link>
            </aside>
            <section className="workspace-main folder-dashboard-main">
                <div className="workspace-topbar">
                    <div>
                        <p className="dashboard-eyebrow">FOLDER WORKSPACE / MULTI-DATASET DASHBOARD</p>
                        <h1>Folder dashboard</h1>
                        <p className="workspace-subtitle">{datasets.length} uploaded files.</p>
                    </div>
                    <div className="workspace-actions">
                        <Link className="workspace-analysis-button" to="/upload">Upload another folder</Link>
                        {analyzedDatasets.length > 0 && <button className="workspace-analysis-button" type="button" onClick={() => window.print()}>Print / save dashboard</button>}
                        <button className="workspace-primary-button" type="button" onClick={generateAllDashboards} disabled={isLoading || isGenerating || !datasets.length}>
                            {needsGeneration ? `Generate dashboard for all ${datasets.length} files` : "Regenerate all dashboards"}
                        </button>
                    </div>
                </div>

                {error && <p className="upload-message upload-error" role="alert">{error}</p>}
                {location.state?.uploadFailures?.map((failure, index) => <p className="upload-message upload-error" role="alert" key={`${failure}-${index}`}>{failure}</p>)}
                {isLoading && <p className="dashboard-layout-status" role="status">Loading folder datasets…</p>}

                {!isGenerating && analyzedDatasets.length > 0 && <section className="metric-grid folder-dashboard-metrics" aria-label="Folder dashboard summary">
                    <article className="metric-card"><p>Files analyzed</p><strong>{analyzedDatasets.length} / {datasets.length}</strong><small>From this folder</small></article>
                    <article className="metric-card metric-blue"><p>Total records</p><strong>{formatValue(totalRows)}</strong><small>Across analyzed files</small></article>
                    <article className="metric-card metric-violet"><p>Quality findings</p><strong>{formatValue(totalFindings)}</strong><small>Review before using the data</small></article>
                    <article className="metric-card metric-amber"><p>Files needing analysis</p><strong>{datasets.length - analyzedDatasets.length}</strong><small>Use Generate dashboard to continue</small></article>
                </section>}

                <div className="folder-dashboard-toolbar">
                    <div><h2>Visualization style</h2><p>Choose how category shares appear across the folder dashboard.</p></div>
                    <label className="dataset-chart-select">Category chart
                        <select aria-label="Folder category chart style" value={chartType} onChange={(event) => setChartType(event.target.value)}>
                            <option value="bar">Bar</option>
                            <option value="column">Column</option>
                            <option value="pie">Pie</option>
                            <option value="donut">Donut</option>
                        </select>
                    </label>
                </div>

                <div className="folder-dashboard-list">
                    {datasets.filter((item) => analyses[item.id] || loadErrors[item.id]).map((item) => {
                        const analysis = analyses[item.id];
                        const results = analysis?.results;
                        const columns = results?.columns || [];
                        const categoryColumns = columns.filter((column) => ["categorical", "boolean"].includes(column.inferred_type) && column.top_values?.length);
                        const categorical = getPreferredCategoryColumn(categoryColumns, results?.row_count || item.row_count || 0);
                        const numeric = columns.find((column) => column.inferred_type === "numeric" && column.statistics && isChartFriendlyNumeric(column));
                        const missing = columns.filter((column) => column.missing_count > 0).sort((a, b) => b.missing_count - a.missing_count).slice(0, 6);
                        const issues = qualityIssues[item.id] || [];

                        return (
                            <section className="folder-dataset-section" key={item.id} aria-labelledby={`folder-dataset-${item.id}`}>
                                <header className="folder-dataset-heading">
                                    <div><p className="dashboard-eyebrow">{item.file_type?.toUpperCase()} DATASET</p><h2 id={`folder-dataset-${item.id}`}>{item.name}</h2>{analysis && <p>{formatValue(results.row_count)} records · {results.column_count} fields</p>}</div>
                                    {analysis && <span className="dataset-chart-selected-column">{issues.length ? `${issues.length} quality findings` : "No quality findings"}</span>}
                                </header>

                                {loadErrors[item.id] && <p className="upload-message upload-error" role="alert">{item.name}: {loadErrors[item.id]}</p>}

                                {analysis && <div className="workspace-content-grid dataset-dashboard-grid folder-file-charts">
                                    <article className="dashboard-panel dataset-chart-panel">
                                        <div className="panel-heading"><div><h3>Category breakdown</h3><p>Most frequent groups in this file</p></div>{categorical && <span className="dataset-chart-selected-column">{categorical.name}</span>}</div>
                                        {categorical ? <DistributionChart column={categorical} chartType={chartType} /> : <p className="dataset-chart-empty">No categorical fields were detected in this file.</p>}
                                    </article>
                                    <article className="dashboard-panel dataset-chart-panel">
                                        <div className="panel-heading"><div><h3>Numeric distribution</h3><p>Frequency across value ranges</p></div>{numeric && <span className="dataset-chart-selected-column">{numeric.name}</span>}</div>
                                        {numeric ? <HistogramChart column={numeric} /> : <p className="dataset-chart-empty">A histogram requires a numeric field.</p>}
                                    </article>
                                    <article className="dashboard-panel dataset-chart-panel">
                                        <div className="panel-heading"><div><h3>Data quality review</h3><p>Issues to review before relying on this file</p></div></div>
                                        <ul className="folder-quality-list">
                                            {missing.length
                                                ? missing.map((column) => <li key={column.name}><strong>{column.name}</strong>: {formatValue(column.missing_count)} missing values</li>)
                                                : <li>No missing values were detected.</li>}
                                            <li>{formatValue(results.duplicate_rows)} duplicate rows detected.</li>
                                            {issues.filter((issue) => issue.issue_type === "numeric_outliers").map((issue) => <li key={`${issue.issue_type}-${issue.column_name}`}><strong>{issue.column_name}</strong>: {issue.description}</li>)}
                                            {!issues.length && <li>No additional quality issues were detected.</li>}
                                        </ul>
                                    </article>
                                    <article className="dashboard-panel dataset-insight-panel">
                                        <div className="panel-heading"><div><h3>File insights</h3><p>Summary of this dataset</p></div></div>
                                        <ul>
                                            {categorical?.top_values?.[0] && <li><strong>{categorical.top_values[0].value}</strong> is the most frequent value in <strong>{categorical.name}</strong> ({formatValue(categorical.top_values[0].count)} records).</li>}
                                            {numeric?.statistics && <li><strong>{numeric.name}</strong> ranges from {formatValue(numeric.statistics.minimum)} to {formatValue(numeric.statistics.maximum)} with an average of {formatValue(numeric.statistics.mean)}.</li>}
                                            <li>{formatValue(results.missing_cells)} missing cells and {formatValue(results.duplicate_rows)} duplicate rows were found across {formatValue(results.row_count)} records.</li>
                                        </ul>
                                    </article>
                                </div>}
                            </section>
                        );
                    })}
                    {!isLoading && !datasets.length && <p className="dataset-chart-empty">No files from this folder are available. Upload the folder again to start a dashboard.</p>}
                </div>
            </section>
        </main>
    );
}

function ManualChartPreview({ chart }) {
    const points = chart?.points || [];
    if (!points.length) return <p className="dataset-chart-empty">No values are available for this chart.</p>;

    if (chart.chart_type === "pie" || chart.chart_type === "donut") {
        const positivePoints = points.map((point) => ({ ...point, value: Math.max(0, Number(point.value) || 0) }));
        const total = positivePoints.reduce((sum, point) => sum + point.value, 0);
        if (!total) return <p className="dataset-chart-empty">Pie and donut charts need at least one positive value.</p>;
        const radius = 48;
        const circumference = 2 * Math.PI * radius;
        let offset = 0;
        return (
            <div className="dataset-pie-layout">
                <svg className={`dataset-pie-chart${chart.chart_type === "donut" ? " dataset-donut-chart" : ""}`} viewBox="0 0 120 120" role="img" aria-label={`Custom ${chart.chart_type} chart`}>
                    {positivePoints.map((point, index) => {
                        const length = point.value / total * circumference;
                        const segment = <circle key={point.label} cx="60" cy="60" r={radius} fill="none" stroke={CHART_COLORS[index % CHART_COLORS.length]} strokeWidth={chart.chart_type === "donut" ? 22 : 96} strokeDasharray={`${length} ${circumference - length}`} strokeDashoffset={-offset} transform="rotate(-90 60 60)" />;
                        offset += length;
                        return segment;
                    })}
                    {chart.chart_type === "donut" && <text x="60" y="58" textAnchor="middle" className="dataset-donut-total">{formatValue(total)}</text>}
                    {chart.chart_type === "donut" && <text x="60" y="73" textAnchor="middle" className="dataset-donut-caption">total</text>}
                </svg>
                <ul className="dataset-chart-legend">
                    {positivePoints.map((point, index) => <li key={point.label}><span style={{ backgroundColor: CHART_COLORS[index % CHART_COLORS.length] }} /><span title={point.label}>{point.label}</span><strong>{formatValue(point.value)} · {(point.value / total * 100).toFixed(1)}%</strong></li>)}
                </ul>
            </div>
        );
    }

    if (["line", "area", "scatter"].includes(chart.chart_type)) {
        const values = points.map((point) => Number(point.value) || 0);
        const minimum = Math.min(0, ...values);
        const maximum = Math.max(0, ...values);
        const range = maximum - minimum || 1;
        const coordinates = points.map((point, index) => ({
            x: points.length === 1 ? 50 : index / (points.length - 1) * 100,
            y: 90 - ((Number(point.value) - minimum) / range) * 80,
        }));
        const polyline = coordinates.map((point) => `${point.x},${point.y}`).join(" ");
        return (
            <div className={`dataset-trend-chart${chart.chart_type === "area" ? " dataset-area-chart" : ""}`} role="img" aria-label={`Custom ${chart.chart_type} chart`}>
                <svg viewBox="0 0 100 100" preserveAspectRatio="none">
                    {chart.chart_type === "area" && <polygon points={`0,100 ${polyline} 100,100`} />}
                    {chart.chart_type !== "scatter" && <polyline points={polyline} />}
                    {coordinates.map((point, index) => <circle key={points[index].label} cx={point.x} cy={point.y} r="2" />)}
                </svg>
                <div className="dataset-trend-axis">{points.map((point) => <span key={point.label} title={point.label}>{point.label}</span>)}</div>
            </div>
        );
    }

    const maximum = Math.max(1, ...points.map((point) => Math.abs(Number(point.value) || 0)));
    return (
        <div className="dataset-chart-bars" role="img" aria-label={`Custom ${chart.chart_type} chart`}>
            {points.map((point) => <div className="dataset-chart-row" key={point.label}>
                <span className="dataset-chart-label" title={point.label}>{point.label}</span>
                <span className="dataset-chart-track"><span className="dataset-chart-bar" style={{ width: `${Math.abs(Number(point.value) || 0) / maximum * 100}%` }} /></span>
                <strong>{formatValue(point.value)}</strong>
            </div>)}
        </div>
    );
}

function SingleDatasetDashboard() {
    return <GuidedDashboard />;
}

function Dashboard() {
    const location = useLocation();
    const queryIds = new URLSearchParams(location.search).get("datasets");
    const requestedIds = location.state?.datasetIds?.length
        ? location.state.datasetIds
        : (queryIds || "").split(",");
    const datasetIds = [...new Set(requestedIds.map(String).filter(Boolean))];
    const isFolderWorkspace = new URLSearchParams(location.search).get("folder") === "1";

    return isFolderWorkspace || datasetIds.length > 1
        ? <FolderDashboard datasetIds={datasetIds} location={location} />
        : <SingleDatasetDashboard />;
}

export default Dashboard;
