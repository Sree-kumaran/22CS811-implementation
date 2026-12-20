import { ArrowLeft, Layers, Server } from "lucide-react";
import NavIcon from "../components/ui/NavIcon.jsx";
import PageHeader from "../components/ui/PageHeader.jsx";
import SectionCard from "../components/ui/SectionCard.jsx";
import StatusBadge from "../components/ui/StatusBadge.jsx";

export default function PlaceholderPage({ item, onNavigate }) {
  return (
    <div className="page-stack">
      <PageHeader
        badge={<StatusBadge tone="neutral">Coming in a later increment</StatusBadge>}
        title={item.label}
        description={item.description}
        actions={
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => onNavigate("dashboard")}
          >
            <ArrowLeft size={15} aria-hidden="true" />
            <span>Back to Dashboard</span>
          </button>
        }
      />

      <SectionCard
        id={`planned-${item.id}`}
        title="Module Not Yet Implemented"
        subtitle={`Planned phase: ${item.plannedIncrement || "Future increment"}`}
      >
        <div className="planned-card-body">
          <div className="planned-hero">
            <span className="planned-icon" aria-hidden="true">
              <NavIcon name={item.icon} size={24} />
            </span>
            <div>
              <h3 className="planned-title">{item.label} is intentionally deferred</h3>
              <p className="planned-copy">
                To keep Increment 01 strictly scoped to the UI shell and design system,
                no simulated measurements, mock charts, or fabricated alerts are shown
                on this route.
              </p>
            </div>
          </div>

          {item.plannedCapabilities?.length > 0 && (
            <div className="planned-list-wrap">
              <h4 className="planned-list-heading">
                <Layers size={15} aria-hidden="true" />
                <span>Planned scope</span>
              </h4>
              <ul className="planned-list">
                {item.plannedCapabilities.map((capability) => (
                  <li key={capability}>{capability}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="planned-actions">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => onNavigate("dashboard")}
            >
              View Overview Dashboard
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => onNavigate("status")}
            >
              <Server size={15} aria-hidden="true" />
              <span>Check System Status</span>
            </button>
          </div>
        </div>
      </SectionCard>
    </div>
  );
}
