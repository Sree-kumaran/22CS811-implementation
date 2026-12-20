import { useRef, useState } from "react";
import { MapPin, Radio, Search } from "lucide-react";
import {
  fetchLocationObservations,
  searchLocations,
} from "../../api/environment.js";
import DataTableShell from "../ui/DataTableShell.jsx";
import EmptyState from "../ui/EmptyState.jsx";
import ErrorPanel from "../ui/ErrorPanel.jsx";
import LoadingSkeleton from "../ui/LoadingSkeleton.jsx";
import SectionCard from "../ui/SectionCard.jsx";
import StatusBadge from "../ui/StatusBadge.jsx";

const LOCATION_COLUMNS = [
  { key: "station", label: "Station" },
  { key: "region", label: "Locality / Country" },
  { key: "parameters", label: "Sensors" },
  { key: "lastUpdated", label: "Last Updated (UTC)" },
  { key: "action", label: "Readings", align: "right" },
];

const OBSERVATION_COLUMNS = [
  { key: "parameter", label: "Pollutant" },
  { key: "value", label: "Value", align: "right" },
  { key: "unit", label: "Unit" },
  { key: "observedAt", label: "Observed At (UTC)" },
  { key: "coordinates", label: "Coordinates" },
  { key: "source", label: "Source" },
];

function formatTimestamp(isoString) {
  if (!isoString) {
    return "Not provided";
  }
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return isoString;
  }
  return parsed.toISOString().replace("T", " ").slice(0, 19) + "Z";
}

function formatCoords(coords) {
  if (
    !coords ||
    typeof coords.latitude !== "number" ||
    typeof coords.longitude !== "number"
  ) {
    return "Not supplied";
  }
  return `${coords.latitude.toFixed(4)}, ${coords.longitude.toFixed(4)}`;
}

