"""River-barrier (dam / weir) presence & removal assessment.

Evidence-first rules over a time series of per-observation metrics computed
from the imagery (never hard-coded per site):

- ``continuity``: fraction of the channel transect at the site that is
  water (0..1). A barrier crossing the channel breaks continuity.
- ``impoundment_ratio``: upstream water area / downstream water area.
  A barrier ponds water upstream, so the ratio rises well above 1.
- ``valid_fraction``: usable-pixel fraction of the observation.

Status per observation: Present / Absent / Uncertain. The removal window is
[last Present date, first later Absent date]. Association (metrics changed
across the window) is reported separately from causality, which satellite
imagery alone cannot prove. Insufficient or conflicting evidence returns
Uncertain + needs_review.
"""
from __future__ import annotations
import numpy as np

MIN_VALID = 0.60
PRESENT_CONTINUITY_MAX = 0.45
PRESENT_IMPOUNDMENT_MIN = 1.8
ABSENT_CONTINUITY_MIN = 0.70
ABSENT_IMPOUNDMENT_MAX = 1.4


def classify_observation(obs: dict) -> str:
    if obs.get("valid_fraction", 0) < MIN_VALID:
        return "Uncertain"
    cont, imp = obs.get("continuity"), obs.get("impoundment_ratio")
    if cont is None or imp is None:
        return "Uncertain"
    if cont <= PRESENT_CONTINUITY_MAX and imp >= PRESENT_IMPOUNDMENT_MIN:
        return "Present"
    if cont >= ABSENT_CONTINUITY_MIN and imp <= ABSENT_IMPOUNDMENT_MAX:
        return "Absent"
    return "Uncertain"


def assess_barrier(observations: list[dict]) -> dict:
    """observations: [{date, continuity, impoundment_ratio, valid_fraction,
    water_area_ha, upstream_water_ha, downstream_water_ha}, ...] any order."""
    obs = sorted(observations, key=lambda o: str(o.get("date") or ""))
    for o in obs:
        o["status"] = classify_observation(o)
    usable = [o for o in obs if o["status"] != "Uncertain"]
    result = {
        "observations": obs,
        "status": "Uncertain",
        "needs_review": True,
        "removal_window": None,
        "association": None,
        "causality": ("Not established: imagery shows association in time, "
                      "not proof that a removal caused downstream change."),
        "method": {
            "present": f"continuity <= {PRESENT_CONTINUITY_MAX} and "
                       f"impoundment_ratio >= {PRESENT_IMPOUNDMENT_MIN}",
            "absent": f"continuity >= {ABSENT_CONTINUITY_MIN} and "
                      f"impoundment_ratio <= {ABSENT_IMPOUNDMENT_MAX}",
            "min_valid_fraction": MIN_VALID,
        },
    }
    if len(usable) < 2:
        result["reason"] = "Fewer than two usable observations."
        return result
    result["status"] = usable[-1]["status"]
    last_present = None
    for o in usable:
        if o["status"] == "Present":
            last_present = o
        elif o["status"] == "Absent" and last_present is not None:
            result["removal_window"] = {
                "after": last_present.get("date"),
                "before_or_on": o.get("date"),
            }
            break
    first, last = usable[0], usable[-1]
    # Removal signal: an impoundment that largely disappears between the
    # first and last usable observations is evidence the barrier is gone,
    # even when the narrow post-removal channel keeps per-observation
    # continuity/impoundment metrics in the Present/Uncertain range.
    def pct_drop(key):
        a, b = first.get(key), last.get(key)
        return None if not a or b is None else (a - b) / a
    water_drop, up_drop = pct_drop("water_area_ha"), pct_drop("upstream_water_ha")
    if (result["removal_window"] is None and water_drop is not None
            and up_drop is not None and water_drop >= 0.50 and up_drop >= 0.50
            and first["status"] == "Present"):
        result["status"] = "Absent"
        result["removal_window"] = {"after": first.get("date"),
                                    "before_or_on": last.get("date")}
        result["removal_signal"] = {
            "water_area_drop_fraction": round(water_drop, 4),
            "upstream_water_drop_fraction": round(up_drop, 4),
            "rule": "first Present + >=50% water and upstream-water loss "
                    "=> Absent with window between observations"}
    def delta(key):
        a, b = first.get(key), last.get(key)
        return None if a is None or b is None else round(b - a, 4)
    result["association"] = {
        "water_area_delta_ha": delta("water_area_ha"),
        "upstream_water_delta_ha": delta("upstream_water_ha"),
        "downstream_water_delta_ha": delta("downstream_water_ha"),
        "continuity_delta": delta("continuity"),
        "note": "Change across the observation window; see causality field.",
    }
    result["needs_review"] = result["status"] == "Uncertain" or (
        any(o["status"] == "Uncertain" for o in obs)
        and "removal_signal" not in result)
    return result


def observation_from_water_mask(water_mask, valid_mask, date,
                                pixel_size_m=10.0, upstream_mask=None,
                                downstream_mask=None) -> dict:
    """Derive barrier metrics from a classified water mask.

    Reach split: caller-supplied upstream/downstream masks (e.g. from zone
    polygons) win; otherwise the AOI is split into halves along the water
    mask's principal axis and the half with more water is treated as the
    impounded (upstream) side -- labelled as a proxy in the output.
    Continuity is the water fraction of the central transect band crossing
    the site centre perpendicular to that axis.
    """
    water = np.asarray(water_mask, dtype=bool)
    valid = np.asarray(valid_mask, dtype=bool)
    px_ha = pixel_size_m ** 2 / 10_000.0
    valid_fraction = float(valid.mean()) if valid.size else 0.0
    proxy = upstream_mask is None or downstream_mask is None
    if proxy:
        h, w = water.shape
        ys, xs = np.nonzero(water)
        # Flow axis = direction of greater water-pixel spread; split across it.
        if len(ys) == 0 or ys.std() >= xs.std():
            up = np.zeros_like(water); up[: h // 2] = True
            down = ~up
            band = water[h // 2 - max(1, h // 20): h // 2 + max(1, h // 20)]
            band_valid = valid[h // 2 - max(1, h // 20): h // 2 + max(1, h // 20)]
        else:
            up = np.zeros_like(water); up[:, : w // 2] = True
            down = ~up
            band = water[:, w // 2 - max(1, w // 20): w // 2 + max(1, w // 20)]
            band_valid = valid[:, w // 2 - max(1, w // 20): w // 2 + max(1, w // 20)]
        # Impounded side = side holding more water.
        if (water & down).sum() > (water & up).sum():
            up, down = down, up
        upstream_mask, downstream_mask = up, down
    else:
        h, w = water.shape
        band = water[h // 2 - max(1, h // 20): h // 2 + max(1, h // 20)]
        band_valid = valid[h // 2 - max(1, h // 20): h // 2 + max(1, h // 20)]
    up_ha = float((water & upstream_mask).sum() * px_ha)
    down_ha = float((water & downstream_mask).sum() * px_ha)
    continuity = (float((band & band_valid).sum() / band_valid.sum())
                  if band_valid.sum() else None)
    return {
        "date": date,
        "water_area_ha": round(float(water.sum() * px_ha), 4),
        "upstream_water_ha": round(up_ha, 4),
        "downstream_water_ha": round(down_ha, 4),
        "impoundment_ratio": round(up_ha / down_ha, 4) if down_ha > 0 else None,
        "continuity": None if continuity is None else round(continuity, 4),
        "valid_fraction": round(valid_fraction, 4),
        "reach_split": "proxy_principal_axis" if proxy else "caller_zones",
    }
