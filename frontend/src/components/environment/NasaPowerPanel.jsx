import { useRef, useState } from "react";
import { CloudSun, Download } from "lucide-react";
import { fetchWeather } from "../../api/environment.js";
import DataTableShell from "../ui/DataTableShell.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import ErrorPanel from "../ui/ErrorPanel.jsx";
import LoadingSkeleton from "../ui/LoadingSkeleton.jsx";
import SectionCard from "../ui/SectionCard.jsx";
import StatusBadge from "../ui/StatusBadge.jsx";

const AVAILABLE_PARAMS = [
  { code: "T2M", label: "Temp (T2M)" },
  { code: "RH2M", label: "Humidity (RH2M)" },
  { code: "WS2M", label: "Wind (WS2M)" },
  { code: "PRECTOTCORR", label: "Precip (PRECTOTCORR)" },
];

const WEATHER_COLUMNS = [
  { key: "date", label: "Date" },
  { key: "parameter", label: "Parameter" },
  { key: "mean", label: "Regional Mean", align: "right" },
  { key: "range", label: "Min – Max", align: "right" },
  { key: "unit", label: "Unit" },
  { key: "coverage", label: "Grid Points (Valid / Missing)", align: "right" },
];

function getDefaultDateRange() {
  const end = new Date();
  end.setUTCDate(end.getUTCDate() - 3);
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - 6);
  return {
    startDate: start.toISOString().slice(0, 10),
    endDate: end.toISOString().slice(0, 10),
  };
}

