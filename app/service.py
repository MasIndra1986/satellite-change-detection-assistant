"""Evidence-first site analysis service.

Flow: resolve location -> per period, try a real Planetary Computer
Sentinel-2 L2A / Sentinel-1 RTC median composite (SAS-signed COG window
reads clipped to the AOI); on any failure fall back to clearly-labelled
synthetic demo scenes -> compute indicators from band arrays with
site-calibrated (Otsu, clamped) thresholds -> zone aggregation + river
barrier assessment -> derive answers ONLY from computed deltas.
Insufficient valid data => Uncertain + needs_review. No hard-coded answers.
"""
from __future__ import annotations
import hashlib
import threading
import time
import numpy as np
from . import indices as ix
from .barrier import assess_barrier, observation_from_water_mask
from .models import Indicator
from .raster import bbox_for, composite_period, grid_size
from .synthetic import synthetic_scene

MIN_VALID_FRACTION = 0.60
WATER_THRESHOLD = 0.0
SAR_FLOOD_THRESHOLD_DB = -17.0
MNDWI_CAL_RANGE = (-0.10, 0.30)
SAR_CAL_RANGE_DB = (-20.0, -14.0)

_sites: dict[str, dict] = {}
_result_cache: dict[str, dict] = {}
_lock = threading.Lock()


def _site_key(req) -> str:
    if req.site_id:
        return req.site_id
    raw = f"{req.location.lat:.5f},{req.location.lon:.5f},{req.radius_m}"
    return "site-" + hashlib.sha256(raw.encode()).hexdigest()[:12]


def _period_label(period, fallback):
    return f"{period.start}..{period.end}" if period else fallback


def _period_bands(req, period, fallback_label):
    lat = req.location.lat if req.location else 0.0
    lon = req.location.lon if req.location else 0.0
    if req.location is not None:
        real = composite_period(lat, lon, req.radius_m, period)
        if real is not None:
            bands, meta = real
            synth = synthetic_scene(lat, lon, _period_label(period, fallback_label),
                                    size=meta["grid_size"])
            missing = [k for k in synth if k not in bands]
            for k in missing:
                bands[k] = synth[k]
            meta["synthetic_filled_bands"] = missing
            return bands, meta, ("real" if not missing else "partial")
    bands = synthetic_scene(lat, lon, _period_label(period, fallback_label),
                            size=grid_size(req.radius_m))
    meta = {"sentinel-2-l2a": [], "sentinel-1-rtc": [],
            "grid_size": int(next(iter(bands.values())).shape[0]),
            "pixel_size_m": round(2 * req.radius_m / 64, 3),
            "synthetic_filled_bands": sorted(bands)}
    return bands, meta, "synthetic"


def calibrate_threshold(values, fixed, clamp_range):
    """Otsu-calibrate only on demonstrably bimodal scenes.

    On unimodal scenes (land-only / water-only / uniform backscatter) an
    Otsu split is arbitrary and would drift the threshold, so the
    documented fixed threshold is kept and the diagnostics are reported.
    """
    diag = ix.otsu_diagnostics(values)
    if diag["threshold"] is None:
        return fixed, "fixed (Otsu degenerate)"
    if not diag["bimodal"]:
        return fixed, (f"fixed {fixed} (scene not bimodal: BC="
                       f"{diag['bimodality_coefficient']}, eta={diag['eta']}, "
                       f"minority={diag['minority_fraction']}; Otsu "
                       f"{diag['threshold']:.4f} rejected)")
    clamped = min(max(diag["threshold"], clamp_range[0]), clamp_range[1])
    return round(float(clamped), 4), (f"Otsu {diag['threshold']:.4f} clamped to "
                                      f"{clamp_range} (bimodal: BC="
                                      f"{diag['bimodality_coefficient']}, "
                                      f"eta={diag['eta']})")


