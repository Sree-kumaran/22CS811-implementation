import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import { apiRequest } from "../src/api/client.js";

const originalFetch = globalThis.fetch;

afterEach(() => {
  globalThis.fetch = originalFetch;
});

describe("apiRequest error handling", () => {
  it("throws a descriptive error on non-OK HTTP responses", async () => {
    globalThis.fetch = async () => ({
      ok: false,
      status: 503,
      json: async () => ({}),
    });

    await assert.rejects(
      () => apiRequest("/api/health"),
      /API request failed with HTTP 503 for \/api\/health/
    );
  });

  it("extracts structured backend provider error messages", async () => {
    globalThis.fetch = async () => ({
      ok: false,
      status: 503,
      json: async () => ({
        error: "ProviderConfigError",
        provider: "openaq",
        message: "OPENAQ_API_KEY is not configured.",
      }),
    });

    await assert.rejects(
      () => apiRequest("/api/locations/search?iso=IN"),
      /OPENAQ_API_KEY is not configured\./
    );
  });

  it("propagates network errors when the backend is unreachable", async () => {
    globalThis.fetch = async () => {
      throw new TypeError("Failed to fetch");
    };

    await assert.rejects(() => apiRequest("/api/health"), {
      name: "TypeError",
      message: "Failed to fetch",
    });
  });

  it("parses JSON payload on successful response", async () => {
    globalThis.fetch = async (url) => {
      assert.equal(url, "http://127.0.0.1:8000/api/health");
      return {
        ok: true,
        status: 200,
        json: async () => ({ status: "ok", version: "0.1.0" }),
      };
    };

    const data = await apiRequest("/api/health");
    assert.deepEqual(data, { status: "ok", version: "0.1.0" });
  });
});
