import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Database, Layers, Play, RefreshCw } from "lucide-react";
import {
  fetchDatasetMetadata,
  fetchDatasetReadiness,
  listDatasets,
  prepareConvLstmDataset,
  prepareLstmDataset,
} from "../api/datasets.js";
import DataTableShell from "../components/ui/DataTableShell.jsx";
import EmptyState from "../components/ui/EmptyState.jsx";
import ErrorPanel from "../components/ui/ErrorPanel.jsx";
import LoadingSkeleton from "../components/ui/LoadingSkeleton.jsx";
import PageHeader from "../components/ui/PageHeader.jsx";
import SectionCard from "../components/ui/SectionCard.jsx";
import StatusBadge from "../components/ui/StatusBadge.jsx";

function formatUtc(iso) {
  if (!iso) {
    return "None";
  }
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) {
    return iso;
  }
  return dt.toISOString().replace("T", " ").slice(0, 19) + "Z";
}

const PARAM_COLUMNS = [
  { key: "parameter", label: "Parameter" },
  { key: "unit", label: "Unit" },
  { key: "classification", label: "Classification" },
  { key: "count", label: "Records", align: "right" },
  { key: "spatial", label: "Locations", align: "right" },
  { key: "days", label: "Days", align: "right" },
  { key: "interval", label: "Median Interval", align: "right" },
];

const DATASET_COLUMNS = [
  { key: "id", label: "Dataset ID" },
  { key: "kind", label: "Type" },
  { key: "target", label: "Target" },
  { key: "shape", label: "Input Shape" },
  { key: "sequences", label: "Valid Seq.", align: "right" },
  { key: "generated", label: "Generated (UTC)" },
  { key: "action", label: "Inspect", align: "right" },
];

