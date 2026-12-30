import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { analyzeDatasetInBackground } from "../api/analysis";
import { apiRequest } from "../api/client";

function getQualityScore(results, issues) {
    const rowCount = Number(results.row_count || 0);
    const columnCount = Number(results.column_count || 0);
    const totalCells = rowCount * columnCount;
    if (!rowCount || !columnCount || !totalCells) return null;

    const analysisScope = results.analysis_scope || {};
    const sampledRows = analysisScope.sampled
        ? Math.max(1, Number(analysisScope.rows_analyzed || rowCount))
        : rowCount;
    const missingCells = Number(results.missing_cells || 0);
    const duplicateRows = Number(results.duplicate_rows || 0);
    const invalidIssues = issues.filter((issue) => (
        ["inconsistent_numeric_values", "non_finite_numeric_values"].includes(issue.issue_type)
    ));
    let exactInvalidValues = 0;
    let sampledInvalidValues = 0;
    for (const issue of invalidIssues) {
        const details = issue.details || {};
        const exact = String(details.scope || "").toLowerCase().includes("exact")
            || !details.analysis_scope?.sampled;
        if (exact) exactInvalidValues += Number(issue.affected_rows || 0);
        else sampledInvalidValues += Number(issue.affected_rows || 0);
    }

    const missingPenalty = Math.min(100, missingCells / totalCells * 100);
    const duplicatePenalty = Math.min(100, duplicateRows / sampledRows * 100);
    const sampledCells = sampledRows * columnCount;
    const invalidPenalty = Math.min(
        100,
        exactInvalidValues / totalCells * 100
            + sampledInvalidValues / sampledCells * 100,
    );
    const score = Math.max(0, Math.round(100 - missingPenalty - duplicatePenalty - invalidPenalty));
    const formatPenalty = (value) => `${value.toFixed(1)} points`;

    return {
        score,
        breakdown: [
            `Missing: ${missingCells.toLocaleString()} (${formatPenalty(missingPenalty)})`,
            `Duplicates: ${duplicateRows.toLocaleString()} (${formatPenalty(duplicatePenalty)}${analysisScope.sampled ? ", sample" : ""})`,
            `Invalid values: ${(exactInvalidValues + sampledInvalidValues).toLocaleString()} (${formatPenalty(invalidPenalty)}${sampledInvalidValues ? ", sample/mixed" : ""})`,
        ].join(" · "),
    };
}

