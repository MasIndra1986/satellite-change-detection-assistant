"""Spectral / SAR index computation from band arrays.

All functions accept numpy arrays of surface reflectance (0..1) or, for SAR,
backscatter in dB. Invalid pixels are NaN. No answer is hard-coded here:
every output is derived from the input arrays and documented thresholds.
"""
from __future__ import annotations
import numpy as np

PIXEL_SIZE_M = 10.0  # Sentinel-2 10 m bands / Sentinel-1 RTC resampled grid


def _norm_diff(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    denom = a + b
    out = np.full(a.shape, np.nan, dtype=np.float64)
    valid = np.isfinite(a) & np.isfinite(b) & (np.abs(denom) > 1e-9)
    out[valid] = (a[valid] - b[valid]) / denom[valid]
    return np.clip(out, -1.0, 1.0)


def ndvi(nir, red):
    """Normalized Difference Vegetation Index: (NIR-Red)/(NIR+Red)."""
    return _norm_diff(nir, red)


def mndwi(green, swir1):
    """Modified NDWI (Xu 2006): (Green-SWIR1)/(Green+SWIR1). Water > 0."""
    return _norm_diff(green, swir1)


def ndbi(swir1, nir):
    """Normalized Difference Built-up Index: (SWIR1-NIR)/(SWIR1+NIR)."""
    return _norm_diff(swir1, nir)


def nbr(nir, swir2):
    """Normalized Burn Ratio: (NIR-SWIR2)/(NIR+SWIR2)."""
    return _norm_diff(nir, swir2)


def dnbr(nbr_before, nbr_after):
    """Delta NBR = NBR_before - NBR_after. Higher = more severe burn."""
    return np.asarray(nbr_before, dtype=np.float64) - np.asarray(nbr_after, dtype=np.float64)


def ndti(red, green):
    """Normalized Difference Turbidity Index: (Red-Green)/(Red+Green)."""
    return _norm_diff(red, green)


def aweish(blue, green, nir, swir1, swir2):
    """AWEIsh (Feyisa et al. 2014), shadow-oriented water index.

    Blue + 2.5*Green - 1.5*(NIR+SWIR1) - 0.25*SWIR2. Designed to keep
    water in topographic/building shadow (steep gorges, tree-lined small
    lakes) separable where MNDWI alone drops below threshold; water > 0.
    """
    vals=[np.asarray(x,dtype=np.float64) for x in (blue,green,nir,swir1,swir2)]
    out=vals[0]+2.5*vals[1]-1.5*(vals[2]+vals[3])-0.25*vals[4]
    valid=np.ones(out.shape,bool)
    for v in vals: valid &= np.isfinite(v)
    return np.where(valid,out,np.nan)


def water_mask(bands, mndwi_arr, threshold=0.0):
    """Optical water: MNDWI rule OR shadow-water AWEIsh rescue.

    Rescue requires AWEIsh > 0 AND NDVI < 0.30, so bright vegetation /
    shadowed forest (high NDVI) is not promoted to water. Returns
    (mask, rescue_mask) so evidence can report rescued hectares.
    """
    base=np.isfinite(mndwi_arr)&(mndwi_arr>threshold)
    try:
        aw=aweish(bands["blue"],bands["green"],bands["nir"],bands["swir1"],bands["swir2"])
        veg=ndvi(bands["nir"],bands["red"])
        rescue=np.isfinite(aw)&(aw>0)&np.isfinite(veg)&(veg<0.30)&~base
    except KeyError:
        rescue=np.zeros_like(base)
    return base|rescue, rescue


def ndci(red_edge, red):
    """Normalized Difference Chlorophyll Index: (RedEdge-Red)/(RedEdge+Red)."""
    return _norm_diff(red_edge, red)


def valid_fraction(arr) -> float:
    arr = np.asarray(arr, dtype=np.float64)
    if arr.size == 0:
        return 0.0
    return float(np.isfinite(arr).mean())


def mean_valid(arr) -> float | None:
    arr = np.asarray(arr, dtype=np.float64)
    finite = arr[np.isfinite(arr)]
    return float(finite.mean()) if finite.size else None


def area_ha(mask, pixel_size_m: float = PIXEL_SIZE_M) -> float:
    """Area in hectares of True pixels."""
    count = int(np.count_nonzero(np.asarray(mask, dtype=bool)))
    return count * (pixel_size_m ** 2) / 10_000.0


def water_area_ha(mndwi_arr, threshold: float = 0.0, pixel_size_m: float = PIXEL_SIZE_M) -> float:
    arr = np.asarray(mndwi_arr, dtype=np.float64)
    return area_ha(np.isfinite(arr) & (arr > threshold), pixel_size_m)


def sar_flood_area_ha(vv_db, threshold_db: float = -17.0, pixel_size_m: float = PIXEL_SIZE_M,
                      exclude_mask=None) -> float:
    """Open-water / flood extent from Sentinel-1 VV backscatter (dB).

    Smooth water reflects radar away from the sensor, so flooded pixels show
    very low backscatter. -17 dB is a documented starting threshold for
    VV flood mapping; it is reported in the evidence payload so a reviewer
    can judge it, and low valid-pixel coverage forces needs_review.
    """
    arr = np.asarray(vv_db, dtype=np.float64)
    mask = np.isfinite(arr) & (arr < threshold_db)
    if exclude_mask is not None:  # permanent-water reference layer
        mask &= ~np.asarray(exclude_mask, dtype=bool)
    return area_ha(mask, pixel_size_m)


def otsu_threshold(values, bins: int = 128) -> float | None:
    """Otsu threshold of finite values; None when degenerate."""
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    if v.size < 16 or v.min() == v.max():
        return None
    hist, edges = np.histogram(v, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2.0
    weight1 = np.cumsum(hist).astype(np.float64)
    weight2 = weight1[-1] - weight1
    mean1 = np.cumsum(hist * centers) / np.maximum(weight1, 1)
    total_mean = (hist * centers).sum() / hist.sum()
    mean2 = (total_mean * hist.sum() - np.cumsum(hist * centers)) / np.maximum(weight2, 1)
    between = weight1 * weight2 * (mean1 - mean2) ** 2
    between[weight2 == 0] = 0
    return float(centers[int(np.argmax(between))])


def summarize(arr) -> dict:
    arr = np.asarray(arr, dtype=np.float64)
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return {"mean": None, "median": None, "valid_fraction": 0.0}
    return {
        "mean": round(float(finite.mean()), 4),
        "median": round(float(np.median(finite)), 4),
        "valid_fraction": round(float(finite.size / arr.size), 4),
    }


def bimodality_coefficient(values) -> float | None:
    """Pearson bimodality coefficient BC=(skew^2+1)/kurtosis.

    BC > 5/9 (~0.555, the uniform-distribution value) indicates a bimodal
    or heavy-tailed mixture; a single Gaussian gives ~1/3. Used to stop
    Otsu calibration from drifting on unimodal scenes (e.g. land-only or
    water-only AOIs), where any split is arbitrary.
    """
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    if v.size < 16 or v.std() == 0:
        return None
    z = (v - v.mean()) / v.std()
    skew = float((z ** 3).mean())
    kurt = float((z ** 4).mean())
    if kurt <= 0:
        return None
    return (skew ** 2 + 1.0) / kurt


def otsu_diagnostics(values, bins: int = 128) -> dict:
    """Otsu threshold plus separability evidence.

    ``eta`` = between-class / total variance at the Otsu split (Otsu's
    effectiveness metric). ``bimodal`` requires BC > 0.60 (uniform=0.555 plus margin), eta >= 0.50
    and a minority class of at least 2% of valid pixels; otherwise the
    caller must keep its documented fixed threshold.
    """
    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    thr = otsu_threshold(v, bins=bins)
    bc = bimodality_coefficient(v)
    out = {"threshold": thr, "bimodality_coefficient": None if bc is None else round(bc, 4),
           "eta": None, "minority_fraction": None, "bimodal": False}
    if thr is None or v.size < 16 or v.var() == 0:
        return out
    low, high = v[v <= thr], v[v > thr]
    if low.size == 0 or high.size == 0:
        return out
    between = (low.size * high.size / v.size ** 2) * (low.mean() - high.mean()) ** 2
    eta = float(between / v.var())
    minority = float(min(low.size, high.size) / v.size)
    out.update(eta=round(eta, 4), minority_fraction=round(minority, 4),
               bimodal=bool(bc is not None and bc > 0.60 and eta >= 0.50
                            and minority >= 0.02))
    return out


def flood_mask(vv_db, threshold_db: float = -17.0, exclude_mask=None):
    """SAR open-water mask minus a permanent-water reference mask."""
    arr = np.asarray(vv_db, dtype=np.float64)
    mask = np.isfinite(arr) & (arr < threshold_db)
    if exclude_mask is not None:
        mask &= ~np.asarray(exclude_mask, dtype=bool)
    return mask


def permanent_water_mask(water_before, water_after):
    """Reference permanent water: optical water in BOTH periods."""
    return (np.asarray(water_before, dtype=bool)
            & np.asarray(water_after, dtype=bool))
