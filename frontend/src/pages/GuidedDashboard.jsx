import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../api/client";
import { runAnalysisJob } from "../api/analysis";

const token = () => window.localStorage.getItem("adp-access-token");
const TYPE_LABELS = { numeric: "Number", categorical: "Text or category", boolean: "Yes / no", datetime: "Date" };
const TYPE_OPTIONS = ["numeric", "categorical", "boolean", "datetime"];
const COLORS = ["#1764a0", "#42a887", "#e78b32", "#735bb8", "#d55f62", "#4c91a6"];
const EMPTY_CHART = { chart_type: "histogram", measure_column: "", category_column: "", date_column: "", x_column: "", y_column: "", aggregation: "count", filters: {}, exclude_missing: false, top_n: 10, include_other: true, sort_by: "value", sort_direction: "descending", title: "" };

function fmt(value) {
    return Number(value || 0).toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function ChartPreview({ chart, svgRef }) {
    if (!chart) return <div className="guided-chart-empty">Choose a chart and compatible columns to see a preview.</div>;
    if (chart.empty || !chart.points?.length) return <div className="guided-chart-empty" role="status">No rows match these filters. Change or reset a filter to see the chart.</div>;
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
        </svg><ul className="guided-legend">{points.map((point, index) => <li key={point.label}><i style={{ background: COLORS[index % COLORS.length] }} />{point.label}<strong>{((Number(point.value) / total) * 100).toFixed(1)}%</strong></li>)}</ul></div>;
    }
    if (chart.chart_type === "scatter") {
        const xs = points.map((point) => Number(point.x)); const ys = points.map((point) => Number(point.y));
        const xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
        return <svg ref={svgRef} className="guided-plot" viewBox="0 0 760 330" role="img" aria-label={`${chart.title || "Relationship"} scatter plot`}>
            {[0, 1, 2, 3, 4].map((i) => <g key={i}><line x1="58" x2="744" y1={28 + i * 62} y2={28 + i * 62} className="guided-gridline" /><text x="48" y={32 + i * 62} textAnchor="end" className="guided-axis-label">{fmt(ymax - (ymax - ymin) * i / 4)}</text></g>)}
            {points.map((point, i) => <circle key={i} cx={64 + ((Number(point.x) - xmin) / Math.max(1e-9, xmax - xmin)) * 674} cy={278 - ((Number(point.y) - ymin) / Math.max(1e-9, ymax - ymin)) * 248} r="3.5" fill={COLORS[0]} opacity=".58"><title>{fmt(point.x)}, {fmt(point.y)}</title></circle>)}
            <text x="400" y="320" textAnchor="middle" className="guided-axis-label">{chart.x_column}</text>
        </svg>;
    }
    if (chart.chart_type === "line") {
        const path = points.map((point, index) => `${60 + (points.length === 1 ? 0 : index / (points.length - 1) * 670)},${278 - ((Number(point.value) - minimum) / range) * 248}`).join(" ");
        return <svg ref={svgRef} className="guided-plot" viewBox="0 0 760 330" role="img" aria-label={`${chart.title || "Values over time"} line chart`}>
            {[0, 1, 2, 3, 4].map((i) => <g key={i}><line x1="58" x2="744" y1={28 + i * 62} y2={28 + i * 62} className="guided-gridline" /><text x="48" y={32 + i * 62} textAnchor="end" className="guided-axis-label">{fmt(maximum - (maximum - minimum) * i / 4)}</text></g>)}
            <polyline points={path} className="guided-line" />{points.map((point, i) => <circle key={point.label} cx={60 + (points.length === 1 ? 0 : i / (points.length - 1) * 670)} cy={278 - ((Number(point.value) - minimum) / range) * 248} r="4" className="guided-point"><title>{point.label}: {fmt(point.value)}</title></circle>)}
            {points.filter((_, index) => index % Math.max(1, Math.ceil(points.length / 8)) === 0).map((point, index) => <text key={point.label} x={60 + (points.indexOf(point) / Math.max(1, points.length - 1)) * 670} y="310" textAnchor="middle" className="guided-axis-label">{point.label}</text>)}
        </svg>;
    }
    const rowHeight = 34;
    const height = Math.max(180, points.length * rowHeight + 24);
    return <div className="guided-bar-scroll"><svg ref={svgRef} className="guided-bars-svg" viewBox={`0 0 760 ${height}`} role="img" aria-label={`${chart.title || "Chart"} ${chart.chart_type} chart`}>
        {points.map((point, index) => {
            const y = 12 + index * rowHeight;
            const barWidth = Math.max(0, Number(point.value)) / maximum * 470;
            return <g key={`${point.label}-${index}`}><text x="4" y={y + 20} className="guided-bar-label">{point.label.length > 28 ? `${point.label.slice(0, 27)}…` : point.label}</text><rect x="236" y={y + 4} width="470" height="19" rx="4" fill="#edf2f5" /><rect x="236" y={y + 4} width={barWidth} height="19" rx="4" fill={COLORS[0]} /><text x="716" y={y + 20} className="guided-bar-value">{fmt(point.value)}</text><title>{point.label}: {fmt(point.value)}</title></g>;
        })}
    </svg></div>;
}

