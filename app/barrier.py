"""River-barrier (dam / weir) presence & removal assessment.

Evidence-first rules over a time series of per-observation metrics computed
from the imagery (never hard-coded per site):

- ``continuity``: fraction of along-channel bins through the site that
  contain water in the channel corridor (0..1), measured along the water
  mask's principal (flow) axis. A barrier + dry downstream reach breaks
  it; a free-flowing channel keeps it near 1 even when the river is only
  a few pixels wide (a whole-transect water fraction would read ~0.02
  for any narrow river and could never signal Absent).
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
# Impoundment is the primary Present signal; continuity corroborates
# (a reservoir itself fills along-channel bins, so continuity at a
# present barrier reads mid-range, not near zero).
PRESENT_CONTINUITY_MAX = 0.75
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
    if not usable:
        # A would-be-Present first observation (impounded, broken
        # continuity) whose water then essentially vanishes is still
        # evidence of removal, flagged for review.
        first, last = obs[0], obs[-1]
        def _drop(a, b):
            return None if not a or b is None else (a - b) / a
        wd = _drop(first.get("water_area_ha"), last.get("water_area_ha"))
        if (len(obs) >= 2 and wd is not None and wd >= 0.80
                and (first.get("impoundment_ratio") or 0) >= PRESENT_IMPOUNDMENT_MIN
                and (first.get("continuity") if first.get("continuity") is not None else 1)
                <= PRESENT_CONTINUITY_MAX):
            result["status"] = "Absent"
            result["removal_window"] = {"after": first.get("date"),
                                        "before_or_on": last.get("date")}
            result["removal_signal"] = {
                "water_area_drop_fraction": round(wd, 4),
                "rule": "impounded first observation + >=80% water loss "
                        "=> Absent (needs_review: thin evidence)"}
            result["needs_review"] = True
            return result
        result["reason"] = "No usable observations."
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
    first, last = obs[0], obs[-1]
    # Removal signal: an impoundment that largely disappears between the
    # first and last usable observations is evidence the barrier is gone,
    # even when the narrow post-removal channel keeps per-observation
    # continuity/impoundment metrics in the Present/Uncertain range.
    def pct_drop(key):
        a, b = first.get(key), last.get(key)
        return None if not a or b is None else (a - b) / a
    water_drop, up_drop = pct_drop("water_area_ha"), pct_drop("upstream_water_ha")
    if (result["removal_window"] is None and water_drop is not None
            and up_drop is not None
            and ((first["status"] == "Present"
                  and ((water_drop >= 0.50 and up_drop >= 0.50)
                       or (up_drop >= 0.80 and water_drop >= 0.30)))
                 or (last["status"] == "Absent" and water_drop >= 0.30
                     and up_drop >= 0.30))):
        result["status"] = "Absent"
        result["removal_window"] = {"after": first.get("date"),
                                    "before_or_on": last.get("date")}
        result["removal_signal"] = {
            "water_area_drop_fraction": round(water_drop, 4),
            "upstream_water_drop_fraction": round(up_drop, 4),
            "rule": "first Present + >=50% water and upstream-water loss "
                    "=> Absent with window between observations"}
    if (result["removal_window"] is None and result["status"] == "Absent"
            and water_drop is not None and water_drop >= 0.30):
        result["removal_window"] = {"after": first.get("date"),
                                    "before_or_on": last.get("date")}
        result.setdefault("removal_signal", {
            "water_area_drop_fraction": round(water_drop, 4),
            "rule": "Absent final status + >=30% water loss => window "
                    "between first and last observations"})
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


def _channel_continuity(water, valid):
    """Along-channel water continuity through the site centre.

    Principal axis of the water pixels = flow direction. Water pixels are
    projected onto that axis; continuity is the fraction of along-axis
    bins (within the central 60% of the water extent, at least the
    central half of the AOI) that contain water near the channel
    centreline. Returns (continuity, axis) where axis is the unit flow
    vector in (row, col) coordinates, or (None, None) with no water.
    """
    ys, xs = np.nonzero(water)
    if len(ys) < 10:
        return (0.0 if len(ys) == 0 else None), None
    h, w = water.shape
    cy, cx = (h - 1) / 2.0, (w - 1) / 2.0
    pts = np.column_stack([ys - cy, xs - cx]).astype(float)
    cov = np.cov(pts.T)
    vals, vecs = np.linalg.eigh(cov)
    axis = vecs[:, int(np.argmax(vals))]          # flow direction
    perp = np.array([-axis[1], axis[0]])
    t = pts @ axis                                 # along-channel coord
    s = pts @ perp                                 # across-channel coord
    # Channel corridor: central band around the median centreline offset.
    centre_s = float(np.median(s))
    half_width = max(2.0, float(np.percentile(np.abs(s - centre_s), 60)))
    in_corridor = np.abs(s - centre_s) <= half_width
    span = max(float(np.percentile(t, 97) - np.percentile(t, 3)), 10.0)
    lo, hi = -0.30 * span, 0.30 * span             # central reach at site
    n_bins = 20
    edges = np.linspace(lo, hi, n_bins + 1)
    # Valid-pixel coverage per bin (sampled on the full grid).
    gy, gx = np.mgrid[0:h, 0:w]
    gt = (gy - cy) * axis[0] + (gx - cx) * axis[1]
    gs = (gy - cy) * perp[0] + (gx - cx) * perp[1]
    corridor_valid = valid & (np.abs(gs - centre_s) <= half_width)
    filled = usable_bins = 0
    for i in range(n_bins):
        in_bin = (gt >= edges[i]) & (gt < edges[i + 1])
        if (corridor_valid & in_bin).sum() < 3:
            continue
        usable_bins += 1
        if (in_corridor & (t >= edges[i]) & (t < edges[i + 1])).sum() >= 2:
            filled += 1
    if usable_bins < 5:
        return None, axis
    return round(filled / usable_bins, 4), axis


def observation_from_water_mask(water_mask, valid_mask, date,
                                pixel_size_m=10.0, upstream_mask=None,
                                downstream_mask=None) -> dict:
    """Derive barrier metrics from a classified water mask.

    Reach split: caller-supplied upstream/downstream masks (zone polygons,
    e.g. buffered OSM centreline reaches) win; otherwise the AOI is split
    by the line through the site centre perpendicular to the flow axis
    and the wetter side is treated as the impounded (upstream) side --
    labelled as a proxy in the output.
    """
    water = np.asarray(water_mask, dtype=bool)
    valid = np.asarray(valid_mask, dtype=bool)
    px_ha = pixel_size_m ** 2 / 10_000.0
    valid_fraction = float(valid.mean()) if valid.size else 0.0
    continuity, axis = _channel_continuity(water, valid)
    proxy = upstream_mask is None or downstream_mask is None
    if proxy:
        h, w = water.shape
        gy, gx = np.mgrid[0:h, 0:w]
        if axis is None:
            up = np.zeros_like(water); up[: h // 2] = True
        else:
            t = (gy - (h - 1) / 2.0) * axis[0] + (gx - (w - 1) / 2.0) * axis[1]
            up = t < 0
        down = ~up
        if (water & down).sum() > (water & up).sum():
            up, down = down, up
        upstream_mask, downstream_mask = up, down
    up_ha = float((water & upstream_mask).sum() * px_ha)
    down_ha = float((water & downstream_mask).sum() * px_ha)
    if down_ha > 0:
        ratio = round(up_ha / down_ha, 4)
    elif up_ha > 0:
        ratio = 99.0   # impounded water, dry downstream: strongly Present-side
    else:
        ratio = None
    return {
        "date": date,
        "water_area_ha": round(float(water.sum() * px_ha), 4),
        "upstream_water_ha": round(up_ha, 4),
        "downstream_water_ha": round(down_ha, 4),
        "impoundment_ratio": ratio,
        "continuity": continuity,
        "valid_fraction": round(valid_fraction, 4),
        "reach_split": "proxy_principal_axis" if proxy else "caller_zones",
    }
