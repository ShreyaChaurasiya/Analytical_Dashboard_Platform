import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiRequest } from "../api/client";

const MAX_FILE_SIZE = 1 * 1024 * 1024 * 1024;
const MAX_NON_STREAMING_FILE_SIZE = 8 * 1024 * 1024;
const STREAMING_EXTENSIONS = ["csv", "tsv", "txt", "parquet", "orc"];
const SUPPORTED_EXTENSIONS = [
    "csv", "tsv", "txt", "xlsx", "xls", "ods", "json", "jsonl", "xml",
    "parquet", "feather", "orc", "avro", "sas7bdat", "xpt", "sav", "dta",
    "dbf", "geojson", "sqlite", "sqlite3", "db", "ndjson",
];
const ACCEPTED_FILES = SUPPORTED_EXTENSIONS.map((extension) => `.${extension}`).join(",");

function getFileKey(file) {
    return file.webkitRelativePath || `${file.name} (${file.size} bytes, ${file.lastModified})`;
}

function getExtension(file) {
    return file.name.split(".").pop().toLowerCase();
}

function DatasetUploadModal({ open, onClose }) {
    const navigate = useNavigate();
    const [files, setFiles] = useState([]);
    const [error, setError] = useState("");
    const [selectionNotice, setSelectionNotice] = useState("");
    const [isSaving, setIsSaving] = useState(false);

    useEffect(() => {
        if (!open) return undefined;
        const closeOnEscape = (event) => {
            if (event.key === "Escape" && !isSaving) onClose();
        };
        document.addEventListener("keydown", closeOnEscape);
        return () => document.removeEventListener("keydown", closeOnEscape);
    }, [isSaving, onClose, open]);

    if (!open) return null;

    const addFiles = (selectedFiles) => {
        setError("");
        const addedFiles = [];
        const skippedFiles = [];
        const existingKeys = new Set(files.map(getFileKey));

        Array.from(selectedFiles).forEach((selectedFile) => {
            const extension = getExtension(selectedFile);
            const reason = !SUPPORTED_EXTENSIONS.includes(extension)
                ? "unsupported format"
                : selectedFile.size > MAX_FILE_SIZE
                    ? "over 1 GB"
                    : !STREAMING_EXTENSIONS.includes(extension)
                        && selectedFile.size > MAX_NON_STREAMING_FILE_SIZE
                        ? "over 8 MB (use CSV, TSV, TXT, Parquet, or ORC for larger files)"
                    : selectedFile.size === 0
                        ? "empty"
                        : "";
            if (reason) skippedFiles.push(`${selectedFile.name} (${reason})`);
            else if (!existingKeys.has(getFileKey(selectedFile))) {
                addedFiles.push(selectedFile);
                existingKeys.add(getFileKey(selectedFile));
            }
        });

        if (addedFiles.length) setFiles((current) => [...current, ...addedFiles]);
        const skippedSummary = skippedFiles.slice(0, 5).join(", ");
        const additionalCount = skippedFiles.length - 5;
        setSelectionNotice(skippedFiles.length
            ? `Skipped ${skippedFiles.length} file${skippedFiles.length === 1 ? "" : "s"}: ${skippedSummary}${additionalCount > 0 ? ` and ${additionalCount} more` : ""}.`
            : "");
        if (!addedFiles.length && !files.length) setError("No supported, non-empty files up to 1 GB were selected.");
    };

    const clearSelection = () => {
        setFiles([]);
        setError("");
        setSelectionNotice("");
    };

    const saveDataset = async (event) => {
        event.preventDefault();
        if (!files.length) return;
        setError("");
        setIsSaving(true);
        const uploaded = [];
        const failures = [];

        for (const selectedFile of files) {
            try {
                const formData = new FormData();
                formData.append("file", selectedFile);
                const dataset = await apiRequest("/api/datasets/upload", {
                    method: "POST",
                    body: formData,
                    token: window.localStorage.getItem("adp-access-token"),
                });
                uploaded.push(dataset);
            } catch (uploadError) {
                failures.push(`${selectedFile.name}: upload failed (${uploadError.message}).`);
                if (uploadError.status === 401) break;
            }
        }

        setIsSaving(false);
        if (!uploaded.length) {
            setError(`No files were uploaded. ${failures.join(" ")}`);
            return;
        }

        const datasetIds = uploaded.map((dataset) => dataset.id);
        onClose();
        navigate(`/dashboard?datasets=${datasetIds.join(",")}`, {
            state: { datasetId: uploaded[0].id, datasetIds, uploadFailures: failures },
        });
    };

    return (
        <div className="dataset-upload-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !isSaving) onClose(); }}>
            <section className="dataset-upload-modal" role="dialog" aria-modal="true" aria-labelledby="dataset-upload-modal-heading">
                <div className="dataset-upload-modal-heading">
                    <div><p className="dashboard-eyebrow">WORKSPACE / UPLOAD DATA</p><h2 id="dataset-upload-modal-heading">Upload dataset</h2><p>Select one or more data files directly from the dashboard.</p></div>
                    <button className="dataset-upload-modal-close" type="button" onClick={onClose} disabled={isSaving} aria-label="Close upload dialog">×</button>
                </div>
                <form className="upload-panel" onSubmit={saveDataset}>
                    <label className="upload-file-field" htmlFor="dashboard-dataset-files"><strong>Select multiple data files</strong><span>CSV, TSV, TXT, Parquet and ORC support up to 1 GB; other supported formats are limited to 8 MB per file.</span><input id="dashboard-dataset-files" type="file" accept={ACCEPTED_FILES} multiple disabled={isSaving} onChange={(event) => { addFiles(event.target.files); event.target.value = ""; }} /></label>
                    {files.length > 0 && <div className="upload-selected-file"><p>{files.length} data file{files.length === 1 ? "" : "s"} selected</p><ul>{files.slice(0, 5).map((item) => <li key={getFileKey(item)}>{getFileKey(item)} · {(item.size / (1024 * 1024)).toFixed(1)} MB</li>)}</ul>{files.length > 5 && <p>and {files.length - 5} more files</p>}<button className="panel-link" type="button" onClick={clearSelection} disabled={isSaving}>Clear selection</button></div>}
                    {selectionNotice && <p className="upload-message" role="status">{selectionNotice}</p>}
                    {error && <p className="upload-message upload-error" role="alert">{error}</p>}
                    <div className="dataset-upload-modal-actions"><button className="workspace-secondary-button" type="button" onClick={onClose} disabled={isSaving}>Cancel</button><button className="workspace-primary-button" type="submit" disabled={isSaving || !files.length}>{isSaving ? `Uploading ${files.length} dataset${files.length === 1 ? "" : "s"}…` : `Upload ${files.length || ""} dataset${files.length === 1 ? "" : "s"}`}</button></div>
                    <p className="upload-local-note">Your original files are preserved.</p>
                </form>
            </section>
        </div>
    );
}

export default DatasetUploadModal;
