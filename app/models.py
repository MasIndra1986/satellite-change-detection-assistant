from __future__ import annotations
from datetime import date
from enum import Enum
from pydantic import BaseModel, Field, model_validator


class Indicator(str, Enum):
    mndwi_water_area = "mndwi_water_area"
    sentinel1_flood_area = "sentinel1_flood_area"
    ndvi = "ndvi"
    ndbi = "ndbi"
    dnbr = "dnbr"
    ndti = "ndti"
    ndci = "ndci"


ALL_INDICATORS = list(Indicator)


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Period(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def _order(self):
        if self.end < self.start:
            raise ValueError("period end must be >= start")
        return self


class Zone(BaseModel):
    name: str = Field(min_length=1)
    # Optional GeoJSON-like polygon ring [[lon, lat], ...]; recorded as evidence.
    polygon: list[list[float]] | None = None


class SiteCreate(BaseModel):
    location: Location | None = None
    site_id: str | None = None
    question: str = Field(min_length=3)
    radius_m: int = Field(default=500, ge=50, le=5000)
    period_before: Period | None = None
    period_after: Period | None = None
    event_date: date | None = None
    zones: list[Zone] = []
    indicators: list[Indicator] = ALL_INDICATORS
    language: str = "en"

    @model_validator(mode="after")
    def _need_location_or_site(self):
        if self.location is None and not self.site_id:
            raise ValueError("either location {lat, lon} or site_id is required")
        return self


class AskRequest(BaseModel):
    question: str = Field(min_length=3)
    site_id: str | None = None
    location: Location | None = None
    radius_m: int = Field(default=500, ge=50, le=5000)
    period_before: Period | None = None
    period_after: Period | None = None
    event_date: date | None = None
    zones: list[Zone] = []
    indicators: list[Indicator] = ALL_INDICATORS
    language: str = "en"

    @model_validator(mode="after")
    def _need_location_or_site(self):
        if self.location is None and not self.site_id:
            raise ValueError("either location {lat, lon} or site_id is required")
        return self