export default function NasaPowerPanel({ selectedStationLocation }) {
  const defaults = getDefaultDateRange();
  const [startDate, setStartDate] = useState(defaults.startDate);
  const [endDate, setEndDate] = useState(defaults.endDate);
  const [latMin, setLatMin] = useState("11");
  const [latMax, setLatMax] = useState("14");
  const [lonMin, setLonMin] = useState("78");
  const [lonMax, setLonMax] = useState("81");
  const [selectedParams, setSelectedParams] = useState(["T2M", "RH2M", "WS2M"]);

  const [state, setState] = useState("idle"); // idle | loading | ready | error
  const [weatherData, setWeatherData] = useState(null);
  const [error, setError] = useState("");
  const abortRef = useRef(null);

  function toggleParam(code) {
    setSelectedParams((prev) => {
      if (prev.includes(code)) {
        return prev.length > 1 ? prev.filter((item) => item !== code) : prev;
      }
      return [...prev, code];
    });
  }

  function applyStationBounds() {
    const coords = selectedStationLocation?.coordinates;
    if (
      !coords ||
      typeof coords.latitude !== "number" ||
      typeof coords.longitude !== "number"
    ) {
      return;
    }
    const minLat = Math.max(-90, coords.latitude - 1);
    const maxLat = Math.min(90, minLat + 2);
    const minLon = Math.max(-180, coords.longitude - 1);
    const maxLon = Math.min(180, minLon + 2);
    setLatMin(minLat.toFixed(2));
    setLatMax(maxLat.toFixed(2));
    setLonMin(minLon.toFixed(2));
    setLonMax(maxLon.toFixed(2));
  }

  async function runWeatherFetch(event) {
    if (event) {
      event.preventDefault();
    }
    if (abortRef.current) {
      abortRef.current.abort();
    }
    const controller = new AbortController();
    abortRef.current = controller;

    setState("loading");
    setError("");

    try {
      const payload = await fetchWeather(
        {
          startDate,
          endDate,
          latMin,
          latMax,
          lonMin,
          lonMax,
          parameters: selectedParams,
        },
        controller.signal
      );
      setWeatherData(payload);
      setState("ready");
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      setWeatherData(null);
      setError(err.message || "Unable to fetch NASA POWER meteorological data.");
      setState("error");
    }
  }

  const hasStationCoords =
    typeof selectedStationLocation?.coordinates?.latitude === "number" &&
    typeof selectedStationLocation?.coordinates?.longitude === "number";

  const weatherRows = (weatherData?.daily_summary || []).map((item) => ({
    id: `${item.date}-${item.parameter}`,
    date: <span className="mono">{item.date}</span>,
    parameter: (
      <div className="station-cell">
        <strong>{item.parameter}</strong>
        <span className="cell-sub">{item.parameter_label}</span>
      </div>
    ),
    mean:
      item.mean === null || item.mean === undefined ? (
        <StatusBadge tone="neutral">Missing</StatusBadge>
      ) : (
        <strong className="mono">{item.mean}</strong>
      ),
    range:
      item.min_value === null || item.max_value === null ? (
        <span className="cell-sub">N/A</span>
      ) : (
        <span className="mono cell-sub">
          {item.min_value} – {item.max_value}
        </span>
      ),
    unit: item.unit || "N/A",
    coverage: (
      <span className="mono cell-sub">
        {item.valid_points} / {item.missing_points}
      </span>
    ),
  }));

  return (
    <SectionCard
      id="nasa-power-weather"
      title="Regional Meteorology (NASA POWER)"
      subtitle="Gridded/regional daily meteorological data — not live ground-station measurements"
      action={<StatusBadge tone="neutral">Daily · Gridded</StatusBadge>}
      noBodyPadding
    >
      <form className="weather-controls" onSubmit={runWeatherFetch}>
        <div className="weather-inputs-grid">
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
          <label className="filter-field">
            <span className="filter-label">Lat Min (°)</span>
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
            <span className="filter-label">Lat Max (°)</span>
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
            <span className="filter-label">Lon Min (°)</span>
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
            <span className="filter-label">Lon Max (°)</span>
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

        <div className="weather-params-row">
          <div className="param-chips" role="group" aria-label="NASA POWER parameters">
            {AVAILABLE_PARAMS.map((param) => {
              const active = selectedParams.includes(param.code);
              return (
                <button
                  key={param.code}
                  type="button"
                  className={`chip-toggle ${active ? "is-active" : ""}`.trim()}
                  aria-pressed={active}
                  onClick={() => toggleParam(param.code)}
                >
                  {param.label}
                </button>
              );
            })}
          </div>

          <div className="inline-actions">
            {hasStationCoords && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={applyStationBounds}
              >
                Center on station (2°×2°)
              </button>
            )}
            <button
              type="submit"
              className="btn btn-primary"
              disabled={state === "loading"}
            >
              <Download size={15} aria-hidden="true" />
              <span>{state === "loading" ? "Fetching..." : "Fetch weather"}</span>
            </button>
          </div>
        </div>
      </form>

      {state === "loading" && (
        <div className="panel-pad">
          <LoadingSkeleton
            lines={3}
            label="Fetching gridded regional daily data from NASA POWER"
          />
        </div>
      )}

      {state === "error" && (
        <div className="panel-pad">
          <ErrorPanel
            title="NASA POWER request failed"
            message={error}
            hint="Ensure latitude and longitude spans are at least 2° each (and at most 10°) and start_date ≤ end_date."
            onRetry={runWeatherFetch}
          />
        </div>
      )}

      {state === "ready" && weatherData && (
        <div className="weather-disclaimer-bar">
          <span>
            <strong>Source:</strong> {weatherData.source} ({weatherData.community}) &middot;{" "}
            {weatherData.grid_points_count} grid points &middot; Bounds:{" "}
            <span className="mono">
              [{weatherData.region_bounds.lat_min}, {weatherData.region_bounds.lat_max}]°N, [
              {weatherData.region_bounds.lon_min}, {weatherData.region_bounds.lon_max}]°E
            </span>
          </span>
          <span className="cell-sub">
            {weatherData.disclaimer} Sentinel {weatherData.fill_value_sentinel} values are
            excluded as missing.
          </span>
        </div>
      )}

      {state !== "loading" && state !== "error" && (
        <DataTableShell
          caption="NASA POWER daily regional meteorological summary"
          columns={WEATHER_COLUMNS}
          rows={weatherRows}
          emptyState={
            <EmptyState
              compact
              icon={CloudSun}
              title={
                state === "ready"
                  ? "No weather rows returned for this selection"
                  : "Request regional daily weather from NASA POWER"
              }
              message="Bounding boxes must span at least 2° in both latitude and longitude. No API key is required."
            />
          }
        />
      )}
    </SectionCard>
  );
}
