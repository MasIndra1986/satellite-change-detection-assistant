"""Microsoft Planetary Computer STAC search (public, no credentials for search).

Search endpoint is open. Asset download requires SAS signing; when signing or
raster access is unavailable the service falls back to clearly-labelled
synthetic scenes and records that fact in the evidence payload.
"""
from __future__ import annotations
import math
import os

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"


def bbox_for(lat: float, lon: float, radius_m: int) -> list[float]:
    dlat = radius_m / 111_320.0
    dlon = radius_m / (111_320.0 * max(math.cos(math.radians(lat)), 0.01))
    return [lon - dlon, lat - dlat, lon + dlon, lat + dlat]


def search_scenes(lat, lon, radius_m, period, collection, limit=5, timeout=8.0):
    """Return list of scene metadata dicts; [] on any failure (offline-safe)."""
    try:
        import httpx
        body = {
            "collections": [collection],
            "bbox": bbox_for(lat, lon, radius_m),
            "limit": limit,
            "sortby": [{"field": "properties.datetime", "direction": "desc"}],
        }
        if period is not None:
            body["datetime"] = f"{period.start.isoformat()}T00:00:00Z/{period.end.isoformat()}T23:59:59Z"
        # Some sandboxes export a NO_PROXY pattern httpx cannot parse; clear
        # it for client construction only, then restore the environment.
        saved = {k: os.environ.pop(k) for k in ("NO_PROXY", "no_proxy") if k in os.environ}
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(STAC_SEARCH, json=body)
        finally:
            os.environ.update(saved)
        resp.raise_for_status()
        features = resp.json().get("features", [])
        scenes = []
        for f in features:
            props = f.get("properties", {})
            scenes.append({
                "id": f.get("id"),
                "collection": collection,
                "datetime": props.get("datetime"),
                "cloud_cover": props.get("eo:cloud_cover"),
                "platform": props.get("platform"),
            })
        return scenes
    except Exception:
        return []
