import { apiRequest } from "./client";

export async function analyzeDatasetInBackground(datasetId, token) {
    let job = await apiRequest(
        `/api/analysis/datasets/${encodeURIComponent(datasetId)}/analysis/jobs`,
        { method: "POST", token },
    );
    while (job.status === "queued" || job.status === "running") {
        await new Promise((resolve) => window.setTimeout(resolve, 1000));
        job = await apiRequest(`/api/jobs/${encodeURIComponent(job.id)}`, { token });
    }
    if (job.status !== "completed") {
        throw new Error(job.error_message || "The dataset could not be analyzed.");
    }
    const [analysis, issues] = await Promise.all([
        apiRequest(`/api/analysis/datasets/${encodeURIComponent(datasetId)}/analysis`, { token }),
        apiRequest(`/api/quality/datasets/${encodeURIComponent(datasetId)}/issues`, { token }),
    ]);
    return { analysis, issues };
}
