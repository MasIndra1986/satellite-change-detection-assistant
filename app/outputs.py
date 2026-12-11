"""Deliverable outputs: COG, GeoJSON, PNG before/after chips, JSONL.

All artefacts derive from the computed arrays of an analysis record; the
georeferencing is the AOI bbox in EPSG:4326 (grid rows north->south).
"""
from __future__ import annotations
import json
from pathlib import Path
import numpy as np


def _transform(bbox, width, height):
    from rasterio.transform import from_bounds
    return from_bounds(bbox[0], bbox[1], bbox[2], bbox[3], width, height)


def write_cog(array, bbox, path, description=""):
    """Write a float32 Cloud-Optimized GeoTIFF (tiled + overviews)."""
    import rasterio
    arr = np.asarray(array, dtype=np.float32)
    profile = {
        "driver": "GTiff", "dtype": "float32", "count": 1,
        "height": arr.shape[0], "width": arr.shape[1],
        "crs": "EPSG:4326", "transform": _transform(bbox, arr.shape[1], arr.shape[0]),
        "nodata": float("nan"), "tiled": True, "blockxsize": 256,
        "blockysize": 256, "compress": "deflate",
    }
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(arr, 1)
        if description:
            dst.set_band_description(1, description)
        dst.build_overviews([2, 4], rasterio.enums.Resampling.average)
        dst.update_tags(ns="rio_overview", resampling="average")
    return str(path)


def water_geojson(water_mask, bbox):
    """Polygonize a water mask to a GeoJSON FeatureCollection (EPSG:4326)."""
    from rasterio.features import shapes
    mask = np.asarray(water_mask, dtype=bool)
    transform = _transform(bbox, mask.shape[1], mask.shape[0])
    features = []
    for geom, value in shapes(mask.astype(np.uint8), mask=mask,
                              transform=transform):
        if value == 1:
            features.append({"type": "Feature", "geometry": geom,
                             "properties": {"class": "water"}})
    return {"type": "FeatureCollection", "features": features}


def _chip_rgb(bands, water=None):
    """False-colour chip (NIR, Red, Green) stretched 2-98th percentile.

    Cloud/shadow-masked (NaN) pixels render mid-grey, never black, so
    masked cloud cannot be mistaken for water. Detected water pixels
    are overlaid blue when a water mask is supplied.
    """
    chans = []
    valid = None
    for name in ("nir", "red", "green"):
        arr = np.asarray(bands.get(name, np.zeros((8, 8))), dtype=np.float64)
        finite = arr[np.isfinite(arr)]
        if finite.size:
            lo, hi = np.percentile(finite, [2, 98])
            scaled = np.clip((arr - lo) / max(hi - lo, 1e-9), 0, 1)
        else:
            scaled = np.zeros_like(arr)
        chans.append(scaled)
        valid = np.isfinite(arr) if valid is None else valid & np.isfinite(arr)
    rgb = np.dstack(chans) * 255
    rgb[~valid] = (175, 175, 175)
    if water is not None:
        mask = np.asarray(water, dtype=bool)
        if mask.shape == rgb.shape[:2]:
            rgb[mask] = (0, 110, 255)
    return rgb.astype(np.uint8)


def write_png_chip(bands_before, bands_after, path,
                   water_before=None, water_after=None):
    """Side-by-side before/after PNG chip (grey = cloud-masked, blue = water)."""
    from PIL import Image
    before = _chip_rgb(bands_before, water_before)
    after = _chip_rgb(bands_after, water_after)
    h = max(before.shape[0], after.shape[0])
    def pad(a):
        return np.pad(a, ((0, h - a.shape[0]), (0, 0), (0, 0)))
    combined = np.hstack([pad(before), np.full((h, 4, 3), 255, np.uint8), pad(after)])
    Image.fromarray(combined).save(path)
    return str(path)


def write_outputs(record, outdir):
    """Write all artefacts for a record; returns {kind: path}."""
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    bbox = record["bbox"]
    arrays = record["arrays"]
    written = {}
    written["mndwi_before_cog"] = write_cog(
        arrays["mndwi_before"], bbox, out / "mndwi_before.tif", "MNDWI before")
    written["mndwi_after_cog"] = write_cog(
        arrays["mndwi_after"], bbox, out / "mndwi_after.tif", "MNDWI after")
    for label in ("before", "after"):
        gj = water_geojson(arrays[f"water_{label}"], bbox)
        p = out / f"water_{label}.geojson"
        p.write_text(json.dumps(gj))
        written[f"water_{label}_geojson"] = str(p)
    written["before_after_png"] = write_png_chip(
        arrays["bands_before"], arrays["bands_after"], out / "before_after.png",
        arrays.get("water_before"), arrays.get("water_after"))
    p = out / "answers.jsonl"
    with p.open("w") as fh:
        fh.write(json.dumps({
            "site_id": record["site_id"], "question": record["question"],
            "indicators": record["indicators"],
            "barrier": record.get("barrier"),
            "data_source": record["evidence"]["data_source"],
            "needs_review": record["evidence"]["needs_review"],
        }) + "\n")
    written["answers_jsonl"] = str(p)
    return written
