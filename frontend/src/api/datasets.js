import { apiRequest } from "./client.js";

export function fetchDatasetReadiness(signal) {
  return apiRequest("/api/datasets/readiness", { signal });
}

export function listDatasets(signal) {
  return apiRequest("/api/datasets", { signal });
}

export function fetchDatasetMetadata(datasetId, signal) {
  return apiRequest(`/api/datasets/${encodeURIComponent(datasetId)}`, { signal });
}

export function prepareLstmDataset(payload, signal) {
  return apiRequest("/api/datasets/prepare/lstm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}

export function prepareConvLstmDataset(payload, signal) {
  return apiRequest("/api/datasets/prepare/convlstm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
}
