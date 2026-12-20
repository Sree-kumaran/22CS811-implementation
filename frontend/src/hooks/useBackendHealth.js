import { useCallback, useEffect, useState } from "react";
import { getApiBaseUrl } from "../api/client.js";
import { fetchHealth } from "../api/health.js";

/**
 * Queries the real FastAPI GET /api/health endpoint without fabricating values.
 * States: "loading" | "ready" | "error"
 */
export function useBackendHealth() {
  const apiBaseUrl = getApiBaseUrl();
  const [state, setState] = useState("loading");
  const [health, setHealth] = useState(null);
  const [error, setError] = useState("");
  const [lastCheckedAt, setLastCheckedAt] = useState(null);
  const [checkCount, setCheckCount] = useState(0);

  const recheck = useCallback(() => {
    setCheckCount((count) => count + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState("loading");
    setError("");

    fetchHealth(controller.signal)
      .then((payload) => {
        setHealth(payload);
        setLastCheckedAt(new Date().toISOString());
        setState("ready");
      })
      .catch((err) => {
        if (err.name === "AbortError") {
          return;
        }
        setHealth(null);
        setError(err.message || "Unable to reach the backend health endpoint.");
        setLastCheckedAt(new Date().toISOString());
        setState("error");
      });

    return () => controller.abort();
  }, [checkCount]);

  return {
    apiBaseUrl,
    state,
    health,
    error,
    lastCheckedAt,
    recheck,
  };
}
