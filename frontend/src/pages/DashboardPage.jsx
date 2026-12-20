import { useState } from "react";
import {
  Activity,
  ArrowRight,
  BellOff,
  Clock,
  Flame,
  Gauge,
  RefreshCw,
  TrendingUp,
} from "lucide-react";
import { APP_FULL_NAME } from "../config/navigation.js";
import NasaPowerPanel from "../components/environment/NasaPowerPanel.jsx";
import OpenAQExplorer from "../components/environment/OpenAQExplorer.jsx";
import ChartPlaceholder from "../components/placeholders/ChartPlaceholder.jsx";
import MapPlaceholder from "../components/placeholders/MapPlaceholder.jsx";
import EmptyState from "../components/ui/EmptyState.jsx";
import ErrorPanel from "../components/ui/ErrorPanel.jsx";
import KpiCard from "../components/ui/KpiCard.jsx";
import LoadingSkeleton from "../components/ui/LoadingSkeleton.jsx";
import PageHeader from "../components/ui/PageHeader.jsx";
import SectionCard from "../components/ui/SectionCard.jsx";
import StatusBadge from "../components/ui/StatusBadge.jsx";

function mapIntegrationTone(state) {
  if (state === "configured") {
    return "accent";
  }
  if (state === "not_integrated" || state === "not_configured") {
    return "neutral";
  }
  return "pending";
}

