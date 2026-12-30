import { useEffect, useRef } from "react";
import { Link, useLocation } from "react-router-dom";
import { GuidedComparisonAnswers } from "../components/GuidedComparisonBuilder";

function GuidedDashboardResultsPage() {
    const { state } = useLocation();
    const hasAutoPrinted = useRef(false);
    const {
        datasetId,
        datasetName,
        dashboard,
        scope,
        topicOptions,
        chartType,
    } = state || {};
    const generatedDashboard = {
        datasetId,
        datasetName,
        dashboard,
        scope,
        topicOptions,
        chartType: chartType || dashboard?.chart_type,
    };

    useEffect(() => {
        if (!state?.autoPrint || hasAutoPrinted.current) return;
        const collapsibleSections = Array.from(
            document.querySelectorAll(".guided-dashboard-results-page details"),
        );
        const previousOpenStates = collapsibleSections.map((section) => section.open);
        collapsibleSections.forEach((section) => { section.open = true; });

        const restoreSections = () => {
            window.removeEventListener("afterprint", restoreSections);
            collapsibleSections.forEach((section, index) => {
                section.open = previousOpenStates[index];
            });
        };
        window.addEventListener("afterprint", restoreSections);

        let secondFrame = 0;
        const firstFrame = window.requestAnimationFrame(() => {
            secondFrame = window.requestAnimationFrame(() => {
                hasAutoPrinted.current = true;
                window.print();
            });
        });
        return () => {
            window.cancelAnimationFrame(firstFrame);
            if (secondFrame) window.cancelAnimationFrame(secondFrame);
            restoreSections();
        };
    }, [state?.autoPrint]);

    return (
        <main className="workspace-page workspace-page-no-sidebar">
            <section className="workspace-main guided-dashboard-results-page">
                <div className="workspace-topbar">
                    <div>
                        <p className="dashboard-eyebrow">GUIDED COMPARISON / RESULTS</p>
                        <h1>Your dashboard</h1>
                        {datasetName && <p className="workspace-subtitle">{datasetName}</p>}
                    </div>
                    <div className="workspace-actions">
                        <Link
                            className="workspace-analysis-button"
                            to="/dashboard"
                            state={{ datasetId, ...(dashboard ? { generatedDashboard } : {}) }}
                        >
                            Back to dashboard
                        </Link>
                    </div>
                </div>
                {dashboard ? (
                    <GuidedComparisonAnswers
                        datasetName={datasetName}
                        scope={scope}
                        dashboard={dashboard}
                        topicOptions={topicOptions || []}
                        chartType={chartType || dashboard.chart_type}
                    />
                ) : (
                    <section className="guided-dashboard-result-empty" role="status">
                        <h2>No generated dashboard is available</h2>
                        <p>Generate a chart from the comparison setup to see its results here.</p>
                        <Link className="workspace-primary-button" to="/dashboard" state={{ datasetId }}>
                            Open comparison setup
                        </Link>
                    </section>
                )}
            </section>
        </main>
    );
}

export default GuidedDashboardResultsPage;
