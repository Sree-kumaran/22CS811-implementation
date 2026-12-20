import {
  Activity,
  BarChart3,
  Bell,
  Database,
  LayoutDashboard,
  MapPin,
  Server,
  Settings,
  TrendingUp,
} from "lucide-react";

const ICON_MAP = {
  "layout-dashboard": LayoutDashboard,
  activity: Activity,
  "trending-up": TrendingUp,
  "map-pin": MapPin,
  "bar-chart-3": BarChart3,
  database: Database,
  bell: Bell,
  settings: Settings,
  server: Server,
};

export default function NavIcon({ name, size = 18, className = "" }) {
  const Icon = ICON_MAP[name] || LayoutDashboard;
  return <Icon size={size} strokeWidth={1.85} className={className} aria-hidden="true" />;
}
