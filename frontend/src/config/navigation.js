export const APP_SHORT_NAME = "Air Quality Intelligence";
export const APP_FULL_NAME =
  "Real-Time Air Quality Forecasting and Pollution Hotspot Prediction";

export const NAV_ITEMS = [
  {
    id: "dashboard",
    label: "Dashboard",
    section: "primary",
    icon: "layout-dashboard",
    implemented: true,
    description: "Operational overview and system readiness.",
  },
  {
    id: "monitoring",
    label: "Air Quality Monitoring",
    section: "primary",
    icon: "activity",
    implemented: false,
    plannedIncrement: "Data Ingestion & Persistence",
    description:
      "Live pollutant observations (PM2.5, PM10, NO2, O3, CO, SO2) and meteorological readings collected from OpenAQ and OpenWeather.",
    plannedCapabilities: [
      "Scheduled ingestion from OpenAQ and OpenWeather APIs",
      "Schema normalization, validation, and unit consistency",
      "Bounded sliding-window observation storage in MongoDB",
      "Station-level time-series inspection and freshness tracking",
    ],
  },
  {
    id: "datasets",
    label: "Dataset Preparation",
    section: "primary",
    icon: "database",
    implemented: true,
    description:
      "Data-readiness audit, temporal alignment, feature engineering, and leakage-free LSTM/ConvLSTM dataset preparation.",
  },
  {
    id: "forecasting",
    label: "Forecasting",
    section: "primary",
    icon: "trending-up",
    implemented: false,
    plannedIncrement: "ML Forecasting Engine",
    description:
      "Short-term pollution forecasts built on historical sliding-window observations with model evaluation metrics.",
    plannedCapabilities: [
      "Lag and weather feature engineering with pandas and NumPy",
      "Short-horizon forecasting models (scikit-learn and XGBoost)",
      "Model evaluation metrics (MAE, RMSE) and baseline comparisons",
      "Forecast uncertainty and horizon selector controls",
    ],
  },
  {
    id: "hotspots",
    label: "Pollution Hotspots",
    section: "primary",
    icon: "map-pin",
    implemented: false,
    plannedIncrement: "Hotspot Ranking & Geospatial Map",
    description:
      "Geospatial ranking and interactive Leaflet map highlighting elevated pollution concentrations and emerging risk zones.",
    plannedCapabilities: [
      "Composite hotspot scoring and ranking algorithm",
      "Interactive Leaflet map with station and hotspot layers",
      "Severity filtering and trend persistence indicators",
      "Location drill-down linked to SHAP and LLM explanations",
    ],
  },
  {
    id: "analytics",
    label: "Analytics",
    section: "primary",
    icon: "bar-chart-3",
    implemented: false,
    plannedIncrement: "Explainability & Comparative Analytics",
    description:
      "Historical trends, pollutant correlations, SHAP feature attributions, and evidence-grounded Groq LLM summaries.",
    plannedCapabilities: [
      "Temporal comparisons and diurnal pollution profiles",
      "SHAP feature attribution breakdowns for forecast drivers",
      "Evidence-grounded natural-language summaries via Groq API",
      "Exportable evaluation snapshots",
    ],
  },
  {
    id: "alerts",
    label: "Alerts",
    section: "primary",
    icon: "bell",
    implemented: false,
    plannedIncrement: "Threshold Monitoring & Alerting",
    description:
      "Configurable air-quality threshold notifications triggered when observed or forecasted values exceed policy limits.",
    plannedCapabilities: [
      "Threshold rules per pollutant and monitoring area",
      "Alert severity tiers and deduplication",
      "Historical alert log tied to real observation timestamps",
      "Clear stale-data and provider-outage advisories",
    ],
  },
  {
    id: "settings",
    label: "Settings",
    section: "system",
    icon: "settings",
    implemented: false,
    plannedIncrement: "Configuration & Preferences",
    description:
      "Application display preferences, default monitoring region selection, and alert threshold defaults.",
    plannedCapabilities: [
      "Default focus region and unit preferences",
      "Refresh interval configuration for live polling",
      "Non-sensitive UI preference persistence",
      "Read-only visibility into active server capabilities",
    ],
  },
  {
    id: "status",
    label: "System Status",
    section: "system",
    icon: "server",
    implemented: true,
    description: "Live backend API health, database state, and provider configuration.",
  },
];

export const DEFAULT_ROUTE = "dashboard";

export function findNavItem(routeId) {
  return NAV_ITEMS.find((item) => item.id === routeId) || NAV_ITEMS[0];
}

export function getRouteFromHash(hashString) {
  const cleaned = String(hashString || "")
    .replace(/^#\/?/, "")
    .trim()
    .toLowerCase();
  if (!cleaned) {
    return DEFAULT_ROUTE;
  }
  const match = NAV_ITEMS.find((item) => item.id === cleaned);
  return match ? match.id : DEFAULT_ROUTE;
}

export function formatHashForRoute(routeId) {
  return `#/${routeId}`;
}
