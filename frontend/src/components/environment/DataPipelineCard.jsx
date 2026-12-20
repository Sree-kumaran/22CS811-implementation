import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Database, Play, RefreshCw } from "lucide-react";
import {
  fetchDataHealth,
  fetchIngestionStatus,
  fetchWindowStatus,
  triggerIngest,
} from "../../api/dataPipeline.js";
import { fetchProvidersStatus } from "../../api/environment.js";
import ErrorPanel from "../ui/ErrorPanel.jsx";
import LoadingSkeleton from "../ui/LoadingSkeleton.jsx";
import SectionCard from "../ui/SectionCard.jsx";
import StatusBadge from "../ui/StatusBadge.jsx";

function formatUtc(iso) {
  if (!iso) {
    return "None recorded";
  }
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return iso;
  }
  return dt.toISOString().replace("T", " ").slice(0, 19) + "Z";
}

function getDefaultDates() {
  const end = new Date();
  end.setUTCDate(end.getUTCDate() - 3);
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - 2);
  return {
    startDate: start.toISOString().slice(0, 10),
    endDate: end.toISOString().slice(0, 10),
  };
}

function parseLocationIds(rawInput) {
  return rawInput
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean)
    .map((part) => Number(part));
}

export default function DataPipelineCard() {
  const defaultDates = getDefaultDates();
  const [state, setState] = useState("loading"); // loading | ready | error
  const [dataHealth, setDataHealth] = useState(null);
  const [windowStatus, setWindowStatus] = useState(null);
  const [ingestionStatus, setIngestionStatus] = useState(null);
  const [providersStatus, setProvidersStatus] = useState(null);
  const [error, setError] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);

  const [source, setSource] = useState("nasa_power");
  const [locationIdsInput, setLocationIdsInput] = useState("");
  const [startDate, setStartDate] = useState(defaultDates.startDate);
  const [endDate, setEndDate] = useState(defaultDates.endDate);
  const [latMin, setLatMin] = useState("11");
  const [latMax, setLatMax] = useState("14");
  const [lonMin, setLonMin] = useState("78");
  const [lonMax, setLonMax] = useState("81");
  const [ingestState, setIngestState] = useState("idle"); // idle | running | done | error
  const [ingestResult, setIngestResult] = useState(null);
  const [ingestError, setIngestError] = useState("");

  const refresh = useCallback(() => {
    setRefreshTick((tick) => tick + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState("loading");
    setError("");

    Promise.all([
      fetchDataHealth(controller.signal),
      fetchWindowStatus(controller.signal),
      fetchIngestionStatus(5, controller.signal),
      fetchProvidersStatus(controller.signal),
    ])
      .then(([healthPayload, windowPayload, ingestPayload, providersPayload]) => {
        setDataHealth(healthPayload);
        setWindowStatus(windowPayload);
        setIngestionStatus(ingestPayload);
        setProvidersStatus(providersPayload);
        setState("ready");
      })
      .catch((err) => {
        if (err.name === "AbortError") {
          return;
        }
        setError(err.message || "Unable to fetch data-pipeline status.");
        setState("error");
      });

    return () => controller.abort();
  }, [refreshTick]);

  async function handleIngestSubmit(event) {
    event.preventDefault();
    setIngestState("running");
    setIngestError("");
    setIngestResult(null);

    const payload = {
      source,
      compute_aggregates: true,
    };

    if (source === "openaq" || source === "both") {
      const parsedIds = parseLocationIds(locationIdsInput);
      if (
        parsedIds.length === 0 ||
        parsedIds.some((id) => !Number.isInteger(id) || id <= 0)
      ) {
        setIngestError(
          "Enter one or more positive OpenAQ location IDs (comma-separated)."
        );
        setIngestState("error");
        return;
      }
      if (parsedIds.length === 1) {
        payload.location_id = parsedIds[0];
      } else {
        payload.location_ids = parsedIds;
      }
    }

    if (source === "nasa_power" || source === "both") {
      payload.start_date = startDate;
      payload.end_date = endDate;
      payload.lat_min = Number(latMin);
      payload.lat_max = Number(latMax);
      payload.lon_min = Number(lonMin);
      payload.lon_max = Number(lonMax);
      payload.parameters = ["T2M", "RH2M"];
    }

    try {
      const result = await triggerIngest(payload);
      setIngestResult(result);
      setIngestState("done");
      refresh();
    } catch (err) {
      setIngestError(err.message || "Manual ingestion request failed.");
      setIngestState("error");
    }
  }

  const dbConnected = Boolean(dataHealth?.database?.connected);
  const lastRun =
    ingestionStatus?.last_ingestion_run ||
    windowStatus?.last_ingestion_run ||
    dataHealth?.last_ingestion_run;

  const sourceErrorList = ingestResult
    ? [ingestResult.openaq, ingestResult.nasa_power]
        .filter((entry) => entry && entry.error_message)
        .map((entry) => `${entry.source}: ${entry.error_message}`)
    : [];

  return (
    <SectionCard
      id="data-pipeline"
      title="Data Pipeline & MongoDB Window"
      subtitle="Live MongoDB connectivity, provider availability, sliding-window retention, and manual bounded ingestion"
      action={
        <div className="inline-actions">
          {state === "ready" && (
            <StatusBadge tone={dbConnected ? "ok" : "error"} showDot>
              {dbConnected ? "MongoDB connected" : "MongoDB unavailable"}
            </StatusBadge>
          )}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={refresh}
            disabled={state === "loading"}
          >
            <RefreshCw
              size={14}
              className={state === "loading" ? "spin" : ""}
              aria-hidden="true"
            />
            <span>Refresh</span>
          </button>
        </div>
      }
    >
      {state === "loading" && (
        <LoadingSkeleton lines={4} label="Checking MongoDB and window status" />
      )}

      {state === "error" && (
        <ErrorPanel
          title="Unable to load data-pipeline status"
          message={error}
          onRetry={refresh}
        />
      )}

      {state === "ready" && dataHealth && windowStatus && (
        <div className="status-details">
          <div className="info-row">
            <span className="info-row-icon" aria-hidden="true">
              <Database size={18} />
            </span>
            <div>
              <p className="info-row-text">{dataHealth.database.detail}</p>
              <p className="info-row-note">
                Database: <span className="mono">{dataHealth.database.database_name}</span>
                {dataHealth.database.latency_ms !== null && (
                  <> &middot; Ping: {dataHealth.database.latency_ms} ms</>
                )}
                {" "}&middot; Indexes: {dataHealth.database.indexes_ready ? "ready" : "pending"}
              </p>
            </div>
          </div>

          {providersStatus?.providers && (
            <div className="summary-strip">
              {Object.values(providersStatus.providers)
                .filter((p) => p.name === "openaq" || p.name === "nasa_power")
                .map((provider) => (
                  <div key={provider.name} className="summary-item">
                    <span className="summary-label">{provider.display_name}</span>
                    <StatusBadge
                      tone={provider.state === "configured" ? "accent" : "pending"}
                    >
                      {provider.state.replaceAll("_", " ")}
                    </StatusBadge>
                    <span className="summary-meta">{provider.data_kind}</span>
                  </div>
                ))}
            </div>
          )}

          <dl className="detail-grid">
            <div className="detail-cell">
              <dt>Raw Retention Window</dt>
              <dd className="mono">{windowStatus.policy.raw_data_retention_hours} hours</dd>
            </div>
            <div className="detail-cell">
              <dt>Station Freshness</dt>
              <dd className="mono">{windowStatus.policy.data_freshness_hours} hours</dd>
            </div>
            <div className="detail-cell">
              <dt>Meteorology Freshness</dt>
              <dd className="mono">{windowStatus.policy.meteorology_freshness_hours} hours</dd>
            </div>
            <div className="detail-cell">
              <dt>Aggregate Retention</dt>
              <dd className="mono">{windowStatus.policy.aggregate_retention_days} days</dd>
            </div>
            <div className="detail-cell">
              <dt>Aggregation Interval</dt>
              <dd className="mono">{windowStatus.policy.aggregation_interval_minutes} min</dd>
            </div>
            <div className="detail-cell">
              <dt>Window Start (UTC)</dt>
              <dd className="mono">{formatUtc(windowStatus.window_start_utc)}</dd>
            </div>
          </dl>

          {dbConnected && windowStatus.air_quality_counts && windowStatus.meteorology_counts && (
            <div className="summary-strip">
              <div className="summary-item">
                <span className="summary-label">Air Quality (Raw)</span>
                <strong className="mono">{windowStatus.air_quality_counts.in_window} in window</strong>
                <span className="summary-meta">
                  Fresh: {windowStatus.air_quality_counts.fresh} &middot; Stale:{" "}
                  {windowStatus.air_quality_counts.stale_in_window} &middot; Pending TTL:{" "}
                  {windowStatus.air_quality_counts.expired_pending_ttl}
                </span>
              </div>
              <div className="summary-item">
                <span className="summary-label">Meteorology (Raw)</span>
                <strong className="mono">{windowStatus.meteorology_counts.in_window} in window</strong>
                <span className="summary-meta">
                  Fresh: {windowStatus.meteorology_counts.fresh} &middot; Stale:{" "}
                  {windowStatus.meteorology_counts.stale_in_window} &middot; Pending TTL:{" "}
                  {windowStatus.meteorology_counts.expired_pending_ttl}
                </span>
              </div>
              <div className="summary-item">
                <span className="summary-label">Stored Aggregates</span>
                <strong className="mono">{windowStatus.aggregates_total ?? 0}</strong>
                <span className="summary-meta">
                  Separate {windowStatus.policy.aggregate_retention_days}-day retention
                </span>
              </div>
              <div className="summary-item">
                <span className="summary-label">Last Ingestion Run</span>
                <span className="mono cell-sub">{formatUtc(lastRun?.completed_at_utc)}</span>
                <span className="summary-meta">
                  {lastRun
                    ? `${lastRun.status.toUpperCase()} · Ins: ${lastRun.totals.inserted} · Dup: ${lastRun.totals.duplicate} · Rej: ${lastRun.totals.rejected}`
                    : "No ingestion run recorded yet"}
                </span>
              </div>
            </div>
          )}

          {lastRun?.error_details && Object.keys(lastRun.error_details).length > 0 && (
            <div className="status-banner-warn" role="status">
              <AlertTriangle size={16} aria-hidden="true" />
              <span>
                <strong>Last run diagnostics:</strong>{" "}
                {Object.entries(lastRun.error_details)
                  .map(([src, msg]) => `${src} (${msg})`)
                  .join(" · ")}
              </span>
            </div>
          )}

          <p className="info-row-note">{windowStatus.ttl_note}</p>

          <form className="pipeline-ingest-form" onSubmit={handleIngestSubmit}>
            <h3 className="subpanel-title">Manual Bounded Ingestion (POST /api/data/ingest)</h3>
            <div className="pipeline-ingest-row">
              <label className="filter-field">
                <span className="filter-label">Source</span>
                <select
                  className="text-input"
                  value={source}
                  onChange={(event) => setSource(event.target.value)}
                >
                  <option value="nasa_power">NASA POWER (regional daily)</option>
                  <option value="openaq">OpenAQ (station latest)</option>
                  <option value="both">Both (independent)</option>
                </select>
              </label>

              {(source === "openaq" || source === "both") && (
                <label className="filter-field filter-field-grow">
                  <span className="filter-label">OpenAQ Location ID(s)</span>
                  <input
                    type="text"
                    className="text-input"
                    value={locationIdsInput}
                    placeholder="e.g. 2178 or 2178, 2179"
                    onChange={(event) => setLocationIdsInput(event.target.value)}
                    required
                  />
                </label>
              )}

              {(source === "nasa_power" || source === "both") && (
                <>
                  <label className="filter-field">
                    <span className="filter-label">Start Date</span>
                    <input
                      type="date"
                      className="text-input"
                      value={startDate}
                      onChange={(event) => setStartDate(event.target.value)}
                      required
                    />
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">End Date</span>
                    <input
                      type="date"
                      className="text-input"
                      value={endDate}
                      onChange={(event) => setEndDate(event.target.value)}
                      required
                    />
                  </label>
                </>
              )}

              <button
                type="submit"
                className="btn btn-primary"
                disabled={ingestState === "running"}
              >
                <Play size={14} aria-hidden="true" />
                <span>{ingestState === "running" ? "Ingesting..." : "Run ingestion"}</span>
              </button>
            </div>

            {(source === "nasa_power" || source === "both") && (
              <div className="pipeline-bounds-row">
                <label className="filter-field">
                  <span className="filter-label">Lat Min</span>
                  <input
                    type="number"
                    step="0.1"
                    className="text-input"
                    value={latMin}
                    onChange={(event) => setLatMin(event.target.value)}
                    required
                  />
                </label>
                <label className="filter-field">
                  <span className="filter-label">Lat Max</span>
                  <input
                    type="number"
                    step="0.1"
                    className="text-input"
                    value={latMax}
                    onChange={(event) => setLatMax(event.target.value)}
                    required
                  />
                </label>
                <label className="filter-field">
                  <span className="filter-label">Lon Min</span>
                  <input
                    type="number"
                    step="0.1"
                    className="text-input"
                    value={lonMin}
                    onChange={(event) => setLonMin(event.target.value)}
                    required
                  />
                </label>
                <label className="filter-field">
                  <span className="filter-label">Lon Max</span>
                  <input
                    type="number"
                    step="0.1"
                    className="text-input"
                    value={lonMax}
                    onChange={(event) => setLonMax(event.target.value)}
                    required
                  />
                </label>
              </div>
            )}

            {ingestState === "error" && (
              <ErrorPanel title="Ingestion failed" message={ingestError} />
            )}

            {ingestState === "done" && ingestResult && ingestResult.status === "failed" && (
              <ErrorPanel
                title={`Ingestion run ${ingestResult.run_id.slice(0, 8)} failed`}
                message={
                  sourceErrorList.join(" · ") ||
                  "No providers succeeded during this ingestion run."
                }
                hint={`Received: ${ingestResult.totals.received}, accepted: ${ingestResult.totals.accepted}, rejected: ${ingestResult.totals.rejected}.`}
              />
            )}

            {ingestState === "done" && ingestResult && ingestResult.status === "partial" && (
              <div className="status-banner-warn" role="status">
                <AlertTriangle size={18} aria-hidden="true" />
                <span>
                  Run <span className="mono">{ingestResult.run_id.slice(0, 8)}</span>{" "}
                  completed (<strong>PARTIAL</strong>): received{" "}
                  {ingestResult.totals.received}, accepted {ingestResult.totals.accepted},
                  inserted {ingestResult.totals.inserted}, duplicates{" "}
                  {ingestResult.totals.duplicate}, conflicts{" "}
                  {ingestResult.totals.conflict}, rejected {ingestResult.totals.rejected},
                  aggregates {ingestResult.totals.aggregates_upserted}.
                  {sourceErrorList.length > 0 && ` Issues: ${sourceErrorList.join(" · ")}`}
                </span>
              </div>
            )}

            {ingestState === "done" && ingestResult && ingestResult.status === "ok" && (
              <div className="status-banner-ok">
                <CheckCircle2 size={18} aria-hidden="true" />
                <span>
                  Run <span className="mono">{ingestResult.run_id.slice(0, 8)}</span>{" "}
                  completed (<strong>OK</strong>): received{" "}
                  {ingestResult.totals.received}, accepted {ingestResult.totals.accepted},
                  inserted {ingestResult.totals.inserted}, duplicates{" "}
                  {ingestResult.totals.duplicate}, conflicts{" "}
                  {ingestResult.totals.conflict}, rejected {ingestResult.totals.rejected},
                  aggregates {ingestResult.totals.aggregates_upserted}.
                </span>
              </div>
            )}
          </form>
        </div>
      )}
    </SectionCard>
  );
}