function Quality() {
    const [searchParams, setSearchParams] = useSearchParams();
    const [datasets, setDatasets] = useState([]);
    const [datasetId, setDatasetId] = useState(searchParams.get("dataset") || "");
    const [issues, setIssues] = useState([]);
    const [analysis, setAnalysis] = useState(null);
    const [needsAnalysis, setNeedsAnalysis] = useState(false);
    const [isLoading, setIsLoading] = useState(true);
    const [isLoadingFindings, setIsLoadingFindings] = useState(false);
    const [isAnalyzing, setIsAnalyzing] = useState(false);
    const [convertingColumn, setConvertingColumn] = useState("");
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");
    const [severityFilter, setSeverityFilter] = useState("all");
    const [searchTerm, setSearchTerm] = useState("");

    useEffect(() => {
        let isCurrent = true;
        apiRequest("/api/datasets", { token: window.localStorage.getItem("adp-access-token") })
            .then((result) => {
                if (!isCurrent) return;
                setDatasets(result);
                const requestedId = searchParams.get("dataset");
                const initialId = result.some((item) => String(item.id) === requestedId)
                    ? requestedId
                    : result.length ? String(result[0].id) : "";
                setDatasetId(initialId);
                if (initialId !== requestedId) {
                    setSearchParams(initialId ? { dataset: initialId } : {}, { replace: true });
                }
            })
            .catch((loadError) => {
                if (isCurrent) setError(loadError.message || "Datasets could not be loaded.");
            })
            .finally(() => {
                if (isCurrent) setIsLoading(false);
            });
        return () => {
            isCurrent = false;
        };
    }, [searchParams, setSearchParams]);

    useEffect(() => {
        let isCurrent = true;
        if (!datasetId) {
            setIssues([]);
            setAnalysis(null);
            setNeedsAnalysis(false);
            return () => {
                isCurrent = false;
            };
        }

        setIsLoadingFindings(true);
        setError("");
        setMessage("");
        setIssues([]);
        setAnalysis(null);
        setNeedsAnalysis(false);
        const token = window.localStorage.getItem("adp-access-token");
        Promise.all([
            apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/analysis`, { token }),
            apiRequest(`/api/quality/datasets/${encodeURIComponent(datasetId)}/issues`, { token }),
        ])
            .then(([analysisResult, issueRows]) => {
                if (!isCurrent) return;
                setAnalysis(analysisResult);
                setIssues(issueRows);
                setNeedsAnalysis(!analysisResult);
            })
            .catch((loadError) => {
                if (!isCurrent) return;
                if (loadError.message.toLowerCase().includes("run an analysis")) {
                    setNeedsAnalysis(true);
                    return;
                }
                setError(loadError.message || "Quality findings could not be loaded.");
            })
            .finally(() => {
                if (isCurrent) setIsLoadingFindings(false);
            });
        return () => {
            isCurrent = false;
        };
    }, [datasetId]);

    const selectedDataset = useMemo(
        () => datasets.find((dataset) => String(dataset.id) === datasetId),
        [datasets, datasetId],
    );

    const selectDataset = (event) => {
        const value = event.target.value;
        setDatasetId(value);
        setSeverityFilter("all");
        setSearchTerm("");
        setSearchParams(value ? { dataset: value } : {});
    };

    const runAnalysis = async () => {
        if (!datasetId) return;
        setIsAnalyzing(true);
        setError("");
        setMessage("");
        try {
            const result = await analyzeDatasetInBackground(
                datasetId,
                window.localStorage.getItem("adp-access-token"),
            );
            setAnalysis(result.analysis);
            setIssues(result.issues);
            setNeedsAnalysis(false);
            setMessage("Quality checks are complete.");
        } catch (analysisError) {
            setError(analysisError.message || "Quality analysis could not be completed.");
        } finally {
            setIsAnalyzing(false);
        }
    };

    const confirmNumericConversion = async (columnName) => {
        if (!datasetId || !columnName) return;
        setConvertingColumn(columnName);
        setIsAnalyzing(true);
        setError("");
        setMessage("");
        try {
            const token = window.localStorage.getItem("adp-access-token");
            await apiRequest(
                `/api/analysis/datasets/${encodeURIComponent(datasetId)}/types`,
                {
                    method: "PUT",
                    token,
                    body: JSON.stringify({ overrides: { [columnName]: "numeric" } }),
                },
            );
            const result = await analyzeDatasetInBackground(datasetId, token);
            setAnalysis(result.analysis);
            setIssues(result.issues);
            setNeedsAnalysis(false);
            setMessage(
                `${columnName} is now analyzed as numeric. Unreadable values remain reported and are excluded from numeric calculations.`,
            );
        } catch (conversionError) {
            setError(conversionError.message || "The column could not be converted to numeric.");
        } finally {
            setConvertingColumn("");
            setIsAnalyzing(false);
        }
    };

    const severityCounts = useMemo(() => issues.reduce((counts, issue) => {
        const severity = String(issue.severity || "").toLowerCase();
        if (Object.prototype.hasOwnProperty.call(counts, severity)) {
            counts[severity] += 1;
        }
        return counts;
    }, { high: 0, medium: 0, low: 0 }), [issues]);
    const filteredIssues = useMemo(() => {
        const query = searchTerm.trim().toLowerCase();
        const severityOrder = { high: 0, medium: 1, low: 2 };
        return issues
            .filter((issue) => severityFilter === "all" || String(issue.severity).toLowerCase() === severityFilter)
            .filter((issue) => !query || [
                issue.description,
                issue.issue_type,
                issue.column_name,
                issue.severity,
            ].some((value) => String(value || "").toLowerCase().includes(query)))
            .sort((first, second) => (
                (severityOrder[String(first.severity).toLowerCase()] ?? 3)
                - (severityOrder[String(second.severity).toLowerCase()] ?? 3)
                || Number(second.affected_rows || 0) - Number(first.affected_rows || 0)
            ));
    }, [issues, searchTerm, severityFilter]);
    const qualityResults = analysis?.results || {};
    const qualityScore = getQualityScore(qualityResults, issues);
    const formatDetailValue = (value) => (
        value !== null && typeof value === "object"
            ? JSON.stringify(value)
            : String(value)
    );

    return (
        <main className="quality-page">
            <header className="quality-header">
                <div>
                    <p className="dashboard-eyebrow">WORKSPACE / QUALITY CHECKS</p>
                    <h1>Data quality</h1>
                    <p>Find missing values, duplicate rows, and unusual values before relying on your data.</p>
                </div>
                <div className="quality-header-actions">
                    <Link className="reports-back-link" to="/dashboard">Back to dashboard</Link>
                    {selectedDataset && <Link className="reports-back-link" to={`/datasets/${selectedDataset.id}`}>Dataset details</Link>}
                </div>
            </header>

            <section className="quality-dataset-selector" aria-label="Select dataset for quality checks">
                <label>
                    <span>Dataset</span>
                    <select aria-label="Dataset for quality checks" value={datasetId} onChange={selectDataset} disabled={isLoading || !datasets.length}>
                        {datasets.length
                            ? datasets.map((dataset) => <option value={dataset.id} key={dataset.id}>{dataset.name}</option>)
                            : <option value="">No datasets available</option>}
                    </select>
                </label>
                <div className="quality-selector-context">
                    <span className="quality-selected-dataset">{selectedDataset?.name || "Choose a dataset"}</span>
                    <span>{selectedDataset?.row_count != null ? `${selectedDataset.row_count.toLocaleString()} rows` : "Quality results are generated from the selected dataset"}</span>
                </div>
                {datasetId && (
                    <button className="workspace-primary-button" type="button" onClick={runAnalysis} disabled={isAnalyzing || isLoadingFindings}>
                        {isAnalyzing ? "Running checks…" : analysis ? "Run checks again" : "Run quality checks"}
                    </button>
                )}
            </section>

            {error && <p className="reports-status" role="alert">{error}</p>}
            {message && <p className="reports-status" role="status">{message}</p>}
            {isLoading ? (
                <p className="reports-status" role="status">Loading datasets…</p>
            ) : !datasets.length ? (
                <section className="reports-empty" aria-label="No datasets to check">
                    <h2>Upload data to begin quality checks</h2>
                    <p>After upload, select a dataset and run its quality analysis.</p>
                    <Link className="workspace-primary-button" to="/upload">Upload dataset</Link>
                </section>
            ) : isLoadingFindings ? (
                <p className="reports-status" role="status">Loading the latest quality findings…</p>
            ) : error ? (
                <section className="quality-error-state" aria-label="Quality results unavailable">
                    <h2>Quality results are unavailable</h2>
                    <p>The latest findings could not be loaded. Run the checks again to try a fresh analysis.</p>
                    <button className="workspace-primary-button" type="button" onClick={runAnalysis} disabled={isAnalyzing}>
                        {isAnalyzing ? "Running checks…" : "Retry quality checks"}
                    </button>
                </section>
            ) : needsAnalysis ? (
                <section className="reports-empty" aria-label="Analysis required">
                    <h2>No quality analysis yet</h2>
                    <p>Run quality checks to inspect missing values and other detected data issues.</p>
                </section>
            ) : (
                <>
                    <section className="quality-metric-grid" aria-label="Quality check summary">
                        <article className="quality-metric-card">
                            <span>Data quality score</span>
                            <strong>{qualityScore ? `${qualityScore.score}%` : "—"}</strong>
                            <small>{qualityScore?.breakdown || "A completed analysis is needed."}</small>
                        </article>
                        <article className="quality-metric-card quality-metric-high">
                            <span>High severity</span>
                            <strong>{severityCounts.high.toLocaleString()}</strong>
                            <small>{severityCounts.high ? "Review these first" : "No high-severity findings"}</small>
                        </article>
                        <article className="quality-metric-card">
                            <span>Missing cells</span>
                            <strong>{Number(qualityResults.missing_cells || 0).toLocaleString()}</strong>
                            <small>Across all analyzed fields</small>
                        </article>
                        <article className="quality-metric-card">
                            <span>Duplicate rows</span>
                            <strong>{Number(qualityResults.duplicate_rows || 0).toLocaleString()}</strong>
                            <small>{selectedDataset?.row_count?.toLocaleString() ?? "—"} rows checked</small>
                        </article>
                    </section>

                    <section className={`quality-status-banner${issues.length ? " has-findings" : ""}`} role="status">
                        <span className="quality-status-icon" aria-hidden="true">{issues.length ? "!" : "✓"}</span>
                        <div>
                            <strong>{issues.length ? `${issues.length} finding${issues.length === 1 ? "" : "s"} need review` : "Your dataset passed these quality checks"}</strong>
                            <p>{analysis ? `Last checked ${new Date(analysis.created_at).toLocaleString()}. Findings are signals to investigate, not automatic proof that a value is incorrect.` : "No completed quality analysis is available yet."}</p>
                        </div>
                    </section>

                    {issues.length ? (
                        <section className="quality-findings-section" aria-label="Quality findings">
                            <div className="quality-findings-heading">
                                <div>
                                    <h2>Findings</h2>
                                    <p>Prioritized by severity. Search by column, issue type, or description.</p>
                                </div>
                                <span className="quality-result-count" role="status">
                                    Showing {filteredIssues.length} of {issues.length}
                                </span>
                            </div>
                            <div className="quality-findings-toolbar">
                                <label className="quality-search">
                                    <span className="quality-search-icon" aria-hidden="true">⌕</span>
                                    <span className="sr-only">Search findings</span>
                                    <input
                                        aria-label="Search findings"
                                        type="search"
                                        placeholder="Search findings…"
                                        value={searchTerm}
                                        onChange={(event) => setSearchTerm(event.target.value)}
                                    />
                                </label>
                                <div className="quality-severity-filters" role="group" aria-label="Filter findings by severity">
                                    {[
                                        ["all", "All", issues.length],
                                        ["high", "High", severityCounts.high],
                                        ["medium", "Medium", severityCounts.medium],
                                        ["low", "Low", severityCounts.low],
                                    ].map(([value, label, count]) => (
                                        <button
                                            className={`quality-filter-button${severityFilter === value ? " is-active" : ""}`}
                                            type="button"
                                            key={value}
                                            aria-pressed={severityFilter === value}
                                            onClick={() => setSeverityFilter(value)}
                                        >
                                            {label}<span>{count}</span>
                                        </button>
                                    ))}
                                </div>
                            </div>
                            {filteredIssues.length ? (
                                <div className="quality-issue-list">
                                    {filteredIssues.map((issue) => {
                                        const severity = String(issue.severity || "low").toLowerCase();
                                        const confirmedNumeric = analysis?.results?.columns?.some(
                                            (column) => column.name === issue.column_name
                                                && column.inferred_type === "numeric",
                                        );
                                        const details = issue.details && typeof issue.details === "object"
                                            ? Object.entries(issue.details)
                                            : [];
                                        return (
                                            <article className={`quality-finding-card severity-border-${severity}`} key={issue.id}>
                                                <div className="quality-finding-main">
                                                    <div className="quality-finding-heading">
                                                        <span className={`quality-severity severity-${severity}`}>{severity}</span>
                                                        <span className="quality-issue-type">{String(issue.issue_type || "data issue").replaceAll("_", " ")}</span>
                                                        {issue.column_name && <span className="quality-column-chip">{issue.column_name}</span>}
                                                    </div>
                                                    <h3>{issue.description}</h3>
                                                    <p className="quality-finding-impact">
                                                        <strong>{Number(issue.affected_rows || 0).toLocaleString()}</strong>
                                                        {" "}affected row{issue.affected_rows === 1 ? "" : "s"}
                                                    </p>
                                                    {issue.issue_type === "inconsistent_numeric_values"
                                                        && issue.details?.unreadable_examples?.length > 0 && (
                                                            <p className="quality-finding-impact">
                                                                Unreadable examples: {issue.details.unreadable_examples.map((value) => `"${value}"`).join(", ")}
                                                            </p>
                                                        )}
                                                    {issue.issue_type === "inconsistent_numeric_values"
                                                        && issue.column_name
                                                        && Number(issue.details?.unparsed_values || 0) > 0
                                                        && !confirmedNumeric && (
                                                            <button
                                                                className="workspace-primary-button"
                                                                type="button"
                                                                onClick={() => confirmNumericConversion(issue.column_name)}
                                                                disabled={Boolean(convertingColumn) || isAnalyzing}
                                                            >
                                                                {convertingColumn === issue.column_name
                                                                    ? "Analyzing as numeric…"
                                                                    : `Confirm numeric conversion for ${issue.column_name}`}
                                                            </button>
                                                        )}
                                                </div>
                                                {details.length > 0 && (
                                                    <details className="quality-finding-details">
                                                        <summary>View technical details</summary>
                                                        <dl>
                                                            {details.map(([key, value]) => (
                                                                <div key={key}>
                                                                    <dt>{key.replaceAll("_", " ")}</dt>
                                                                    <dd>{formatDetailValue(value)}</dd>
                                                                </div>
                                                            ))}
                                                        </dl>
                                                    </details>
                                                )}
                                            </article>
                                        );
                                    })}
                                </div>
                            ) : (
                                <div className="quality-filter-empty" role="status">
                                    <strong>No findings match these filters</strong>
                                    <p>Try a different search term or severity.</p>
                                    <button type="button" onClick={() => { setSearchTerm(""); setSeverityFilter("all"); }}>
                                        Clear filters
                                    </button>
                                </div>
                            )}
                        </section>
                    ) : (
                        <section className="quality-clear-state" aria-label="No quality issues">
                            <span aria-hidden="true">✓</span>
                            <h2>No quality issues found</h2>
                            <p>The latest analysis did not identify missing values, duplicate rows, or other quality findings.</p>
                        </section>
                    )}
                </>
            )}
        </main>
    );
}

export default Quality;
