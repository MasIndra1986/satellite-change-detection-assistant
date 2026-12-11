"""Stage-5: shadow-water rescue, centreline-distance reaches, partial periods."""
import numpy as np
from app import indices as ix
from app.reach import reach_masks, reaches_from_way


def test_aweish_rescues_shadowed_water_not_forest():
    # shadowed water: low reflectance, MNDWI below 0; forest: high NDVI
    bands = {k: np.zeros((2, 2)) for k in
             ("blue", "green", "red", "nir", "swir1", "swir2")}
    bands["blue"][0, 0], bands["green"][0, 0] = 0.030, 0.025
    bands["nir"][0, 0], bands["swir1"][0, 0], bands["swir2"][0, 0] = 0.008, 0.006, 0.004
    bands["red"][0, 0] = 0.012
    bands["blue"][1, 1], bands["green"][1, 1] = 0.020, 0.040
    bands["nir"][1, 1], bands["swir1"][1, 1], bands["swir2"][1, 1] = 0.300, 0.120, 0.050
    bands["red"][1, 1] = 0.030
    mndwi = ix.mndwi(bands["green"], bands["swir1"])
    mask, rescue = ix.water_mask(bands, mndwi, threshold=0.65)  # MNDWI alone misses
    assert mask[0, 0] and rescue[0, 0]
    assert not mask[1, 1]


def test_reach_masks_cover_downstream_despite_bend():
    geom = [{"lat": 48.0 + i * 0.002, "lon": 2.0 + 0.004 * abs(i)}
            for i in range(-8, 9)]  # sharp V bend at site
    reach = reaches_from_way(geom, 48.0, 2.0, 1500)
    bbox = [2.0 - 0.02, 48.0 - 0.0135, 2.0 + 0.02, 48.0 + 0.0135]
    up, down = reach_masks(reach, bbox, (100, 100), 48.0, 2.0)
    assert up.mean() > 0.01 and down.mean() > 0.01
    assert down[:40].sum() > 0 and up[60:].sum() > 0  # both lobes present
