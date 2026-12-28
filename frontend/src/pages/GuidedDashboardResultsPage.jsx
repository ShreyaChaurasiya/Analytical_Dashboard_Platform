import { Link, useLocation } from "react-router-dom";
import { GuidedComparisonAnswers } from "../components/GuidedComparisonBuilder";

function GuidedDashboardResultsPage() {
    const { state } = useLocation();
    const {
        datasetId,
        datasetName,
        dashboard,
        scope,
        topicOptions,
        chartType,
    } = state || {};

    return (
        <main className="workspace-page workspace-page-no-sidebar">
            <aside className="workspace-sidebar" aria-label="Dashboard sections">
                <div className="workspace-sidebar-header">
                    <Link className="workspace-nav-link active" to="/dashboard" state={{ datasetId }}>
                        Dashboard
                    </Link>
                </div>
            </aside>
            <section className="workspace-main guided-dashboard-results-page">
                <div className="workspace-topbar">
                    <div>
                        <p className="dashboard-eyebrow">GUIDED COMPARISON / RESULTS</p>
                        <h1>Your dashboard</h1>
                        {datasetName && <p className="workspace-subtitle">{datasetName}</p>}
                    </div>
                    <div className="workspace-actions">
                        <Link className="workspace-analysis-button" to="/dashboard" state={{ datasetId }}>
                            Back to comparison setup
                        </Link>
                        {dashboard && <button className="workspace-analysis-button" type="button" onClick={() => window.print()}>
                            Print / save dashboard
                        </button>}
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
