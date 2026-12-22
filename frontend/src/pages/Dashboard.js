import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { analyzeDatasetInBackground } from "../api/analysis";
import { API_BASE_URL, apiRequest } from "../api/client";
import { runAnalysisJob } from "../api/analysis";
import GuidedDashboard from "./GuidedDashboard";
import DatasetUploadModal from "../components/DatasetUploadModal";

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
    const navigate = useNavigate();
    const [datasets, setDatasets] = useState([]);
    const [analyses, setAnalyses] = useState({});
    const [qualityIssues, setQualityIssues] = useState({});
    const [isUploadOpen, setIsUploadOpen] = useState(false);
    const [loadErrors, setLoadErrors] = useState({});
    const [isLoading, setIsLoading] = useState(true);
    const [isGenerating, setIsGenerating] = useState(false);
    const [chartType, setChartType] = useState("bar");
    const [error, setError] = useState("");
    const [isWorkspaceOpen, setIsWorkspaceOpen] = useState(true);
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
        <main className={`workspace-page workspace-page-no-sidebar${isWorkspaceOpen ? "" : " workspace-page-collapsed"}`}>
            <aside className="workspace-sidebar" aria-label="Dashboard sections">
                <div className="workspace-sidebar-header"><button className="workspace-hide-control" type="button" aria-label="Hide workspace" aria-expanded={isWorkspaceOpen} onClick={() => setIsWorkspaceOpen(false)}>☰</button></div>
                <button className="workspace-nav-link workspace-nav-home" type="button" disabled>Home</button>
                <Link className="workspace-nav-link active" to="/dashboard" aria-current="page">Dashboard</Link>
                <button className="workspace-nav-link" type="button" onClick={() => window.print()}>Downloads</button>
                <div className="workspace-sidebar-divider" />
                <Link className="workspace-nav-link" to="/dashboard/settings">Settings</Link>
                <div className="workspace-sidebar-footer">
                    <button className="workspace-logout-button" type="button" onClick={() => {
                        window.localStorage.removeItem("adp-authenticated");
                        window.localStorage.removeItem("adp-access-token");
                        window.localStorage.removeItem("adp-refresh-token");
                        window.dispatchEvent(new Event("adp-auth-changed"));
                        navigate("/login", { replace: true });
                    }}>Logout</button>
                </div>
            </aside>
            {!isWorkspaceOpen && <button className="workspace-show-control" type="button" aria-label="Show workspace" onClick={() => setIsWorkspaceOpen(true)}>☰</button>}
            <section className="workspace-main folder-dashboard-main">
                <div className="workspace-topbar">
                    <div>
                        <p className="dashboard-eyebrow">FOLDER WORKSPACE / MULTI-DATASET DASHBOARD</p>
                        <h1>Folder dashboard</h1>
                        <p className="workspace-subtitle">{datasets.length} uploaded files.</p>
                    </div>
                    <div className="workspace-actions">
                        <button className="workspace-analysis-button" type="button" onClick={() => setIsUploadOpen(true)}>Upload another folder</button>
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
            <DatasetUploadModal open={isUploadOpen} onClose={() => setIsUploadOpen(false)} />
        </main>
    );
}

