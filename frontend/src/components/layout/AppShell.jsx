import { useEffect, useState } from "react";
import { APP_FULL_NAME } from "../../config/navigation.js";
import Sidebar from "./Sidebar.jsx";
import TopBar from "./TopBar.jsx";

export default function AppShell({
  activeRoute,
  currentNavItem,
  healthState,
  theme,
  onToggleTheme,
  onNavigate,
  children,
}) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    if (!mobileMenuOpen) {
      return undefined;
    }
    function handleKeyDown(event) {
      if (event.key === "Escape") {
        setMobileMenuOpen(false);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileMenuOpen]);

  function handleNavigate(routeId) {
    setMobileMenuOpen(false);
    onNavigate(routeId);
  }

  return (
    <div className={`app-shell ${sidebarCollapsed ? "sidebar-is-collapsed" : ""}`.trim()}>
      <Sidebar
        activeRoute={activeRoute}
        collapsed={sidebarCollapsed}
        mobileOpen={mobileMenuOpen}
        onNavigate={handleNavigate}
        onToggleCollapse={() => setSidebarCollapsed((value) => !value)}
        onCloseMobile={() => setMobileMenuOpen(false)}
      />

      <div className="app-workspace">
        <TopBar
          currentNavItem={currentNavItem}
          healthState={healthState}
          theme={theme}
          onToggleTheme={onToggleTheme}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onNavigate={handleNavigate}
        />

        <main className="app-main" id="main-content">
          <div className="app-content-inner">{children}</div>
        </main>

        <footer className="app-footer">
          <span>{APP_FULL_NAME}</span>
          <span>Increment 01 &middot; UI Shell &amp; Design System</span>
        </footer>
      </div>
    </div>
  );
}
