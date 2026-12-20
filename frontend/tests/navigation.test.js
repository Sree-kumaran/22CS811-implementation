import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  DEFAULT_ROUTE,
  NAV_ITEMS,
  findNavItem,
  formatHashForRoute,
  getRouteFromHash,
} from "../src/config/navigation.js";

describe("navigation configuration", () => {
  it("contains all required sidebar destinations", () => {
    const labels = NAV_ITEMS.map((item) => item.label);
    for (const required of [
      "Dashboard",
      "Air Quality Monitoring",
      "Forecasting",
      "Pollution Hotspots",
      "Analytics",
      "Alerts",
      "Settings",
      "System Status",
    ]) {
      assert.ok(labels.includes(required), `Missing nav item: ${required}`);
    }
  });

  it("marks only Dashboard, Dataset Preparation, and System Status as implemented", () => {
    const implemented = NAV_ITEMS.filter((item) => item.implemented).map((item) => item.id);
    assert.deepEqual(implemented, ["dashboard", "datasets", "status"]);
  });

  it("resolves hash routes safely and falls back to dashboard", () => {
    assert.equal(getRouteFromHash(""), DEFAULT_ROUTE);
    assert.equal(getRouteFromHash("#/status"), "status");
    assert.equal(getRouteFromHash("#/hotspots"), "hotspots");
    assert.equal(getRouteFromHash("#/unknown-route"), DEFAULT_ROUTE);
  });

  it("formats hash routes consistently and looks up nav metadata", () => {
    assert.equal(formatHashForRoute("dashboard"), "#/dashboard");
    assert.equal(formatHashForRoute("status"), "#/status");
    assert.equal(findNavItem("status").label, "System Status");
    assert.equal(findNavItem("does-not-exist").id, DEFAULT_ROUTE);
  });
});