function ClassificationPresentation({ analysis, dataset, targetCandidates, activeTargetColumn, selectedTargetColumn, setSelectedTargetColumn, runAnalysis, isAnalyzing, qualityIssues, selectedFeatureColumns, setSelectedFeatureColumns }) {
    const results = analysis?.results || {};
    const target = results.target;
    const targetColumn = target?.column || activeTargetColumn?.name;
    const effectiveTargetName = targetCandidates.find(
        (column) => column.name === selectedTargetColumn,
    )?.name
        || targetCandidates.find(
            (column) => column.name === target?.column,
        )?.name
        || targetCandidates.find(
            (column) => column.name === activeTargetColumn?.name,
        )?.name
        || targetCandidates[0]?.name
        || "";
    const classEntries = Object.entries(target?.class_counts || {});
    const classFeatureCharts = results.class_feature_charts || [];
    const model = results.classification_model;
    const totalRecords = Number(results.row_count || dataset?.row_count || 0);
    const missingCells = Number(results.missing_cells || 0);
    const qualityScore = totalRecords && results.column_count
        ? Math.round(((totalRecords * results.column_count - missingCells) / (totalRecords * results.column_count)) * 100)
        : null;
    const featureChoices = targetCandidates.filter((column) => column.name !== effectiveTargetName);

    return (
        <section className="classification-presentation" aria-label="Presentation dashboard">
            <div className="classification-presentation-setup">
                <div>
                    <p className="dashboard-eyebrow">CLASSIFICATION VIEW</p>
                    <h2>Choose a column to classify</h2>
                    <p>Column options come from the uploaded dataset. Select the field you want to present as the main category.</p>
                </div>
                <div className="classification-presentation-controls">
                    <label>
                        Dataset column
                        <select
                            aria-label="Presentation classification column"
                            value={effectiveTargetName}
                            onChange={(event) => setSelectedTargetColumn(event.target.value)}
                            disabled={!targetCandidates.length}
                        >
                            {targetCandidates.map((column) => (
                                <option key={column.name} value={column.name}>
                                {formatColumnName(column.name)}{column.unique_count ? ` · ${column.unique_count} classes` : ""}
                                </option>
                            ))}
                            {!targetCandidates.length && <option value="">No suitable columns</option>}
                        </select>
                    </label>
                    <button
                        className="workspace-primary-button"
                        type="button"
                        onClick={() => runAnalysis(selectedTargetColumn || activeTargetColumn?.name)}
                        disabled={!activeTargetColumn || isAnalyzing}
                    >
                        {isAnalyzing ? "Generating presentation…" : "Generate classified dashboard"}
                    </button>
                </div>
            </div>

            {featureChoices.length > 0 && (
                <fieldset className="presentation-feature-selector">
                    <legend>Columns to include in the presentation</legend>
                    <p>Select one or more uploaded columns to display as feature comparisons.</p>
                    <div>
                        {featureChoices.map((column) => (
                            <label key={column.name}>
                                <input
                                    type="checkbox"
                                    checked={selectedFeatureColumns.includes(column.name)}
                                    onChange={(event) => {
                                        setSelectedFeatureColumns((current) => event.target.checked
                                            ? [...current, column.name]
                                            : current.filter((name) => name !== column.name));
                                    }}
                                />
                                {formatColumnName(column.name)}
                            </label>
                        ))}
                    </div>
                </fieldset>
            )}

            {analysis && (
                <>
                    <div className="presentation-summary-grid">
                        <article><span>Records</span><strong>{formatValue(totalRecords)}</strong><small>In the uploaded dataset</small></article>
                        <article><span>Dataset columns</span><strong>{formatValue(results.column_count)}</strong><small>Fields available for analysis</small></article>
                        <article><span>Class groups</span><strong>{formatValue(target?.class_count || classEntries.length)}</strong><small>{targetColumn ? `In ${formatColumnName(targetColumn)}` : "Selected classification field"}</small></article>
                        <article><span>Data quality</span><strong>{qualityScore === null ? "—" : `${qualityScore}%`}</strong><small>{formatValue(missingCells)} missing cells · {qualityIssues.length} findings</small></article>
                    </div>

                    {targetColumn && classEntries.length > 0 && (
                        <div className="presentation-main-grid">
                            <article className="presentation-panel">
                                <div className="presentation-panel-heading">
                                    <div><p>MAIN CATEGORY</p><h3>{formatColumnName(targetColumn)} distribution</h3></div>
                                    <span>{formatValue(totalRecords)} records</span>
                                </div>
                                <div className="presentation-class-list" role="img" aria-label={`${formatColumnName(targetColumn)} class distribution`}>
                                    {classEntries.map(([label, count], index) => {
                                        const percentage = totalRecords ? (count / totalRecords) * 100 : 0;
                                        return (
                                            <div className="presentation-class-row" key={label}>
                                                <span className="presentation-class-color" style={{ backgroundColor: CHART_COLORS[index % CHART_COLORS.length] }} />
                                                <strong>{label}</strong>
                                                <span className="presentation-class-track"><span style={{ width: `${percentage}%`, backgroundColor: CHART_COLORS[index % CHART_COLORS.length] }} /></span>
                                                <b>{formatValue(count)}</b>
                                                <small>{percentage.toFixed(1)}%</small>
                                            </div>
                                        );
                                    })}
                                </div>
                            </article>

                            <article className="presentation-panel presentation-insight-panel">
                                <div className="presentation-panel-heading">
                                    <div><p>CLASSIFICATION SUMMARY</p><h3>How classes appear</h3></div>
                                </div>
                                <p className="presentation-lead">
                                    <strong>{formatColumnName(targetColumn)}</strong> contains {classEntries.length} observed class{classEntries.length === 1 ? "" : "es"} across {formatValue(totalRecords)} records.
                                </p>
                                <ul>
                                    {classEntries.slice(0, 5).map(([label, count]) => (
                                        <li key={label}><strong>{label}</strong>: {formatValue(count)} records ({totalRecords ? ((count / totalRecords) * 100).toFixed(1) : "0.0"}%)</li>
                                    ))}
                                </ul>
                            </article>
                        </div>
                    )}

                    {(selectedFeatureColumns.length
                        ? classFeatureCharts.filter((chart) => selectedFeatureColumns.includes(chart.dimension))
                        : classFeatureCharts
                    ).length > 0 && (
                        <div className="presentation-feature-grid">
                            {(selectedFeatureColumns.length
                                ? classFeatureCharts.filter((chart) => selectedFeatureColumns.includes(chart.dimension))
                                : classFeatureCharts
                            ).map((chart) => (
                                <article className="presentation-panel" key={chart.dimension}>
                                    <div className="presentation-panel-heading">
                                        <div><p>FEATURE COMPARISON</p><h3>{chart.title}</h3></div>
                                        <span>{formatColumnName(chart.dimension)}</span>
                                    </div>
                                    <ClassFeatureChart chart={chart} />
                                </article>
                            ))}
                        </div>
                    )}

                    {model?.available && (
                        <div className="presentation-model-grid">
                            <article className="presentation-panel">
                                <div className="presentation-panel-heading"><div><p>MODEL PERFORMANCE</p><h3>Classification results</h3></div><span>{formatValue(model.test_records)} test records</span></div>
                                <div className="presentation-model-metrics">
                                    <div><span>Accuracy</span><strong>{(Number(model.accuracy) * 100).toFixed(1)}%</strong></div>
                                    <div><span>Precision</span><strong>{(Number(model.precision_weighted) * 100).toFixed(1)}%</strong></div>
                                    <div><span>Recall</span><strong>{(Number(model.recall_weighted) * 100).toFixed(1)}%</strong></div>
                                </div>
                            </article>
                            <article className="presentation-panel">
                                <div className="presentation-panel-heading"><div><p>CONFUSION MATRIX</p><h3>Actual vs predicted</h3></div></div>
                                <div className="classification-table-wrap">
                                    <table className="classification-table">
                                        <thead><tr><th>Actual \ Predicted</th>{model.classes.map((label) => <th key={label}>{label}</th>)}</tr></thead>
                                        <tbody>{model.confusion_matrix.map((row, rowIndex) => (
                                            <tr key={model.classes[rowIndex]}><th>{model.classes[rowIndex]}</th>{row.map((value, columnIndex) => <td key={`${rowIndex}-${columnIndex}`}>{value}</td>)}</tr>
                                        ))}</tbody>
                                    </table>
                                </div>
                            </article>
                            {model.feature_importance?.length > 0 && (
                                <article className="presentation-panel presentation-feature-importance">
                                    <div className="presentation-panel-heading"><div><p>KEY DRIVERS</p><h3>Feature importance</h3></div></div>
                                    <div className="classification-importance-list">
                                        {model.feature_importance.slice(0, 10).map((item) => (
                                            <div className="classification-importance-row" key={item.column}>
                                                <span title={item.column}>{formatColumnName(item.column)}</span>
                                                <span className="classification-importance-track"><span style={{ width: `${Math.max(2, item.importance * 100)}%` }} /></span>
                                                <strong>{(item.importance * 100).toFixed(1)}%</strong>
                                            </div>
                                        ))}
                                    </div>
                                </article>
                            )}
                        </div>
                    )}
                </>
            )}
        </section>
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
    const location = useLocation();
    const navigate = useNavigate();
    const preferredDatasetId = location.state?.datasetId
        || new URLSearchParams(location.search).get("datasets")?.split(",")[0];
    const [datasets, setDatasets] = useState([]);
    const [accountName, setAccountName] = useState("");
    const [reports, setReports] = useState([]);
    const [dashboardExports, setDashboardExports] = useState([]);
    const [datasetFilter, setDatasetFilter] = useState("all");
    const [dataset, setDataset] = useState(null);
    const [analysis, setAnalysis] = useState(null);
    const [selectedTargetColumn, setSelectedTargetColumn] = useState("");
    const [selectedFeatureColumns, setSelectedFeatureColumns] = useState([]);
    const [qualityIssues, setQualityIssues] = useState([]);
    const [layoutDraft, setLayoutDraft] = useState(null);
    const [dashboardLayout, setDashboardLayout] = useState(null);
    const [isEditingDashboard, setIsEditingDashboard] = useState(false);
    const [analysisMessage, setAnalysisMessage] = useState("");
    const [dashboardTemplates, setDashboardTemplates] = useState([]);
    const [dashboardTheme, setDashboardTheme] = useState("light");
    const [templateName, setTemplateName] = useState("");
    const [isSavingDashboard, setIsSavingDashboard] = useState(false);
    const [layoutMessage, setLayoutMessage] = useState("");
    const [isAnalyzing, setIsAnalyzing] = useState(false);
    const [analysisProgress, setAnalysisProgress] = useState(0);
    const [analysisJobStatus, setAnalysisJobStatus] = useState("");
    const [analysisView, setAnalysisView] = useState("overview");
    const [timeRange, setTimeRange] = useState("all");
    const [isLoading, setIsLoading] = useState(true);
    const [error, setError] = useState("");
    const [refreshKey, setRefreshKey] = useState(0);
    const [isUploadOpen, setIsUploadOpen] = useState(false);
    const [analysisFilters, setAnalysisFilters] = useState({});
    const [filterMessage, setFilterMessage] = useState("");
    const [isApplyingFilters, setIsApplyingFilters] = useState(false);
    const [featureChartTypes, setFeatureChartTypes] = useState({});
    const [manualChartConfig, setManualChartConfig] = useState({ dimension: "", measure: "", aggregation: "sum", chart_type: "bar" });
    const [manualChart, setManualChart] = useState(null);
    const [manualChartMessage, setManualChartMessage] = useState("");
    const [isCreatingChart, setIsCreatingChart] = useState(false);
    const [isWorkspaceOpen, setIsWorkspaceOpen] = useState(true);
    const [isDownloadOpen, setIsDownloadOpen] = useState(false);
    const [isExportingSummary, setIsExportingSummary] = useState(false);
    const [exportPendingDelete, setExportPendingDelete] = useState(null);
    const [downloadMessage, setDownloadMessage] = useState("");
    const [selectedTrendPoint, setSelectedTrendPoint] = useState(null);
    const [segmentExplorerDimension, setSegmentExplorerDimension] = useState("");
    const [segmentExplorerLabel, setSegmentExplorerLabel] = useState("");
    const [trendChartType, setTrendChartType] = useState("bar");
    const [trendRange, setTrendRange] = useState("all");

    useEffect(() => {
        let isCurrent = true;

        async function loadDatasets() {
            setIsLoading(true);
            setError("");
            try {
                const token = window.localStorage.getItem("adp-access-token");
                const [result, reportRows, settings, exportRows, templates] = await Promise.all([
                    apiRequest("/api/datasets", { token }),
                    apiRequest("/api/reports", { token }),
                    apiRequest("/api/settings", { token }),
                    apiRequest("/api/dashboard/exports", { token }),
                    apiRequest("/api/dashboard/templates", { token }).catch(() => []),
                ]);
                if (!isCurrent) return;
                setDatasets(result);
                setReports(reportRows);
                setDashboardExports(exportRows);
                setDashboardTemplates(templates);
                setAccountName(settings.full_name || settings.username || "there");
                setAnalysisView(settings.dashboard_analysis_view);
                setTimeRange(settings.dashboard_time_range);

                const preferred = result.find((item) => item.id === Number(preferredDatasetId));
                setDatasetFilter((current) => {
                    if (preferred) return String(preferred.id);
                    if (current !== "all" && result.some((item) => String(item.id) === current)) {
                        return current;
                    }
                    const savedDataset = result.find(
                        (item) => item.id === settings.dashboard_default_dataset_id,
                    );
                    if (savedDataset) return String(savedDataset.id);
                    return "all";
                });
            } catch (loadError) {
                if (isCurrent) setError(loadError.message || "Dashboard data could not be loaded.");
            } finally {
                if (isCurrent) setIsLoading(false);
            }
        }

        loadDatasets();
        return () => {
            isCurrent = false;
        };
    }, [preferredDatasetId, refreshKey]);

    useEffect(() => {
        let isCurrent = true;

        async function loadSelectedDataset() {
            if (datasetFilter === "all") {
                setDataset(null);
                setAnalysis(null);
                setQualityIssues([]);
                setLayoutDraft(null);
                return;
            }

            setDataset(null);
            setAnalysis(null);
            setSelectedTargetColumn("");
            setSelectedFeatureColumns([]);
            setQualityIssues([]);
            setLayoutDraft(null);
            setAnalysisFilters({});
            setFilterMessage("");
            setManualChart(null);
            setManualChartMessage("");
            try {
                const token = window.localStorage.getItem("adp-access-token");
                const [result, latestAnalysis, savedLayout] = await Promise.all([
                    apiRequest(
                        `/api/dashboard/datasets/${encodeURIComponent(datasetFilter)}/dashboard`,
                        { token },
                    ),
                    apiRequest(
                        `/api/analysis/datasets/${encodeURIComponent(datasetFilter)}/analysis`,
                        { token },
                    ).catch(() => null),
                    apiRequest(
                        `/api/dashboard/datasets/${encodeURIComponent(datasetFilter)}/layout`,
                        { token },
                    ).catch(() => null),
                ]);
                if (!isCurrent) return;
                const normalizedLayout = normalizeDashboardLayout({ ...defaultLayout(result.name), ...(savedLayout || {}) });
                const hasAxisData = Object.keys(latestAnalysis?.results?.axis_charts || {}).length > 0;
                if (!hasAxisData) {
                    normalizedLayout.visible_widgets = normalizedLayout.visible_widgets.filter((widget) => widget !== "custom-chart");
                    if (!normalizedLayout.visible_widgets.length) normalizedLayout.visible_widgets = ["value-distribution", "numeric-profile"];
                }
                setDataset(result);
                setAnalysis(latestAnalysis);
                setDashboardLayout(normalizedLayout);
                setLayoutDraft(normalizedLayout);
                setLayoutMessage(savedLayout ? "" : "Saved dashboard settings were unavailable; showing the default layout.");
                if (latestAnalysis) {
                    const issues = await apiRequest(
                        `/api/quality/datasets/${encodeURIComponent(datasetFilter)}/issues`,
                        { token },
                    );
                    if (isCurrent) setQualityIssues(issues);
                }
            } catch (loadError) {
                if (isCurrent) setError(loadError.message || "The selected dataset could not be loaded.");
            }
        }

        loadSelectedDataset();
        return () => {
            isCurrent = false;
        };
    }, [datasetFilter, refreshKey]);

    const visibleDatasets = useMemo(() => {
        if (timeRange === "all") return datasets;
        const days = Number(timeRange);
        const since = Date.now() - days * 24 * 60 * 60 * 1000;
        return datasets.filter((item) => new Date(item.created_at).getTime() >= since);
    }, [datasets, timeRange]);

    useEffect(() => {
        if (datasetFilter !== "all" && !visibleDatasets.some((item) => String(item.id) === datasetFilter)) {
            setDatasetFilter("all");
        }
    }, [datasetFilter, visibleDatasets]);

    const qualityScore = useMemo(() => {
        if (datasetFilter !== "all") return getQualityScore(dataset);
        const scores = visibleDatasets.map(getQualityScore).filter(Number.isFinite);
        return scores.length
            ? Math.round(scores.reduce((total, score) => total + score, 0) / scores.length)
            : null;
    }, [dataset, datasetFilter, visibleDatasets]);

    const analysisColumns = analysis?.results?.columns || [];
    const targetColumnCandidates = [
        ...analysisColumns.filter(
            (column) => column.classification !== "identifier"
                && column.inferred_type !== "empty"
                && column.unique_count >= 2
                && column.unique_count <= 20,
        ),
        ...(dataset?.headers || []).map((name) => ({
            name,
            inferred_type: "unknown",
            classification: "unknown",
            unique_count: null,
        })),
    ].filter(
        (column, index, columns) => columns.findIndex((item) => item.name === column.name) === index,
    );
    const detectedTargetColumn = analysis?.results?.target?.column;
    if (detectedTargetColumn
        && !targetColumnCandidates.some((column) => column.name === detectedTargetColumn)) {
        targetColumnCandidates.push({
            name: detectedTargetColumn,
            inferred_type: "categorical",
            classification: "categorical",
            unique_count: analysis?.results?.target?.class_count || 2,
        });
    }
    const activeTargetColumn = targetColumnCandidates.find(
        (column) => column.name === selectedTargetColumn,
    ) || targetColumnCandidates.find(
        (column) => column.name === analysis?.results?.target?.column,
    ) || targetColumnCandidates[0];
    useEffect(() => {
        if (!selectedTargetColumn && activeTargetColumn?.name) {
            setSelectedTargetColumn(activeTargetColumn.name);
        }
    }, [activeTargetColumn?.name, selectedTargetColumn]);
    const categoryRowCount = analysis?.results?.row_count || dataset?.row_count || 0;
    const manualChartColumns = analysisColumns.filter(
        (column) => column.inferred_type !== "empty" && column.classification !== "identifier",
    );
    const manualChartDimension = analysisColumns.find(
        (column) => column.name === manualChartConfig.dimension
            && column.inferred_type !== "empty"
            && column.classification !== "identifier",
    )?.name || manualChartColumns.find(
        (column) => ["categorical", "boolean"].includes(column.inferred_type)
            && isChartFriendlyCategory(column, categoryRowCount),
    )?.name || manualChartColumns.find(
        (column) => ["categorical", "boolean"].includes(column.inferred_type),
    )?.name || "";
    const categoricalColumns = analysisColumns.filter(
        (column) => ["categorical", "boolean"].includes(column.inferred_type) && column.top_values?.length,
    );
    const numericColumns = analysisColumns.filter(
        (column) => column.inferred_type === "numeric" && column.statistics && isChartFriendlyNumeric(column),
    );
    const axisCharts = analysis?.results?.axis_charts || {};
    const axisCategoryColumns = categoricalColumns.filter(
        (column) => Object.keys(axisCharts[column.name]?.measures || {}).length > 0,
    );
    const selectedXAxisColumn = axisCategoryColumns.find(
        (column) => column.name === layoutDraft?.x_axis_column,
    ) || axisCategoryColumns[0];
    const availableYAxisNames = Object.keys(axisCharts[selectedXAxisColumn?.name]?.measures || {});
    const selectedYAxisColumn = numericColumns.find(
        (column) => column.name === layoutDraft?.y_axis_column && availableYAxisNames.includes(column.name),
    ) || numericColumns.find((column) => availableYAxisNames.includes(column.name));
    const selectedAxisAggregation = layoutDraft?.axis_aggregation || "sum";
    const axisRecords = axisCharts[selectedXAxisColumn?.name]?.measures?.[selectedYAxisColumn?.name]?.[selectedAxisAggregation] || [];
    const selectedDistributionColumn = categoricalColumns.find(
        (column) => column.name === layoutDraft?.category_column
            && isChartFriendlyCategory(column, categoryRowCount),
    ) || getPreferredCategoryColumn(categoricalColumns, categoryRowCount);
    const selectedNumericColumn = numericColumns.find(
        (column) => column.name === layoutDraft?.numeric_column,
    ) || numericColumns[0];
    const detectedMeasure = numericColumns.find((column) => column.name === analysis?.results?.measure_column)
        || numericColumns[0];
    const trend = analysis?.results?.trend || [];
    const visibleTrend = trendRange === "all" ? trend : trend.slice(-Number(trendRange));
    const trendMeasureColumn = analysis?.results?.measure_column || null;
    const trendDateColumn = analysis?.results?.date_column;
    const chartRecommendations = analysis ? getChartRecommendations(analysis.results) : [];
    const stackedChart = analysis?.results?.stacked_chart;
    const effectiveStackedChartType = layoutDraft?.stacked_chart || "none";
    const visibleWidgets = new Set(layoutDraft?.visible_widgets || DASHBOARD_WIDGETS.map((widget) => widget.id));
    const missingColumns = analysisColumns
        .filter((column) => column.missing_count > 0)
        .sort((first, second) => second.missing_count - first.missing_count)
        .slice(0, 8);

    const accountMetrics = [
        {
            label: "Total datasets",
            value: String(visibleDatasets.length),
            note: visibleDatasets.length ? "In your account" : "Upload your first dataset",
            tone: "green",
        },
        {
            label: "Data quality score",
            value: qualityScore === null ? "—" : `${qualityScore}%`,
            note: qualityScore === null ? "Available after upload" : "Based on available dataset summaries",
            tone: "blue",
        },
        {
            label: "Reports generated",
            value: String(reports.length),
            note: reports.length ? "Ready to download" : "Available after analysis",
            tone: "violet",
        },
        {
            label: "Pending reviews",
            value: datasetFilter === "all" ? "—" : String(qualityIssues.length),
            note: datasetFilter === "all"
                ? "Select a dataset to review findings"
                : analysis
                    ? (qualityIssues.length ? "Review detected data issues" : "Nothing needs attention")
                    : "Run analysis to check for issues",
            tone: "amber",
        },
    ];
    const analysisCells = analysis
        ? analysis.results.row_count * analysis.results.column_count
        : 0;
    const analysisQualityScore = analysisCells
        ? Math.round(((analysisCells - analysis.results.missing_cells) / analysisCells) * 100)
        : null;
    const targetSummary = analysis?.results?.target || null;
    const classificationModel = analysis?.results?.classification_model || null;
    const segmentCharts = analysis?.results?.segment_charts || [];
    const classFeatureCharts = analysis?.results?.class_feature_charts || [];
    const measureSummary = analysis?.results?.measure_summary || null;
    const measureSummaryColumn = analysisColumns.find((column) => column.name === measureSummary?.column);
    const measureSegmentCharts = analysis?.results?.measure_segment_charts || [];
    const featureDistributionCharts = analysis?.results?.feature_distribution_charts || [];
    const numericFeatureColumns = analysisColumns.filter(
        (column) => column.inferred_type === "numeric"
            && isChartFriendlyNumeric(column)
            && column.histogram?.length,
    );
    const numericFeatureProfiles = targetSummary ? [] : numericFeatureColumns.slice(0, 8);
    const availableSegmentCharts = (targetSummary ? segmentCharts : measureSegmentCharts)
        .filter((chart) => chart.points?.length);
    const segmentExplorerChart = availableSegmentCharts.find(
        (chart) => chart.dimension === segmentExplorerDimension,
    ) || availableSegmentCharts[0];
    const segmentExplorerPoint = segmentExplorerChart?.points.find(
        (point) => point.label === segmentExplorerLabel,
    ) || segmentExplorerChart?.points[0];
    const comparableSegments = segmentCharts
        .flatMap((chart) => chart.points.map((point) => ({
            ...point,
            dimension: chart.dimension,
            dimensionTitle: chart.title,
        })))
        .filter((point) => point.count >= MIN_SEGMENT_SAMPLE_SIZE)
        .sort((first, second) => second.rate - first.rate);
    const highestSegment = comparableSegments[0];
    const lowestSegment = comparableSegments.find(
        (point) => point.dimension !== highestSegment?.dimension || point.label !== highestSegment?.label,
    );
    const comparableMeasureSegments = measureSegmentCharts
        .flatMap((chart) => chart.points.map((point) => ({
            ...point,
            dimension: chart.dimension,
            dimensionTitle: chart.title,
        })))
        .sort((first, second) => second.value - first.value);
    const highestMeasureSegment = comparableMeasureSegments[0];
    const lowestMeasureSegment = comparableMeasureSegments.find(
        (point) => point.dimension !== highestMeasureSegment?.dimension || point.label !== highestMeasureSegment?.label,
    );
    const highestFeatureCategory = featureDistributionCharts
        .flatMap((chart) => chart.points.slice(0, 1).map((point) => ({
            ...point,
            dimensionTitle: chart.title,
        })))
        .sort((first, second) => second.count - first.count)[0];
    const highestNumericRange = numericFeatureProfiles
        .flatMap((column) => (column.histogram || []).map((bin) => ({
            ...bin,
            dimensionTitle: column.name,
        })))
        .sort((first, second) => second.count - first.count)[0];
    const numericFeatureCount = analysisColumns.filter(
        (column) => column.inferred_type === "numeric" && column.classification !== "identifier",
    ).length;
    const categoricalFeatureCount = analysisColumns.filter(
        (column) => ["categorical", "boolean"].includes(column.inferred_type) && column.classification !== "identifier",
    ).length;
    const targetClassEntries = Object.entries(targetSummary?.class_counts || {});
    const dominantTargetClass = targetClassEntries.sort((first, second) => second[1] - first[1])[0];
    const targetDistributionChart = targetSummary && !targetSummary.positive_label ? {
        dimension: targetSummary.column,
        title: `${formatColumnName(targetSummary.column)} distribution`,
        target_column: targetSummary.column,
        classes: targetClassEntries.map(([label]) => label),
        points: targetClassEntries.map(([label, count]) => ({
            label,
            count,
            class_counts: { [label]: count },
        })),
    } : null;
    const selectedMetrics = analysis ? [
        {
            label: detectedMeasure ? `${formatColumnName(detectedMeasure.name)} total` : "Records analyzed",
            value: detectedMeasure?.statistics?.sum !== undefined
                ? formatValue(detectedMeasure.statistics.sum)
                : formatValue(analysis.results.row_count),
            note: detectedMeasure ? `Automatic measure from ${dataset?.name || "this dataset"}` : (dataset?.name || "Selected dataset"),
            tone: "green",
        },
        {
            label: "Data fields",
            value: formatValue(analysis.results.column_count),
            note: "Fields in this dataset",
            tone: "blue",
        },
        {
            label: "Data completeness",
            value: analysisQualityScore === null ? "—" : `${analysisQualityScore}%`,
            note: `${formatValue(analysis.results.missing_cells)} missing cells · ${formatValue(analysis.results.duplicate_rows)} duplicate rows`,
            tone: "violet",
        },
        {
            label: "Review items",
            value: formatValue(analysis.results.duplicate_rows),
            note: qualityIssues.length
                ? `${qualityIssues.length} quality findings`
                : "No quality findings",
            tone: "amber",
        },
        ] : accountMetrics;

    const downloadDashboardExport = async (savedExport) => {
        setDownloadMessage("");
        const response = await fetch(
            `${API_BASE_URL}/api/dashboard/exports/${encodeURIComponent(savedExport.id)}/download`,
            {
                headers: {
                    Authorization: `Bearer ${window.localStorage.getItem("adp-access-token")}`,
                },
            },
        );
        if (!response.ok) {
            const result = await response.json().catch(() => ({}));
            throw new Error(result.detail || "The dashboard download could not be retrieved.");
        }
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = savedExport.file_name;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    };

    const saveDashboardLayout = async (layoutToSave = layoutDraft) => {
        if (!datasetFilter || !layoutToSave) return;
        const persistedLayout = {
            ...layoutToSave,
            category_column: layoutToSave.category_column || selectedDistributionColumn?.name || null,
            numeric_column: layoutToSave.numeric_column || selectedNumericColumn?.name || null,
            x_axis_column: layoutToSave.x_axis_column || selectedXAxisColumn?.name || null,
            y_axis_column: layoutToSave.y_axis_column || selectedYAxisColumn?.name || null,
            series_column: layoutToSave.series_column || stackedChart?.series_column || null,
            stacked_chart: layoutToSave.stacked_chart || effectiveStackedChartType,
        };
        setIsSavingDashboard(true);
        setLayoutMessage("");
        try {
            const endpoint = `/api/dashboard/datasets/${encodeURIComponent(datasetFilter)}/layout`;
            const token = window.localStorage.getItem("adp-access-token");
            let savedLayout;
            let savedWithLegacyApi = false;
            try {
                savedLayout = await apiRequest(endpoint, {
                    method: "PUT",
                    token,
                    body: JSON.stringify(persistedLayout),
                });
            } catch (saveError) {
                if (!/extra inputs are not permitted|input should be/i.test(saveError.message || "")) throw saveError;
                // Keep the page usable with an API process that predates custom axes.
                // Persist the shared fields; retain the axis selection in this session.
                const legacyLayout = {
                    title: persistedLayout.title,
                    visible_widgets: persistedLayout.visible_widgets.filter((widget) => widget !== "custom-chart"),
                    category_column: persistedLayout.category_column,
                    numeric_column: persistedLayout.numeric_column,
                    distribution_chart: persistedLayout.distribution_chart,
                };
                if (!legacyLayout.visible_widgets.length) legacyLayout.visible_widgets = ["value-distribution"];
                savedLayout = await apiRequest(endpoint, {
                    method: "PUT",
                    token,
                    body: JSON.stringify(legacyLayout),
                });
                savedWithLegacyApi = true;
            }
            setDashboardLayout(savedLayout);
            setLayoutDraft({ ...persistedLayout, ...savedLayout });
            setIsEditingDashboard(false);
            setLayoutMessage(savedWithLegacyApi
                ? "Dashboard settings saved. X/Y chart choices remain active for this session; restart the API to save them permanently."
                : "Your dashboard changes have been saved.");
        } catch (saveError) {
            setLayoutMessage(saveError.message || "The dashboard changes could not be saved.");
        } finally {
            setIsSavingDashboard(false);
        }
    };

    const toggleDashboardWidget = (widgetId) => {
        setLayoutDraft((current) => {
            if (!current) return current;
            const visible = current.visible_widgets.includes(widgetId)
                ? current.visible_widgets.filter((id) => id !== widgetId)
                : [...current.visible_widgets, widgetId];
            return { ...current, visible_widgets: visible.length ? visible : current.visible_widgets };
        });
    };

    const cancelDashboardEdit = () => {
        setLayoutDraft(dashboardLayout || defaultLayout(dataset?.name));
        setIsEditingDashboard(false);
        setLayoutMessage("");
    };

    const applyDashboardTemplate = (templateId) => {
        const template = dashboardTemplates.find((item) => item.id === templateId);
        if (!template) return;
        setLayoutDraft(normalizeDashboardLayout({ ...defaultLayout(dataset?.name), ...template.layout }));
        setDashboardTheme(template.theme || "light");
        setLayoutMessage(`Applied “${template.name}”. Save dashboard to keep these settings.`);
    };

    const saveDashboardTemplate = async () => {
        if (!templateName.trim() || !layoutDraft) return;
        try {
            const template = await apiRequest("/api/dashboard/templates", {
                method: "POST",
                token: window.localStorage.getItem("adp-access-token"),
                body: JSON.stringify({ name: templateName.trim(), theme: dashboardTheme, layout: layoutDraft }),
            });
            setDashboardTemplates((current) => [...current, template]);
            setTemplateName("");
            setLayoutMessage("Dashboard template saved.");
        } catch (templateError) {
            setLayoutMessage(templateError.message || "The dashboard template could not be saved.");
        }
    };

    const deleteDashboardTemplate = async (templateId) => {
        try {
            await apiRequest(`/api/dashboard/templates/${encodeURIComponent(templateId)}`, {
                method: "DELETE",
                token: window.localStorage.getItem("adp-access-token"),
            });
            setDashboardTemplates((current) => current.filter((item) => item.id !== templateId));
            setLayoutMessage("Dashboard template deleted.");
        } catch (templateError) {
            setLayoutMessage(templateError.message || "The dashboard template could not be deleted.");
        }
    };

    const createDashboardExport = async () => {
        setIsExportingSummary(true);
        setDownloadMessage("");
        try {
            const savedExport = await apiRequest("/api/dashboard/exports/summary", {
                method: "POST",
                token: window.localStorage.getItem("adp-access-token"),
                body: JSON.stringify({
                    dataset_id: datasetFilter === "all" ? null : Number(datasetFilter),
                    time_range: timeRange,
                }),
            });
            setDashboardExports((current) => [savedExport, ...current]);
            await downloadDashboardExport(savedExport);
            setDownloadMessage("A copy was downloaded to your device and saved in Dashboard downloads.");
        } catch (exportError) {
            setDownloadMessage(exportError.message || "The dashboard summary could not be downloaded.");
        } finally {
            setIsExportingSummary(false);
        }
    };

    const deleteDashboardExport = async () => {
        if (!exportPendingDelete) return;
        const exportId = exportPendingDelete.id;
        try {
            await apiRequest(`/api/dashboard/exports/${encodeURIComponent(exportId)}`, {
                method: "DELETE",
                token: window.localStorage.getItem("adp-access-token"),
            });
            setDashboardExports((current) => current.filter((item) => item.id !== exportId));
            setExportPendingDelete(null);
            setDownloadMessage("The saved dashboard copy was deleted. A copy already downloaded to your device remains there.");
        } catch (deleteError) {
            setDownloadMessage(deleteError.message || "The dashboard download could not be deleted.");
        }
    };

    const retrieveDashboardExport = async (savedExport) => {
        try {
            await downloadDashboardExport(savedExport);
            setDownloadMessage("A copy was downloaded to your device. The saved server copy is unchanged.");
        } catch (downloadError) {
            setDownloadMessage(downloadError.message || "The dashboard download could not be retrieved.");
        }
    };

    const runAnalysis = useCallback(async (targetColumn = null) => {
        if (datasetFilter === "all") {
            setAnalysisMessage("Select a dataset from the Dataset filter before running analysis.");
            return;
        }

        setIsAnalyzing(true);
        setAnalysisProgress(0);
        setAnalysisJobStatus("queued");
        setError("");
        try {
            const token = window.localStorage.getItem("adp-access-token");
            const result = await runAnalysisJob(datasetFilter, token, (job) => {
                setAnalysisProgress(job.progress || 0);
                setAnalysisJobStatus(job.status || "running");
            }, targetColumn);
            const issues = await apiRequest(
                `/api/quality/datasets/${encodeURIComponent(datasetFilter)}/issues`,
                { token },
            );
            setAnalysis(result);
            setQualityIssues(issues);
            setAnalysisProgress(100);
            setAnalysisJobStatus("done");
        } catch (analysisError) {
            setError(analysisError.message || "The dataset could not be analyzed.");
        } finally {
            setIsAnalyzing(false);
        }
    }, [datasetFilter]);

    const applyAnalysisFilters = async () => {
        if (datasetFilter === "all") return;
        setIsApplyingFilters(true);
        setFilterMessage("");
        try {
            const filters = Object.fromEntries(
                Object.entries(analysisFilters)
                    .map(([column, selection]) => [
                        column,
                        Array.isArray(selection)
                            ? selection.filter(Boolean)
                            : selection && typeof selection === "object"
                                ? Object.fromEntries(Object.entries(selection).filter(([, value]) => value !== "" && value !== null && value !== undefined))
                                : selection,
                    ])
                    .filter(([, selection]) => Array.isArray(selection) ? selection.length > 0 : Object.keys(selection || {}).length > 0 || (typeof selection !== "object" && Boolean(selection))),
            );
            const result = await apiRequest(
                `/api/analysis/datasets/${encodeURIComponent(datasetFilter)}/analysis/query`,
                {
                    method: "POST",
                    token: window.localStorage.getItem("adp-access-token"),
                    body: JSON.stringify({ filters }),
                },
            );
            setAnalysis((current) => current ? { ...current, results: result } : current);
            setFilterMessage("Filters applied to the dashboard.");
        } catch (filterError) {
            setFilterMessage(filterError.message || "The selected filters could not be applied.");
        } finally {
            setIsApplyingFilters(false);
        }
    };

    const resetAnalysisFilters = async () => {
        setAnalysisFilters({});
        setFilterMessage("");
        if (datasetFilter !== "all") {
            setIsApplyingFilters(true);
            try {
                const result = await apiRequest(
                    `/api/analysis/datasets/${encodeURIComponent(datasetFilter)}/analysis`,
                    { token: window.localStorage.getItem("adp-access-token") },
                );
                setAnalysis((current) => current ? { ...current, results: result.results } : current);
                setFilterMessage("Filters reset.");
            } catch (filterError) {
                setFilterMessage(filterError.message || "The filters could not be reset.");
            } finally {
                setIsApplyingFilters(false);
            }
        }
    };

    const createManualChart = async () => {
        if (datasetFilter === "all" || !manualChartDimension) return;
        setIsCreatingChart(true);
        setManualChartMessage("");
        setManualChart(null);
        try {
            const chart = await apiRequest(
                `/api/analysis/datasets/${encodeURIComponent(datasetFilter)}/analysis/chart`,
                {
                    method: "POST",
                    token: window.localStorage.getItem("adp-access-token"),
                    body: JSON.stringify({
                        ...manualChartConfig,
                        dimension: manualChartDimension,
                        measure: manualChartConfig.measure || null,
                    }),
                },
            );
            setManualChart(chart);
        } catch (chartError) {
            setManualChartMessage(chartError.message || "The custom chart could not be created.");
        } finally {
            setIsCreatingChart(false);
        }
    };


    return (
        <main className={`workspace-page workspace-page-empty${isWorkspaceOpen ? "" : " workspace-page-collapsed"}`}>
            <aside className="workspace-sidebar" aria-label="Dashboard sections">
                <div className="workspace-sidebar-header"><button className="workspace-hide-control" type="button" aria-label="Hide workspace" aria-expanded={isWorkspaceOpen} onClick={() => setIsWorkspaceOpen(false)}>☰</button></div>
                <button className="workspace-nav-link workspace-nav-home" type="button" disabled>Home</button>
                <Link className="workspace-nav-link active" to="/dashboard" aria-current="page">Dashboard</Link>
                <div className="workspace-download-menu">
                    <button className="workspace-nav-link" type="button" aria-expanded={isDownloadOpen} onClick={() => setIsDownloadOpen((open) => !open)}>Downloads</button>
                    {isDownloadOpen && <div className="workspace-download-dropdown">
                        <button type="button" onClick={createDashboardExport} disabled={isExportingSummary}>
                            {isExportingSummary ? "Saving summary…" : "Download summary CSV"}
                        </button>
                        {dashboardExports.length > 0 && (
                            <div className="workspace-saved-exports">
                                <span>Saved on this website</span>
                                {dashboardExports.map((savedExport) => (
                                    <div key={savedExport.id} className="workspace-saved-export">
                                        <button type="button" onClick={() => retrieveDashboardExport(savedExport)}>
                                            {savedExport.file_name}
                                        </button>
                                        {exportPendingDelete?.id === savedExport.id ? (
                                            <span className="workspace-export-delete-confirmation">
                                                <span>Delete server copy?</span>
                                                <button type="button" onClick={() => setExportPendingDelete(null)}>Cancel</button>
                                                <button type="button" onClick={deleteDashboardExport}>Confirm</button>
                                            </span>
                                        ) : (
                                            <button type="button" onClick={() => setExportPendingDelete(savedExport)}>Delete</button>
                                        )}
                                    </div>
                                ))}
                            </div>
                        )}
                        {downloadMessage && <span className="workspace-download-status" role="status">{downloadMessage}</span>}
                    </div>}
                </div>
                <div className="workspace-sidebar-divider" />
                <Link className="workspace-nav-link" to="/dashboard/settings">Settings</Link>
                <div className="workspace-sidebar-footer">
                    <button className="workspace-logout-button" type="button" onClick={() => {
                        window.localStorage.removeItem("adp-authenticated");
                        window.localStorage.removeItem("adp-access-token");
                        window.localStorage.removeItem("adp-refresh-token");
                        window.dispatchEvent(new Event("adp-auth-changed"));
                        navigate("/login", { replace: true });
                    }}>Logout</button>
                </div>
            </aside>
            {!isWorkspaceOpen && <button className="workspace-show-control" type="button" aria-label="Show workspace" onClick={() => setIsWorkspaceOpen(true)}>☰</button>}

            <section className="workspace-main">
                <div className="workspace-topbar">
                    <div className="workspace-heading-copy">
                        <nav className="workspace-breadcrumb" aria-label="Breadcrumb">
                            <ol>
                                <li><strong>Hello</strong></li>
                                <li aria-current="page"><strong>Welcome, {accountName || "there"}</strong></li>
                            </ol>
                        </nav>
                        <div className="workspace-title-row">
                            <div>
                                <p className="dashboard-eyebrow">DATA WORKSPACE</p>
                                <h1>{layoutDraft?.title || dataset?.name || "Start with your data"}</h1>
                            </div>
                            <span className={`workspace-status-pill${error ? " is-error" : isLoading ? " is-loading" : ""}`}>
                                <span aria-hidden="true" />
                                {error ? "Data needs attention" : isLoading ? "Refreshing data" : dataset ? "Dataset selected" : "Workspace ready"}
                            </span>
                        </div>
                        {analysis && <p className="workspace-subtitle">{`${formatValue(analysis.results.row_count)} rows · ${analysis.results.column_count} columns · analyzed ${new Date(analysis.created_at).toLocaleString()}`}</p>}
                    </div>
                    <div className="workspace-actions">
                        {analysis && <button className="workspace-analysis-button" type="button" onClick={() => window.print()}>Export visual PDF</button>}
                        <Link className="workspace-analysis-button" to="/dashboard?guided=1">Guided dashboard</Link>
                        <button className="workspace-analysis-button" type="button" onClick={runAnalysis} disabled={isAnalyzing || datasetFilter === "all"}>{analysis ? "Regenerate dashboard" : "Generate dashboard"}</button>
                        <button className="workspace-primary-button" type="button" onClick={() => setIsUploadOpen(true)}>Upload dataset</button>
                    </div>
                </div>

                <div className="workspace-filterbar workspace-filterbar-expanded dashboard-filterbar" aria-label="Dashboard filters">
                    <label id="dataset-filter">Dataset<select aria-label="Dataset" value={datasetFilter} onChange={(event) => setDatasetFilter(event.target.value)} disabled={isLoading}>
                        <option value="all">All uploaded datasets</option>
                        {visibleDatasets.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}
                    </select></label>
                    <label>Analysis view<select aria-label="Analysis view" value={analysisView} onChange={(event) => setAnalysisView(event.target.value)}>
                        <option value="overview">Overview</option>
                        <option value="activity">Data activity</option>
                        <option value="summary">Data summary</option>
                    </select></label>
                    <label>Time range<select aria-label="Time range" value={timeRange} onChange={(event) => setTimeRange(event.target.value)}>
                        <option value="all">All available data</option>
                        <option value="7">Last 7 days</option>
                        <option value="30">Last 30 days</option>
                    </select></label>
                    <span className="workspace-updated">{error ? "Dashboard data unavailable" : isLoading ? "Loading datasets…" : dataset ? dataset.name : "No dataset selected"}</span>
                </div>

                {error && <section className="analysis-progress-card" role="alert"><div className="analysis-progress-copy"><div><strong>Dashboard data could not be loaded</strong><p>{error}</p></div></div><button className="panel-link" type="button" onClick={() => setRefreshKey((key) => key + 1)}>Try again</button></section>}
                {location.state?.uploadFailures?.length > 0 && !location.state?.uploadSummary && location.state.uploadFailures.map((failure, index) => <p className="upload-message upload-error" role="alert" key={`${failure}-${index}`}>{failure}</p>)}

                {<div className="workspace-content-grid dataset-dashboard-grid dashboard-controls-grid">
                    <ClassificationPresentation
                        analysis={analysis}
                        dataset={dataset}
                        targetCandidates={targetColumnCandidates}
                        activeTargetColumn={activeTargetColumn}
                        selectedTargetColumn={selectedTargetColumn}
                        setSelectedTargetColumn={setSelectedTargetColumn}
                        runAnalysis={runAnalysis}
                        isAnalyzing={isAnalyzing}
                        qualityIssues={qualityIssues}
                        selectedFeatureColumns={selectedFeatureColumns}
                        setSelectedFeatureColumns={setSelectedFeatureColumns}
                    />
                </div>}
                {location.state?.uploadSummary && !analysis && <section className="analysis-progress-card" role="status">
                    <div className="analysis-progress-copy"><div><strong>Upload complete</strong><p>{location.state.uploadSummary}</p>
                        {location.state.uploadFailures?.map((failure, index) => <p key={`${failure}-${index}`}>{failure}</p>)}
                    </div></div>
                </section>}
                {isAnalyzing && <section className="analysis-progress-card" role="status" aria-live="polite">
                    <div className="analysis-progress-copy"><div><strong>{analysisJobStatus === "queued" ? "Analysis queued" : "Analyzing dataset"}</strong><p>Approximately {analysisProgress}% complete. You can keep this page open while the worker processes the file.</p></div><strong>{analysisProgress}%</strong></div>
                    <progress max="100" value={analysisProgress} aria-label="Analysis progress" />
                </section>}
                {analysis?.results?.analysis_scope?.sampled && <p className="analysis-progress-card" role="note">Row and missing-value counts cover the full dataset. Distributions, correlations, trends, duplicate checks and outlier checks use a sample of {analysis.results.analysis_scope.rows_analyzed.toLocaleString()} rows.</p>}
                {analysisMessage && <section className="analysis-progress-card" role="status"><div className="analysis-progress-copy"><div><strong>Analysis not started</strong><p>{analysisMessage}</p></div></div></section>}
                {isEditingDashboard && layoutDraft && <section className="dashboard-editor" aria-label="Customize dashboard">
                    <div className="dashboard-editor-heading"><div><h2>Customize dashboard</h2><p>Choose a title, charts, and columns. Changes are saved to your account.</p></div></div>
                    <label className="dashboard-editor-title">Dashboard title
                        <input
                            aria-label="Dashboard title"
                            maxLength={120}
                            value={layoutDraft.title}
                            onChange={(event) => setLayoutDraft((current) => ({ ...current, title: event.target.value }))}
                        />
                    </label>
                    <fieldset className="dashboard-widget-options">
                        <legend>Visible sections</legend>
                        {DASHBOARD_WIDGETS.map((widget) => (
                            <label key={widget.id}>
                                <input
                                    type="checkbox"
                                    checked={layoutDraft.visible_widgets.includes(widget.id)}
                                    onChange={() => toggleDashboardWidget(widget.id)}
                                    disabled={layoutDraft.visible_widgets.length === 1 && layoutDraft.visible_widgets.includes(widget.id)}
                                />
                                {widget.label}
                            </label>
                        ))}
                    </fieldset>
                    <div className="dashboard-editor-fields">
                        <label>Saved template
                            <select aria-label="Saved dashboard template" defaultValue="" onChange={(event) => applyDashboardTemplate(event.target.value)}>
                                <option value="">Choose a template</option>
                                {dashboardTemplates.map((template) => <option value={template.id} key={template.id}>{template.name}</option>)}
                            </select>
                        </label>
                        <label>Dashboard theme
                            <select aria-label="Dashboard theme" value={dashboardTheme} onChange={(event) => setDashboardTheme(event.target.value)}>
                                <option value="light">Light</option><option value="dark">Dark</option><option value="teal">Teal</option><option value="executive">Executive</option>
                            </select>
                        </label>
                        <label>X-axis · category
                            <select
                                aria-label="Custom chart X-axis category"
                                value={selectedXAxisColumn?.name || ""}
                                onChange={(event) => {
                                    const nextName = event.target.value || null;
                                    const nextMeasures = Object.keys(axisCharts[nextName]?.measures || {});
                                    setLayoutDraft((current) => ({
                                        ...current,
                                        x_axis_column: nextName,
                                        y_axis_column: nextMeasures[0] || null,
                                    }));
                                }}
                                disabled={!axisCategoryColumns.length}
                            >
                                {axisCategoryColumns.map((column) => <option key={column.name} value={column.name}>{formatColumnName(column.name)}</option>)}
                                {!axisCategoryColumns.length && <option value="">No chartable categories</option>}
                            </select>
                        </label>
                        <label>Y-axis · measure
                            <select
                                aria-label="Custom chart Y-axis measure"
                                value={selectedYAxisColumn?.name || ""}
                                onChange={(event) => setLayoutDraft((current) => ({ ...current, y_axis_column: event.target.value || null }))}
                                disabled={!availableYAxisNames.length}
                            >
                                {numericColumns.filter((column) => availableYAxisNames.includes(column.name)).map((column) => <option key={column.name} value={column.name}>{formatColumnName(column.name)}</option>)}
                                {!availableYAxisNames.length && <option value="">No compatible measures</option>}
                            </select>
                        </label>
                        <label>Value shown
                            <select aria-label="Custom chart value shown" value={selectedAxisAggregation} onChange={(event) => setLayoutDraft((current) => ({ ...current, axis_aggregation: event.target.value }))}>
                                <option value="sum">Total</option><option value="average">Average</option><option value="count">Record count</option><option value="min">Minimum</option><option value="max">Maximum</option>
                            </select>
                        </label>
                        <label>Custom chart style
                            <select aria-label="Custom chart style" value={layoutDraft.axis_chart_type || "bar"} onChange={(event) => setLayoutDraft((current) => ({ ...current, axis_chart_type: event.target.value }))}>
                                <option value="bar">Bar</option><option value="line">Line</option>
                            </select>
                        </label>
                        {!Object.keys(axisCharts).length && <p className="dashboard-layout-status" role="status">Custom axis data is missing from this saved analysis. Restart the backend, then choose Regenerate dashboard to enable these selectors.</p>}
                        <label>Value distribution column
                            <select
                                aria-label="Value distribution column"
                                value={layoutDraft.category_column || selectedDistributionColumn?.name || ""}
                                onChange={(event) => setLayoutDraft((current) => ({ ...current, category_column: event.target.value || null }))}
                                disabled={!categoricalColumns.length}
                            >
                                {categoricalColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}
                                {!categoricalColumns.length && <option value="">No category columns</option>}
                            </select>
                        </label>
                        <label>Category chart style
                            <select
                                aria-label="Category chart style"
                                value={layoutDraft.distribution_chart}
                                onChange={(event) => setLayoutDraft((current) => ({ ...current, distribution_chart: event.target.value }))}
                            >
                                <option value="bar">Horizontal bar</option>
                                <option value="column">Column</option>
                                <option value="pie">Pie</option>
                                <option value="donut">Donut</option>
                            </select>
                        </label>
                        <label>Stacked series column
                            <select aria-label="Stacked series column" value={layoutDraft.series_column || stackedChart?.series_column || ""} onChange={(event) => setLayoutDraft((current) => ({ ...current, series_column: event.target.value || null }))} disabled={categoricalColumns.length < 2}>
                                <option value="">No stacked series</option>
                                {categoricalColumns.filter((column) => column.name !== (layoutDraft.category_column || selectedDistributionColumn?.name)).map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}
                            </select>
                        </label>
                        <label>Stacked chart style
                            <select aria-label="Stacked chart style" value={layoutDraft.stacked_chart || "none"} onChange={(event) => setLayoutDraft((current) => ({ ...current, stacked_chart: event.target.value }))} disabled={!stackedChart}>
                                <option value="none">Off</option><option value="bar">Stacked bar</option><option value="area">Stacked area</option>
                            </select>
                        </label>
                        <label>Numeric profile column
                            <select
                                aria-label="Numeric profile column"
                                value={layoutDraft.numeric_column || selectedNumericColumn?.name || ""}
                                onChange={(event) => setLayoutDraft((current) => ({ ...current, numeric_column: event.target.value || null }))}
                                disabled={!numericColumns.length}
                            >
                                {numericColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}
                                {!numericColumns.length && <option value="">No numeric columns</option>}
                            </select>
                        </label>
                    </div>
                    <div className="dashboard-editor-actions">
                        <button className="workspace-primary-button" type="button" onClick={() => saveDashboardLayout()} disabled={isSavingDashboard || !layoutDraft.title.trim()}>{isSavingDashboard ? "Saving…" : "Save dashboard"}</button>
                        <input className="dashboard-template-name" aria-label="New template name" placeholder="Template name" value={templateName} onChange={(event) => setTemplateName(event.target.value)} />
                        <button type="button" className="workspace-analysis-button" onClick={saveDashboardTemplate} disabled={!templateName.trim()}>Save as template</button>
                        {dashboardTemplates.map((template) => <button type="button" className="dashboard-template-delete" key={template.id} onClick={() => deleteDashboardTemplate(template.id)} aria-label={`Delete ${template.name}`}>Delete {template.name}</button>)}
                        <button type="button" className="report-preview-close" onClick={cancelDashboardEdit} disabled={isSavingDashboard}>Cancel</button>
                    </div>
                </section>}

                {false && analysis && classificationModel?.available && <section className="classification-dashboard" aria-label="Machine learning classification results">
                    <div className="classification-dashboard-heading"><div><p className="dashboard-eyebrow">BACKEND MACHINE-LEARNING RESULT</p><h2>Classification results</h2><p>Target: <strong>{formatColumnName(classificationModel.target_column)}</strong>. Metrics are calculated on a held-out test set by the backend.</p></div></div>
                    <div className="classification-metric-grid">
                        {[['Accuracy', classificationModel.accuracy], ['Precision', classificationModel.precision_weighted], ['Recall', classificationModel.recall_weighted]].map(([label, value]) => <article key={label}><span>{label}</span><strong>{(Number(value) * 100).toFixed(1)}%</strong><small>Weighted test-set score</small></article>)}
                        <article><span>Test records</span><strong>{formatValue(classificationModel.test_records)}</strong><small>{formatValue(classificationModel.train_records)} used for training</small></article>
                    </div>
                    <div className="classification-detail-grid">
                        <article className="classification-card"><h3>Confusion matrix</h3><p>Rows are actual classes; columns are predicted classes.</p><div className="classification-table-wrap"><table className="classification-table"><thead><tr><th>Actual \ Predicted</th>{classificationModel.classes.map((label) => <th key={label}>{label}</th>)}</tr></thead><tbody>{classificationModel.confusion_matrix.map((row, rowIndex) => <tr key={classificationModel.classes[rowIndex]}><th>{classificationModel.classes[rowIndex]}</th>{row.map((value, columnIndex) => <td key={`${rowIndex}-${columnIndex}`}>{value}</td>)}</tr>)}</tbody></table></div></article>
                        <article className="classification-card"><h3>Feature importance</h3><p>Relative contribution used by the backend model.</p><div className="classification-importance-list">{classificationModel.feature_importance.map((item) => <div className="classification-importance-row" key={item.column}><span title={item.column}>{formatColumnName(item.column)}</span><span className="classification-importance-track"><span style={{ width: `${Math.max(2, item.importance * 100)}%` }} /></span><strong>{(item.importance * 100).toFixed(1)}%</strong></div>)}</div></article>
                    </div>
                </section>}

                {false && analysis && targetSummary?.positive_label && <section className="outcome-dashboard" aria-label="Outcome dashboard">
                    <div className="outcome-header"><p className="dashboard-eyebrow">GENERATED ANALYTICAL DASHBOARD</p><h2>{formatColumnName(targetSummary.column)} outcome dashboard</h2><p>Explore the overall outcome and how it varies across groups in this dataset.</p></div>
                    <div className="outcome-overview-grid">
                        <article className="outcome-rate-card">
                            <OutcomeRateGauge rate={targetSummary.positive_rate} label={targetSummary.positive_label} />
                            <div className="outcome-rate-copy"><h3>Overall {formatColumnName(targetSummary.column)} rate</h3><p>{formatValue(targetSummary.positive_count)} of {formatValue(targetSummary.labeled_count ?? analysis.results.row_count)} labeled records are marked <strong>{targetSummary.positive_label}</strong>.</p></div>
                            <div className="outcome-class-counts" aria-label="Outcome counts">
                                {Object.entries(targetSummary.class_counts || {}).map(([label, count]) => (
                                    <div key={label} className={label.toLowerCase() === targetSummary.positive_label.toLowerCase() ? "outcome-class-positive" : ""}>
                                        <strong>{formatValue(count)}</strong><span>{label}</span>
                                    </div>
                                ))}
                            </div>
                        </article>
                        <div className="outcome-kpi-grid">
                            <article><span>Records analyzed</span><strong>{formatValue(analysis.results.row_count)}</strong><small>In the current selection</small></article>
                            <article><span>Features analyzed</span><strong>{formatValue(analysis.results.column_count - 1)}</strong><small>Excluding {formatColumnName(targetSummary.column)}</small></article>
                            <article><span>Feature comparisons</span><strong>{formatValue(segmentCharts.length)}</strong><small>Observed across available groups</small></article>
                            <article><span>Data completeness</span><strong>{analysisQualityScore === null ? "—" : `${analysisQualityScore}%`}</strong><small>{formatValue(analysis.results.missing_cells)} missing cells · {formatValue(analysis.results.duplicate_rows)} duplicates</small></article>
                        </div>
                    </div>
                    {analysis.results.analytical_warnings?.map((warning) => <div className="outcome-warning" role="note" key={warning}>{warning}</div>)}
                    <div className="outcome-segment-grid">{segmentCharts.map((chart) => <article className="outcome-segment-card" key={chart.dimension}>
                        <div className="outcome-segment-heading"><div><h3>{chart.title}</h3><p>{chart.subtitle}</p></div><span className="outcome-segment-benchmark">Overall <strong>{targetSummary.positive_rate}%</strong></span></div>
                        <div className="outcome-bar-list">{chart.points.map((point) => <div className="outcome-bar-row" key={point.label}>
                            <span className="outcome-label" title={point.label}>{point.label}</span>
                            <span className="outcome-track"><span style={{ width: `${Math.max(1, point.rate)}%` }} /></span>
                            <strong>{point.rate}%</strong>
                            <small>{formatValue(point.count)}{point.count < MIN_SEGMENT_SAMPLE_SIZE ? " · small sample" : ""}</small>
                        </div>)}</div>
                        <p className="outcome-chart-explanation">Each bar shows the share of records marked {targetSummary.positive_label} within that {formatColumnName(chart.dimension)} group. The number beside it is the group size; compare groups within this chart, not across unrelated datasets.</p>
                    </article>)}</div>
                    <div className="outcome-detail-grid outcome-explorer-grid">
                        <article className="outcome-detail-card">
                            <div className="outcome-section-heading"><div><h3>Segment explorer</h3><p>Compare one group with the dataset-wide outcome rate.</p></div></div>
                            {segmentExplorerChart && segmentExplorerPoint ? <>
                                <div className="outcome-explorer-controls">
                                    <label>Segment by<select aria-label="Segment by" value={segmentExplorerChart.dimension} onChange={(event) => {
                                        setSegmentExplorerDimension(event.target.value);
                                        setSegmentExplorerLabel("");
                                    }}>
                                        {availableSegmentCharts.map((chart) => <option key={chart.dimension} value={chart.dimension}>{chart.title}</option>)}
                                    </select></label>
                                    <label>Group<select aria-label="Segment group" value={segmentExplorerPoint.label} onChange={(event) => setSegmentExplorerLabel(event.target.value)}>
                                        {segmentExplorerChart.points.map((point) => <option key={point.label} value={point.label}>{point.label}</option>)}
                                    </select></label>
                                </div>
                                <div className="outcome-explorer-result">
                                    <OutcomeRateGauge rate={segmentExplorerPoint.rate} label={targetSummary.positive_label} />
                                    <div><strong>{formatValue(segmentExplorerPoint.count)} matching records</strong>
                                        <p>{segmentExplorerPoint.rate}% marked {targetSummary.positive_label} in {segmentExplorerPoint.label}.</p>
                                        <p className="outcome-explorer-delta">{Math.abs(segmentExplorerPoint.rate - targetSummary.positive_rate).toFixed(1)} points {segmentExplorerPoint.rate > targetSummary.positive_rate ? "above" : segmentExplorerPoint.rate < targetSummary.positive_rate ? "below" : "at"} the overall rate.</p>
                                        {segmentExplorerPoint.count < MIN_SEGMENT_SAMPLE_SIZE && <p className="outcome-sample-warning">Small group size; treat this comparison as exploratory.</p>}
                                    </div>
                                </div>
                            </> : <p className="outcome-muted-note">No suitable groups were found for a segment comparison.</p>}
                            <p className="outcome-caveat">Group patterns describe these records; they do not predict individuals or prove cause.</p>
                        </article>
                    </div>
                    <div className="outcome-detail-grid outcome-closing-grid">
                        <article className="outcome-detail-card">
                            <div className="outcome-section-heading"><div><h3>Findings and suggested actions</h3><p>Patterns are descriptive; review context and sample sizes before deciding what to do.</p></div></div>
                            <div className="outcome-findings-list">
                                {highestSegment ? <FindingActionRow
                                    key="highest-outcome"
                                    finding={<><strong>{highestSegment.label}</strong> in {formatColumnName(highestSegment.dimensionTitle)} has the highest observed {targetSummary.positive_label} rate: {highestSegment.rate}% across {formatValue(highestSegment.count)} records.</>}
                                    action="Check the group size, data quality, and collection context. If this pattern matters, discuss appropriate follow-up with the relevant subject-matter team."
                                /> : <FindingActionRow
                                    key="no-comparable-outcome"
                                    finding={`No segment comparison has at least ${MIN_SEGMENT_SAMPLE_SIZE} records to support a stable rate comparison.`}
                                    action="Review group definitions or gather more records before comparing outcome rates."
                                />}
                                {lowestSegment && <FindingActionRow
                                    key="lowest-outcome"
                                    finding={<><strong>{lowestSegment.label}</strong> in {formatColumnName(lowestSegment.dimensionTitle)} has the lowest observed rate: {lowestSegment.rate}% across {formatValue(lowestSegment.count)} records.</>}
                                    action="Compare its sample and collection conditions with other groups; a lower rate does not establish a protective cause."
                                />}
                                {analysis.results.missing_cells > 0 && <FindingActionRow
                                    key="missing-outcome-data"
                                    finding={`${formatValue(analysis.results.missing_cells)} cells are missing and may affect the comparisons.`}
                                    action="Review which fields and groups contain missing values before interpreting differences."
                                />}
                            </div>
                        </article>
                        <aside className="outcome-about-data">
                            <h3>About this data</h3>
                            <ul>
                                <li>{formatValue(analysis.results.row_count)} records across {formatValue(analysis.results.column_count)} fields; {formatValue(analysis.results.missing_cells)} missing cells and {formatValue(analysis.results.duplicate_rows)} duplicate rows.</li>
                                <li>The outcome is the recorded value of <strong>{formatColumnName(targetSummary.column)}</strong>; the charts compare its observed rate with one feature at a time.</li>
                                <li>These are descriptive patterns, not proof of cause, individual predictions, or a diagnosis. Confirm definitions and collection context against the source data.</li>
                            </ul>
                        </aside>
                    </div>
                </section>}

                {false && (analysis && (!targetSummary || !targetSummary.positive_label) ? (
                    <section className="outcome-dashboard generic-data-dashboard" aria-label="Dataset overview dashboard">
                        <div className="outcome-header"><p className="dashboard-eyebrow">GENERATED ANALYTICAL DASHBOARD</p><h2>{dataset?.name || "Dataset"} dashboard</h2><p>Explore patterns, summaries, and data quality in this dataset.</p></div>
                        <div className="outcome-overview-grid">
                            <article className="outcome-rate-card generic-data-summary">
                                <div className="generic-record-total">
                                    <strong>{formatValue(targetSummary ? targetSummary.class_count : analysis.results.row_count)}</strong>
                                    <span>{targetSummary ? `Classes in ${formatColumnName(targetSummary.column)}` : "Records analyzed"}</span>
                                </div>
                                <div className="outcome-rate-copy">
                                    <h3>{targetSummary
                                        ? `${formatColumnName(targetSummary.column)} class overview`
                                        : "Dataset feature overview"}</h3>
                                    <p>{targetSummary
                                        ? `${formatValue(analysis.results.row_count)} records are grouped into ${targetSummary.class_count} observed ${formatColumnName(targetSummary.column)} classes. Charts below show how those classes are distributed across dataset features.`
                                        : `${formatValue(analysis.results.column_count)} fields analyzed. The charts below show value counts for categorical features and record distributions across numeric ranges.`}</p>
                                </div>
                                <div className="outcome-class-counts" aria-label="Field types">
                                    <div><strong>{formatValue(analysis.results.row_count)}</strong><span>Records analyzed</span></div>
                                    <div><strong>{analysisColumns.length}</strong><span>Features analyzed</span></div>
                                </div>
                            </article>
                            <div className="outcome-kpi-grid">
                                <article><span>Records analyzed</span><strong>{formatValue(analysis.results.row_count)}</strong><small>In the current selection</small></article>
                                <article><span>Feature charts</span><strong>{formatValue(targetSummary
                                    ? classFeatureCharts.length + 1
                                    : featureDistributionCharts.length + numericFeatureProfiles.length + measureSegmentCharts.length)}</strong><small>Available for the selected dataset</small></article>
                                <article><span>Data completeness</span><strong>{analysisQualityScore === null ? "—" : `${analysisQualityScore}%`}</strong><small>{formatValue(analysis.results.missing_cells)} missing cells · {formatValue(analysis.results.duplicate_rows)} duplicates</small></article>
                                <article><span>Quality findings</span><strong>{formatValue(qualityIssues.length)}</strong><small>{qualityIssues.length ? "Review detected findings" : "No findings to review"}</small></article>
                            </div>
                        </div>
                        {targetDistributionChart && <article className="outcome-segment-card class-distribution-card">
                            <div className="outcome-segment-heading">
                                <div><h3>{targetDistributionChart.title}</h3><p>Records in each observed target class</p></div>
                                <span className="outcome-segment-benchmark">Target feature <strong>{formatColumnName(targetSummary.column)}</strong></span>
                            </div>
                            <ClassFeatureChart chart={targetDistributionChart} />
                            <p className="outcome-chart-explanation">Each bar shows the count for a class in {formatColumnName(targetSummary.column)}. This identifies the dataset's outcome categories and how common they are; it is not a prediction of future attacks.</p>
                        </article>}
                        {classFeatureCharts.length > 0 && <div className="outcome-segment-grid class-feature-grid">{classFeatureCharts.map((chart) => (
                            <article className="outcome-segment-card" key={chart.dimension}>
                                <div className="outcome-segment-heading">
                                    <div><h3>{chart.title}</h3><p>{chart.subtitle}</p></div>
                                    <span className="outcome-segment-benchmark">Grouped by <strong>{chart.dimension_type === "numeric_range" ? "value range" : "feature value"}</strong></span>
                                </div>
                                <ClassFeatureChart chart={chart} />
                                <p className="outcome-chart-explanation">Each bar is a {formatColumnName(chart.dimension)} group. Its colored sections show how records in that group split across {formatColumnName(targetSummary.column)} classes; the number at the end is the group size. This is an observed association, not proof that the feature causes a class.</p>
                            </article>
                        ))}</div>}
                        {numericFeatureProfiles.length > 0 && <div className="outcome-segment-grid generic-measure-segment-grid">{numericFeatureProfiles.map((column) => (
                            <article className="outcome-segment-card" key={column.name}>
                                <div className="outcome-segment-heading">
                                    <div><h3>{formatColumnName(column.name)} distribution</h3><p>Record frequency across observed value ranges</p></div>
                                    <span className="outcome-segment-benchmark">Feature <strong>{formatColumnName(column.name)}</strong></span>
                                </div>
                                <HistogramChart column={column} />
                                <p className="outcome-chart-explanation">Each interval groups values of {formatColumnName(column.name)}; a taller bar means more records fall in that range. This describes this feature's distribution, not a relationship with another field.</p>
                            </article>
                        ))}</div>}
                        {measureSegmentCharts.length > 0 && <div className="outcome-segment-grid generic-measure-segment-grid">{measureSegmentCharts.map((chart) => {
                            const chartKey = `${dataset?.id || datasetFilter}:${chart.dimension}`;
                            const chartType = featureChartTypes[chartKey] || "bar";
                            return <article className="outcome-segment-card" key={chart.dimension}>
                                <div className="outcome-segment-heading">
                                    <div><h3>{chart.title}</h3><p>{chart.subtitle}</p></div>
                                    <div className="generic-segment-chart-controls">
                                        <span className="outcome-segment-benchmark">Overall average <strong>{formatValue(measureSummary?.mean)}</strong></span>
                                        <label className="dataset-chart-select">Chart
                                            <select aria-label={`${chart.title} chart type`} value={chartType} onChange={(event) => setFeatureChartTypes((current) => ({ ...current, [chartKey]: event.target.value }))}>
                                                <option value="bar">Bar</option>
                                                <option value="column">Column</option>
                                                {chart.dimension_type === "numeric_range" && <option value="line">Line</option>}
                                            </select>
                                        </label>
                                    </div>
                                </div>
                                <MeasureSegmentChart chart={chart} chartType={chartType} />
                                <p className="outcome-chart-explanation">{chart.dimension_type === "numeric_range"
                                    ? chartType === "line"
                                        ? `Each point is the average ${formatColumnName(chart.measure_column)} in an ordered ${formatColumnName(chart.dimension)} range. The line connects ranges to show a pattern; it does not connect individual records.`
                                        : `Each ${chartType === "column" ? "column" : "bar"} compares the average ${formatColumnName(chart.measure_column)} across ordered ${formatColumnName(chart.dimension)} ranges. Values and group sizes are shown for comparison.`
                                    : `Each ${chartType === "column" ? "column" : "bar"} compares the average ${formatColumnName(chart.measure_column)} for a ${formatColumnName(chart.dimension)} group. Values are descriptive group averages, not evidence that the feature causes the difference.`}</p>
                            </article>;
                        })}</div>}
                        {featureDistributionCharts.length > 0 && <div className="outcome-segment-grid generic-measure-segment-grid">{featureDistributionCharts.map((chart) => {
                            const chartKey = `${dataset?.id || datasetFilter}:${chart.dimension}`;
                            const chartType = featureChartTypes[chartKey] || "bar";
                            const chartColumn = {
                                name: chart.dimension,
                                top_values: chart.points.map((point) => ({ value: point.label, count: point.count })),
                            };
                            return <article className="outcome-segment-card" key={chart.dimension}>
                                <div className="outcome-segment-heading">
                                    <div><h3>{chart.title}</h3><p>{chart.subtitle}</p></div>
                                    <div className="generic-segment-chart-controls">
                                        <span className="outcome-segment-benchmark">Feature values <strong>{chart.points.length}</strong></span>
                                        <label className="dataset-chart-select">Chart
                                            <select aria-label={`${chart.title} chart type`} value={chartType} onChange={(event) => setFeatureChartTypes((current) => ({ ...current, [chartKey]: event.target.value }))}>
                                                <option value="bar">Bar</option>
                                                <option value="column">Column</option>
                                                <option value="pie">Pie</option>
                                                <option value="donut">Donut</option>
                                            </select>
                                        </label>
                                    </div>
                                </div>
                                <DistributionChart column={chartColumn} chartType={chartType} />
                                <p className="outcome-chart-explanation">{chartType === "pie" || chartType === "donut"
                                    ? "Slices show each displayed value's share of the displayed categories."
                                    : `Each ${chartType === "column" ? "column height" : "bar length"} shows the number of records for a value in ${formatColumnName(chart.dimension)}.`} The chart shows up to eight frequent values and groups the rest as “Other values.” This describes one feature and does not compare it with other features.</p>
                            </article>;
                        })}</div>}
                        {measureSummary && measureSegmentCharts.length === 0 && measureSummaryColumn && <div className="outcome-segment-grid">
                            <article className="outcome-segment-card">
                                <div className="outcome-segment-heading"><div><h3>{formatColumnName(measureSummary.column)} distribution</h3><p>Record frequency across this feature's value ranges.</p></div></div>
                                <HistogramChart column={measureSummaryColumn} />
                                <p className="outcome-chart-explanation">Each interval groups numeric values into a range; its bar shows how many records fall there. This describes the spread of {formatColumnName(measureSummary.column)}, not how it relates to another feature.</p>
                            </article>
                        </div>}
                        {!measureSummary && !targetDistributionChart && featureDistributionCharts.length === 0 && numericFeatureProfiles.length === 0 && classFeatureCharts.length === 0 && measureSegmentCharts.length === 0 && <div className="outcome-detail-grid">
                            <article className="outcome-detail-card">
                                <div className="outcome-section-heading"><div><h3>No groupable features found</h3><p>This dataset has no suitable measure or low-cardinality field groups to compare.</p></div></div>
                                <p className="outcome-muted-note">Use the filters or Build a chart controls above to explore specific columns.</p>
                            </article>
                        </div>}
                        {measureSummary && measureSegmentCharts.length > 0 && <div className="outcome-detail-grid outcome-explorer-grid">
                            <article className="outcome-detail-card">
                                <div className="outcome-section-heading"><div><h3>Segment explorer</h3><p>Compare a group's average with the dataset-wide average.</p></div></div>
                                {segmentExplorerChart && segmentExplorerPoint ? <>
                                    <div className="outcome-explorer-controls">
                                        <label>Segment by<select aria-label="Measure segment by" value={segmentExplorerChart.dimension} onChange={(event) => {
                                            setSegmentExplorerDimension(event.target.value);
                                            setSegmentExplorerLabel("");
                                        }}>
                                            {availableSegmentCharts.map((chart) => <option key={chart.dimension} value={chart.dimension}>{chart.title}</option>)}
                                        </select></label>
                                        <label>Group<select aria-label="Measure segment group" value={segmentExplorerPoint.label} onChange={(event) => setSegmentExplorerLabel(event.target.value)}>
                                            {segmentExplorerChart.points.map((point) => <option key={point.label} value={point.label}>{point.label}</option>)}
                                        </select></label>
                                    </div>
                                    <div className="outcome-explorer-result">
                                        <div className="generic-measure-value">{formatValue(segmentExplorerPoint.value)}</div>
                                        <div><strong>{formatValue(segmentExplorerPoint.count)} matching records</strong>
                                            <p>Average {formatColumnName(measureSummary.column)} for {segmentExplorerPoint.label}.</p>
                                            <p className="outcome-explorer-delta">{formatValue(Math.abs(segmentExplorerPoint.value - measureSummary.mean))} {segmentExplorerPoint.value > measureSummary.mean ? "above" : segmentExplorerPoint.value < measureSummary.mean ? "below" : "at"} the overall average.</p>
                                            {segmentExplorerPoint.count < MIN_SEGMENT_SAMPLE_SIZE && <p className="outcome-sample-warning">Small group size; treat this comparison as exploratory.</p>}
                                        </div>
                                    </div>
                                </> : <p className="outcome-muted-note">No suitable groups were found for a segment comparison.</p>}
                                <p className="outcome-caveat">These are descriptive group averages; they do not establish cause or predict individual values.</p>
                            </article>
                        </div>}
                    {(analysisView === "overview" || analysisView === "activity" || analysisView === "summary") && <div className="workspace-content-grid dataset-dashboard-grid">
                        {(analysisView === "overview" || analysisView === "activity") && visibleWidgets.has("custom-chart") && axisRecords.length > 0 && <article className="dashboard-panel dataset-chart-panel">
                            <div className="panel-heading"><div><h2>{layoutDraft?.title || "Custom X/Y chart"}</h2><p>Compare a selected category and measure.</p></div></div>
                            <AxisChart records={axisRecords} xAxis={selectedXAxisColumn?.name} yAxis={selectedYAxisColumn?.name} chartType={layoutDraft?.axis_chart_type || "bar"} />
                        </article>}
                        {trend.length > 0 && <article className="dashboard-panel dataset-chart-panel dashboard-trend-panel">
                            <div className="panel-heading"><div><h2>{trendMeasureColumn ? `${formatColumnName(trendMeasureColumn)} over time` : `Records by ${formatColumnName(trendDateColumn)}`}</h2><p>{trendMeasureColumn ? `${analysis.results.trend_aggregation === "mean" ? "Average" : "Total"} ${formatColumnName(trendMeasureColumn)} for each date period.` : `Number of dataset rows recorded in each ${formatColumnName(trendDateColumn)} period.`}</p></div><div className="dataset-chart-heading-controls"><label className="dataset-chart-select">Chart style<select aria-label="Trend chart style" value={trendChartType} onChange={(event) => setTrendChartType(event.target.value)}><option value="bar">Bars</option><option value="area">Area</option></select></label><label className="dataset-chart-select">Range<select aria-label="Trend range" value={trendRange} onChange={(event) => setTrendRange(event.target.value)}><option value="all">All periods</option><option value="6">Last 6</option><option value="3">Last 3</option></select></label></div></div>
                            <TrendChart trend={visibleTrend} measureColumn={trendMeasureColumn} dateColumn={trendDateColumn} aggregation={analysis.results.trend_aggregation} chartType={trendChartType} onSelect={setSelectedTrendPoint} />
                            {selectedTrendPoint && <div className="dashboard-drilldown" role="status"><strong>{selectedTrendPoint.period}</strong><span>{formatValue(selectedTrendPoint.value)} {trendMeasureColumn ? formatColumnName(trendMeasureColumn) : "records"}</span><small>{formatValue(selectedTrendPoint.count)} rows included</small><button type="button" onClick={() => setSelectedTrendPoint(null)}>Clear</button></div>}
                        </article>}
                        {effectiveStackedChartType !== "none" && <article className="dashboard-panel dataset-chart-panel dashboard-stacked-panel">
                            <div className="panel-heading"><div><h2>{stackedChart ? `${formatColumnName(stackedChart.measure_column)} by ${formatColumnName(stackedChart.category_column)}` : "Stacked comparison"}</h2><p>{stackedChart ? `Stacked by ${formatColumnName(stackedChart.series_column)} using ${stackedChart.aggregation}.` : "This dataset does not have enough compatible fields for a stacked chart."}</p></div></div>
                            <StackedChart chart={stackedChart} chartType={effectiveStackedChartType} />
                        </article>}
                        {(analysisView === "overview" || analysisView === "activity") && visibleWidgets.has("value-distribution") && selectedDistributionColumn && <article className="dashboard-panel dataset-chart-panel">
                            <div className="panel-heading">
                                <div><h2>Category breakdown</h2><p>Compare the most common groups. Bars compare counts; pie and donut charts compare each group’s share.</p></div>
                                <div className="dataset-chart-heading-controls">
                                    {selectedDistributionColumn && <span className="dataset-chart-selected-column">{selectedDistributionColumn.name}</span>}
                                    <label className="dataset-chart-select">Chart style
                                        <select aria-label="Category chart style" value={layoutDraft?.distribution_chart || "bar"} onChange={(event) => saveDashboardLayout({ ...layoutDraft, distribution_chart: event.target.value })} disabled={isSavingDashboard}>
                                            <option value="bar">Bar</option>
                                            <option value="column">Column</option>
                                            <option value="pie">Pie</option>
                                            <option value="donut">Donut</option>
                                        </select>
                                    </label>
                                </div>
                            </div>
                            {selectedDistributionColumn
                                ? <DistributionChart column={selectedDistributionColumn} chartType={layoutDraft?.distribution_chart || "bar"} />
                                : <p className="dataset-chart-empty">No categorical columns were detected. Use the numeric profile to explore your values.</p>}
                            {selectedDistributionColumn && <p className="outcome-chart-explanation">This chart counts each value in {formatColumnName(selectedDistributionColumn.name)}. A pie or donut shows shares of the displayed values; it does not compare this feature with another field.</p>}
                        </article>}
                        {(analysisView === "overview" || analysisView === "activity") && visibleWidgets.has("numeric-profile") && numericColumns.length > 0 && <article className="dashboard-panel dataset-chart-panel">
                            <div className="panel-heading">
                                <div><h2>{selectedNumericColumn ? `${formatColumnName(selectedNumericColumn.name)} summary` : "Numeric summary"}</h2><p>Range and central tendency for this measure.</p></div>
                                {selectedNumericColumn && <span className="dataset-chart-selected-column">{selectedNumericColumn.name}</span>}
                            </div>
                            {selectedNumericColumn
                                ? <NumericProfileChart column={selectedNumericColumn} />
                                : <p className="dataset-chart-empty">No numeric columns were detected in this dataset.</p>}
                            {selectedNumericColumn && <p className="outcome-chart-explanation">Minimum and maximum show the range; mean and median summarize the center. A difference between mean and median can indicate a skewed distribution.</p>}
                        </article>}
                        {(analysisView === "overview" || analysisView === "activity") && visibleWidgets.has("numeric-profile") && numericColumns.length > 0 && <article className="dashboard-panel dataset-chart-panel">
                            <div className="panel-heading">
                                <div><h2>{selectedNumericColumn ? `${formatColumnName(selectedNumericColumn.name)} ranges` : "Value ranges"}</h2><p>How records are distributed across numeric ranges.</p></div>
                                {selectedNumericColumn && <span className="dataset-chart-selected-column">{selectedNumericColumn.name}</span>}
                            </div>
                            {selectedNumericColumn
                                ? <HistogramChart column={selectedNumericColumn} />
                                : <p className="dataset-chart-empty">A histogram appears when the dataset contains a numeric column.</p>}
                            {selectedNumericColumn && <p className="outcome-chart-explanation">Each interval groups numeric values; taller bars mean more records fall in that range. The histogram describes one field's distribution.</p>}
                        </article>}
                        {(analysisView === "overview" || analysisView === "summary") && visibleWidgets.has("missing-values") && <article className="dashboard-panel dataset-chart-panel">
                                <div className="panel-heading"><div><h2>Data completeness</h2><p>Fields that need the most attention</p></div></div>
                            {missingColumns.length ? (
                                <div className="dataset-chart-bars" role="img" aria-label="Missing values by column">
                                    {missingColumns.map((column) => (
                                        <div className="dataset-chart-row" key={column.name}>
                                            <span className="dataset-chart-label" title={column.name}>{column.name}</span>
                                            <span className="dataset-chart-track"><span className="dataset-chart-bar dataset-chart-bar-warning" style={{ width: `${column.missing_count / Math.max(1, analysis.results.row_count) * 100}%` }} /></span>
                                            <strong>{formatValue(column.missing_count)}</strong>
                                        </div>
                                    ))}
                                </div>
                            ) : <p className="dataset-chart-empty">Great quality: no missing values were detected.</p>}
                            {missingColumns.length > 0 && <p className="outcome-chart-explanation">Bar length compares missing-cell counts by field. It helps identify where data is incomplete; it does not describe the values of those records.</p>}
                        </article>}
                        {(analysisView === "overview" || analysisView === "summary") && visibleWidgets.has("column-overview") && <article className="dashboard-panel dataset-chart-panel">
                                <div className="panel-heading"><div><h2>Dataset fields</h2><p>Detected types, distinct values, and completeness</p></div></div>
                            <div className="dataset-columns-table-wrap"><table className="dataset-columns-table">
                                <thead><tr><th scope="col">Column</th><th scope="col">Type</th><th scope="col">Unique</th><th scope="col">Missing</th></tr></thead>
                                <tbody>{analysisColumns.map((column) => <tr key={column.name}>
                                    <td>{column.name}</td><td><span className="dataset-type-pill">{column.inferred_type}{column.classification && column.classification !== column.inferred_type ? ` · ${column.classification}` : ""}</span></td><td>{formatValue(column.unique_count)}</td><td>{formatValue(column.missing_count)}</td>
                                </tr>)}</tbody>
                            </table></div>
                        </article>}
                        {(analysisView === "overview" || analysisView === "summary") && visibleWidgets.has("data-quality") && <article className="dashboard-panel dataset-chart-panel dataset-quality-panel">
                            <div className="panel-heading"><div><h2>Data quality checks</h2><p>Review missing data, duplicate rows, and detected findings.</p></div></div>
                            <DataQualitySummary results={analysis.results} issues={qualityIssues} datasetId={dataset?.id} />
                        </article>}
                        {(analysisView === "overview" || analysisView === "summary") && <PreparationSummary results={analysis.results} />}
                        {(analysisView === "overview" || analysisView === "summary") && <article className="dashboard-panel dataset-chart-panel">
                            <div className="panel-heading"><div><h2>Recommended analysis</h2><p>Charts selected from the detected data types and available fields.</p></div></div>
                            {chartRecommendations.length ? (
                                <ul className="dataset-recommendation-list">
                                    {chartRecommendations.map((recommendation) => <li key={`${recommendation.chart_type}-${recommendation.title}`}><strong>{recommendation.title}</strong><span>{formatColumnName(recommendation.chart_type)} · {recommendation.aggregation || "descriptive"}</span></li>)}
                                </ul>
                            ) : <p className="dataset-chart-empty">There are not enough compatible fields for an automatic chart recommendation.</p>}
                            {analysis.results.filters?.length > 0 && <p className="dataset-chart-caption">Available filters: {analysis.results.filters.map((filter) => filter.column).join(", ")}</p>}
                        </article>}
                        {visibleWidgets.has("insights") && <article className="dashboard-panel dataset-insight-panel">
                             <div className="panel-heading"><div><h2>Key findings for {dataset?.name || "this dataset"}</h2><p>Plain-language highlights from the analysis</p></div></div>
                            <ul>
                                {(analysis.results.insights || []).map((insight) => <li key={`${insight.kind}-${insight.column || insight.text}`}><strong>{insight.kind === "quality" ? "Data quality" : "Finding"}:</strong> {insight.text}</li>)}
                                <li><strong>{analysis.results.row_count.toLocaleString()}</strong> rows across <strong>{analysis.results.column_count}</strong> columns.</li>
                                {selectedDistributionColumn?.top_values?.[0] && <li><strong>{selectedDistributionColumn.top_values[0].value}</strong> is the most common value in <strong>{selectedDistributionColumn.name}</strong> ({formatValue(selectedDistributionColumn.top_values[0].count)} records).</li>}
                                {selectedNumericColumn?.statistics && <li><strong>{selectedNumericColumn.name}</strong> ranges from {formatValue(selectedNumericColumn.statistics.minimum)} to {formatValue(selectedNumericColumn.statistics.maximum)}; its average is {formatValue(selectedNumericColumn.statistics.mean)}.</li>}
                                {missingColumns.length
                                    ? <li><strong>{missingColumns[0].name}</strong> needs the most attention, with {formatValue(missingColumns[0].missing_count)} blank values.</li>
                                    : <li>Every analyzed field has a value; no missing cells were found.</li>}
                                <li>{formatValue(analysis.results.duplicate_rows)} duplicate rows detected. {qualityIssues.length ? `${qualityIssues.length} quality findings are available to review.` : "No additional quality findings need review."}</li>
                            </ul>
                        </article>}
                    </div>}
                    <div className="outcome-detail-grid outcome-closing-grid">
                        <article className="outcome-detail-card">
                            <div className="outcome-section-heading"><div><h3>Findings and suggested actions</h3><p>Use these observations as prompts to investigate, not as proof of cause.</p></div></div>
                            <div className="outcome-findings-list">
                                {highestMeasureSegment ? <>
                                    <FindingActionRow
                                        key="highest-measure"
                                        finding={<><strong>{highestMeasureSegment.label}</strong> in {formatColumnName(highestMeasureSegment.dimensionTitle)} has the highest average {formatColumnName(measureSummary.column)}: {formatValue(highestMeasureSegment.value)} across {formatValue(highestMeasureSegment.count)} records.</>}
                                        action="Check the group size, metric definition, and units; compare the source records before drawing conclusions."
                                    />
                                    {lowestMeasureSegment && <FindingActionRow
                                        key="lowest-measure"
                                        finding={<><strong>{lowestMeasureSegment.label}</strong> in {formatColumnName(lowestMeasureSegment.dimensionTitle)} has the lowest average: {formatValue(lowestMeasureSegment.value)} across {formatValue(lowestMeasureSegment.count)} records.</>}
                                        action="Review whether the difference is meaningful for your use case; this comparison does not show what caused it."
                                    />}
                                </> : targetSummary && dominantTargetClass ? <FindingActionRow
                                    key="most-common-target-class"
                                    finding={<><strong>{dominantTargetClass[0]}</strong> is the most frequent {formatColumnName(targetSummary.column)} class, with {formatValue(dominantTargetClass[1])} of {formatValue(targetSummary.labeled_count ?? analysis.results.row_count)} labeled records ({(dominantTargetClass[1] / Math.max(1, targetSummary.labeled_count ?? analysis.results.row_count) * 100).toFixed(1)}%).</>}
                                    action={classFeatureCharts.length
                                        ? "Compare the class mix across feature groups below to identify where the observed distribution differs; investigate the source data before acting."
                                        : "Review the class distribution and dataset documentation; no suitable feature-group comparisons were available."}
                                /> : highestFeatureCategory ? <FindingActionRow
                                    key="most-common-category"
                                    finding={<><strong>{highestFeatureCategory.label}</strong> is the most frequent displayed value in {formatColumnName(highestFeatureCategory.dimensionTitle)} ({formatValue(highestFeatureCategory.count)} records).</>}
                                    action="Check whether this distribution matches expectations and review other features separately; these charts do not establish relationships between them."
                                /> : highestNumericRange ? <FindingActionRow
                                    key="most-common-numeric-range"
                                    finding={<><strong>{highestNumericRange.start}–{highestNumericRange.end}</strong> is the most populated displayed range in {formatColumnName(highestNumericRange.dimensionTitle)} ({formatValue(highestNumericRange.count)} records).</>}
                                    action="Review the histogram and units to understand where values concentrate; this single-feature pattern does not explain why it occurs."
                                /> : <FindingActionRow
                                    key="no-grouped-findings"
                                    finding="There were not enough suitable feature values to produce an automatic group comparison."
                                    action="Use Dashboard filters or Build a chart to explore a specific field, and verify its definition before interpreting it."
                                />}
                                {(analysis.results.missing_cells > 0 || analysis.results.duplicate_rows > 0) && <FindingActionRow
                                    key="data-quality"
                                    finding={`${formatValue(analysis.results.missing_cells)} missing cells and ${formatValue(analysis.results.duplicate_rows)} duplicate rows were detected.`}
                                    action="Review affected fields and duplicate records before relying on group averages or counts."
                                />}
                            </div>
                            <p className="outcome-caveat">These are patterns in the uploaded records. They do not prove that one feature causes another or predict individual values.</p>
                        </article>
                        <aside className="outcome-about-data">
                            <h3>About this data</h3>
                            <ul>
                                <li>{formatValue(analysis.results.row_count)} records across {formatValue(analysis.results.column_count)} fields ({numericFeatureCount} numeric and {categoricalFeatureCount} categorical/boolean features).</li>
                                <li>{formatValue(analysis.results.missing_cells)} missing cells and {formatValue(analysis.results.duplicate_rows)} duplicate rows were found.</li>
                                {measureSummary && <li>Group charts compare the average recorded value of <strong>{formatColumnName(measureSummary.column)}</strong> across one feature at a time.</li>}
                                {targetSummary && <li>Class charts compare observed <strong>{formatColumnName(targetSummary.column)}</strong> categories with one feature at a time; they show association, not causation.</li>}
                                {!measureSummary && !targetSummary && <li>Category and numeric charts show each feature's distribution; they do not imply a relationship between separate features.</li>}
                                <li>Source context and measurement units should be confirmed from the original dataset; these summaries are descriptive, not causal findings.</li>
                            </ul>
                        </aside>
                    </div>
                    </section>
                ) : (
                    <div className="workspace-content-grid">
                        {analysisView === "overview" && <article className="dashboard-panel dataset-insight-panel">
                             <div className="panel-heading"><div><h2>Recent activity</h2><p>Your generated dashboards and reports will appear here.</p></div></div>
                            <p>{reports.length ? `${reports.length} report${reports.length === 1 ? "" : "s"} available.` : "Your first report will appear here after analysis."}</p>
                        </article>}
                    </div>
                ))}
            </section>
            <DatasetUploadModal open={isUploadOpen} onClose={() => setIsUploadOpen(false)} />
        </main>
    );
}

function Dashboard() {
    const location = useLocation();
    if (new URLSearchParams(location.search).get("guided") === "1") {
        return <GuidedDashboard />;
    }
    const queryIds = new URLSearchParams(location.search).get("datasets");
    const requestedIds = location.state?.datasetIds?.length
        ? location.state.datasetIds
        : location.state?.datasetId
            ? [location.state.datasetId]
            : (queryIds || "").split(",");
    const datasetIds = [...new Set(requestedIds.map(String).filter(Boolean))];
    const isFolderWorkspace = new URLSearchParams(location.search).get("folder") === "1";
    const showClassicDashboard = new URLSearchParams(location.search).get("classic") === "1";

    if (isFolderWorkspace || datasetIds.length > 1) {
        return <FolderDashboard datasetIds={datasetIds} location={location} />;
    }
    return showClassicDashboard
        ? <SingleDatasetDashboard />
        : <GuidedDashboard initialDatasetId={datasetIds[0] || ""} />;
}

export default Dashboard;