function formatIntegrationLabel(state) {
  if (!state) {
    return "Unknown";
  }
  const text = state.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function getLatestObservationTimestamp(stationData) {
  const observations = stationData?.observations;
  if (!Array.isArray(observations) || observations.length === 0) {
    return null;
  }
  let latest = null;
  for (const obs of observations) {
    if (!obs.observed_at_utc) {
      continue;
    }
    const ts = new Date(obs.observed_at_utc);
    if (!Number.isNaN(ts.getTime()) && (!latest || ts > latest)) {
      latest = ts;
    }
  }
  return latest ? latest.toISOString().replace("T", " ").slice(0, 16) + "Z" : null;
}

export default function DashboardPage({ healthInfo, onNavigate }) {
  const { state, health, error, recheck } = healthInfo;
  const [selectedStationData, setSelectedStationData] = useState(null);

  const openaqState = health?.external_providers?.openaq?.state;
  const openaqConfigured =
    openaqState === "configured"
      ? true
      : openaqState === "not_configured"
        ? false
        : undefined;

  const latestObsTs = getLatestObservationTimestamp(selectedStationData);
  const observationCount = selectedStationData?.observations?.length || 0;

  return (
    <div className="page-stack">
      <PageHeader
        badge={<StatusBadge tone="accent">Increment 02 · Provider APIs</StatusBadge>}
        title="Overview Dashboard"
        description={`${APP_FULL_NAME}. Query real OpenAQ v3 station observations and NASA POWER gridded daily meteorology through FastAPI; forecasting, persistence, and hotspot ranking remain deferred.`}
        actions={
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => onNavigate("status")}
          >
            <span>System Status</span>
            <ArrowRight size={15} aria-hidden="true" />
          </button>
        }
      />

      <section aria-label="Key air quality indicators" className="kpi-grid">
        <KpiCard
          label="Current Air Quality Index"
          value="--"
          icon={Gauge}
          statusLabel="Awaiting AQI calculation"
          statusTone="pending"
          helper="OpenAQ reports raw pollutants"
        />
        <KpiCard
          label="Forecasted AQI"
          value="--"
          icon={TrendingUp}
          statusLabel="Not integrated"
          statusTone="neutral"
          helper="ML models deferred"
        />
        <KpiCard
          label="Active Pollution Hotspots"
          value="--"
          icon={Flame}
          statusLabel="Not integrated"
          statusTone="neutral"
          helper="Hotspot scoring deferred"
        />
        <KpiCard
          label="Data Freshness"
          value={latestObsTs ? latestObsTs.slice(11) : "--"}
          icon={Clock}
          statusLabel={latestObsTs ? `${observationCount} readings loaded` : "Awaiting data"}
          statusTone={latestObsTs ? "ok" : "pending"}
          helper={
            latestObsTs
              ? `${selectedStationData.location.name} (${latestObsTs.slice(0, 10)})`
              : "Select an OpenAQ station below"
          }
        />
      </section>

      <OpenAQExplorer
        openaqConfigured={openaqConfigured}
        selectedStationData={selectedStationData}
        onStationObservationsLoaded={setSelectedStationData}
      />

      <NasaPowerPanel selectedStationLocation={selectedStationData?.location} />

      <div className="dashboard-grid-main">
        <SectionCard
          id="trend-chart"
          title="Air-Quality Trend & Forecast"
          subtitle="Bounded sliding-window observations and short-term forecast horizon"
          action={<StatusBadge tone="neutral">Placeholder</StatusBadge>}
        >
          <ChartPlaceholder
            title="Forecast chart not yet integrated"
            description="Sliding-window persistence and forecasting models are deferred to later increments. No synthetic curves or placeholder series are displayed."
            yAxisLabel="AQI / µg/m³"
            xAxisLabel="Sliding Time Window"
          />
        </SectionCard>

        <SectionCard
          id="hotspot-map"
          title="Pollution Hotspot Map"
          subtitle="Spatial distribution and ranked monitoring zones"
          action={<StatusBadge tone="neutral">Placeholder</StatusBadge>}
        >
          <MapPlaceholder
            title="Map view not yet integrated"
            description="Interactive Leaflet hotspot layers and risk ranking will be introduced in a later increment. No fabricated coordinates or pins are shown."
          />
        </SectionCard>
      </div>

      <div className="dashboard-grid-secondary">
        <SectionCard
          id="recent-alerts"
          title="Recent Alerts"
          subtitle="Threshold advisories and provider freshness warnings"
          action={<StatusBadge tone="neutral">Not integrated</StatusBadge>}
        >
          <EmptyState
            compact
            icon={BellOff}
            title="No alerts recorded"
            message="Alert generation is not enabled in this increment. No simulated or placeholder alerts are shown."
          />
        </SectionCard>

        <SectionCard
          id="provider-summary"
          title="Data Providers & System Status"
          subtitle="Live status reported by the FastAPI backend health endpoint"
          action={
            <div className="inline-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={recheck}
                disabled={state === "loading"}
              >
                <RefreshCw
                  size={14}
                  className={state === "loading" ? "spin" : ""}
                  aria-hidden="true"
                />
                <span>{state === "loading" ? "Checking..." : "Re-check"}</span>
              </button>
              <button
                type="button"
                className="btn btn-ghost"
                onClick={() => onNavigate("status")}
              >
                Details
              </button>
            </div>
          }
        >
          {state === "loading" && (
            <LoadingSkeleton lines={3} label="Checking backend health status" />
          )}

          {state === "error" && (
            <ErrorPanel
              title="Backend API unreachable"
              message={error}
              hint="The dashboard shell remains usable offline. Start the FastAPI backend or verify VITE_API_BASE_URL."
              onRetry={recheck}
            />
          )}

          {state === "ready" && health && (
            <div className="summary-strip">
              <div className="summary-item">
                <div className="summary-item-header">
                  <Activity size={15} className="summary-icon" aria-hidden="true" />
                  <span className="summary-label">Backend API</span>
                </div>
                <StatusBadge tone="ok" showDot>
                  {health.status.toUpperCase()}
                </StatusBadge>
                <span className="summary-meta">
                  v{health.version} &middot; {health.environment}
                </span>
              </div>

              <div className="summary-item">
                <div className="summary-item-header">
                  <span className="summary-label">MongoDB Database</span>
                </div>
                <StatusBadge tone={mapIntegrationTone(health.database?.state)}>
                  {formatIntegrationLabel(health.database?.state)}
                </StatusBadge>
                <span className="summary-meta">Persistence deferred</span>
              </div>

              {health.external_providers &&
                Object.entries(health.external_providers).map(([name, info]) => (
                  <div key={name} className="summary-item">
                    <div className="summary-item-header">
                      <span className="summary-label summary-label-upper">
                        {name.replaceAll("_", " ")}
                      </span>
                    </div>
                    <StatusBadge tone={mapIntegrationTone(info.state)}>
                      {formatIntegrationLabel(info.state)}
                    </StatusBadge>
                    <span className="summary-meta">
                      {name === "nasa_power"
                        ? "No key required"
                        : info.state === "configured"
                          ? "Key configured"
                          : "Key not set"}
                    </span>
                  </div>
                ))}
            </div>
          )}
        </SectionCard>
      </div>
    </div>
  );
}
