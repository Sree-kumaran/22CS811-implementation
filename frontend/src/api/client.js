const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";

export function getApiBaseUrl() {
  const configured = import.meta.env?.VITE_API_BASE_URL;
  const raw =
    typeof configured === "string" && configured.trim()
      ? configured.trim()
      : DEFAULT_API_BASE_URL;
  return raw.replace(/\/+$/, "");
}

export async function apiRequest(path, options = {}) {
  const baseUrl = getApiBaseUrl();
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const response = await fetch(`${baseUrl}${normalizedPath}`, {
    headers: {
      Accept: "application/json",
      ...options.headers,
    },
    ...options,
  });

  if (!response.ok) {
    let detailMessage = "";
    try {
      const errorPayload = await response.json();
      if (errorPayload && typeof errorPayload.message === "string") {
        detailMessage = errorPayload.message;
      } else if (errorPayload && typeof errorPayload.detail === "string") {
        detailMessage = errorPayload.detail;
      }
    } catch {
      // Response body was not JSON; fall back to HTTP status error message.
    }

    if (detailMessage) {
      throw new Error(detailMessage);
    }

    throw new Error(
      `API request failed with HTTP ${response.status} for ${normalizedPath}`
    );
  }

  return response.json();
}
