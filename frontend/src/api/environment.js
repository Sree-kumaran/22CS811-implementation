import { apiRequest } from "./client.js";

function buildQueryString(params) {
  const search = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value === undefined || value === null || String(value).trim() === "") {
      return;
    }
    search.set(key, String(value).trim());
  });
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

export function fetchProvidersStatus(signal) {
  return apiRequest("/api/providers/status", { signal });
}

export function searchLocations(params = {}, signal) {
  const query = buildQueryString({
    query: params.query,
    iso: params.iso,
    latitude: params.latitude,
    longitude: params.longitude,
    radius: params.radius,
    limit: params.limit ?? 15,
  });
  return apiRequest(`/api/locations/search${query}`, { signal });
}

export function fetchLocationObservations(locationId, signal) {
  return apiRequest(`/api/locations/${encodeURIComponent(locationId)}/observations`, {
    signal,
  });
}

export function fetchWeather(params, signal) {
  const query = buildQueryString({
    start_date: params.startDate,
    end_date: params.endDate,
    lat_min: params.latMin,
    lat_max: params.latMax,
    lon_min: params.lonMin,
    lon_max: params.lonMax,
    parameters: Array.isArray(params.parameters)
      ? params.parameters.join(",")
      : params.parameters,
    community: params.community ?? "RE",
  });
  return apiRequest(`/api/environment/weather${query}`, { signal });
}

export function fetchEnvironmentSnapshot(params, signal) {
  const query = buildQueryString({
    location_id: params.locationId,
    start_date: params.startDate,
    end_date: params.endDate,
    lat_min: params.latMin,
    lat_max: params.latMax,
    lon_min: params.lonMin,
    lon_max: params.lonMax,
    parameters: Array.isArray(params.parameters)
      ? params.parameters.join(",")
      : params.parameters,
    community: params.community ?? "RE",
  });
  return apiRequest(`/api/environment/snapshot${query}`, { signal });
}
