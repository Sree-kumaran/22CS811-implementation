import { useState } from "react";
import { ChevronRight, Menu, Moon, Search, Server, Sun } from "lucide-react";
import { APP_SHORT_NAME } from "../../config/navigation.js";
import StatusBadge from "../ui/StatusBadge.jsx";

function getSystemStatusIndicator(healthState) {
  if (healthState === "ready") {
    return { tone: "ok", label: "API online" };
  }
  if (healthState === "error") {
    return { tone: "error", label: "API unreachable" };
  }
  return { tone: "neutral", label: "Checking API" };
}

export default function TopBar({
  currentNavItem,
  healthState,
  theme,
  onToggleTheme,
  onOpenMobileMenu,
  onNavigate,
}) {
  const isDark = theme === "dark";
  const [searchQuery, setSearchQuery] = useState("");
  const [searchNotice, setSearchNotice] = useState(false);

  const apiIndicator = getSystemStatusIndicator(healthState);

  function handleSearchSubmit(event) {
    event.preventDefault();
    setSearchNotice(true);
  }

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="topbar-menu-btn"
          onClick={onOpenMobileMenu}
          aria-label="Open navigation menu"
          aria-controls="app-sidebar"
        >
          <Menu size={20} aria-hidden="true" />
        </button>

        <div className="topbar-title-group">
          <nav className="breadcrumb" aria-label="Breadcrumb">
            <span>{APP_SHORT_NAME}</span>
            <ChevronRight size={14} aria-hidden="true" />
            <span className="breadcrumb-current">{currentNavItem.label}</span>
          </nav>
          <span className="topbar-page-title">{currentNavItem.label}</span>
        </div>
      </div>

      <div className="topbar-right">
        <form
          className="topbar-search"
          role="search"
          aria-label="Location search (UI preview only)"
          onSubmit={handleSearchSubmit}
        >
          <Search size={16} className="topbar-search-icon" aria-hidden="true" />
          <input
            type="search"
            className="topbar-search-input"
            value={searchQuery}
            placeholder="Search monitoring location (UI only)..."
            aria-label="Search monitoring location. Data integration pending."
            onChange={(event) => {
              setSearchQuery(event.target.value);
              if (searchNotice) {
                setSearchNotice(false);
              }
            }}
            onFocus={() => setSearchNotice(true)}
            onBlur={() => setSearchNotice(false)}
          />
          <span className="topbar-search-pill" aria-hidden="true">
            UI only
          </span>
          {searchNotice && (
            <div className="topbar-search-popover" role="status">
              Location search is a UI preview only until OpenAQ station data
              integration is implemented.
            </div>
          )}
        </form>

        <div className="topbar-indicators">
          <StatusBadge tone="accent" showDot className="topbar-data-badge">
            On-demand provider APIs
          </StatusBadge>

          <button
            type="button"
            className="topbar-theme-btn"
            onClick={onToggleTheme}
            aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
            aria-pressed={isDark}
            title={isDark ? "Switch to light mode" : "Switch to dark mode"}
          >
            {isDark ? <Sun size={16} aria-hidden="true" /> : <Moon size={16} aria-hidden="true" />}
          </button>

          <button
            type="button"
            className="topbar-status-btn"
            onClick={() => onNavigate("status")}
            aria-label={`Open System Status. Backend status: ${apiIndicator.label}`}
          >
            <Server size={15} aria-hidden="true" />
            <span className={`status-dot dot-${apiIndicator.tone}`} aria-hidden="true" />
            <span className="topbar-status-text">{apiIndicator.label}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
