"""Deterministic synthetic scenes for offline demo / tests.

Clearly labelled SYNTHETIC in every API payload. Values are generated from a
seed derived from location + period, so before/after differences are computed
from arrays exactly like real data -- never hard-coded answers.
"""
from __future__ import annotations
import hashlib
import numpy as np


def _seed(lat: float, lon: float, period_label: str) -> int:
    h = hashlib.sha256(f"{lat:.5f},{lon:.5f},{period_label}".encode()).hexdigest()
    return int(h[:8], 16)


def synthetic_scene(lat: float, lon: float, period_label: str, size: int = 64) -> dict:
    rng = np.random.default_rng(_seed(lat, lon, period_label))
    yy, xx = np.mgrid[0:size, 0:size]
    # Smooth spatial fields (land cover gradient + a water body blob).
    cx, cy = rng.uniform(0.3, 0.7) * size, rng.uniform(0.3, 0.7) * size
    water_radius = rng.uniform(0.12, 0.30) * size
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    water = dist < water_radius
    veg = np.clip(0.75 - 0.5 * (xx / size) + rng.normal(0, 0.05, (size, size)), 0, 1)

    def band(base_water, base_land, noise=0.02):
        arr = np.where(water, base_water, base_land * (0.6 + 0.4 * veg))
        return np.clip(arr + rng.normal(0, noise, (size, size)), 0.001, 1.0)

    scene = {
        "blue": band(0.08, 0.05),
        "green": band(0.10, 0.07),
        "red": band(0.04, 0.06),
        "red_edge": band(0.05, 0.16),
        "nir": band(0.02, 0.38),
        "swir1": band(0.01, 0.22),
        "swir2": band(0.008, 0.14),
        # Sentinel-1 VV in dB: water very dark, land brighter.
        "vv_db": np.where(water, rng.normal(-22, 1.5, (size, size)),
                          rng.normal(-11, 2.0, (size, size))),
    }
    # Simulate a small cloud gap so valid-fraction logic is exercised.
    cloud = (xx - size * 0.85) ** 2 + (yy - size * 0.15) ** 2 < (size * 0.10) ** 2
    for key in scene:
        if key != "vv_db":
            scene[key] = np.where(cloud, np.nan, scene[key])
    return scene
