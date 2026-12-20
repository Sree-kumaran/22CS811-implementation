import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import {
  fetchAggregates,
  fetchDataHealth,
  fetchIngestionStatus,
  fetchRecentData,
  fetchWindowStatus,
  triggerIngest,
} from "../src/api/dataPipeline.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe("data pipeline API client helpers", () => {
  it("calls data health, window status, recent, and aggregates endpoints", async () => {
    const urls = [];
    globalThis.fetch = async (url) => {
      urls.push(url);
      return { ok: true, status: 200, json: async () => ({}) };
    };

    await fetchDataHealth();
    await fetchWindowStatus();
    await fetchIngestionStatus(5);
    await fetchRecentData({ data_classification: "station_observation", limit: 10 });
    await fetchAggregates({ parameter: "pm25" });

    assert.equal(urls[0], "http://127.0.0.1:8000/api/data/health");
    assert.equal(urls[1], "http://127.0.0.1:8000/api/data/window/status");
    assert.equal(urls[2], "http://127.0.0.1:8000/api/data/ingestion/status?limit=5");
    assert.ok(urls[3].includes("/api/data/recent?"));
    assert.ok(urls[3].includes("data_classification=station_observation"));
    assert.ok(urls[4].includes("/api/data/aggregates?parameter=pm25"));
  });

  it("sends POST JSON body to /api/data/ingest", async () => {
    let captured = null;
    globalThis.fetch = async (url, options) => {
      captured = { url, options };
      return { ok: true, status: 200, json: async () => ({ status: "ok" }) };
    };

    await triggerIngest({ source: "openaq", location_id: 2178 });
    assert.equal(captured.url, "http://127.0.0.1:8000/api/data/ingest");
    assert.equal(captured.options.method, "POST");
    assert.deepEqual(JSON.parse(captured.options.body), {
      source: "openaq",
      location_id: 2178,
    });
  });
});
