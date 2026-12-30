import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { apiRequest } from "../api/client";
import { runAnalysisJob } from "../api/analysis";

const token = () => window.localStorage.getItem("adp-access-token");
const COLORS = ["#1764a0", "#42a887", "#e78b32", "#735bb8", "#d55f62", "#4c91a6"];

function fmt(value) {
    return Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function pieSlicePath(startAngle, endAngle, radius = 88) {
    const point = (angle) => [120 + radius * Math.cos(angle), 120 + radius * Math.sin(angle)];
    const [startX, startY] = point(startAngle);
    const [endX, endY] = point(endAngle);
    const largeArc = endAngle - startAngle > Math.PI ? 1 : 0;
    return `M 120 120 L ${startX} ${startY} A ${radius} ${radius} 0 ${largeArc} 1 ${endX} ${endY} Z`;
}

function ChartPreview({ chart, svgRef }) {
    if (!chart) return <div className="guided-chart-empty">Choose a chart and compatible columns to see a preview.</div>;
    if (chart.empty || !chart.points?.length) return <div className="guided-chart-empty" role="status">No graphable values were found for this column.</div>;
    const points = chart.points;
    const values = points.map((point) => Number(point.value) || 0);
    const maximum = Math.max(1, ...values);
    const minimum = Math.min(0, ...values);
    const range = Math.max(1, maximum - minimum);
    if (chart.chart_type === "donut") {
        const total = values.reduce((sum, value) => sum + value, 0) || 1;
        let offset = 0;
        return <div className="guided-donut-wrap"><svg ref={svgRef} viewBox="0 0 240 240" role="img" aria-label={`${chart.title || "Share of total"} donut chart`}>
            <circle cx="120" cy="120" r="82" fill="none" stroke="#e8eef2" strokeWidth="38" />
            {points.map((point, index) => {
                const length = Math.max(0, Number(point.value)) / total * 515.22;
                const slice = <circle key={point.label} cx="120" cy="120" r="82" fill="none" stroke={COLORS[index % COLORS.length]} strokeWidth="38" strokeDasharray={`${length} ${515.22 - length}`} strokeDashoffset={-offset} transform="rotate(-90 120 120)"><title>{point.label}: {fmt(point.value)}</title></circle>;
                offset += length;
                return slice;
            })}
            <text x="120" y="116" textAnchor="middle" className="guided-donut-total">{fmt(total)}</text><text x="120" y="136" textAnchor="middle" className="guided-donut-label">total</text>
        </svg><ul className="guided-legend">{points.map((point, index) => <li key={point.label}><i style={{ background: COLORS[index % COLORS.length] }} />{point.label}<strong>{fmt(point.value)} · {((Number(point.value) / total) * 100).toFixed(1)}%</strong></li>)}</ul></div>;
    }
    if (chart.chart_type === "pie") {
        const total = values.reduce((sum, value) => sum + value, 0) || 1;
        let angle = -Math.PI / 2;
        return <div className="guided-donut-wrap"><svg ref={svgRef} viewBox="0 0 240 240" role="img" aria-label={`${chart.title || "Share of values"} pie chart`}>
            {points.map((point, index) => {
                const nextAngle = angle + Math.max(0, Number(point.value)) / total * Math.PI * 2;
                const wedge = <path key={point.label} d={pieSlicePath(angle, nextAngle)} fill={COLORS[index % COLORS.length]} stroke="#fff" strokeWidth="2"><title>{point.label}: {fmt(point.value)}</title></path>;
                angle = nextAngle;
                return wedge;
            })}
        </svg><ul className="guided-legend">{points.map((point, index) => <li key={point.label}><i style={{ background: COLORS[index % COLORS.length] }} />{point.label}<strong>{fmt(point.value)} · {((Number(point.value) / total) * 100).toFixed(1)}%</strong></li>)}</ul></div>;
    }
    if (chart.chart_type === "scatter") {
        const xs = points.map((point) => Number(point.x)); const ys = points.map((point) => Number(point.y));
        const xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
        if (chart.z_column && points.every((point) => Number.isFinite(Number(point.z)))) {
            const zs = points.map((point) => Number(point.z));
            const zmin = Math.min(...zs), zmax = Math.max(...zs);
            return <svg ref={svgRef} className="guided-plot guided-plot-3d" viewBox="0 0 760 380" role="img" aria-label={`3D scatter plot with ${chart.x_column}, ${chart.y_column}, and ${chart.z_column}`}>
                {[0, 1, 2, 3, 4].map((step) => {
                    const ratio = step / 4;
                    const x = 100 + ratio * 455;
                    return <g key={step} stroke="#dce6ed" strokeWidth="1">
                        <line x1={x} y1="300" x2={x} y2="303" /><line x1="100" y1={300 - ratio * 205} x2="104" y2={300 - ratio * 205} />
                        <line x1={100 + ratio * 105} y1={300 - ratio * 95} x2={103 + ratio * 105} y2={298 - ratio * 95} />
                        <text x={x} y="322" textAnchor="middle" fill="#657c8b" stroke="none" fontSize="9">{fmt(xmin + (xmax - xmin) * ratio)}</text>
                        <text x="88" y={304 - ratio * 205} textAnchor="end" fill="#657c8b" stroke="none" fontSize="9">{fmt(ymin + (ymax - ymin) * ratio)}</text>
                        <text x={106 + ratio * 105} y={303 - ratio * 95} textAnchor="start" fill="#657c8b" stroke="none" fontSize="9">{fmt(zmin + (zmax - zmin) * ratio)}</text>
                        <line x1={x} y1="300" x2={100 + ratio * 105} y2={205} strokeDasharray="2 5" opacity=".45" />
                        <line x1="100" y1={300 - ratio * 205} x2={205} y2={205 - ratio * 95} strokeDasharray="2 5" opacity=".45" />
                    </g>;
                })}
                <path d="M100 300 L570 300 M100 300 L100 78 M100 300 L215 196" fill="none" stroke="#8298a8" strokeWidth="1.5" />
                {points.map((point, index) => {
                    const xRatio = (Number(point.x) - xmin) / Math.max(1e-9, xmax - xmin);
                    const yRatio = (Number(point.y) - ymin) / Math.max(1e-9, ymax - ymin);
                    const zRatio = (Number(point.z) - zmin) / Math.max(1e-9, zmax - zmin);
                    const x = 100 + xRatio * 455 + zRatio * 105;
                    const y = 300 - yRatio * 205 - zRatio * 95;
                    return <circle key={`${index}-${point.x}-${point.y}-${point.z}`} cx={x} cy={y} r={3 + zRatio * 2} fill={COLORS[Math.round(zRatio * (COLORS.length - 1))]} opacity=".76"><title>{`${chart.x_column}: ${fmt(point.x)}, ${chart.y_column}: ${fmt(point.y)}, ${chart.z_column}: ${fmt(point.z)}`}</title></circle>;
                })}
                <text x="575" y="322" fill="#526a7b" fontSize="11">X: {chart.x_column}</text>
                <text x="100" y="65" fill="#526a7b" fontSize="11">Y: {chart.y_column}</text>
                <text x="218" y="193" fill="#526a7b" fontSize="11">Z: {chart.z_column}</text>
            </svg>;
        }
        return <svg ref={svgRef} className="guided-plot" viewBox="0 0 760 330" role="img" aria-label={`${chart.title || "Relationship"} scatter plot`}>
            {[0, 1, 2, 3, 4].map((i) => <g key={i}><line x1="72" x2="738" y1={28 + i * 58} y2={28 + i * 58} className="guided-gridline" /><text x="62" y={32 + i * 58} textAnchor="end" className="guided-axis-label">{fmt(ymax - (ymax - ymin) * i / 4)}</text><text x={72 + i * 166.5} y="302" textAnchor="middle" className="guided-axis-label">{fmt(xmin + (xmax - xmin) * i / 4)}</text></g>)}
            {points.map((point, i) => <circle key={i} cx={72 + ((Number(point.x) - xmin) / Math.max(1e-9, xmax - xmin)) * 666} cy={260 - ((Number(point.y) - ymin) / Math.max(1e-9, ymax - ymin)) * 232} r="3.5" fill={COLORS[0]} opacity=".58"><title>{`${chart.x_column}: ${fmt(point.x)}, ${chart.y_column}: ${fmt(point.y)}`}</title></circle>)}
            <text x="405" y="326" textAnchor="middle" className="guided-axis-title">{chart.x_column}</text><text x="16" y="145" textAnchor="middle" transform="rotate(-90 16 145)" className="guided-axis-title">{chart.y_column}</text>
        </svg>;
    }
    if (chart.chart_type === "line") {
        const path = points.map((point, index) => `${60 + (points.length === 1 ? 0 : index / (points.length - 1) * 670)},${278 - ((Number(point.value) - minimum) / range) * 248}`).join(" ");
        return <svg ref={svgRef} className="guided-plot" viewBox="0 0 760 330" role="img" aria-label={`${chart.title || "Values over time"} line chart`}>
            {[0, 1, 2, 3, 4].map((i) => <g key={i}><line x1="58" x2="744" y1={28 + i * 62} y2={28 + i * 62} className="guided-gridline" /><text x="48" y={32 + i * 62} textAnchor="end" className="guided-axis-label">{fmt(maximum - (maximum - minimum) * i / 4)}</text></g>)}
            <polyline points={path} className="guided-line" />{points.map((point, i) => <circle key={point.label} cx={60 + (points.length === 1 ? 0 : i / (points.length - 1) * 670)} cy={278 - ((Number(point.value) - minimum) / range) * 248} r="4" className="guided-point"><title>{point.label}: {fmt(point.value)}</title></circle>)}
            {points.filter((_, index) => index % Math.max(1, Math.ceil(points.length / 8)) === 0).map((point, index) => <text key={point.label} x={60 + (points.indexOf(point) / Math.max(1, points.length - 1)) * 670} y="310" textAnchor="middle" className="guided-axis-label">{point.label}</text>)}
            <text x="405" y="328" textAnchor="middle" className="guided-axis-title">{chart.x_label || "Value range"}</text><text x="15" y="145" textAnchor="middle" transform="rotate(-90 15 145)" className="guided-axis-title">{chart.y_label || "Records"}</text>
        </svg>;
    }
    if (chart.chart_type === "histogram") {
        const plotLeft = 70, plotTop = 28, plotWidth = 660, plotHeight = 250;
        const binWidth = plotWidth / Math.max(1, points.length);
        return <svg ref={svgRef} className="guided-plot guided-histogram" viewBox="0 0 760 350" role="img" aria-label={`${chart.title || "Distribution"} histogram. Vertical axis is record count; horizontal axis is ${chart.x_label || chart.measure_column}.`}>
            {[0, 1, 2, 3, 4].map((tick) => {
                const count = maximum * tick / 4;
                const y = plotTop + plotHeight - plotHeight * tick / 4;
                return <g key={tick}><line x1={plotLeft} x2={plotLeft + plotWidth} y1={y} y2={y} className="guided-gridline" /><text x={plotLeft - 10} y={y + 4} textAnchor="end" className="guided-axis-label">{fmt(count)}</text></g>;
            })}
            {points.map((point, index) => {
                const barHeight = Number(point.value) / maximum * plotHeight;
                const labelStep = Math.max(1, Math.ceil(points.length / 8));
                const x = plotLeft + index * binWidth;
                return <g key={`${point.label}-${index}`}><rect x={x + 2} y={plotTop + plotHeight - barHeight} width={Math.max(1, binWidth - 4)} height={barHeight} rx="3" fill={COLORS[0]}><title>{`${point.label}: ${fmt(point.value)} records`}</title></rect>{index % labelStep === 0 && <text x={x + binWidth / 2} y="298" textAnchor="middle" className="guided-axis-label">{point.label}</text>}</g>;
            })}
            <text x={plotLeft + plotWidth / 2} y="336" textAnchor="middle" className="guided-axis-title">{chart.x_label || `${chart.measure_column} range`}</text>
            <text x="17" y="154" textAnchor="middle" transform="rotate(-90 17 154)" className="guided-axis-title">Number of records</text>
        </svg>;
    }
    if (chart.chart_type === "bar" && chart.series_column) {
        const categoryLabels = [...new Set(points.map((point) => point.label))].sort((left, right) => {
            const leftNumber = Number(left), rightNumber = Number(right);
            return Number.isFinite(leftNumber) && Number.isFinite(rightNumber) ? leftNumber - rightNumber : left.localeCompare(right);
        });
        const seriesLabels = [...new Set(points.map((point) => point.series))];
        const groupedMaximum = Math.max(1, ...points.map((point) => Number(point.value) || 0));
        const height = categoryLabels.length * 48 + 70;
        const plotLeft = 205, plotWidth = 470;
        return <div className="guided-grouped-chart"><svg ref={svgRef} className="guided-bars-svg" viewBox={`0 0 760 ${height}`} role="img" aria-label={`${chart.title}: record counts grouped by ${chart.category_column} and ${chart.series_column}`}>
            <text x="4" y="17" className="guided-axis-title">{chart.category_column}</text><text x={plotLeft} y="17" className="guided-axis-title">Number of records</text>
            {[0, 1, 2, 3, 4].map((tick) => <g key={tick}><line x1={plotLeft + plotWidth * tick / 4} x2={plotLeft + plotWidth * tick / 4} y1="25" y2={height - 34} className="guided-gridline" /><text x={plotLeft + plotWidth * tick / 4} y={height - 17} textAnchor="middle" className="guided-axis-label">{fmt(groupedMaximum * tick / 4)}</text></g>)}
            {categoryLabels.map((category, categoryIndex) => <g key={category}>
                <text x="4" y={40 + categoryIndex * 48 + Math.max(14, seriesLabels.length * 9)} className="guided-bar-label">{category}</text>
                {seriesLabels.map((series, seriesIndex) => {
                    const point = points.find((item) => item.label === category && item.series === series);
                    const value = Number(point?.value) || 0;
                    const y = 28 + categoryIndex * 48 + seriesIndex * Math.min(19, 36 / Math.max(1, seriesLabels.length));
                    const color = COLORS[seriesIndex % COLORS.length];
                    return <g key={`${category}-${series}`}><rect x={plotLeft} y={y} width={plotWidth} height="13" rx="4" fill="#edf2f5" /><rect x={plotLeft} y={y} width={value / groupedMaximum * plotWidth} height="13" rx="4" fill={color} /><text x={plotLeft + value / groupedMaximum * plotWidth + 6} y={y + 11} className="guided-bar-value">{fmt(value)}</text></g>;
                })}
            </g>)}
            <text x={plotLeft + plotWidth / 2} y={height - 1} textAnchor="middle" className="guided-axis-title">Record count</text>
        </svg><ul className="guided-legend">{seriesLabels.map((series, index) => <li key={series}><i style={{ background: COLORS[index % COLORS.length] }} />{chart.series_column}: {series}</li>)}</ul></div>;
    }
    const rowHeight = 34;
    const height = Math.max(210, points.length * rowHeight + 48);
    return <div className="guided-bar-scroll"><svg ref={svgRef} className="guided-bars-svg" viewBox={`0 0 760 ${height}`} role="img" aria-label={`${chart.title || "Chart"} ${chart.chart_type} chart`}>
        <text x="4" y="17" className="guided-axis-title">{chart.category_column || (chart.chart_type === "histogram" ? `${chart.measure_column} range` : chart.measure_column) || "Category"}</text><text x="236" y="17" className="guided-axis-title">{chart.value_axis_label || "Number of records"}</text>
        {points.map((point, index) => {
            const y = 28 + index * rowHeight;
            const barWidth = Math.max(0, Number(point.value)) / maximum * 470;
            return <g key={`${point.label}-${index}`}><text x="4" y={y + 20} className="guided-bar-label">{point.label.length > 28 ? `${point.label.slice(0, 27)}…` : point.label}</text><rect x="236" y={y + 4} width="470" height="19" rx="4" fill="#edf2f5" /><rect x="236" y={y + 4} width={barWidth} height="19" rx="4" fill={COLORS[0]} /><text x="716" y={y + 20} className="guided-bar-value">{fmt(point.value)}</text><title>{point.label}: {fmt(point.value)}</title></g>;
        })}
        {[0, 1, 2, 3, 4].map((tick) => <g key={tick}><line x1={236 + 470 * tick / 4} x2={236 + 470 * tick / 4} y1="23" y2={height - 27} className="guided-gridline" /><text x={236 + 470 * tick / 4} y={height - 8} textAnchor="middle" className="guided-axis-label">{fmt(maximum * tick / 4)}</text></g>)}
    </svg></div>;
}

const CLASSIFICATION_ORDER = [
    "numeric", "categorical", "boolean", "datetime", "percentage", "currency",
    "duration", "ordinal", "geographic", "identifier", "empty",
];
const CLASSIFICATION_LABELS = {
    numeric: "Numeric",
    categorical: "Category",
    boolean: "Boolean",
    datetime: "Date",
    percentage: "Percentage",
    currency: "Currency",
    duration: "Duration",
    ordinal: "Ordinal",
    geographic: "Geographic",
    identifier: "Identifier",
    empty: "Empty",
};

function getBaseType(column, overrides) {
    return overrides[column.name] || column.detected_type || column.inferred_type || "empty";
}

function getColumnClassification(column, overrides) {
    const hasOverride = Object.prototype.hasOwnProperty.call(overrides, column.name) && overrides[column.name];
    const baseType = getBaseType(column, overrides);
    if (hasOverride) return baseType;
    const classification = String(column.classification || "").toLowerCase();
    if (classification && classification !== column.detected_type && classification !== column.inferred_type) {
        return classification;
    }
    const name = column.name.toLowerCase().replace(/[\s-]+/g, "_");
    if (/^(id|uuid|guid|hash|key|identifier|code)(_|$)/.test(name) || /(_id|_uuid|_guid|_hash|_key|_code)$/.test(name)) return "identifier";
    if (["currency", "amount", "revenue", "sales", "price", "cost", "profit", "income"].some((term) => name.includes(term))) return "currency";
    if (["percent", "percentage", "rate", "ratio"].some((term) => name.includes(term))) return "percentage";
    if (["duration", "elapsed", "time_taken", "latency", "seconds", "minutes", "hours"].some((term) => name.includes(term))) return "duration";
    if (["country", "state", "province", "city", "latitude", "longitude", "postal", "zipcode"].some((term) => name.includes(term))) return "geographic";
    const ordinalValues = new Set(["very low", "low", "medium", "high", "very high", "poor", "fair", "good", "excellent", "small", "large"]);
    const labels = (column.top_values || []).map((item) => String(item.value).toLowerCase());
    if (baseType === "categorical" && Number(column.unique_count) <= 7 && labels.length >= 2 && labels.every((label) => ordinalValues.has(label))) return "ordinal";
    return baseType;
}

function classificationLabel(classification) {
    return CLASSIFICATION_LABELS[classification]
        || classification.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function graphOptionsFor(column, classification, numericColumns) {
    if (!column) return { recommended: "bar", options: [] };
    const baseType = column.inferred_type || column.detected_type;
    const uniqueCount = Number(column.unique_count || 0);
    if (classification === "identifier") return { recommended: "bar", options: [{ id: "bar", label: "Top values" }] };
    if (baseType === "numeric") {
        const options = [{ id: "histogram", label: "Histogram" }, { id: "line", label: "Distribution line" }];
        if (uniqueCount > 0 && uniqueCount <= 20) options.push({ id: "bar", label: "Value counts" });
        if (uniqueCount > 0 && uniqueCount <= 12) options.push({ id: "pie", label: "Pie chart" });
        if (numericColumns.length >= 2) options.push({ id: "scatter2d", label: "Compare with another metric" });
        const recommended = uniqueCount > 0 && uniqueCount <= 6 ? "bar" : "histogram";
        return { recommended, options };
    }
    if (baseType === "datetime") return { recommended: "line", options: [{ id: "line", label: "Time trend" }, { id: "bar", label: "Counts by date" }] };
    if (baseType === "boolean") return { recommended: "bar", options: [{ id: "bar", label: "Count each state" }, { id: "donut", label: "Donut chart" }, { id: "pie", label: "Pie chart" }] };
    if (baseType === "categorical") {
        const options = [{ id: "bar", label: "Category counts" }];
        if (uniqueCount > 0 && uniqueCount <= 10) options.unshift({ id: "pie", label: "Pie chart" }, { id: "donut", label: "Donut chart" });
        return { recommended: uniqueCount > 0 && uniqueCount <= 6 ? "donut" : "bar", options };
    }
    return { recommended: "bar", options: [{ id: "bar", label: "Value counts" }] };
}

function GuidedDashboard({ initialDatasetId = "" }) {
    const { onOpenUpload } = useOutletContext() || {};
    const [datasets, setDatasets] = useState([]);
    const [datasetId, setDatasetId] = useState("");
    const [dataset, setDataset] = useState(null);
    const [analysis, setAnalysis] = useState(null);
    const [overrides, setOverrides] = useState({});
    const [typeFilter, setTypeFilter] = useState("numeric");
    const [selectedColumn, setSelectedColumn] = useState("");
    const [breakdownColumn, setBreakdownColumn] = useState("");
    const [graphMode, setGraphMode] = useState("auto");
    const [axisColumns, setAxisColumns] = useState({ x: "", y: "", z: "" });
    const [chart, setChart] = useState(null);
    const [loading, setLoading] = useState(true);
    const [analyzing, setAnalyzing] = useState(false);
    const [progress, setProgress] = useState(0);
    const [chartLoading, setChartLoading] = useState(false);
    const [message, setMessage] = useState("");
    const [chartError, setChartError] = useState("");
    const loadSequence = useRef(0);
    const svgRef = useRef(null);
    const columns = useMemo(() => analysis?.results?.columns || [], [analysis]);
    const numericColumns = useMemo(() => columns.filter((column) => getBaseType(column, overrides) === "numeric" && getColumnClassification(column, overrides) !== "identifier"), [columns, overrides]);
    const breakdownColumns = useMemo(() => columns.filter((column) => {
        const classification = getColumnClassification(column, overrides);
        const uniqueCount = Number(column.unique_count);
        const categorical = ["categorical", "boolean", "ordinal"].includes(classification);
        const lowCardinalityNumeric = getBaseType(column, overrides) === "numeric" && uniqueCount <= 20 && classification !== "identifier";
        return column.name !== selectedColumn && uniqueCount > 1 && uniqueCount <= 20 && (categorical || lowCardinalityNumeric);
    }), [columns, overrides, selectedColumn]);

    const columnsForType = useMemo(
        () => columns.filter((column) => getColumnClassification(column, overrides) === typeFilter),
        [columns, overrides, typeFilter],
    );
    const typeCounts = useMemo(() => columns.reduce((counts, column) => {
        const classification = getColumnClassification(column, overrides);
        counts[classification] = (counts[classification] || 0) + 1;
        return counts;
    }, {}), [columns, overrides]);
    const classificationOptions = useMemo(() => Object.entries(typeCounts)
        .map(([id, count]) => ({ id, label: classificationLabel(id), count }))
        .sort((left, right) => {
            const leftOrder = CLASSIFICATION_ORDER.indexOf(left.id);
            const rightOrder = CLASSIFICATION_ORDER.indexOf(right.id);
            return (leftOrder < 0 ? CLASSIFICATION_ORDER.length : leftOrder)
                - (rightOrder < 0 ? CLASSIFICATION_ORDER.length : rightOrder)
                || left.label.localeCompare(right.label);
        }), [typeCounts]);

    const loadDataset = useCallback(async (id) => {
        if (!id) return;
        const sequence = ++loadSequence.current;
        setLoading(true);
        setMessage("");
        setChart(null);
        setChartError("");
        setBreakdownColumn("");
        const accessToken = token();
        try {
            const [summary, latest, typeOverrides] = await Promise.all([
                apiRequest(`/api/datasets/${encodeURIComponent(id)}`, { token: accessToken }),
                apiRequest(`/api/analysis/datasets/${encodeURIComponent(id)}/analysis`, { token: accessToken }),
                apiRequest(`/api/analysis/datasets/${encodeURIComponent(id)}/types`, { token: accessToken }).catch(() => ({})),
            ]);
            if (sequence !== loadSequence.current) return;
            setDataset(summary);
            setOverrides(typeOverrides || {});
            let loadedAnalysis = latest;
            if (!loadedAnalysis) {
                setAnalyzing(true);
                setProgress(0);
                loadedAnalysis = await runAnalysisJob(id, accessToken, (job) => setProgress(job.progress || 0));
                if (sequence !== loadSequence.current) return;
            }
            setAnalysis(loadedAnalysis);
            const nextColumns = loadedAnalysis?.results?.columns || [];
            const availableType = CLASSIFICATION_ORDER.find((type) => nextColumns.some((column) => getColumnClassification(column, typeOverrides || {}) === type))
                || (nextColumns[0] ? getColumnClassification(nextColumns[0], typeOverrides || {}) : "empty");
            setTypeFilter(availableType);
            setSelectedColumn(nextColumns.find((column) => getColumnClassification(column, typeOverrides || {}) === availableType)?.name || "");
            setGraphMode("auto");
            setAxisColumns({ x: "", y: "", z: "" });
        } catch (error) {
            if (sequence === loadSequence.current) setMessage(error.message || "This dataset could not be loaded.");
        } finally {
            if (sequence === loadSequence.current) {
                setLoading(false);
                setAnalyzing(false);
            }
        }
    }, []);

    useEffect(() => {
        let current = true;
        (async () => {
            try {
                const [items, settings] = await Promise.all([
                    apiRequest("/api/datasets", { token: token() }),
                    apiRequest("/api/settings", { token: token() }).catch(() => ({})),
                ]);
                if (!current) return;
                setDatasets(items);
                const requested = initialDatasetId && items.some((item) => String(item.id) === String(initialDatasetId))
                    ? initialDatasetId
                    : settings.dashboard_default_dataset_id;
                const preferred = requested && items.some((item) => String(item.id) === String(requested))
                    ? requested
                    : items[0]?.id;
                setDatasetId(preferred ? String(preferred) : "");
                if (preferred) await loadDataset(String(preferred));
            } catch (error) {
                if (current) setMessage(error.message || "Your datasets could not be loaded.");
            } finally {
                if (current) setLoading(false);
            }
        })();
        return () => { current = false; };
    }, [initialDatasetId, loadDataset]);

    useEffect(() => {
        if (!columnsForType.some((column) => column.name === selectedColumn)) {
            setSelectedColumn(columnsForType[0]?.name || "");
            setChart(null);
            setChartError("");
        }
    }, [columnsForType, selectedColumn]);

    const changeType = (nextType) => {
        setTypeFilter(nextType);
        setSelectedColumn("");
        setBreakdownColumn("");
        setGraphMode("auto");
        setAxisColumns({ x: "", y: "", z: "" });
        setChart(null);
        setChartError("");
    };

    const selectedColumnDetails = columnsForType.find((column) => column.name === selectedColumn);
    const graphChoices = graphOptionsFor(selectedColumnDetails, typeFilter, numericColumns);
    const activeGraphMode = graphMode === "auto" ? graphChoices.recommended : graphMode;
    const setAxis = (axis, value) => setAxisColumns((current) => ({ ...current, [axis]: value }));

    const generateChart = async () => {
        if (!datasetId || !selectedColumn) return;
        const column = columnsForType.find((item) => item.name === selectedColumn);
        if (!column) return;
        const baseType = getBaseType(column, overrides);
        const isDate = baseType === "datetime";
        const isNumeric = baseType === "numeric";
        const graphType = activeGraphMode;
        const title = baseType === "boolean"
            ? `Records by ${selectedColumn} state`
            : graphType === "pie" || graphType === "donut"
            ? `Share of records by ${selectedColumn}`
            : graphType === "histogram" || (graphType === "line" && isNumeric)
                ? `Distribution of ${selectedColumn}`
                : isDate && graphType === "line" ? `Trend by ${selectedColumn}` : `Records by ${selectedColumn}`;
        setChartLoading(true);
        setChartError("");
        if (graphType === "scatter2d") {
            const yColumn = selectedColumn;
            const xColumn = axisColumns.x && axisColumns.x !== yColumn ? axisColumns.x : numericColumns.find((item) => item.name !== yColumn)?.name;
            if (!xColumn || !yColumn) {
                setChartError("Choose a second numeric column to compare against the selected metric.");
                setChartLoading(false);
                return;
            }
            try {
                const result = await apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/chart-view`, {
                    method: "POST", token: token(),
                    body: JSON.stringify({ chart_type: "scatter", x_column: xColumn, y_column: yColumn, title: `${yColumn} compared with ${xColumn}`, filters: {}, top_n: 100 }),
                });
                setChart({ ...result, description: `Each dot represents one dataset row. X shows ${xColumn}; Y shows ${yColumn}. A pattern shows how the two measurements vary together; it does not show that one causes the other.` });
            } catch (error) {
                setChartError(error.message || "The scatter graph could not be generated.");
            } finally {
                setChartLoading(false);
            }
            return;
        }
        if (graphType === "bar") {
            try {
                const groupedTitle = breakdownColumn
                    ? `Record count by ${selectedColumn} and ${breakdownColumn}`
                    : `Record count by ${selectedColumn}`;
                const result = await apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/chart-view`, {
                    method: "POST", token: token(),
                    body: JSON.stringify({ chart_type: "bar", category_column: selectedColumn, series_column: breakdownColumn || undefined, title: groupedTitle, filters: {}, top_n: 100, include_other: false, sort_by: "label", sort_direction: "ascending" }),
                });
                const example = result.points?.find((point) => String(point.series).toLowerCase() === "yes") || result.points?.[0];
                const description = breakdownColumn
                    ? `Each bar is a record count for one ${selectedColumn} value, split by ${breakdownColumn}. For example, ${example ? `the ${example.series} bar for ${selectedColumn} ${example.label} counts rows with those exact values` : `each ${breakdownColumn} bar counts rows for its ${selectedColumn} value`}. Counts show volume, not a percentage or rate.`
                    : `Each bar counts dataset rows with that exact ${selectedColumn} value. It describes the distribution of ${selectedColumn}; it does not compare the records against another outcome.`;
                setChart({ ...result, title: groupedTitle, description, category_column: selectedColumn, series_column: breakdownColumn || null, value_axis_label: "Number of records" });
            } catch (error) {
                setChartError(error.message || "The record-count chart could not be generated.");
            } finally {
                setChartLoading(false);
            }
            return;
        }
        const useHistogram = graphType === "histogram" || (graphType === "line" && isNumeric);
        const trends = analysis?.results?.date_column === selectedColumn ? analysis.results.trend || [] : [];
        const values = useHistogram
            ? (column.histogram || []).map((item) => ({ label: `${item.start} - ${item.end}`, value: item.count, count: item.count }))
            : isDate && trends.length
                ? trends.map((item) => ({ label: item.period, value: item.value, count: item.count }))
                : (column.top_values || [])
                    .map((item) => ({ label: String(item.value), value: item.count, count: item.count }))
                    .sort((left, right) => isDate ? left.label.localeCompare(right.label) : right.value - left.value);
        const usesTrendMetric = isDate && trends.length > 0 && analysis.results.measure_column;
        const yLabel = usesTrendMetric
            ? `${analysis.results.trend_aggregation || "value"} of ${analysis.results.measure_column}`
            : "Number of records";
        const booleanBreakdown = values.map((point) => `${point.label}: ${fmt(point.count)} records`).join("; ");
        const description = baseType === "boolean"
            ? `This is a two-state field. The observed values are ${booleanBreakdown}. “Two-state” only describes the data format; check the dataset definition to know whether True means present, enabled, or something else.`
            : graphType === "pie" || graphType === "donut"
            ? `Each slice shows the share of records in a ${selectedColumn} value. The legend lists the record count and percentage.`
            : usesTrendMetric
                ? `Each mark shows the ${analysis.results.trend_aggregation || "value"} of ${analysis.results.measure_column} for a date period in ${selectedColumn}.`
                : isDate && graphType === "line"
                    ? `Each point shows how many records have that ${selectedColumn} date. The line follows the dates in order.`
                    : useHistogram
                        ? `Each vertical bar groups records into a ${selectedColumn} value range. Its height is the number of records in that range.`
                        : `Each bar shows the number of records with that ${selectedColumn} value.`;
        setChart({
            chart_type: graphType,
            title,
            total_rows: analysis.results.row_count,
            filtered_rows: analysis.results.row_count,
            empty: values.length === 0,
            points: values,
            description,
            x_label: useHistogram ? `${selectedColumn} range` : selectedColumn,
            y_label: yLabel,
            category_column: !isNumeric ? selectedColumn : null,
            measure_column: isNumeric ? selectedColumn : null,
        });
        setChartLoading(false);
    };
    const completeness = analysis?.results?.row_count && analysis?.results?.column_count
        ? Math.round((1 - Number(analysis.results.missing_cells || 0) / (analysis.results.row_count * analysis.results.column_count)) * 100)
        : 100;

    if (loading) return <main className="guided-dashboard"><section className="guided-loading" role="status">Loading your data...</section></main>;
    if (!datasets.length) return <main className="guided-dashboard"><section className="guided-empty"><p className="guided-kicker">START WITH YOUR DATA</p><h1>Choose a dataset</h1><p>Upload a file to classify its columns and generate a graph.</p><button className="workspace-primary-button" type="button" onClick={onOpenUpload}>Upload dataset</button></section></main>;

    return <main className="guided-dashboard classification-chart-dashboard">
        <header className="guided-header">
            <div><p className="guided-kicker">DATA WORKSPACE</p><h1>{dataset?.name || "Explore a dataset"}</h1><p>Filter columns by their detected classification, then graph the selected column.</p></div>
            <div className="guided-header-actions"><label className="guided-dataset-select">Dataset<select aria-label="Dataset" value={datasetId} onChange={(event) => { const id = event.target.value; setDatasetId(id); loadDataset(id); }}>{datasets.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label><button className="workspace-primary-button" type="button" onClick={onOpenUpload}>Upload dataset</button></div>
        </header>
        {message && <p className="guided-error" role="alert">{message}</p>}
        {analyzing && <section className="guided-progress" role="status"><strong>Classifying columns</strong><span>{progress}%</span><progress max="100" value={progress} /></section>}
        {analysis && <>
            <section className="guided-kpis classification-summary" aria-label="Dataset summary">
                <article><span>Rows</span><strong>{fmt(analysis.results.row_count)}</strong></article>
                <article><span>Columns</span><strong>{fmt(analysis.results.column_count)}</strong></article>
                <article><span>Completeness</span><strong>{completeness}%</strong></article>
                <article><span>Duplicate rows</span><strong>{fmt(analysis.results.duplicate_rows)}</strong></article>
            </section>
            <section className="guided-panel" aria-labelledby="column-classification-heading">
                <div className="guided-section-heading"><div><p className="guided-kicker">COLUMN CLASSIFICATIONS</p><h2 id="column-classification-heading">Choose a column for your graph</h2><p>Classification filters list only columns that match the selected type. The selected column is used in the graph.</p></div></div>
                <div className="classification-type-filters" role="group" aria-label="Filter columns by detected classification">
                    {classificationOptions.map(({ id, label, count }) => <button key={id} type="button" className={`classification-type-filter${typeFilter === id ? " is-selected" : ""}`} aria-pressed={typeFilter === id} onClick={() => changeType(id)}>
                        <span>{label}</span><strong>{count}</strong><small>{id === "boolean" ? "Two values; meaning depends on the field" : "Graph style adapts to values"}</small>
                    </button>)}
                </div>
                {columnsForType.length ? <div className="classification-column-picker">
                    <label>Column classified as {classificationLabel(typeFilter)}<select aria-label="Graph column" value={selectedColumn} onChange={(event) => { setSelectedColumn(event.target.value); setGraphMode("auto"); setAxisColumns({ x: "", y: "", z: "" }); setBreakdownColumn(""); setChart(null); setChartError(""); }}>
                        {columnsForType.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}
                    </select></label>
                    {selectedColumnDetails && <p>{fmt(selectedColumnDetails.unique_count)} distinct values - {fmt(selectedColumnDetails.missing_percentage)}% missing</p>}
                    <label>Graph type<select aria-label="Graph type" value={activeGraphMode} onChange={(event) => { setGraphMode(event.target.value); setChart(null); setChartError(""); }}>
                        {graphChoices.options.map((option) => <option key={option.id} value={option.id}>{option.label}{option.id === graphChoices.recommended ? " (recommended)" : ""}</option>)}
                    </select></label>
                    {activeGraphMode === "bar" && breakdownColumns.length > 0 && <label>Break down by (optional)<select aria-label="Break down by" value={breakdownColumn} onChange={(event) => { setBreakdownColumn(event.target.value); setChart(null); setChartError(""); }}>
                        <option value="">No breakdown</option>{breakdownColumns.map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}
                    </select></label>}
                    {activeGraphMode === "scatter2d" && <div className="classification-axis-picker">
                        <label>Compare against (X axis)<select value={axisColumns.x || numericColumns.find((item) => item.name !== selectedColumn)?.name || ""} onChange={(event) => setAxis("x", event.target.value)}>{numericColumns.filter((item) => item.name !== selectedColumn).map((item) => <option key={item.name} value={item.name}>{item.name}</option>)}</select></label>
                        <p>Y axis: {selectedColumn} (the metric selected above)</p>
                    </div>}
                    <button className="workspace-primary-button" type="button" onClick={generateChart} disabled={!selectedColumn || chartLoading}>{chartLoading ? "Generating graph..." : "Generate graph"}</button>
                </div> : <p className="guided-chart-empty">No columns have this classification. Choose another type.</p>}
                {chartError && <p className="guided-error" role="alert">{chartError}</p>}
                {chart && <section className="guided-chart-preview classification-chart-result" aria-label="Generated graph">
                    <div className="guided-preview-heading"><div><h3>{chart.title || selectedColumn}</h3><p>{chart.empty ? "No graphable values were found for this column." : `${fmt(chart.filtered_rows)} records included`}</p></div></div>
                    {chart.description && <p className="guided-chart-description">{chart.description}</p>}
                    <ChartPreview chart={chart} svgRef={svgRef} />
                    {chart.warnings?.map((warning) => <p className="guided-cardinality-note" role="status" key={warning}>{warning}</p>)}
                </section>}
            </section>
        </>}
    </main>;
}

export default GuidedDashboard;
