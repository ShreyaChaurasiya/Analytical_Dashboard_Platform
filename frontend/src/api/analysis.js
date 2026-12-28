import { apiRequest } from "./client";

const delay = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

export async function runAnalysisJob(datasetId, token, onProgress = () => {}, targetColumn = null) {
    let job = await apiRequest(
        "/api/analysis/datasets/" + encodeURIComponent(datasetId) + "/analysis/jobs",
        {
            method: "POST",
            token,
            ...(targetColumn ? { body: JSON.stringify({ target_column: targetColumn }) } : {}),
        },
    );

    // Accept a completed synchronous response while older servers are restarting.
    if (job?.results) return job;
    if (!job?.id || !job?.status) throw new Error("The analysis job could not be started.");

    onProgress(job);
    while (job.status === "queued" || job.status === "running") {
        await delay(1000);
        job = await apiRequest("/api/jobs/" + encodeURIComponent(job.id), { token });
        onProgress(job);
    }
    if (job.status === "failed") {
        throw new Error(job.error || "Analysis failed. Check the file and try again.");
    }
    if (job.status !== "done") {
        throw new Error("The analysis job returned an unknown status.");
    }
    return apiRequest(
        "/api/analysis/datasets/" + encodeURIComponent(datasetId) + "/analysis?job_id=" + encodeURIComponent(job.id),
        { token },
    );
}

export async function analyzeDatasetInBackground(datasetId, token, onProgress) {
    const analysis = await runAnalysisJob(datasetId, token, onProgress);
    const issues = await apiRequest(
        "/api/quality/datasets/" + encodeURIComponent(datasetId) + "/issues",
        { token },
    );
    return { analysis, issues };
}

export async function getGuidedDashboardOptions(datasetId, token) {
    return apiRequest(
        `/api/analysis/datasets/${encodeURIComponent(datasetId)}/analysis/guided-options`,
        { token },
    );
}

export async function createGuidedDashboard(datasetId, request, token) {
    return apiRequest(
        `/api/analysis/datasets/${encodeURIComponent(datasetId)}/analysis/guided-dashboard`,
        {
            method: "POST",
            token,
            body: JSON.stringify(request),
        },
    );
}
