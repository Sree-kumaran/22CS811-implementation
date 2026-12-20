import { AlertTriangle, RefreshCw } from "lucide-react";

export default function ErrorPanel({
  title = "Unable to load data",
  message,
  hint,
  onRetry,
  retryLabel = "Retry",
  retrying = false,
}) {
  return (
    <div className="error-panel" role="alert">
      <div className="error-panel-icon" aria-hidden="true">
        <AlertTriangle size={20} strokeWidth={1.9} />
      </div>
      <div className="error-panel-content">
        <h3 className="error-panel-title">{title}</h3>
        {message && <p className="error-panel-message">{message}</p>}
        {hint && <p className="error-panel-hint">{hint}</p>}
        {onRetry && (
          <div className="error-panel-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onRetry}
              disabled={retrying}
            >
              <RefreshCw
                size={15}
                className={retrying ? "spin" : ""}
                aria-hidden="true"
              />
              <span>{retrying ? "Retrying..." : retryLabel}</span>
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
