export default function EmptyState({
  icon: Icon,
  title,
  message,
  action,
  compact = false,
}) {
  return (
    <div className={`empty-state ${compact ? "empty-state-compact" : ""}`.trim()}>
      {Icon && (
        <span className="empty-state-icon" aria-hidden="true">
          <Icon size={compact ? 20 : 26} strokeWidth={1.65} />
        </span>
      )}
      <h3 className="empty-state-title">{title}</h3>
      {message && <p className="empty-state-message">{message}</p>}
      {action && <div className="empty-state-action">{action}</div>}
    </div>
  );
}
