"""Real raster access via Microsoft Planetary Computer.

STAC search is public. Asset hrefs point at Azure Blob containers; read
access is granted by the public SAS token endpoint
``/api/sas/v1/token/{account}/{container}`` (no personal credentials).
AOI windows are read with rasterio (HTTP range reads on the COGs) and
resampled onto a common square grid covering ``2*radius_m`` so every band
of a period shares one geometry. Multi-scene periods are median-composited.
Any failure raises / returns None so the caller can fall back to the
clearly-labelled synthetic demo scenes.
"""
from __future__ import annotations
import math
import os
import re
import threading
import time
import numpy as np

STAC_SEARCH = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
SAS_TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{account}/{container}"
_BLOB_RE = re.compile(r"https://([^.]+)\.blob\.core\.windows\.net/([^/]+)/")

# Sentinel-2 L2A asset -> internal band name
S2_BANDS = {"B02": "blue", "B03": "green", "B04": "red", "B05": "red_edge",
            "B08": "nir", "B11": "swir1", "B12": "swir2"}
# SCL classes treated as invalid: no-data, saturated, cloud shadow,
# cloud medium/high, thin cirrus, snow.
SCL_INVALID = (0, 1, 3, 8, 9, 10, 11)

_token_cache: dict[tuple[str, str], tuple[str, float]] = {}
_composite_cache: dict[tuple, tuple] = {}
# Bound concurrent COG reads across all nesting levels (periods x scenes
# x bands); unbounded fan-out makes GDAL/HTTP reads fail en masse.
_READ_SEM = threading.Semaphore(12)


def offline() -> bool:
    return os.environ.get("SATASSIST_OFFLINE", "").lower() in ("1", "true", "yes")


def _client(timeout=20.0):
    import httpx
    # Some sandboxes export a NO_PROXY pattern httpx cannot parse; clear it
    # for client construction only, then restore the environment.
    saved = {k: os.environ.pop(k) for k in ("NO_PROXY", "no_proxy") if k in os.environ}
    try:
        return httpx.Client(timeout=timeout)
    finally:
        os.environ.update(saved)


def sign_href(href: str) -> str:
    """Append a Planetary Computer SAS token to an Azure Blob href."""
    m = _BLOB_RE.match(href)
    if not m:
        return href
    account, container = m.group(1), m.group(2)
    now = time.time()
    cached = _token_cache.get((account, container))
    if cached and cached[1] > now + 60:
        token = cached[0]
    else:
        with _client() as client:
            resp = client.get(SAS_TOKEN.format(account=account, container=container))
        resp.raise_for_status()
        payload = resp.json()
        token = payload["token"]
        _token_cache[(account, container)] = (token, now + 1800)
    sep = "&" if "?" in href else "?"
    return f"{href}{sep}{token}"


def bbox_for(lat: float, lon: float, radius_m: int) -> list[float]:
    dlat = radius_m / 111_320.0
    dlon = radius_m / (111_320.0 * max(math.cos(math.radians(lat)), 0.01))
    return [lon - dlon, lat - dlat, lon + dlon, lat + dlat]


def grid_size(radius_m: int) -> int:
    """Common-grid edge in pixels: ~10 m/px, clamped for speed/memory."""
    return int(min(512, max(32, round(2 * radius_m / 10.0))))


def search_items(collection, lat, lon, radius_m, period, limit=5,
                 max_cloud=None, timeout=20.0):
    """STAC items (with assets) intersecting the AOI; [] on failure."""
    body = {
        "collections": [collection],
        "bbox": bbox_for(lat, lon, radius_m),
        "limit": limit,
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    }
    if period is not None:
        body["datetime"] = (f"{period.start.isoformat()}T00:00:00Z/"
                            f"{period.end.isoformat()}T23:59:59Z")
    if max_cloud is not None:
        body["query"] = {"eo:cloud_cover": {"lt": max_cloud}}
    with _client(timeout) as client:
        resp = client.post(STAC_SEARCH, json=body)
    resp.raise_for_status()
    return resp.json().get("features", [])


def read_aoi(href, lat, lon, radius_m, size, scale=1.0, offset=0.0):
    """Read one COG band clipped to the AOI, resampled to size x size.

    Returns float64 array with NaN for nodata / outside coverage.
    """
    with _READ_SEM:
        return _read_aoi_locked(href, lat, lon, radius_m, size, scale, offset)


def _read_aoi_locked(href, lat, lon, radius_m, size, scale=1.0, offset=0.0):
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import transform_bounds
    from rasterio.windows import from_bounds
    bbox = bbox_for(lat, lon, radius_m)
    gdal_opts = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", VSI_CACHE="TRUE", VSI_CACHE_SIZE=67108864, GDAL_CACHEMAX=256,
                     CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.tiff,.TIF,.TIFF,.jp2",
                     GDAL_HTTP_TIMEOUT="30")
    ca = os.environ.get("SSL_CERT_FILE") or os.environ.get("GDAL_CURL_CA_BUNDLE")
    if ca and os.path.exists(ca):
        gdal_opts["GDAL_CURL_CA_BUNDLE"] = ca
    env = rasterio.Env(**gdal_opts)
    with env, rasterio.open(sign_href(href)) as src:
        bounds = transform_bounds("EPSG:4326", src.crs, *bbox, densify_pts=21)
        window = from_bounds(*bounds, transform=src.transform)
        data = src.read(1, window=window, out_shape=(size, size),
                        resampling=Resampling.bilinear, boundless=True,
                        fill_value=src.nodata if src.nodata is not None else 0)
        nodata = src.nodata
    arr = data.astype(np.float64)
    if nodata is not None:
        arr[arr == nodata] = np.nan
    arr = arr * scale + offset
    return arr