function StepHeader({ number, title, active, done, onClick }) {
    return <button className={`guided-step-tab${active ? " is-active" : ""}${done ? " is-done" : ""}`} type="button" onClick={onClick} aria-current={active ? "step" : undefined}><span>{done ? "✓" : number}</span>{title}</button>;
}

function GuidedDashboard() {
    const [datasets, setDatasets] = useState([]);
    const [datasetId, setDatasetId] = useState("");
    const [dataset, setDataset] = useState(null);
    const [analysis, setAnalysis] = useState(null);
    const [overrides, setOverrides] = useState({});
    const [chartSpec, setChartSpec] = useState(EMPTY_CHART);
    const [chart, setChart] = useState(null);
    const [step, setStep] = useState(1);
    const [loading, setLoading] = useState(true);
    const [analyzing, setAnalyzing] = useState(false);
    const [progress, setProgress] = useState(0);
    const [savingType, setSavingType] = useState("");
    const [message, setMessage] = useState("");
    const [chartError, setChartError] = useState("");
    const [chartLoading, setChartLoading] = useState(false);
    const [saved, setSaved] = useState(false);
    const [sort, setSort] = useState({ by: "value", direction: "descending" });
    const requestSequence = useRef(0);
    const svgRef = useRef(null);
    const results = analysis?.results;
    const columns = useMemo(() => results?.columns || [], [results]);
    const effectiveType = useCallback((column) => overrides[column.name] || column.detected_type || column.inferred_type, [overrides]);
    const numericColumns = useMemo(() => columns.filter((column) => (overrides[column.name] || column.detected_type || column.inferred_type) === "numeric"), [columns, overrides]);
    const categoryColumns = useMemo(() => columns.filter((column) => ["categorical", "boolean"].includes(overrides[column.name] || column.detected_type || column.inferred_type)), [columns, overrides]);
    const dateColumns = useMemo(() => columns.filter((column) => (overrides[column.name] || column.detected_type || column.inferred_type) === "datetime"), [columns, overrides]);
    const typeCounts = useMemo(() => ({ numeric: columns.filter((column) => effectiveType(column) === "numeric").length, text: columns.filter((column) => ["categorical", "boolean"].includes(effectiveType(column))).length, date: columns.filter((column) => effectiveType(column) === "datetime").length }), [columns, effectiveType]);
    const missingByColumn = useMemo(() => [...columns].filter((column) => column.missing_count > 0).sort((a, b) => b.missing_count - a.missing_count), [columns]);
    const incompleteOverTwenty = columns.filter((column) => column.missing_percentage > 20).length;
    const highCardinalityColumns = columns.filter((column) => column.unique_count >= 1000);

    const loadDataset = useCallback(async (id) => {
        if (!id) return;
        const sequence = ++requestSequence.current;
        setLoading(true); setMessage(""); setChart(null); setChartError(""); setSaved(false);
        const accessToken = token();
        try {
            const [summary, latest, typeOverrides, savedView] = await Promise.all([
                apiRequest(`/api/datasets/${encodeURIComponent(id)}`, { token: accessToken }),
                apiRequest(`/api/analysis/datasets/${encodeURIComponent(id)}/analysis`, { token: accessToken }),
                apiRequest(`/api/analysis/datasets/${encodeURIComponent(id)}/types`, { token: accessToken }).catch(() => ({})),
                apiRequest(`/api/analysis/datasets/${encodeURIComponent(id)}/saved-view`, { token: accessToken }).catch(() => ({})),
            ]);
            if (sequence !== requestSequence.current) return;
            setDataset(summary); setOverrides(typeOverrides || {});
            let loadedAnalysis = latest;
            if (!loadedAnalysis) {
                setAnalyzing(true); setProgress(0);
                loadedAnalysis = await runAnalysisJob(id, accessToken, (job) => setProgress(job.progress || 0));
                if (sequence !== requestSequence.current) return;
                setAnalyzing(false);
            }
            setAnalysis(loadedAnalysis);
            const initialSpec = savedView && savedView.chart_type ? { ...EMPTY_CHART, ...savedView } : {
                ...EMPTY_CHART,
                measure_column: loadedAnalysis.results.columns.find((column) => (typeOverrides[column.name] || column.detected_type || column.inferred_type) === "numeric")?.name || "",
                category_column: loadedAnalysis.results.columns.find((column) => ["categorical", "boolean"].includes(typeOverrides[column.name] || column.detected_type || column.inferred_type))?.name || "",
                date_column: loadedAnalysis.results.columns.find((column) => (typeOverrides[column.name] || column.detected_type || column.inferred_type) === "datetime")?.name || "",
            };
            setSort({ by: savedView?.sort_by || "value", direction: savedView?.sort_direction || "descending" });
            setChartSpec(initialSpec);
            if (savedView?.chart_type) setStep(3);
        } catch (loadError) {
            if (sequence === requestSequence.current) setMessage(loadError.message || "This dataset could not be loaded.");
        } finally {
            if (sequence === requestSequence.current) { setLoading(false); setAnalyzing(false); }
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
                const preferred = settings.dashboard_default_dataset_id && items.some((item) => String(item.id) === String(settings.dashboard_default_dataset_id)) ? settings.dashboard_default_dataset_id : items[0]?.id;
                setDatasetId(preferred ? String(preferred) : "");
                if (preferred) await loadDataset(String(preferred));
            } catch (loadError) {
                if (current) setMessage(loadError.message || "Your datasets could not be loaded.");
            } finally { if (current) setLoading(false); }
        })();
        return () => { current = false; };
    }, [loadDataset]);

    const updateSpec = (field, value) => {
        setSaved(false); setChartSpec((current) => ({ ...current, [field]: value }));
    };

    const setChartType = (chartType) => {
        setChart(null); setChartError(""); setSaved(false);
        setChartSpec((current) => ({
            ...current,
            chart_type: chartType,
            measure_column: chartType === "donut" || (["bar", "line"].includes(chartType) && current.aggregation === "count")
                ? ""
                : current.measure_column || numericColumns[0]?.name || "",
            category_column: chartType === "donut"
                ? categoryColumns.find((column) => column.unique_count <= 6)?.name || ""
                : current.category_column || categoryColumns[0]?.name || "",
            date_column: current.date_column || dateColumns[0]?.name || "",
            x_column: current.x_column || numericColumns[0]?.name || "",
            y_column: current.y_column || numericColumns[1]?.name || "",
        }));
    };

    const updateType = async (column, type) => {
        setSavingType(column.name); setMessage("");
        try {
            const selectedType = type === "automatic" ? null : type;
            const persisted = await apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/types`, { method: "PUT", token: token(), body: JSON.stringify({ overrides: { [column.name]: selectedType } }) });
            setOverrides(persisted);
            const displayedType = selectedType || column.detected_type || column.inferred_type;
            setAnalysis((current) => current ? { ...current, results: { ...current.results, columns: current.results.columns.map((item) => item.name === column.name ? { ...item, inferred_type: displayedType } : item) } } : current);
            setMessage(type === "automatic" ? `${column.name} is using its detected type again.` : `${column.name} is now treated as ${TYPE_LABELS[type].toLowerCase()}.`);
        } catch (error) { setMessage(error.message || "The column type could not be saved."); }
        finally { setSavingType(""); }
    };

    const requestChart = useCallback(async (spec = chartSpec) => {
        if (!datasetId || !results) return;
        const requestId = ++requestSequence.current;
        setChartLoading(true); setChartError("");
        const payload = { ...spec, sort_by: sort.by, sort_direction: sort.direction };
        try {
            const next = await apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/chart-view`, { method: "POST", token: token(), body: JSON.stringify(payload) });
            if (requestId === requestSequence.current) setChart(next);
        } catch (error) {
            if (requestId === requestSequence.current) { setChart(null); setChartError(error.message || "The preview could not be built."); }
        } finally { if (requestId === requestSequence.current) setChartLoading(false); }
    }, [chartSpec, datasetId, results, sort]);

    useEffect(() => {
        if (!results || step < 2) return undefined;
        const timer = window.setTimeout(() => requestChart(chartSpec), 220);
        return () => window.clearTimeout(timer);
    }, [chartSpec, requestChart, results, step, sort]);

    const saveView = async () => {
        try {
            await apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/saved-view`, { method: "PUT", token: token(), body: JSON.stringify({ ...chartSpec, sort_by: sort.by, sort_direction: sort.direction }) });
            setSaved(true); setMessage("This view is saved for this dataset.");
        } catch (error) { setMessage(error.message || "This view could not be saved."); }
    };

    const filters = chartSpec.filters || {};
    const setFilter = (column, value) => updateSpec("filters", { ...filters, [column]: value });
    const removeFilter = (column) => { const next = { ...filters }; delete next[column]; updateSpec("filters", next); };
    const resetFilters = () => { updateSpec("filters", {}); updateSpec("exclude_missing", false); };

    const downloadSvg = () => {
        const svg = svgRef.current;
        if (!svg) return;
        const clone = svg.cloneNode(true); clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
        const blob = new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml;charset=utf-8" });
        const url = URL.createObjectURL(blob); const link = document.createElement("a");
        link.href = url; link.download = `${chartSpec.title || dataset?.name || "chart"}.svg`; link.click(); URL.revokeObjectURL(url);
    };
    const downloadPng = () => {
        const svg = svgRef.current; if (!svg) return;
        const clone = svg.cloneNode(true); clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
        const source = new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml;charset=utf-8" });
        const url = URL.createObjectURL(source); const image = new Image();
        image.onload = () => { const canvas = document.createElement("canvas"); canvas.width = 1520; canvas.height = 660; canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height); URL.revokeObjectURL(url); canvas.toBlob((blob) => { if (!blob) return; const blobUrl = URL.createObjectURL(blob); const link = document.createElement("a"); link.href = blobUrl; link.download = `${chartSpec.title || dataset?.name || "chart"}.png`; link.click(); URL.revokeObjectURL(blobUrl); }); };
        image.src = url;
    };
    const downloadCsv = () => {
        if (!chart?.points?.length) return;
        const headers = chart.chart_type === "scatter" ? [chart.x_column, chart.y_column] : [chart.category_column || chart.measure_column || "Value", chart.measure_column ? chart.aggregation : "Rows"];
        const rows = chart.points.map((point) => chart.chart_type === "scatter" ? [point.x, point.y] : [point.label, point.value]);
        const quote = (value) => `"${String(value ?? "").replaceAll("\"", "\"\"")}"`;
        const content = [headers, ...rows].map((row) => row.map(quote).join(",")).join("\r\n");
        const url = URL.createObjectURL(new Blob([content], { type: "text/csv;charset=utf-8" })); const link = document.createElement("a"); link.href = url; link.download = `${chartSpec.title || dataset?.name || "chart"}.csv`; link.click(); URL.revokeObjectURL(url);
    };

    const missingCells = Number(results?.missing_cells || 0);
    const cellCount = Number(results?.row_count || 0) * Number(results?.column_count || 0);
    const completeness = cellCount ? Math.round((cellCount - missingCells) / cellCount * 100) : 100;
    const duplicateNote = results?.analysis_scope?.sampled ? "Estimate from the analysis sample" : "Exact duplicate rows";
    const chartTypes = [
        ["histogram", "How are values spread?", numericColumns.length > 0],
        ["bar", "Compare categories", categoryColumns.length > 0],
        ["line", "Change over time", dateColumns.length > 0],
        ["scatter", "Relationship between two numbers", numericColumns.length > 1],
        ["donut", "Share of total", categoryColumns.some((column) => column.unique_count <= 6)],
    ];

    if (loading) return <main className="guided-dashboard"><section className="guided-loading" role="status">Loading your data…</section></main>;
    if (!datasets.length) return <main className="guided-dashboard"><section className="guided-empty"><p className="guided-kicker">START WITH YOUR DATA</p><h1>Let’s get to know a dataset.</h1><p>Upload a file and we’ll summarize its columns before you choose a chart.</p><Link className="workspace-primary-button" to="/upload">Upload dataset</Link></section></main>;

    return <main className="guided-dashboard">
        <header className="guided-header"><div><p className="guided-kicker">DATA WORKSPACE</p><h1>{dataset?.name || "Explore a dataset"}</h1><p>Start with a clear summary, choose a view, then refine it.</p></div><div className="guided-header-actions"><label className="guided-dataset-select">Dataset<select aria-label="Dataset" value={datasetId} onChange={(event) => { const id = event.target.value; setDatasetId(id); setStep(1); loadDataset(id); }}>
            {datasets.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label><Link className="workspace-primary-button" to="/upload">Upload dataset</Link><Link className="guided-secondary-button" to="/dashboard/settings">Customize dashboard</Link></div></header>
        <nav className="guided-steps" aria-label="Dashboard steps"><StepHeader number="1" title="Know your data" active={step === 1} done={Boolean(results)} onClick={() => setStep(1)} /><StepHeader number="2" title="What do you want to see?" active={step === 2} done={Boolean(chart)} onClick={() => results && setStep(2)} /><StepHeader number="3" title="Filters and final chart" active={step === 3} done={saved} onClick={() => chart && setStep(3)} /></nav>

        {message && <p className="guided-status" role="status">{message}</p>}
        {loading && <p className="guided-status" role="status">Loading this dataset…</p>}
        {analyzing && <section className="guided-progress" role="status"><strong>Preparing your data summary</strong><span>{progress}%</span><progress max="100" value={progress} /></section>}
        {!analyzing && !results && <section className="guided-empty"><h2>We couldn’t analyze this file yet.</h2><p>{message || "Check the file and try again."}</p><button type="button" onClick={() => loadDataset(datasetId)}>Try again</button></section>}

        {step === 1 && results && <section className="guided-panel" aria-labelledby="know-data-heading">
            <div className="guided-section-heading"><div><p className="guided-kicker">STEP 1</p><h2 id="know-data-heading">Know your data</h2><p>Here’s what we found. You can correct a column type whenever the automatic guess is wrong.</p></div></div>
            <div className="guided-kpis" aria-label="Dataset summary">
                <article><span>Rows</span><strong>{fmt(results.row_count)}</strong></article><article><span>Columns</span><strong>{fmt(results.column_count)}</strong></article><article><span>Completeness</span><strong>{completeness}%</strong></article><article><span>Duplicates</span><strong>{fmt(results.duplicate_rows)}</strong><small>{duplicateNote}</small></article>
            </div>
            <div className="guided-summary-copy"><p>{incompleteOverTwenty ? `${incompleteOverTwenty} column${incompleteOverTwenty === 1 ? " has" : "s have"} more than 20% missing values.` : "No columns have more than 20% missing values."} {typeCounts.numeric} number, {typeCounts.text} text, and {typeCounts.date} date columns were identified.</p><p>{fmt(missingCells)} values are missing across the dataset. Review the column table and missing-value chart before building a view.</p>{highCardinalityColumns.length > 0 && <p className="guided-cardinality-note">{highCardinalityColumns.map((column) => column.name).join(", ")} {highCardinalityColumns.length === 1 ? "has" : "have"} thousands of categories. Category charts start with the top 10 plus Other.</p>}</div>
            <div className="guided-column-table-wrap"><table className="guided-column-table"><thead><tr><th>Column</th><th>Type</th><th>Missing</th><th>Unique</th><th>Examples</th></tr></thead><tbody>{columns.map((column) => <tr key={column.name}>
                <th scope="row">{column.name}</th><td><select aria-label={`Type for ${column.name}`} value={effectiveType(column)} disabled={savingType === column.name} onChange={(event) => updateType(column, event.target.value)}>{overrides[column.name] && <option value="automatic">Automatic ({TYPE_LABELS[column.detected_type] || column.detected_type})</option>}{TYPE_OPTIONS.map((type) => <option key={type} value={type}>{TYPE_LABELS[type]}</option>)}</select></td>
                <td><div className="guided-missing-cell"><span>{fmt(column.missing_percentage)}%</span><i><b style={{ width: `${Math.min(100, column.missing_percentage || 0)}%` }} /></i></div></td><td>{fmt(column.unique_count)}</td><td>{(column.top_values || []).filter((value) => value.value !== "Other values").slice(0, 3).map((value) => value.value).join(", ") || "—"}</td>
            </tr>)}</tbody></table></div>
            <div className="guided-insight-grid"><article><h3>Missing values by column</h3>{missingByColumn.length ? <div className="guided-missing-chart" role="img" aria-label="Missing values sorted by column">{missingByColumn.map((column) => <div key={column.name}><span title={column.name}>{column.name}</span><i><b style={{ width: `${Math.min(100, column.missing_percentage || 0)}%` }} /></i><strong>{fmt(column.missing_count)}</strong></div>)}</div> : <p>No missing values were found.</p>}</article><article><h3>Column types</h3><div className="guided-type-chart" role="img" aria-label="Counts of number, text, and date columns">{[["Numbers", typeCounts.numeric, "#1764a0"], ["Text", typeCounts.text, "#42a887"], ["Dates", typeCounts.date, "#e78b32"]].map(([label, value, color]) => <div key={label}><i style={{ height: `${Math.max(4, Number(value) / Math.max(1, results.column_count) * 100)}%`, background: color }} /><strong>{value}</strong><span>{label}</span></div>)}</div></article></div>
            <div className="guided-step-actions"><button className="workspace-primary-button" type="button" onClick={() => { setStep(2); if (!chartSpec.measure_column && numericColumns[0]) updateSpec("measure_column", numericColumns[0].name); }}>Choose what to see</button></div>
        </section>}

        {step === 2 && results && <section className="guided-panel" aria-labelledby="choose-chart-heading">
            <div className="guided-section-heading"><div><p className="guided-kicker">STEP 2</p><h2 id="choose-chart-heading">What do you want to see?</h2><p>Choose a question in plain language. We’ll match it to a useful chart.</p></div></div>
            <div className="guided-chart-choices">{chartTypes.filter(([, , available]) => available).map(([type, label]) => <button type="button" className={`guided-chart-choice${chartSpec.chart_type === type ? " is-selected" : ""}`} key={type} aria-pressed={chartSpec.chart_type === type} onClick={() => setChartType(type)}><span>{type === "histogram" ? "▥" : type === "bar" ? "▤" : type === "line" ? "⌁" : type === "scatter" ? "⠿" : "◉"}</span>{label}<small>{type === "histogram" ? "Histogram" : type === "bar" ? "Sorted bar" : type === "line" ? "Line" : type === "scatter" ? "Scatter" : "Donut"}</small></button>)}</div>
            <div className="guided-builder-fields">
                {chartSpec.chart_type === "histogram" && <label>How are values spread?<select aria-label="Histogram column" value={chartSpec.measure_column || ""} onChange={(event) => updateSpec("measure_column", event.target.value)}>{numericColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label>}
                {chartSpec.chart_type === "bar" && <><label>Which categories?<select aria-label="Category column" value={chartSpec.category_column || ""} onChange={(event) => updateSpec("category_column", event.target.value)}>{categoryColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label><label>What should the bars show?<select aria-label="Bar measure" value={chartSpec.measure_column || ""} onChange={(event) => updateSpec("measure_column", event.target.value)}><option value="">Number of rows</option>{numericColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label></>}
                {chartSpec.chart_type === "line" && <><label>Which date?<select aria-label="Date column" value={chartSpec.date_column || ""} onChange={(event) => updateSpec("date_column", event.target.value)}>{dateColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label><label>What should the line show?<select aria-label="Line measure" value={chartSpec.measure_column || ""} onChange={(event) => updateSpec("measure_column", event.target.value)}><option value="">Number of rows</option>{numericColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label></>}
                {chartSpec.chart_type === "scatter" && <><label>First number<select aria-label="Scatter X column" value={chartSpec.x_column || numericColumns[0]?.name || ""} onChange={(event) => updateSpec("x_column", event.target.value)}>{numericColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label><label>Second number<select aria-label="Scatter Y column" value={chartSpec.y_column || numericColumns[1]?.name || ""} onChange={(event) => updateSpec("y_column", event.target.value)}>{numericColumns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label></>}
                {chartSpec.chart_type === "donut" && <label>Which categories? (six or fewer)<select aria-label="Donut category" value={chartSpec.category_column || ""} onChange={(event) => updateSpec("category_column", event.target.value)}>{categoryColumns.filter((column) => column.unique_count <= 6).map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}</select></label>}
                {!["histogram", "scatter", "donut"].includes(chartSpec.chart_type) && <><label>Calculate<select aria-label="Calculation" value={chartSpec.aggregation} onChange={(event) => { const aggregation = event.target.value; updateSpec("aggregation", aggregation); if (aggregation === "count") updateSpec("measure_column", ""); else if (!chartSpec.measure_column && numericColumns[0]) updateSpec("measure_column", numericColumns[0].name); }}><option value="sum">Total of</option><option value="average">Average of</option><option value="count">Number of rows</option></select></label><label>Chart title<input aria-label="Chart title" value={chartSpec.title} maxLength={120} onChange={(event) => updateSpec("title", event.target.value)} placeholder="Add a short title" /></label></>}
            </div>
            <section className="guided-chart-preview" aria-label="Chart preview"><div className="guided-preview-heading"><div><h3>{chartSpec.title || (chart?.category_column || chart?.measure_column || "Chart preview")}</h3>{chart && <p>Showing {fmt(chart.filtered_rows)} of {fmt(chart.total_rows)} rows</p>}</div>{chartLoading && <span role="status">Updating preview…</span>}</div><ChartPreview chart={chart} svgRef={svgRef} />{chartError && <p className="guided-error" role="alert">{chartError}</p>}</section>
            <div className="guided-step-actions"><button type="button" className="guided-secondary-button" onClick={() => setStep(1)}>Back to data summary</button><button className="workspace-primary-button" type="button" disabled={!chart || chart.empty} onClick={() => setStep(3)}>Add filters and finish</button></div>
        </section>}

        {step === 3 && results && <section className="guided-panel" aria-labelledby="final-chart-heading">
            <div className="guided-section-heading"><div><p className="guided-kicker">STEP 3</p><h2 id="final-chart-heading">Filters and final chart</h2><p>Refine the rows, clean up the graph, and save this view for the selected dataset.</p></div></div>
            <div className="guided-final-grid"><aside className="guided-filters"><div className="guided-filter-heading"><h3>Filters</h3><button type="button" onClick={resetFilters}>Reset</button></div>
                {categoryColumns.map((column) => { const values = (column.top_values || []).filter((entry) => entry.value !== "Other values").slice(0, 10).map((entry) => entry.value); if (!values.length) return null; const selected = filters[column.name]?.values || []; return <fieldset key={column.name}><legend>{column.name}{column.unique_count > 10 && <small> Top 10 values shown</small>}</legend>{values.map((value) => <label className="guided-checkbox" key={value}><input type="checkbox" checked={selected.includes(value)} onChange={(event) => { const next = event.target.checked ? [...selected, value] : selected.filter((item) => item !== value); setFilter(column.name, next.length ? { values: next } : null); }} />{value}</label>)}</fieldset>; })}
                {numericColumns.map((column) => { const selected = filters[column.name] || {}; const stats = column.statistics || {}; return <fieldset key={column.name}><legend>{column.name} range</legend><label>From<input type="number" value={selected.min ?? ""} placeholder={stats.minimum === undefined ? "Minimum" : String(stats.minimum)} onChange={(event) => setFilter(column.name, { ...selected, min: event.target.value || undefined })} /></label><label>To<input type="number" value={selected.max ?? ""} placeholder={stats.maximum === undefined ? "Maximum" : String(stats.maximum)} onChange={(event) => setFilter(column.name, { ...selected, max: event.target.value || undefined })} /></label></fieldset>; })}
                {dateColumns.map((column) => { const selected = filters[column.name] || {}; return <fieldset key={column.name}><legend>{column.name} dates</legend><label>From<input type="date" value={selected.start || ""} onChange={(event) => setFilter(column.name, { ...selected, start: event.target.value || undefined })} /></label><label>To<input type="date" value={selected.end || ""} onChange={(event) => setFilter(column.name, { ...selected, end: event.target.value || undefined })} /></label></fieldset>; })}
                <label className="guided-checkbox guided-exclude-missing"><input type="checkbox" checked={chartSpec.exclude_missing} onChange={(event) => updateSpec("exclude_missing", event.target.checked)} />Exclude missing values</label>
            </aside><div className="guided-final-chart"><div className="guided-final-controls"><label>Chart title<input aria-label="Final chart title" value={chartSpec.title} maxLength={120} onChange={(event) => updateSpec("title", event.target.value)} placeholder="Add a clear title" /></label><label>Show top<select aria-label="Top N" value={chartSpec.top_n} onChange={(event) => updateSpec("top_n", Number(event.target.value))}>{[5, 10, 15, 20, 50].map((n) => <option key={n} value={n}>Top {n}</option>)}</select></label><label>Sort by<select aria-label="Sort chart" value={`${sort.by}-${sort.direction}`} onChange={(event) => { const [by, direction] = event.target.value.split("-"); setSort({ by, direction }); setSaved(false); }}><option value="value-descending">Largest first</option><option value="value-ascending">Smallest first</option><option value="label-ascending">Name A to Z</option><option value="label-descending">Name Z to A</option></select></label><label className="guided-checkbox"><input type="checkbox" checked={chartSpec.include_other} onChange={(event) => updateSpec("include_other", event.target.checked)} />Group remaining as Other</label></div>
                <div className="guided-filter-chips">{Object.entries(filters).flatMap(([name, value]) => { const label = Array.isArray(value) ? value.join(", ") : typeof value === "object" ? Object.entries(value).filter(([, v]) => v).map(([key, v]) => `${key}: ${v}`).join("–") : String(value); return label ? [<button type="button" key={name} onClick={() => removeFilter(name)}>{name}: {label} ×</button>] : []; })}{chartSpec.exclude_missing && <button type="button" onClick={() => updateSpec("exclude_missing", false)}>Exclude missing ×</button>}</div>
                <div className="guided-chart-preview guided-final-preview"><div className="guided-preview-heading"><div><h3>{chartSpec.title || dataset?.name}</h3><p>{chart ? `Showing ${fmt(chart.filtered_rows)} of ${fmt(chart.total_rows)} rows` : "Preparing chart…"}</p></div><div className="guided-export-buttons"><button type="button" onClick={downloadPng} disabled={!chart || chart.empty}>PNG</button><button type="button" onClick={downloadSvg} disabled={!chart || chart.empty}>SVG</button><button type="button" onClick={downloadCsv} disabled={!chart || chart.empty}>CSV</button></div></div><ChartPreview chart={chart} svgRef={svgRef} />{chart?.warnings?.map((warning) => <p className="guided-cardinality-note" role="status" key={warning}>{warning}</p>)}{chartError && <p className="guided-error" role="alert">{chartError}</p>}{chartLoading && <p className="guided-chart-loading" role="status">Applying filters…</p>}</div>
                <div className="guided-save-row"><button className="workspace-primary-button" type="button" onClick={saveView} disabled={saved || !chart || chart.empty}>{saved ? "View saved" : "Save this view"}</button>{message && <span role="status">{message}</span>}</div>
            </div></div>
        </section>}
    </main>;
}

export default GuidedDashboard;