def _index_maps(bands):
    return {
        "mndwi": ix.mndwi(bands["green"], bands["swir1"]),
        "ndvi": ix.ndvi(bands["nir"], bands["red"]),
        "ndbi": ix.ndbi(bands["swir1"], bands["nir"]),
        "nbr": ix.nbr(bands["nir"], bands["swir2"]),
        "ndti": ix.ndti(bands["red"], bands["green"]),
        "ndci": ix.ndci(bands["red_edge"], bands["red"]),
    }


def zone_mask(polygon, bbox, shape):
    h, w = shape
    xs = bbox[0] + (np.arange(w) + 0.5) * (bbox[2] - bbox[0]) / w
    ys = bbox[3] - (np.arange(h) + 0.5) * (bbox[3] - bbox[1]) / h
    xx, yy = np.meshgrid(xs, ys)
    ring = np.asarray(polygon, dtype=float)
    inside = np.zeros(shape, dtype=bool)
    for i in range(len(ring)):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % len(ring)]
        if y1 == y2:
            continue
        inside ^= ((y1 > yy) != (y2 > yy)) & (
            xx < (x2 - x1) * (yy - y1) / (y2 - y1) + x1)
    return inside


def _zone_aggregation(req, bbox, water_before, water_after, pixel_m):
    zones, masks = {}, {}
    for zone in req.zones:
        if zone.polygon and len(zone.polygon) >= 3:
            mask = zone_mask(zone.polygon, bbox, water_before.shape)
        else:
            mask = np.ones(water_before.shape, dtype=bool)
        masks[zone.name] = mask
        b = round(ix.area_ha(water_before & mask, pixel_m), 4)
        a = round(ix.area_ha(water_after & mask, pixel_m), 4)
        zones[zone.name] = {
            "water_area_before_ha": b, "water_area_after_ha": a,
            "water_area_delta_ha": round(a - b, 4),
            "geometry": "polygon" if zone.polygon else "whole_aoi (no polygon supplied)",
        }
    return zones, masks


def _request_key(req) -> str:
    raw = req.model_dump_json()
    return hashlib.sha256(raw.encode()).hexdigest()


def _osm_reach(req, bbox, shape, water_before, water_after, pixel_m):
    """OSM reach masks (distance-to-centreline) + zone summary, or Nones.

    Falls back (None masks -> labelled proxy) when a reach mask covers
    <1% of the AOI: a degenerate centreline must not manufacture a
    dry-downstream impoundment ratio.
    """
    zone_names = [z.name.lower() for z in req.zones]
    if (req.location is None or any("upstream" in n for n in zone_names)
            or any("downstream" in n for n in zone_names)):
        return None, None, None, {}
    from .reach import fetch_reaches, reach_masks
    reach = fetch_reaches(req.location.lat, req.location.lon, req.radius_m)
    if not reach:
        return None, None, None, {}
    up, down = reach_masks(reach, bbox, shape, req.location.lat, req.location.lon)
    meta = {k: v for k, v in reach.items()
            if not k.endswith(("_polygon", "_polyline_m"))}
    if up is None or up.mean() < 0.01 or down.mean() < 0.01:
        meta["reach_fallback"] = "degenerate reach mask (<1% AOI); proxy split used"
        return meta, None, None, {}
    meta["upstream_mask_fraction"] = round(float(up.mean()), 4)
    meta["downstream_mask_fraction"] = round(float(down.mean()), 4)
    meta["rasterization"] = "distance_to_centreline"
    zones = {}
    for name, mask in (("upstream_reach", up), ("downstream_reach", down)):
        b = round(ix.area_ha(water_before & mask, pixel_m), 4)
        a = round(ix.area_ha(water_after & mask, pixel_m), 4)
        zones[name] = {"water_area_before_ha": b, "water_area_after_ha": a,
                       "water_area_delta_ha": round(a-b, 4),
                       "geometry": "osm_centreline_distance_buffer"}
    return meta, up, down, zones


