import { Database, Plug, RefreshCw, Server } from "lucide-react";
import DataPipelineCard from "../components/environment/DataPipelineCard.jsx";
import DataTableShell from "../components/ui/DataTableShell.jsx";
import ErrorPanel from "../components/ui/ErrorPanel.jsx";
import LoadingSkeleton from "../components/ui/LoadingSkeleton.jsx";
import PageHeader from "../components/ui/PageHeader.jsx";
import SectionCard from "../components/ui/SectionCard.jsx";
import StatusBadge from "../components/ui/StatusBadge.jsx";

function getToneForIntegration(state) {
  if (state === "configured") {
    return "accent";
  }
  if (state === "not_configured" || state === "not_integrated") {
    return "neutral";
  }
  return "pending";
}

function formatStateLabel(state) {
  if (!state) {
    return "Unknown";
  }
  const normalized = state.replaceAll("_", " ");
  return normalized.charAt(0).toUpperCase() + normalized.slice(1);
}

const PROVIDER_COLUMNS = [
  { key: "provider", label: "Provider" },
  { key: "state", label: "Configuration State" },
  { key: "detail", label: "Detail" },
];

export default function SystemStatusPage({ healthInfo }) {
  const { apiBaseUrl, state, health, error, lastCheckedAt, recheck } = healthInfo;

  const providerRows = health?.external_providers
    ? Object.entries(health.external_providers).map(([name, info]) => ({
        id: name,
        provider: <strong className="provider-table-name">{name}</strong>,
        state: (
          <StatusBadge tone={getToneForIntegration(info.state)}>
            {formatStateLabel(info.state)}
          </StatusBadge>
        ),
        detail: info.detail,
      }))
    : [];

  return (
    <div className="page-stack">
      <PageHeader
        badge={
          state === "ready" ? (
            <StatusBadge tone="ok" showDot>
              API reachable
            </StatusBadge>
          ) : state === "error" ? (
            <StatusBadge tone="error" showDot>
              API unreachable
            </StatusBadge>
          ) : (
            <StatusBadge tone="neutral">Checking backend</StatusBadge>
          )
        }
        title="System Status"
        description="Live diagnostics from the FastAPI backend health endpoint. No statuses are hardcoded; unconfigured providers and deferred database checks are reported accurately."
        actions={
          <button
            type="button"
            className="btn btn-primary"
            onClick={recheck}
            disabled={state === "loading"}
          >
            <RefreshCw
              size={15}
              className={state === "loading" ? "spin" : ""}
              aria-hidden="true"
            />
            <span>{state === "loading" ? "Checking..." : "Re-check"}</span>
          </button>
        }
      />

      <SectionCard
        id="backend-health"
        title="Backend API Endpoint"
        subtitle={
          <>
            Target: <code>{apiBaseUrl}/api/health</code>
            {lastCheckedAt && (
              <>
                {" "}
                &middot; Last attempt:{" "}
                <span className="mono">{new Date(lastCheckedAt).toISOString()}</span>
              </>
            )}
          </>
        }
      >
        {state === "loading" && (
          <LoadingSkeleton lines={4} label="Fetching backend health status" />
        )}

        {state === "error" && (
          <ErrorPanel
            title="Unable to reach backend API"
            message={error}
            hint={
              <>
                Confirm the FastAPI server is running at <code>{apiBaseUrl}</code> or
                update <code>VITE_API_BASE_URL</code> in <code>frontend/.env</code>.
              </>
            }
            onRetry={recheck}
            retryLabel="Retry health check"
          />
        )}

        <DataPipelineCard />

      {state === "ready" && health && (
          <div className="status-details">
            <div className="status-banner-ok">
              <Server size={18} aria-hidden="true" />
              <span>
                Backend responded with HTTP 200 and reported status{" "}
                <strong>{health.status.toUpperCase()}</strong>.
              </span>
            </div>

            <dl className="detail-grid">
              <div className="detail-cell">
                <dt>Service</dt>
                <dd>{health.service}</dd>
              </div>
              <div className="detail-cell">
                <dt>API Status</dt>
                <dd>
                  <StatusBadge tone="ok" showDot>
                    {health.status.toUpperCase()}
                  </StatusBadge>
                </dd>
              </div>
              <div className="detail-cell">
                <dt>Version</dt>
                <dd className="mono">{health.version}</dd>
              </div>
              <div className="detail-cell">
                <dt>Environment</dt>
                <dd className="mono">{health.environment}</dd>
              </div>
              <div className="detail-cell">
                <dt>Reported Timestamp (UTC)</dt>
                <dd className="mono">{new Date(health.timestamp).toISOString()}</dd>
              </div>
            </dl>
          </div>
        )}
      </SectionCard>

      <DataPipelineCard />

      {state === "ready" && health && (
        <>
          <SectionCard
            id="database-status"
            title="Database (MongoDB)"
            subtitle="Persistence layer status reported directly by the backend"
            action={
              <StatusBadge tone={getToneForIntegration(health.database?.state)}>
                {formatStateLabel(health.database?.state)}
              </StatusBadge>
            }
          >
            <div className="info-row">
              <span className="info-row-icon" aria-hidden="true">
                <Database size={18} />
              </span>
              <div>
                <p className="info-row-text">{health.database?.detail}</p>
                <p className="info-row-note">
                  Note: A healthy FastAPI response does <strong>not</strong> imply that
                  MongoDB connectivity has been verified.
                </p>
              </div>
            </div>
          </SectionCard>

          <SectionCard
            id="external-providers"
            title="External Provider Configuration"
            subtitle="Presence of API keys on the backend (secret values are never exposed)"
            action={
              <span className="section-meta-icon">
                <Plug size={15} aria-hidden="true" />
                <span>{providerRows.length} tracked</span>
              </span>
            }
            noBodyPadding
          >
            <DataTableShell
              caption="External data and LLM provider configuration status"
              columns={PROVIDER_COLUMNS}
              rows={providerRows}
              emptyState={
                <p className="empty-inline">
                  No external provider entries were returned by the backend.
                </p>
              }
            />
          </SectionCard>

          <SectionCard
            id="raw-payload"
            title="Raw Health Response"
            subtitle="Exact JSON payload returned by GET /api/health"
          >
            <details className="json-disclosure">
              <summary>Show JSON payload</summary>
              <pre className="json-pre">{JSON.stringify(health, null, 2)}</pre>
            </details>
          </SectionCard>
        </>
      )}
    </div>
  );
}
