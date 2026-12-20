import { useCallback, useEffect, useState } from "react";
import AppShell from "./components/layout/AppShell.jsx";
import {
  findNavItem,
  formatHashForRoute,
  getRouteFromHash,
} from "./config/navigation.js";
import { useBackendHealth } from "./hooks/useBackendHealth.js";
import { useTheme } from "./hooks/useTheme.js";
import DashboardPage from "./pages/DashboardPage.jsx";
import DatasetPreparationPage from "./pages/DatasetPreparationPage.jsx";
import PlaceholderPage from "./pages/PlaceholderPage.jsx";
import SystemStatusPage from "./pages/SystemStatusPage.jsx";

export default function App() {
  const [activeRoute, setActiveRoute] = useState(() =>
    getRouteFromHash(window.location.hash)
  );
  const healthInfo = useBackendHealth();
  const { theme, toggleTheme } = useTheme();

  const navigate = useCallback((routeId) => {
    const resolved = findNavItem(routeId).id;
    setActiveRoute(resolved);
    const targetHash = formatHashForRoute(resolved);
    if (window.location.hash !== targetHash) {
      window.location.hash = targetHash;
    }
  }, []);

  useEffect(() => {
    function handleHashChange() {
      setActiveRoute(getRouteFromHash(window.location.hash));
    }
    window.addEventListener("hashchange", handleHashChange);
    return () => window.removeEventListener("hashchange", handleHashChange);
  }, []);

  const currentNavItem = findNavItem(activeRoute);

  function renderPage() {
    if (activeRoute === "dashboard") {
      return <DashboardPage healthInfo={healthInfo} onNavigate={navigate} />;
    }
    if (activeRoute === "datasets") {
      return <DatasetPreparationPage />;
    }
    if (activeRoute === "status") {
      return <SystemStatusPage healthInfo={healthInfo} />;
    }
    return <PlaceholderPage item={currentNavItem} onNavigate={navigate} />;
  }

  return (
    <AppShell
      activeRoute={activeRoute}
      currentNavItem={currentNavItem}
      healthState={healthInfo.state}
      theme={theme}
      onToggleTheme={toggleTheme}
      onNavigate={navigate}
    >
      {renderPage()}
    </AppShell>
  );
}