export default function DatasetPreparationPage() {
  const [state, setState] = useState("loading"); // loading | ready | error
  const [readiness, setReadiness] = useState(null);
  const [datasets, setDatasets] = useState([]);
  const [error, setError] = useState("");
  const [refreshTick, setRefreshTick] = useState(0);

  // LSTM form state
  const [lstmStation, setLstmStation] = useState("");
  const [lstmTarget, setLstmTarget] = useState("pm25");
  const [lstmLookback, setLstmLookback] = useState("12");
  const [lstmHorizon, setLstmHorizon] = useState("1");
  const [lstmMissingPolicy, setLstmMissingPolicy] = useState("drop_incomplete");
  const [lstmResult, setLstmResult] = useState(null);
  const [lstmError, setLstmError] = useState("");
  const [lstmBusy, setLstmBusy] = useState(false);

  // ConvLSTM form state
  const [convTarget, setConvTarget] = useState("pm25");
  const [convResolution, setConvResolution] = useState("0.5");
  const [convFrames, setConvFrames] = useState("6");
  const [convHorizon, setConvHorizon] = useState("1");
  const [convResult, setConvResult] = useState(null);
  const [convError, setConvError] = useState("");
  const [convBusy, setConvBusy] = useState(false);

  const [selectedMeta, setSelectedMeta] = useState(null);

  const refresh = useCallback(() => {
    setRefreshTick((t) => t + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setState("loading");
    setError("");

    Promise.all([
      fetchDatasetReadiness(controller.signal),
      listDatasets(controller.signal),
    ])
      .then(([readinessPayload, listPayload]) => {
        setReadiness(readinessPayload);
        setDatasets(listPayload.datasets || []);
        if (!lstmStation && readinessPayload.distinct_stations?.length > 0) {
          setLstmStation(readinessPayload.distinct_stations[0]);
        }
        setState("ready");
      })
      .catch((err) => {
        if (err.name === "AbortError") {
          return;
        }
        setError(err.message || "Unable to fetch dataset readiness.");
        setState("error");
      });

    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshTick]);

  async function handlePrepareLstm(event) {
    event.preventDefault();
    setLstmBusy(true);
    setLstmError("");
    setLstmResult(null);

    try {
      const resp = await prepareLstmDataset({
        spatial_id: lstmStation.trim(),
        target_parameter: lstmTarget.trim(),
        lookback_steps: Number(lstmLookback),
        forecast_horizon_steps: Number(lstmHorizon),
        missing_policy: lstmMissingPolicy,
      });
      setLstmResult(resp);
      if (resp.dataset) {
        setSelectedMeta(resp.dataset);
        refresh();
      }
    } catch (err) {
      setLstmError(err.message || "LSTM dataset preparation failed.");
    } finally {
      setLstmBusy(false);
    }
  }

  async function handlePrepareConvLstm(event) {
    event.preventDefault();
    setConvBusy(true);
    setConvError("");
    setConvResult(null);

    try {
      const resp = await prepareConvLstmDataset({
        target_parameter: convTarget.trim(),
        grid_resolution_deg: Number(convResolution),
        lookback_frames: Number(convFrames),
        forecast_horizon_frames: Number(convHorizon),
      });
      setConvResult(resp);
      if (resp.dataset) {
        setSelectedMeta(resp.dataset);
        refresh();
      }
    } catch (err) {
      setConvError(err.message || "ConvLSTM dataset preparation failed.");
    } finally {
      setConvBusy(false);
    }
  }

  async function handleInspect(datasetId) {
    try {
      const meta = await fetchDatasetMetadata(datasetId);
      setSelectedMeta(meta);
    } catch (err) {
      setError(err.message || "Unable to load dataset metadata.");
    }
  }

  const allParams = [
    ...(readiness?.air_quality_parameters || []),
    ...(readiness?.meteorology_parameters || []),
  ];
  const paramRows = allParams.map((item) => ({
    id: `${item.data_classification}-${item.parameter}-${item.unit || "none"}`,
    parameter: <strong className="mono">{item.parameter}</strong>,
    unit: item.unit || "N/A",
    classification: (
      <StatusBadge tone={item.data_classification === "station_observation" ? "accent" : "neutral"}>
        {item.data_classification.replaceAll("_", " ")}
      </StatusBadge>
    ),
    count: <span className="mono">{item.record_count}</span>,
    spatial: <span className="mono">{item.distinct_spatial_ids}</span>,
    days: <span className="mono">{item.distinct_days}</span>,
    interval: item.median_interval_minutes ? `${item.median_interval_minutes} min` : "N/A",
  }));

  const datasetRows = datasets.map((item) => ({
    id: <span className="mono cell-sub">{item.dataset_id}</span>,
    kind: <StatusBadge tone="accent">{item.dataset_kind.toUpperCase()}</StatusBadge>,
    target: item.target_definition,
    shape: <span className="mono">[{item.input_shape.join(", ")}]</span>,
    sequences: <span className="mono">{item.valid_sequences}</span>,
    generated: <span className="mono cell-sub">{formatUtc(item.generated_at_utc)}</span>,
    action: (
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        onClick={() => handleInspect(item.dataset_id)}
      >
        Metadata
      </button>
    ),
  }));

  function renderPrepareOutcome(result, errorText) {
    if (errorText) {
      return <ErrorPanel title="Preparation failed" message={errorText} />;
    }
    if (!result) {
      return null;
    }
    if (result.status === "insufficient_data") {
      return (
        <div className="status-banner-warn" role="status">
          <AlertTriangle size={18} aria-hidden="true" />
          <div>
            <strong>Insufficient data:</strong> {result.message}
            {result.reasons?.length > 0 && (
              <ul className="compact-reason-list">
                {result.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
          </div>
        </div>
      );
    }
    const toneClass =
      result.status === "created_with_exclusions"
        ? "status-banner-warn"
        : "status-banner-ok";
    const Icon = result.status === "created_with_exclusions" ? AlertTriangle : CheckCircle2;
    return (
      <div className={toneClass} role="status">
        <Icon size={18} aria-hidden="true" />
        <span>
          <strong>{result.status.replaceAll("_", " ").toUpperCase()}:</strong>{" "}
          {result.message}
        </span>
      </div>
    );
  }

  return (
    <div className="page-stack">
      <PageHeader
        badge={<StatusBadge tone="accent">Increment 05 · Dataset Prep</StatusBadge>}
        title="Dataset Preparation"
        description="Read-only MongoDB data-readiness audit, leakage-free LSTM sequence generation, and mask-preserving ConvLSTM grid preparation. No model training is performed in this increment."
        actions={
          <button
            type="button"
            className="btn btn-secondary"
            onClick={refresh}
            disabled={state === "loading"}
          >
            <RefreshCw size={15} className={state === "loading" ? "spin" : ""} aria-hidden="true" />
            <span>Refresh audit</span>
          </button>
        }
      />

      {state === "loading" && (
        <SectionCard title="Auditing persisted data">
          <LoadingSkeleton lines={4} label="Running read-only MongoDB audit" />
        </SectionCard>
      )}

      {state === "error" && (
        <SectionCard title="Dataset readiness unavailable">
          <ErrorPanel title="Audit request failed" message={error} onRetry={refresh} />
        </SectionCard>
      )}

      {state === "ready" && readiness && (
        <>
          <SectionCard
            id="readiness-summary"
            title="Source Data Readiness Audit"
            subtitle={`Evaluated ${formatUtc(readiness.evaluated_at_utc)} · Read-only MongoDB inspection`}
            action={
              <StatusBadge tone={readiness.database_connected ? "ok" : "error"} showDot>
                {readiness.database_connected ? "MongoDB connected" : "MongoDB unavailable"}
              </StatusBadge>
            }
          >
            <div className="status-details">
              <div className="summary-strip">
                <div className="summary-item">
                  <span className="summary-label">Air Quality (Raw)</span>
                  <strong className="mono">{readiness.air_quality_raw_count}</strong>
                  <span className="summary-meta">
                    Active window: {readiness.active_window_air_quality_count}
                  </span>
                </div>
                <div className="summary-item">
                  <span className="summary-label">Meteorology (Raw)</span>
                  <strong className="mono">{readiness.meteorology_raw_count}</strong>
                  <span className="summary-meta">
                    Active window: {readiness.active_window_meteorology_count}
                  </span>
                </div>
                <div className="summary-item">
                  <span className="summary-label">Stations / Grids</span>
                  <strong className="mono">
                    {readiness.spatial_coverage.air_quality_stations} /{" "}
                    {readiness.spatial_coverage.meteorology_grid_points}
                  </strong>
                  <span className="summary-meta">Distinct days: {readiness.distinct_days}</span>
                </div>
                <div className="summary-item">
                  <span className="summary-label">Time Range (UTC)</span>
                  <span className="mono cell-sub">{formatUtc(readiness.earliest_utc)}</span>
                  <span className="summary-meta">to {formatUtc(readiness.latest_utc)}</span>
                </div>
              </div>

              <div className="dashboard-grid-main">
                <div className="readiness-box">
                  <div className="readiness-box-header">
                    <h3 className="subpanel-title">LSTM Readiness</h3>
                    <StatusBadge
                      tone={readiness.lstm_readiness.feasible ? "ok" : "pending"}
                      showDot
                    >
                      {readiness.lstm_readiness.status.replaceAll("_", " ")}
                    </StatusBadge>
                  </div>
                  {readiness.lstm_readiness.reasons.length > 0 ? (
                    <ul className="compact-reason-list">
                      {readiness.lstm_readiness.reasons.map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="cell-sub">Sufficient station history exists to prepare LSTM datasets.</p>
                  )}
                </div>

                <div className="readiness-box">
                  <div className="readiness-box-header">
                    <h3 className="subpanel-title">ConvLSTM Readiness</h3>
                    <StatusBadge
                      tone={readiness.convlstm_readiness.feasible ? "ok" : "pending"}
                      showDot
                    >
                      {readiness.convlstm_readiness.status.replaceAll("_", " ")}
                    </StatusBadge>
                  </div>
                  {readiness.convlstm_readiness.reasons.length > 0 ? (
                    <ul className="compact-reason-list">
                      {readiness.convlstm_readiness.reasons.map((r) => (
                        <li key={r}>{r}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="cell-sub">Sufficient multi-station grid coverage exists to prepare ConvLSTM datasets.</p>
                  )}
                </div>
              </div>

              <p className="info-row-note">{readiness.retention_policy_note}</p>
            </div>
          </SectionCard>

          <SectionCard
            id="available-features"
            title="Available Features & Units"
            subtitle="Parameters actually stored in MongoDB (no fabricated placeholders)"
            noBodyPadding
          >
            <DataTableShell
              caption="Stored air quality and meteorological parameters"
              columns={PARAM_COLUMNS}
              rows={paramRows}
              emptyState={
                <EmptyState
                  compact
                  icon={Database}
                  title="No observations persisted yet"
                  message="Ingest OpenAQ station observations and NASA POWER meteorological records first to populate available features."
                />
              }
            />
          </SectionCard>

          <div className="dashboard-grid-main">
            <SectionCard
              id="prepare-lstm"
              title="Prepare LSTM Dataset"
              subtitle="Single-station chronological sequences with train-only scaling"
            >
              <form className="prep-form" onSubmit={handlePrepareLstm}>
                <label className="filter-field">
                  <span className="filter-label">Station spatial_id</span>
                  <input
                    type="text"
                    className="text-input"
                    value={lstmStation}
                    placeholder="e.g. openaq_loc_13"
                    onChange={(e) => setLstmStation(e.target.value)}
                    required
                  />
                </label>
                <div className="prep-grid-2">
                  <label className="filter-field">
                    <span className="filter-label">Target Pollutant</span>
                    <input
                      type="text"
                      className="text-input"
                      value={lstmTarget}
                      onChange={(e) => setLstmTarget(e.target.value)}
                      required
                    />
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">Missing Policy</span>
                    <select
                      className="text-input"
                      value={lstmMissingPolicy}
                      onChange={(e) => setLstmMissingPolicy(e.target.value)}
                    >
                      <option value="drop_incomplete">Drop incomplete</option>
                      <option value="preserve">Preserve (train-imputed)</option>
                      <option value="bounded_linear">Bounded linear (features only)</option>
                    </select>
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">Lookback Steps</span>
                    <input
                      type="number"
                      min="2"
                      max="168"
                      className="text-input"
                      value={lstmLookback}
                      onChange={(e) => setLstmLookback(e.target.value)}
                      required
                    />
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">Horizon Steps</span>
                    <input
                      type="number"
                      min="1"
                      max="48"
                      className="text-input"
                      value={lstmHorizon}
                      onChange={(e) => setLstmHorizon(e.target.value)}
                      required
                    />
                  </label>
                </div>
                <button type="submit" className="btn btn-primary" disabled={lstmBusy}>
                  <Play size={14} aria-hidden="true" />
                  <span>{lstmBusy ? "Preparing..." : "Prepare LSTM dataset"}</span>
                </button>
                {renderPrepareOutcome(lstmResult, lstmError)}
              </form>
            </SectionCard>

            <SectionCard
              id="prepare-convlstm"
              title="Prepare ConvLSTM Grid Dataset"
              subtitle="Spatial-temporal tensors preserving NaN masks for missing cells"
            >
              <form className="prep-form" onSubmit={handlePrepareConvLstm}>
                <div className="prep-grid-2">
                  <label className="filter-field">
                    <span className="filter-label">Target Pollutant</span>
                    <input
                      type="text"
                      className="text-input"
                      value={convTarget}
                      onChange={(e) => setConvTarget(e.target.value)}
                      required
                    />
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">Grid Resolution (°)</span>
                    <input
                      type="number"
                      step="0.05"
                      min="0.05"
                      max="5"
                      className="text-input"
                      value={convResolution}
                      onChange={(e) => setConvResolution(e.target.value)}
                      required
                    />
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">Lookback Frames</span>
                    <input
                      type="number"
                      min="2"
                      max="72"
                      className="text-input"
                      value={convFrames}
                      onChange={(e) => setConvFrames(e.target.value)}
                      required
                    />
                  </label>
                  <label className="filter-field">
                    <span className="filter-label">Horizon Frames</span>
                    <input
                      type="number"
                      min="1"
                      max="24"
                      className="text-input"
                      value={convHorizon}
                      onChange={(e) => setConvHorizon(e.target.value)}
                      required
                    />
                  </label>
                </div>
                <button type="submit" className="btn btn-primary" disabled={convBusy}>
                  <Play size={14} aria-hidden="true" />
                  <span>{convBusy ? "Preparing..." : "Prepare ConvLSTM dataset"}</span>
                </button>
                {renderPrepareOutcome(convResult, convError)}
              </form>
            </SectionCard>
          </div>

          <SectionCard
            id="dataset-versions"
            title="Generated Dataset Versions"
            subtitle="Versioned reproducible manifests stored locally (raw MongoDB records untouched)"
            noBodyPadding
          >
            <DataTableShell
              caption="Previously generated dataset versions"
              columns={DATASET_COLUMNS}
              rows={datasetRows}
              emptyState={
                <EmptyState
                  compact
                  icon={Layers}
                  title="No derived datasets generated yet"
                  message="Once sufficient historical data is persisted, prepared LSTM and ConvLSTM dataset versions will appear here."
                />
              }
            />
          </SectionCard>

          {selectedMeta && (
            <SectionCard
              id="dataset-metadata"
              title={`Metadata Manifest — ${selectedMeta.dataset_id}`}
              subtitle={`${selectedMeta.dataset_kind.toUpperCase()} · ${selectedMeta.missing_policy} · Hash ${selectedMeta.config_hash}`}
            >
              <pre className="json-pre">{JSON.stringify(selectedMeta, null, 2)}</pre>
            </SectionCard>
          )}
        </>
      )}
    </div>
  );
}