export default function OpenAQExplorer({
  openaqConfigured,
  selectedStationData,
  onStationObservationsLoaded,
}) {
  const [isoCode, setIsoCode] = useState("IN");
  const [queryText, setQueryText] = useState("");
  const [searchState, setSearchState] = useState("idle"); // idle | loading | ready | error
  const [locations, setLocations] = useState([]);
  const [searchError, setSearchError] = useState("");

  const [selectedLocationId, setSelectedLocationId] = useState(null);
  const [obsState, setObsState] = useState("idle"); // idle | loading | ready | error
  const [obsError, setObsError] = useState("");

  const searchAbortRef = useRef(null);
  const obsAbortRef = useRef(null);

  async function runSearch(event) {
    if (event) {
      event.preventDefault();
    }
    if (searchAbortRef.current) {
      searchAbortRef.current.abort();
    }
    const controller = new AbortController();
    searchAbortRef.current = controller;

    setSearchState("loading");
    setSearchError("");

    try {
      const payload = await searchLocations(
        {
          iso: isoCode,
          query: queryText,
          limit: 15,
        },
        controller.signal
      );
      setLocations(payload.results || []);
      setSearchState("ready");
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      setLocations([]);
      setSearchError(err.message || "Unable to search OpenAQ locations.");
      setSearchState("error");
    }
  }

  async function loadObservations(locationId) {
    if (obsAbortRef.current) {
      obsAbortRef.current.abort();
    }
    const controller = new AbortController();
    obsAbortRef.current = controller;

    setSelectedLocationId(locationId);
    setObsState("loading");
    setObsError("");

    try {
      const payload = await fetchLocationObservations(locationId, controller.signal);
      onStationObservationsLoaded?.(payload);
      setObsState("ready");
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
      onStationObservationsLoaded?.(null);
      setObsError(err.message || "Unable to load station observations.");
      setObsState("error");
    }
  }

  const locationRows = locations.map((loc) => ({
    id: String(loc.location_id),
    station: (
      <div className="station-cell">
        <strong>{loc.name}</strong>
        <span className="cell-sub mono">ID {loc.location_id}</span>
      </div>
    ),
    region: [loc.locality, loc.country_name || loc.country_code]
      .filter(Boolean)
      .join(", ") || "Not supplied",
    parameters:
      loc.parameters?.length > 0 ? (
        <span className="cell-params">{loc.parameters.join(", ")}</span>
      ) : (
        <span className="cell-sub">None listed</span>
      ),
    lastUpdated: <span className="mono cell-sub">{formatTimestamp(loc.last_updated)}</span>,
    action: (
      <button
        type="button"
        className={`btn btn-secondary btn-sm ${
          selectedLocationId === loc.location_id ? "is-selected" : ""
        }`.trim()}
        onClick={() => loadObservations(loc.location_id)}
      >
        View readings
      </button>
    ),
  }));

  const observationRows = (selectedStationData?.observations || []).map((obs) => ({
    id: `${obs.location_id}-${obs.sensor_id}`,
    parameter: (
      <div className="station-cell">
        <strong>{obs.display_name}</strong>
        <span className="cell-sub mono">{obs.parameter}</span>
      </div>
    ),
    value: <strong className="mono">{obs.value}</strong>,
    unit: obs.unit || "N/A",
    observedAt: (
      <div className="station-cell">
        <span className="mono">{formatTimestamp(obs.observed_at_utc)}</span>
        {obs.observed_at_local && (
          <span className="cell-sub mono">Local: {obs.observed_at_local}</span>
        )}
      </div>
    ),
    coordinates: <span className="mono cell-sub">{formatCoords(obs.coordinates)}</span>,
    source: <StatusBadge tone="accent">OpenAQ v3 · Station</StatusBadge>,
  }));

  return (
    <SectionCard
      id="location-table"
      title="OpenAQ Monitoring Stations"
      subtitle="Ground-station air-quality measurements fetched via FastAPI (never direct from browser)"
      action={
        openaqConfigured === false ? (
          <StatusBadge tone="pending">API key missing</StatusBadge>
        ) : (
          <StatusBadge tone="accent">Station observations</StatusBadge>
        )
      }
      noBodyPadding
    >
      <form className="inline-filter-bar" onSubmit={runSearch}>
        <label className="filter-field filter-field-iso">
          <span className="filter-label">Country ISO</span>
          <input
            type="text"
            className="text-input"
            value={isoCode}
            maxLength={2}
            placeholder="IN"
            aria-label="Two-letter ISO country code"
            onChange={(event) => setIsoCode(event.target.value.toUpperCase())}
          />
        </label>

        <label className="filter-field filter-field-grow">
          <span className="filter-label">Filter by station or city name (optional)</span>
          <input
            type="text"
            className="text-input"
            value={queryText}
            placeholder="e.g. Chennai, Delhi, Bengaluru"
            aria-label="Filter stations by name or locality"
            onChange={(event) => setQueryText(event.target.value)}
          />
        </label>

        <button
          type="submit"
          className="btn btn-primary"
          disabled={searchState === "loading"}
        >
          <Search size={15} aria-hidden="true" />
          <span>{searchState === "loading" ? "Searching..." : "Search stations"}</span>
        </button>
      </form>

      {searchState === "loading" && (
        <div className="panel-pad">
          <LoadingSkeleton lines={3} label="Searching OpenAQ monitoring stations" />
        </div>
      )}

      {searchState === "error" && (
        <div className="panel-pad">
          <ErrorPanel
            title="OpenAQ location search failed"
            message={searchError}
            hint="Verify OPENAQ_API_KEY is configured in backend/.env and the FastAPI server is running."
            onRetry={runSearch}
          />
        </div>
      )}

      {searchState !== "loading" && searchState !== "error" && (
        <DataTableShell
          caption="OpenAQ monitoring stations"
          columns={LOCATION_COLUMNS}
          rows={locationRows}
          emptyState={
            <EmptyState
              compact
              icon={Radio}
              title={
                searchState === "ready"
                  ? "No matching OpenAQ stations found"
                  : "Search OpenAQ stations to inspect live readings"
              }
              message={
                searchState === "ready"
                  ? "Try clearing the name filter or selecting a different two-letter country ISO code."
                  : "Requests are proxied through GET /api/locations/search. No mock stations are displayed."
              }
            />
          }
        />
      )}

      {selectedLocationId !== null && (
        <div className="subpanel-divider">
          <div className="subpanel-header">
            <div className="subpanel-title-wrap">
              <MapPin size={16} className="summary-icon" aria-hidden="true" />
              <h3 className="subpanel-title">
                {selectedStationData?.location?.name
                  ? `Latest Station Readings — ${selectedStationData.location.name}`
                  : `Latest Station Readings — Location ${selectedLocationId}`}
              </h3>
            </div>
            {selectedStationData?.location && (
              <span className="cell-sub mono">
                ID {selectedStationData.location.location_id} &middot;{" "}
                {formatCoords(selectedStationData.location.coordinates)}
              </span>
            )}
          </div>

          {obsState === "loading" && (
            <div className="panel-pad">
              <LoadingSkeleton lines={3} label="Loading station observations" />
            </div>
          )}

          {obsState === "error" && (
            <div className="panel-pad">
              <ErrorPanel
                title="Unable to load station observations"
                message={obsError}
                onRetry={() => loadObservations(selectedLocationId)}
              />
            </div>
          )}

          {obsState === "ready" && (
            <DataTableShell
              caption="Latest OpenAQ station observations"
              columns={OBSERVATION_COLUMNS}
              rows={observationRows}
              emptyState={
                <EmptyState
                  compact
                  icon={Radio}
                  title="No latest measurements returned"
                  message="This OpenAQ location did not report recent sensor observations."
                />
              }
            />
          )}
        </div>
      )}
    </SectionCard>
  );
}
