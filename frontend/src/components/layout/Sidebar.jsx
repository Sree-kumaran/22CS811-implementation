import { PanelLeftClose, PanelLeftOpen, Wind, X } from "lucide-react";
import { APP_SHORT_NAME, NAV_ITEMS, formatHashForRoute } from "../../config/navigation.js";
import NavIcon from "../ui/NavIcon.jsx";

function NavSection({ title, items, activeRoute, collapsed, onNavigate }) {
  return (
    <div className="sidebar-group">
      {!collapsed && <div className="sidebar-group-label">{title}</div>}
      <ul className="sidebar-nav-list">
        {items.map((item) => {
          const isActive = item.id === activeRoute;
          return (
            <li key={item.id}>
              <a
                href={formatHashForRoute(item.id)}
                className={`sidebar-nav-link ${isActive ? "is-active" : ""} ${
                  !item.implemented ? "is-deferred" : ""
                }`.trim()}
                aria-current={isActive ? "page" : undefined}
                title={collapsed ? `${item.label}${item.implemented ? "" : " (Planned)"}` : undefined}
                onClick={(event) => {
                  event.preventDefault();
                  onNavigate(item.id);
                }}
              >
                <NavIcon name={item.icon} size={18} className="sidebar-nav-icon" />
                {!collapsed && (
                  <>
                    <span className="sidebar-nav-text">{item.label}</span>
                    {!item.implemented && (
                      <span className="sidebar-nav-tag" aria-label="Planned for a later increment">
                        Soon
                      </span>
                    )}
                  </>
                )}
              </a>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export default function Sidebar({
  activeRoute,
  collapsed,
  mobileOpen,
  onNavigate,
  onToggleCollapse,
  onCloseMobile,
}) {
  const primaryItems = NAV_ITEMS.filter((item) => item.section === "primary");
  const systemItems = NAV_ITEMS.filter((item) => item.section === "system");

  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={onCloseMobile}
        />
      )}

      <aside
        id="app-sidebar"
        className={`sidebar ${collapsed ? "is-collapsed" : ""} ${
          mobileOpen ? "is-mobile-open" : ""
        }`.trim()}
        aria-label="Primary navigation"
      >
        <div className="sidebar-brand">
          <a
            href={formatHashForRoute("dashboard")}
            className="sidebar-brand-link"
            onClick={(event) => {
              event.preventDefault();
              onNavigate("dashboard");
            }}
          >
            <span className="sidebar-logo" aria-hidden="true">
              <Wind size={20} strokeWidth={2} />
            </span>
            {!collapsed && (
              <span className="sidebar-brand-text">
                <span className="sidebar-brand-name">{APP_SHORT_NAME}</span>
                <span className="sidebar-brand-sub">Forecasting Platform</span>
              </span>
            )}
          </a>

          <button
            type="button"
            className="sidebar-mobile-close"
            onClick={onCloseMobile}
            aria-label="Close navigation menu"
          >
            <X size={20} aria-hidden="true" />
          </button>
        </div>

        <nav className="sidebar-nav">
          <NavSection
            title="Monitoring & Models"
            items={primaryItems}
            activeRoute={activeRoute}
            collapsed={collapsed}
            onNavigate={onNavigate}
          />
          <NavSection
            title="System"
            items={systemItems}
            activeRoute={activeRoute}
            collapsed={collapsed}
            onNavigate={onNavigate}
          />
        </nav>

        <div className="sidebar-footer">
          <button
            type="button"
            className="sidebar-collapse-btn"
            onClick={onToggleCollapse}
            aria-expanded={!collapsed}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? (
              <PanelLeftOpen size={18} aria-hidden="true" />
            ) : (
              <>
                <PanelLeftClose size={18} aria-hidden="true" />
                <span>Collapse sidebar</span>
              </>
            )}
          </button>
        </div>
      </aside>
    </>
  );
}