def create_site(req) -> dict:
    cache_key = _request_key(req)
    with _lock:
        cached = _result_cache.get(cache_key)
    if cached is not None:
        return cached
    started = time.time()
    site_id = _site_key(req)
    lat = req.location.lat if req.location else None
    lon = req.location.lon if req.location else None
    bbox = bbox_for(lat or 0.0, lon or 0.0, req.radius_m)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_b = pool.submit(_period_bands, req, req.period_before, "before")
        fut_a = pool.submit(_period_bands, req, req.period_after, "after")
        before, meta_b, real_b = fut_b.result()
        after, meta_a, real_a = fut_a.result()
    if before["green"].shape != after["green"].shape:
        size = min(before["green"].shape[0], after["green"].shape[0])
        def _cc(d):
            return {k: v[(v.shape[0]-size)//2:(v.shape[0]-size)//2+size,
                         (v.shape[1]-size)//2:(v.shape[1]-size)//2+size]
                    for k, v in d.items()}
        before, after = _cc(before), _cc(after)
    pixel_m = float(meta_b["pixel_size_m"]) if real_b != "synthetic" else float(meta_a["pixel_size_m"])
    idx_b, idx_a = _index_maps(before), _index_maps(after)
    dnbr_arr = ix.dnbr(idx_b["nbr"], idx_a["nbr"])
    mndwi_thr, mndwi_cal = calibrate_threshold(
        np.concatenate([idx_b["mndwi"].ravel(), idx_a["mndwi"].ravel()]),
        WATER_THRESHOLD, MNDWI_CAL_RANGE)
    sar_thr, sar_cal = calibrate_threshold(
        np.concatenate([before["vv_db"].ravel(), after["vv_db"].ravel()]),
        SAR_FLOOD_THRESHOLD_DB, SAR_CAL_RANGE_DB)
    water_b, rescue_b = ix.water_mask(before, idx_b["mndwi"], mndwi_thr)
    water_a, rescue_a = ix.water_mask(after, idx_a["mndwi"], mndwi_thr)

    def entry(name, before_val, after_val, unit, valid_fraction):
        delta = None
        if before_val is not None and after_val is not None:
            delta = round(after_val - before_val, 4)
        return {"indicator": name, "unit": unit,
                "before": None if before_val is None else round(before_val, 4),
                "after": None if after_val is None else round(after_val, 4),
                "delta": delta, "valid_fraction": round(valid_fraction, 4),
                "status": "ok" if valid_fraction >= MIN_VALID_FRACTION else "insufficient_data"}

    results, wanted = {}, set(req.indicators)
    if Indicator.mndwi_water_area in wanted:
        results["mndwi_water_area"] = entry(
            "mndwi_water_area", ix.area_ha(water_b, pixel_m),
            ix.area_ha(water_a, pixel_m), "ha",
            min(ix.valid_fraction(idx_b["mndwi"]), ix.valid_fraction(idx_a["mndwi"])))
    permanent_water = ix.permanent_water_mask(water_b, water_a)
    permanent_ha = round(ix.area_ha(permanent_water, pixel_m), 4)
    if Indicator.sentinel1_flood_area in wanted:
        # Specification: Sentinel-1 flood area MINUS permanent water
        # (reference layer = optical MNDWI water in both periods).
        flood_entry = entry(
            "sentinel1_flood_area",
            ix.sar_flood_area_ha(before["vv_db"], sar_thr, pixel_m,
                                 exclude_mask=permanent_water),
            ix.sar_flood_area_ha(after["vv_db"], sar_thr, pixel_m,
                                 exclude_mask=permanent_water), "ha",
            0.0 if "vv_db" in (meta_b.get("synthetic_filled_bands", []) +
                               meta_a.get("synthetic_filled_bands", []))
            else min(ix.valid_fraction(before["vv_db"]),
                     ix.valid_fraction(after["vv_db"])))
        flood_entry["gross_sar_water_before_ha"] = round(
            ix.sar_flood_area_ha(before["vv_db"], sar_thr, pixel_m), 4)
        flood_entry["gross_sar_water_after_ha"] = round(
            ix.sar_flood_area_ha(after["vv_db"], sar_thr, pixel_m), 4)
        flood_entry["permanent_water_excluded_ha"] = permanent_ha
        results["sentinel1_flood_area"] = flood_entry
    for key, ind in [("ndvi", Indicator.ndvi), ("ndbi", Indicator.ndbi),
                     ("ndti", Indicator.ndti), ("ndci", Indicator.ndci)]:
        if ind in wanted:
            results[key] = entry(key, ix.mean_valid(idx_b[key]), ix.mean_valid(idx_a[key]),
                                 "index", min(ix.valid_fraction(idx_b[key]),
                                              ix.valid_fraction(idx_a[key])))
    if Indicator.dnbr in wanted:
        results["dnbr"] = entry("dnbr", 0.0, ix.mean_valid(dnbr_arr), "index",
                                ix.valid_fraction(dnbr_arr))
    zones, zone_masks = _zone_aggregation(req, bbox, water_b, water_a, pixel_m)
    reach_meta, osm_up, osm_down, reach_zones = _osm_reach(
        req, bbox, water_b.shape, water_b, water_a, pixel_m)
    zones.update(reach_zones)
    up_mask = osm_up if osm_up is not None else next(
        (m for n, m in zone_masks.items() if "upstream" in n.lower()), None)
    down_mask = osm_down if osm_down is not None else next(
        (m for n, m in zone_masks.items() if "downstream" in n.lower()), None)
    observations = [
        observation_from_water_mask(water_b, np.isfinite(idx_b["mndwi"]),
            _period_label(req.period_before, "before"), pixel_m, up_mask, down_mask),
        observation_from_water_mask(water_a, np.isfinite(idx_a["mndwi"]),
            _period_label(req.period_after, "after"), pixel_m, up_mask, down_mask),
    ]
    barrier = assess_barrier(observations)
    insufficient = [k for k, v in results.items() if v["status"] != "ok"]
    if real_b == "real" and real_a == "real":
        data_source = ("REAL Sentinel-2 L2A + Sentinel-1 RTC median composites "
                       "via Microsoft Planetary Computer (SAS-signed COG reads)")
    elif "synthetic" not in (real_b, real_a) or "partial" in (real_b, real_a):
        data_source = ("PARTIAL REAL composite; missing bands/period filled with "
                       "labelled SYNTHETIC_DEMO arrays (see synthetic_filled_bands)")
    else:
        data_source = ("SYNTHETIC_DEMO (labelled; real raster access unavailable "
                       "or offline mode)")
    evidence = {
        "site_id": site_id, "location": {"lat": lat, "lon": lon}, "bbox": bbox,
        "radius_m": req.radius_m,
        "event_date": req.event_date.isoformat() if req.event_date else None,
        "zones": zones, "reach": reach_meta, "data_source": data_source,
        "scenes": {"before": meta_b, "after": meta_a},
        "method": {
            "mndwi": f"(Green-SWIR1)/(Green+SWIR1), water where MNDWI > {mndwi_thr} "
                     f"OR AWEIsh>0 with NDVI<0.30 (shadow-water rescue, "
                     f"{round(ix.area_ha(rescue_b, pixel_m),4)} ha before / "
                     f"{round(ix.area_ha(rescue_a, pixel_m),4)} ha after)",
            "mndwi_threshold_calibration": mndwi_cal,
            "sentinel1_flood": (f"VV backscatter < {sar_thr} dB minus permanent "
                                f"water reference layer (MNDWI water in both "
                                f"periods, {permanent_ha} ha excluded)"),
            "sar_threshold_calibration": sar_cal,
            "ndvi": "(NIR-Red)/(NIR+Red)", "ndbi": "(SWIR1-NIR)/(SWIR1+NIR)",
            "dnbr": "NBR_before - NBR_after, NBR=(NIR-SWIR2)/(NIR+SWIR2)",
            "ndti": "(Red-Green)/(Red+Green)", "ndci": "(RedEdge-Red)/(RedEdge+Red)",
            "compositing": "per-band nanmedian of up to 3 Sentinel-2 (cloud<60%) "
                           "and 2 Sentinel-1 scenes per period; SCL cloud/shadow "
                           "classes masked to NaN",
            "pixel_size_m": pixel_m, "min_valid_fraction": MIN_VALID_FRACTION,
        },
        "limitations": [
            "Thresholds are Otsu-calibrated within documented clamps, not "
            "validated against ground truth for this site.",
            "Barrier reach split is a principal-axis proxy unless upstream/"
            "downstream zone polygons are supplied.",
            "Association in time is not proof of causality (see barrier.causality).",
        ],
        "needs_review": bool(insufficient) or barrier["needs_review"],
        "insufficient_indicators": insufficient,
    }
    record = {"site_id": site_id, "question": req.question, "language": req.language,
              "indicators": results, "evidence": evidence, "barrier": barrier,
              "bbox": bbox,
              "arrays": {"bands_before": before, "bands_after": after,
                         "mndwi_before": idx_b["mndwi"], "mndwi_after": idx_a["mndwi"],
                         "water_before": water_b, "water_after": water_a}}
    record["evidence"]["compute_seconds"] = round(time.time() - started, 2)
    with _lock:
        _sites[site_id] = record
        _result_cache[cache_key] = record
    return record


def get_site(site_id: str) -> dict | None:
    with _lock:
        return _sites.get(site_id)


_TOPIC_KEYS = [
    (("flood", "water", "banjir", "air"), ["mndwi_water_area", "sentinel1_flood_area"]),
    (("vegetation", "green", "crop", "vegetasi", "tanaman"), ["ndvi", "ndci"]),
    (("burn", "fire", "kebakaran", "terbakar"), ["dnbr"]),
    (("urban", "built", "building", "bangunan", "perkotaan"), ["ndbi"]),
    (("turbid", "algae", "chlorophyll", "keruh", "alga"), ["ndti", "ndci"]),
]
_BARRIER_WORDS = ("barrier", "dam", "weir", "bendungan", "penghalang")


def answer_question(record: dict, question: str, language: str = "en") -> dict:
    indicators = record["indicators"]
    q = question.lower()
    if any(w in q for w in _BARRIER_WORDS):
        b = record["barrier"]
        if b["status"] == "Uncertain":
            answer = "Uncertain"
        else:
            answer = f"Barrier status: {b['status']}."
            if b["removal_window"]:
                answer += (f" Removal window: after {b['removal_window']['after']}, "
                           f"before or on {b['removal_window']['before_or_on']}.")
        return {"answer": answer, "needs_review": b["needs_review"],
                "barrier": b, "evidence": record["evidence"],
                "indicators_used": ["mndwi_water_area"]}
    keys: list[str] = []
    for words, mapped in _TOPIC_KEYS:
        if any(w in q for w in words):
            keys.extend(k for k in mapped if k in indicators and k not in keys)
    if not keys:
        keys = list(indicators.keys())
    usable = [k for k in keys if indicators[k]["status"] == "ok" and indicators[k]["delta"] is not None]
    if not usable:
        return {"answer": "Uncertain", "needs_review": True,
                "reason": "Insufficient valid satellite evidence for the requested indicators/periods.",
                "evidence": record["evidence"], "indicators_used": keys}
    parts = []
    for k in usable:
        v = indicators[k]
        direction = "increased" if v["delta"] > 0 else "decreased" if v["delta"] < 0 else "unchanged"
        parts.append(f"{k} {direction} by {abs(v['delta'])} {v['unit']} "
                     f"(before={v['before']}, after={v['after']})")
    return {"answer": "; ".join(parts) + ".",
            "needs_review": record["evidence"]["needs_review"],
            "confidence": "medium" if record["evidence"]["needs_review"] else "high",
            "evidence": record["evidence"], "indicators_used": usable}


def analyse_periods(req, periods) -> dict:
    """Barrier observations over a denser time series of periods.

    Same evidence rules as create_site: real composites when available,
    pooled bimodality-gated threshold calibration across all periods,
    OSM reach polygons when no upstream/downstream zones are supplied.
    Returns observations + assess_barrier verdict + per-period scenes.
    """
    from concurrent.futures import ThreadPoolExecutor
    lat = req.location.lat if req.location else 0.0
    lon = req.location.lon if req.location else 0.0
    bbox = bbox_for(lat, lon, req.radius_m)
    with ThreadPoolExecutor(max_workers=min(3, len(periods))) as pool:
        fetched = list(pool.map(
            lambda p: _period_bands(req, p, _period_label(p, "period")), periods))
    size = min(b["green"].shape[0] for b, _, _ in fetched)
    fetched = [({k: v[(v.shape[0]-size)//2:(v.shape[0]-size)//2+size,
                      (v.shape[1]-size)//2:(v.shape[1]-size)//2+size]
                 for k, v in b.items()}, m, r) for b, m, r in fetched]
    pixel_m = float(fetched[0][1]["pixel_size_m"])
    idx = [_index_maps(b) for b, _, _ in fetched]
    real_idx = [i for i, (_, m, kind) in zip(idx, fetched)
                if kind == "real" or (kind == "partial" and "green" not in
                                       m.get("synthetic_filled_bands", []))]
    thr, cal = calibrate_threshold(
        np.concatenate([i["mndwi"].ravel() for i in (real_idx or idx)]),
        WATER_THRESHOLD, MNDWI_CAL_RANGE)
    waters = [ix.water_mask(b, i["mndwi"], thr)[0]
              for b, i in zip((f[0] for f in fetched), idx)]
    _, zone_masks = _zone_aggregation(req, bbox, waters[0], waters[-1], pixel_m)
    reach_meta, osm_up, osm_down, _ = _osm_reach(
        req, bbox, waters[0].shape, waters[0], waters[-1], pixel_m)
    up_mask = osm_up if osm_up is not None else next(
        (m for n, m in zone_masks.items() if "upstream" in n.lower()), None)
    down_mask = osm_down if osm_down is not None else next(
        (m for n, m in zone_masks.items() if "downstream" in n.lower()), None)
    observations = []
    for w, i, p, (_, meta, kind) in zip(waters, idx, periods, fetched):
        obs = observation_from_water_mask(w, np.isfinite(i["mndwi"]),
                                          _period_label(p, "period"), pixel_m,
                                          up_mask, down_mask)
        optical_real = kind == "real" or (
            kind == "partial" and not any(
                b in meta.get("synthetic_filled_bands", [])
                for b in ("green", "swir1", "blue", "nir", "red")))
        if not optical_real:
            # Synthetic-filled optical period: never evidence. A period
            # missing only Sentinel-1 (partial) still carries real
            # optical water evidence and stays usable.
            obs.update(valid_fraction=0.0, water_area_ha=None,
                       upstream_water_ha=None, downstream_water_ha=None,
                       impoundment_ratio=None, continuity=None,
                       data_kind=kind)
        observations.append(obs)
    kinds = [r for _, _, r in fetched]
    return {
        "observations": observations,
        "barrier": assess_barrier([dict(o) for o in observations]),
        "mndwi_threshold": thr, "threshold_calibration": cal,
        "reach": reach_meta,
        "data_source": ("REAL" if all(k == "real" for k in kinds)
                        else "PARTIAL/SYNTHETIC: " + ",".join(kinds)),
        "scenes": [{"period": _period_label(p, "period"),
                    "sentinel-2-l2a": [s.get("id") for s in m["sentinel-2-l2a"]],
                    "sentinel-1-rtc": [s.get("id") for s in m["sentinel-1-rtc"]]}
                   for p, (_, m, _) in zip(periods, fetched)],
        "water_area_ha": [o["water_area_ha"] for o in observations],
    }
