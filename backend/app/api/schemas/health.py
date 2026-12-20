"""Response schemas for health monitoring."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class IntegrationStatus(BaseModel):
    """Status snapshot for a backing dependency or deferred integration."""

    state: Literal["configured", "not_configured", "not_integrated"]
    detail: str


class HealthResponse(BaseModel):
    """Structured response payload returned by GET /api/health."""

    status: Literal["ok"]
    service: str = Field(..., description="Full application name.")
    version: str
    environment: str
    timestamp: datetime = Field(..., description="UTC timestamp of the health check.")
    database: IntegrationStatus
    external_providers: dict[str, IntegrationStatus]
