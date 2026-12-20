import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import {
  fetchDatasetMetadata,
  fetchDatasetReadiness,
  listDatasets,
  prepareConvLstmDataset,
  prepareLstmDataset,
} from "../src/api/datasets.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe("datasets API client helpers", () => {
  it("requests readiness, listing, and metadata endpoints cleanly", async () => {
    const urls = [];
    globalThis.fetch = async (url) => {
      urls.push(url);
      return { ok: true, status: 200, json: async () => ({}) };
    };

    await fetchDatasetReadiness();
    await listDatasets();
    await fetchDatasetMetadata("lstm_loc13_pm25_v1_abc");

    assert.equal(urls[0], "http://127.0.0.1:8000/api/datasets/readiness");
    assert.equal(urls[1], "http://127.0.0.1:8000/api/datasets");
    assert.equal(
      urls[2],
      "http://127.0.0.1:8000/api/datasets/lstm_loc13_pm25_v1_abc"
    );
  });

  it("posts LSTM and ConvLSTM preparation configs to FastAPI", async () => {
    const calls = [];
    globalThis.fetch = async (url, options) => {
      calls.push({ url, method: options.method, body: JSON.parse(options.body) });
      return { ok: true, status: 200, json: async () => ({ status: "insufficient_data" }) };
    };

    await prepareLstmDataset({ spatial_id: "openaq_loc_13", target_parameter: "pm25" });
    await prepareConvLstmDataset({ target_parameter: "pm25", grid_resolution_deg: 0.5 });

    assert.equal(calls[0].url, "http://127.0.0.1:8000/api/datasets/prepare/lstm");
    assert.equal(calls[0].method, "POST");
    assert.equal(calls[1].url, "http://127.0.0.1:8000/api/datasets/prepare/convlstm");
    assert.equal(calls[1].method, "POST");
  });
});
