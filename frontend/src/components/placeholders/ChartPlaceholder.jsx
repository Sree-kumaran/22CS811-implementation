import { LineChart } from "lucide-react";
import StatusBadge from "../ui/StatusBadge.jsx";

/**
 * Lightweight placeholder frame for the future air-quality trend & forecast chart.
 * Intentionally renders no fake series, curves, or synthetic observations.
 */
export default function ChartPlaceholder({
  title = "No time-series data available",
  description = "Live OpenAQ observations and short-term forecasting models are not yet integrated.",
  yAxisLabel = "Concentration / AQI",
  xAxisLabel = "Time Window",
}) {
  return (
    <div className="viz-placeholder viz-chart-placeholder" aria-label={title}>
      <div className="viz-axis-y" aria-hidden="true">
        <span>{yAxisLabel}</span>
      </div>
      <div className="viz-canvas viz-chart-grid">
        <div className="viz-overlay-card">
          <span className="viz-overlay-icon" aria-hidden="true">
            <LineChart size={22} strokeWidth={1.75} />
          </span>
          <StatusBadge tone="pending">Not integrated</StatusBadge>
          <h3 className="viz-overlay-title">{title}</h3>
          <p className="viz-overlay-description">{description}</p>
        </div>
      </div>
      <div className="viz-axis-x" aria-hidden="true">
        <span>{xAxisLabel}</span>
      </div>
    </div>
  );
}
