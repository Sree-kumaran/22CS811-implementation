import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import {
  fetchLocationObservations,
  fetchProvidersStatus,
  fetchWeather,
  searchLocations,
} from "../src/api/environment.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe("environment API client helpers", () => {
  it("builds search query strings omitting empty params", async () => {
    let calledUrl = "";
    globalThis.fetch = async (url) => {
      calledUrl = url;
      return { ok: true, status: 200, json: async () => ({ results: [] }) };
    };

    await searchLocations({ iso: "IN", query: "", limit: 10 });
    assert.equal(
      calledUrl,
      "http://127.0.0.1:8000/api/locations/search?iso=IN&limit=10"
    );
  });

  it("requests observations, weather, and provider status via FastAPI proxy paths", async () => {
    const seen = [];
    globalThis.fetch = async (url) => {
      seen.push(url);
      return { ok: true, status: 200, json: async () => ({}) };
    };

    await fetchLocationObservations(2178);
    await fetchWeather({
      startDate: "2025-01-01",
      endDate: "2025-01-07",
      latMin: 11,
      latMax: 14,
      lonMin: 78,
      lonMax: 81,
      parameters: ["T2M", "RH2M"],
    });
    await fetchProvidersStatus();

    assert.equal(
      seen[0],
      "http://127.0.0.1:8000/api/locations/2178/observations"
    );
    assert.ok(seen[1].includes("/api/environment/weather?"));
    assert.ok(seen[1].includes("parameters=T2M%2CRH2M"));
    assert.equal(seen[2], "http://127.0.0.1:8000/api/providers/status");
  });
});
