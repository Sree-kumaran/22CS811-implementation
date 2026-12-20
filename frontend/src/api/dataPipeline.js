import { apiRequest } from "./client.js";

function buildQuery(params = {}) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || String(value).trim() === "") {
      return;
    }
    search.set(key, String(value).trim());
  });
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

export function fetchDataHealth(signal) {
  return apiRequest("/api/data/health", { signal });
}

export function fetchWindowStatus(signal) {
  return apiRequest("/api/data/window/status", { signal });
}

export function fetchIngestionStatus(limit = 5, signal) {
  return apiRequest(`/api/data/ingestion/status${buildQuery({ limit })}`, { signal });
}

export function fetchRecentData(params = {}, signal) {
  return apiRequest(`/api/data/recent${buildQuery(params)}`, { signal });
}

export function fetchAggregates(params = {}, signal) {
  return apiRequest(`/api/data/aggregates${buildQuery(params)}`, { signal });
}

export function triggerIngest(payload, signal) {
  return apiRequest("/api/data/ingest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}