def s2_offset(item) -> float:
    """Radiometric offset: -0.1 only from processing baseline 04.00
    (2022-01-25) onward; older L2A scenes have no offset. Applying it
    unconditionally saturates indices on pre-2022 imagery."""
    try:
        baseline = float(item["properties"].get("s2:processing_baseline", 0))
    except (TypeError, ValueError):
        baseline = 0.0
    return -0.1 if baseline >= 4.0 else 0.0


def _s2_scene_bands(item, lat, lon, radius_m, size):
    assets = item["assets"]
    from concurrent.futures import ThreadPoolExecutor
    def _read(pair):
        asset, name = pair
        meta = (assets[asset].get("raster:bands") or [{}])[0]
        return name, read_aoi(assets[asset]["href"], lat, lon, radius_m, size,
                              scale=meta.get("scale", 0.0001),
                              offset=meta.get("offset", s2_offset(item)))
    with ThreadPoolExecutor(max_workers=8) as pool:
        bands = dict(pool.map(_read, S2_BANDS.items()))
    if "SCL" in assets:
        scl = read_aoi(assets["SCL"]["href"], lat, lon, radius_m, size)
        invalid = np.isin(scl, SCL_INVALID) | ~np.isfinite(scl)
        for name in bands:
            bands[name] = np.where(invalid, np.nan, bands[name])
    for name in bands:  # reflectance sanity: clip, keep NaN
        bands[name] = np.clip(bands[name], -0.1, 1.5)
    return bands


def _s1_scene_vv_db(item, lat, lon, radius_m, size):
    href = item["assets"]["vv"]["href"]
    linear = read_aoi(href, lat, lon, radius_m, size)
    with np.errstate(divide="ignore", invalid="ignore"):
        db = 10.0 * np.log10(np.where(linear > 0, linear, np.nan))
    return db


def median_composite(scenes: list[dict]) -> dict:
    """Per-band nanmedian across scenes (all same grid)."""
    if not scenes:
        return {}
    out = {}
    for name in scenes[0]:
        stack = np.stack([s[name] for s in scenes])
        with np.errstate(invalid="ignore"):
            out[name] = np.nanmedian(stack, axis=0)
    return out


def _s2_composite(lat, lon, radius_m, period, size, max_s2):
    items = search_items("sentinel-2-l2a", lat, lon, radius_m, period,
                         limit=max_s2 * 2, max_cloud=60)
    def _contains(f):
        b = f.get("bbox") or [0, 0, 0, 0]
        return b[0] <= lon <= b[2] and b[1] <= lat <= b[3]
    items = [f for f in items if _contains(f)] or items
    items.sort(key=lambda f: f["properties"].get("eo:cloud_cover", 100))
    chosen = items[:max_s2]
    from concurrent.futures import ThreadPoolExecutor
    def _one(item):
        for attempt in range(2):
            try:
                return item, _s2_scene_bands(item, lat, lon, radius_m, size)
            except Exception:
                if attempt == 1:
                    return item, None
    scenes, meta = [], []
    with ThreadPoolExecutor(max_workers=max(1, len(chosen))) as pool:
        for item, bands in pool.map(_one, chosen):
            if bands is not None:
                scenes.append(bands)
                meta.append({"id": item["id"],
                             "datetime": item["properties"].get("datetime"),
                             "cloud_cover": item["properties"].get("eo:cloud_cover")})
    return (median_composite(scenes) if scenes else {}), meta


def _s1_composite(lat, lon, radius_m, period, size, max_s1):
    items = search_items("sentinel-1-rtc", lat, lon, radius_m, period,
                         limit=max_s1)
    from concurrent.futures import ThreadPoolExecutor
    def _one(item):
        for attempt in range(2):
            try:
                return item, {"vv_db": _s1_scene_vv_db(item, lat, lon, radius_m, size)}
            except Exception:
                if attempt == 1:
                    return item, None
    scenes, meta = [], []
    with ThreadPoolExecutor(max_workers=max(1, len(items))) as pool:
        for item, bands in pool.map(_one, items):
            if bands is not None:
                scenes.append(bands)
                meta.append({"id": item["id"],
                             "datetime": item["properties"].get("datetime")})
    return (median_composite(scenes) if scenes else {}), meta


def composite_period(lat, lon, radius_m, period, max_s2=3, max_s1=2):
    """Real before/after band composite for one period, or None.

    Returns (bands, meta). bands keys match synthetic_scene() so the rest
    of the pipeline is identical for real and demo data. Results are
    cached in memory: a repeat (cached) two-period question reuses the
    composites instead of re-reading COGs.
    """
    if offline():
        return None
    key = (round(lat, 5), round(lon, 5), radius_m,
           period.start.isoformat() if period else None,
           period.end.isoformat() if period else None, max_s2, max_s1)
    if key in _composite_cache:
        return _composite_cache[key]
    size = grid_size(radius_m)
    meta = {"sentinel-2-l2a": [], "sentinel-1-rtc": [], "grid_size": size,
            "pixel_size_m": round(2 * radius_m / size, 3)}
    bands: dict = {}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_s2 = pool.submit(_s2_composite, lat, lon, radius_m, period, size, max_s2)
        fut_s1 = pool.submit(_s1_composite, lat, lon, radius_m, period, size, max_s1)
        for fut, meta_key in ((fut_s2, "sentinel-2-l2a"), (fut_s1, "sentinel-1-rtc")):
            try:
                comp, comp_meta = fut.result()
                bands.update(comp)
                meta[meta_key] = comp_meta
            except Exception:
                pass
    if "green" not in bands and "vv_db" not in bands:
        return None
    result = (bands, meta)
    _composite_cache[key] = result
    return result
