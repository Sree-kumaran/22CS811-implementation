"""Spatial matching (nearest grid point with max distance) and deterministic ConvLSTM grid definition."""

from dataclasses import dataclass
import math
from typing import Any

import numpy as np

from app.api.schemas.data_pipeline import NormalizedObservation

EARTH_RADIUS_KM = 6371.0088


def is_valid_coord_pair(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in kilometers between two WGS84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(1.0 - a, 0.0)))
    return EARTH_RADIUS_KM * c


def match_nearest_weather_grid_points(
    station_lat: float | None,
    station_lon: float | None,
    weather_records: list[NormalizedObservation],
    *,
    max_distance_km: float = 75.0,
) -> tuple[list[NormalizedObservation], dict[str, Any]]:
    """Select NASA POWER records from the nearest grid cell within `max_distance_km`.

    If no grid cell is within range, returns an empty list rather than silently assigning
    an unrelated distant grid cell.
    """
    if not is_valid_coord_pair(station_lat, station_lon):
        return [], {
            "matched": False,
            "reason": "Station has missing or invalid coordinates.",
            "max_distance_km": max_distance_km,
        }

    # Index distinct grid cells by spatial_id.
    grid_coords: dict[str, tuple[float, float]] = {}
    for rec in weather_records:
        if rec.spatial_id in grid_coords:
            continue
        if is_valid_coord_pair(rec.latitude, rec.longitude):
            grid_coords[rec.spatial_id] = (rec.latitude, rec.longitude)  # type: ignore[assignment]

    if not grid_coords:
        return [], {
            "matched": False,
            "reason": "No meteorological grid points with valid coordinates available.",
            "max_distance_km": max_distance_km,
        }

    best_spatial_id: str | None = None
    best_dist = float("inf")
    for spatial_id, (g_lat, g_lon) in grid_coords.items():
        dist = haversine_km(station_lat, station_lon, g_lat, g_lon)  # type: ignore[arg-type]
        if dist < best_dist:
            best_dist = dist
            best_spatial_id = spatial_id

    if best_spatial_id is None or best_dist > max_distance_km:
        return [], {
            "matched": False,
            "reason": (
                f"Nearest meteorological grid point is {best_dist:.1f} km away, "
                f"exceeding max_distance_km ({max_distance_km:.1f} km)."
            ),
            "nearest_distance_km": round(best_dist, 2) if math.isfinite(best_dist) else None,
            "max_distance_km": max_distance_km,
        }

    matched = [rec for rec in weather_records if rec.spatial_id == best_spatial_id]
    g_lat, g_lon = grid_coords[best_spatial_id]
    return matched, {
        "matched": True,
        "matched_spatial_id": best_spatial_id,
        "grid_latitude": g_lat,
        "grid_longitude": g_lon,
        "distance_km": round(best_dist, 2),
        "max_distance_km": max_distance_km,
        "method": "nearest_grid_point_haversine",
    }


@dataclass(frozen=True)
class SpatialGridSpec:
    """Deterministic regular WGS84 grid definition for ConvLSTM tensors."""

    lat_min: float
    lat_max: float
    lon_min: float
    lon_max: float
    resolution_deg: float
    height: int
    width: int
    crs: str = "EPSG:4326"

    def coord_to_cell(self, lat: float, lon: float) -> tuple[int, int] | None:
        """Map (lat, lon) deterministically to (row, col), or None if outside bounds."""
        if not is_valid_coord_pair(lat, lon):
            return None
        if not (self.lat_min <= lat <= self.lat_max and self.lon_min <= lon <= self.lon_max):
            return None
        row = min(int((lat - self.lat_min) / self.resolution_deg), self.height - 1)
        col = min(int((lon - self.lon_min) / self.resolution_deg), self.width - 1)
        return row, col

    def to_dict(self) -> dict[str, Any]:
        return {
            "lat_min": self.lat_min,
            "lat_max": self.lat_max,
            "lon_min": self.lon_min,
            "lon_max": self.lon_max,
            "resolution_deg": self.resolution_deg,
            "height": self.height,
            "width": self.width,
            "crs": self.crs,
        }


def build_grid_spec(
    *,
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
    resolution_deg: float,
) -> SpatialGridSpec:
    """Validate bounds and build a bounded regular WGS84 SpatialGridSpec."""
    if not (
        -90.0 <= lat_min < lat_max <= 90.0 and -180.0 <= lon_min < lon_max <= 180.0
    ):
        raise ValueError("Invalid geographic bounds for ConvLSTM grid.")
    if resolution_deg <= 0:
        raise ValueError("grid_resolution_deg must be strictly positive.")

    height = max(1, math.ceil((lat_max - lat_min) / resolution_deg))
    width = max(1, math.ceil((lon_max - lon_min) / resolution_deg))
    if height > 64 or width > 64:
        raise ValueError(
            f"Grid dimensions ({height}x{width}) exceed safety limit (64x64). "
            "Increase grid_resolution_deg or narrow the bounding box."
        )

    return SpatialGridSpec(
        lat_min=lat_min,
        lat_max=lat_max,
        lon_min=lon_min,
        lon_max=lon_max,
        resolution_deg=resolution_deg,
        height=height,
        width=width,
    )


def compute_grid_coverage(
    observations: list[NormalizedObservation],
    grid: SpatialGridSpec,
) -> dict[str, Any]:
    """Compute cell occupancy, duplicate-assignment counts, and valid-cell mask."""
    cell_stations: dict[tuple[int, int], set[str]] = {}
    outside_bounds = 0

    for obs in observations:
        if not is_valid_coord_pair(obs.latitude, obs.longitude):
            outside_bounds += 1
            continue
        cell = grid.coord_to_cell(obs.latitude, obs.longitude)  # type: ignore[arg-type]
        if cell is None:
            outside_bounds += 1
            continue
        cell_stations.setdefault(cell, set()).add(obs.spatial_id)

    mask = np.zeros((grid.height, grid.width), dtype=bool)
    duplicate_cells = 0
    for (r, c), stations in cell_stations.items():
        mask[r, c] = True
        if len(stations) > 1:
            duplicate_cells += 1

    total_cells = grid.height * grid.width
    populated_cells = int(mask.sum())
    return {
        "total_cells": total_cells,
        "populated_cells": populated_cells,
        "empty_cells": total_cells - populated_cells,
        "coverage_ratio": round(populated_cells / total_cells, 4) if total_cells else 0.0,
        "duplicate_assignment_cells": duplicate_cells,
        "observations_outside_bounds": outside_bounds,
        "valid_mask": mask,
    }
