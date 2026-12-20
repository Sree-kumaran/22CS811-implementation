/**
 * Semantic status pill badge.
 * Supported tones: "ok" | "pending" | "error" | "neutral" | "accent"
 */
export default function StatusBadge({
  tone = "neutral",
  children,
  showDot = false,
  className = "",
}) {
  return (
    <span className={`status-badge tone-${tone} ${className}`.trim()}>
      {showDot && <span className="status-badge-dot" aria-hidden="true" />}
      <span>{children}</span>
    </span>
  );
}
