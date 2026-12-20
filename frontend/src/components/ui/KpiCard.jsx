import StatusBadge from "./StatusBadge.jsx";

export default function KpiCard({
  label,
  value = "--",
  helper,
  statusLabel = "Awaiting data",
  statusTone = "neutral",
  icon: Icon,
}) {
  return (
    <article className="kpi-card">
      <div className="kpi-card-top">
        <span className="kpi-card-label">{label}</span>
        {Icon && (
          <span className="kpi-card-icon" aria-hidden="true">
            <Icon size={18} strokeWidth={1.8} />
          </span>
        )}
      </div>

      <div className="kpi-card-value" aria-label={`${label}: ${value}`}>
        {value}
      </div>

      <div className="kpi-card-footer">
        <StatusBadge tone={statusTone}>{statusLabel}</StatusBadge>
        {helper && <span className="kpi-card-helper">{helper}</span>}
      </div>
    </article>
  );
}
