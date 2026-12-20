import { Map } from "lucide-react";
import StatusBadge from "../ui/StatusBadge.jsx";

/**
 * Lightweight placeholder frame for the future Leaflet pollution hotspot map.
 * Intentionally renders no fake coordinates, pins, or heatmap polygons.
 */
export default function MapPlaceholder({
  title = "Geospatial map not yet integrated",
  description = "Interactive Leaflet hotspot mapping will connect to ranked station data in a later increment.",
}) {
  return (
    <div className="viz-placeholder viz-map-placeholder" aria-label={title}>
      <div className="viz-canvas viz-map-grid">
        <div className="viz-overlay-card">
          <span className="viz-overlay-icon" aria-hidden="true">
            <Map size={22} strokeWidth={1.75} />
          </span>
          <StatusBadge tone="neutral">Awaiting Leaflet integration</StatusBadge>
          <h3 className="viz-overlay-title">{title}</h3>
          <p className="viz-overlay-description">{description}</p>
        </div>
      </div>
    </div>
  );
}
