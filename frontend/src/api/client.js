export const API_BASE_URL = process.env.REACT_APP_API_URL || "http://localhost:8000";
let accessTokenInMemory = null;
let refreshInFlight = null;

export function getAccessToken() {
    return accessTokenInMemory;
}

export function setAccessToken(token) {
    accessTokenInMemory = token || null;
    try {
        if (accessTokenInMemory) {
            window.localStorage.setItem("adp-authenticated", "true");
            window.localStorage.removeItem("adp-access-token");
        }
    } catch {
        // The in-memory token remains usable for this page session.
    }
}

function clearInvalidSession() {
    accessTokenInMemory = null;
    try {
        window.localStorage.removeItem("adp-access-token");
        window.localStorage.removeItem("adp-authenticated");
    } catch {
        // Continue by notifying the app even if browser storage is unavailable.
    }
    window.dispatchEvent(new Event("adp-auth-changed"));
    window.dispatchEvent(new Event("adp-session-expired"));
}

export function clearAccessSession() {
    clearInvalidSession();
}

async function refreshAccessToken() {
    if (!refreshInFlight) {
        refreshInFlight = (async () => {
            const rotate = async () => {
                const response = await fetch(`${API_BASE_URL}/api/auth/refresh`, {
                    method: "POST",
                    credentials: "include",
                });
                if (!response.ok) return null;
                const result = await response.json();
                setAccessToken(result.access_token);
                window.dispatchEvent(new Event("adp-auth-changed"));
                return result.access_token;
            };

            try {
                const token = navigator.locks?.request
                    ? await navigator.locks.request("adp-refresh-session", rotate)
                    : await rotate();
                if (!token) clearInvalidSession();
                return token;
            } catch {
                clearInvalidSession();
                return null;
            }
        })().finally(() => {
            refreshInFlight = null;
        });
    }
    return refreshInFlight;
}

export async function authenticatedFetch(path, options = {}) {
    const { token, headers: requestHeaders, ...requestOptions } = options;
    const headers = new Headers(requestHeaders || {});
    let accessToken = token || headers.get("Authorization")?.replace(/^Bearer\s+/i, "") || getAccessToken() || "";
    const mayRefresh = !(
        path === "/api/auth/login"
        || path.startsWith("/api/auth/login/")
        || path.startsWith("/api/auth/password/")
        || path === "/api/auth/register"
        || path === "/api/auth/refresh"
    );

    const isFormData = typeof FormData !== "undefined" && requestOptions.body instanceof FormData;
    if (requestOptions.body && !isFormData && !headers.has("Content-Type")) {
        headers.set("Content-Type", "application/json");
    }
    if (accessToken) {
        headers.set("Authorization", `Bearer ${accessToken}`);
    }

    const send = () => fetch(`${API_BASE_URL}${path}`, {
        ...requestOptions,
        credentials: "include",
        headers,
    });

    let response;
    try {
        response = await send();
        if (response.status === 401 && mayRefresh) {
            const refreshedToken = await refreshAccessToken();
            if (refreshedToken) {
                accessToken = refreshedToken;
                headers.set("Authorization", `Bearer ${accessToken}`);
                response = await send();
            }
        }
    } catch (error) {
        if (error instanceof TypeError) {
            throw new Error("Could not connect to the backend. Check that the API server is running.");
        }
        throw error;
    }

    return response;
}

export async function apiRequest(path, options = {}) {
    const { token, headers: requestHeaders, ...requestOptions } = options;
    const response = await authenticatedFetch(path, { ...requestOptions, token, headers: requestHeaders });
    const contentType = response.headers.get("content-type") || "";
    const result = contentType.includes("application/json")
        ? await response.json()
        : {};

    if (!response.ok) {
        const detail = Array.isArray(result.detail)
            ? result.detail.map((item) => item.msg).join(" ")
            : result.detail;
        const requestError = new Error(detail || "The request could not be completed.");
        requestError.status = response.status;
        throw requestError;
    }

    return result;
}

export async function signOut() {
    try {
        await fetch(`${API_BASE_URL}/api/auth/logout`, {
            method: "POST",
            credentials: "include",
        });
    } catch {
        // Clear this browser session even if the API is currently unreachable.
    }
    clearInvalidSession();
}
