"""Stage-3 tests: Otsu bimodality gate + flood minus permanent water."""
import numpy as np
from app import indices as ix
from app.service import calibrate_threshold

rng = np.random.default_rng(42)


def test_unimodal_scene_keeps_fixed_threshold():
    land_only = rng.normal(-0.45, 0.18, 20000)      # MNDWI, no water
    thr, why = calibrate_threshold(land_only, 0.0, (-0.10, 0.30))
    assert thr == 0.0 and "not bimodal" in why
    water_only = rng.normal(0.55, 0.12, 20000)
    thr, why = calibrate_threshold(water_only, 0.0, (-0.10, 0.30))
    assert thr == 0.0 and "not bimodal" in why
    uniform_sar = rng.uniform(-16, -8, 20000)       # VV dB, no flood class
    thr, why = calibrate_threshold(uniform_sar, -17.0, (-20.0, -14.0))
    assert thr == -17.0


def test_bimodal_scene_calibrates_within_clamp():
    mixed = np.r_[rng.normal(0.5, 0.15, 4000), rng.normal(-0.4, 0.2, 16000)]
    diag = ix.otsu_diagnostics(mixed)
    assert diag["bimodal"] and diag["bimodality_coefficient"] > 0.555
    thr, why = calibrate_threshold(mixed, 0.0, (-0.10, 0.30))
    assert -0.10 <= thr <= 0.30 and "bimodal" in why


def test_bimodality_coefficient_gaussian_vs_mixture():
    assert ix.bimodality_coefficient(rng.normal(0, 1, 20000)) < 0.45
    mix = np.r_[rng.normal(-1.5, 0.5, 10000), rng.normal(1.5, 0.5, 10000)]
    assert ix.bimodality_coefficient(mix) > 0.555


def test_flood_minus_permanent_water():
    vv = np.full((10, 10), -10.0)
    vv[:, :5] = -20.0                                # SAR water half
    water_b = np.zeros((10, 10), bool); water_b[:, :3] = True
    water_a = np.zeros((10, 10), bool); water_a[:, :4] = True
    permanent = ix.permanent_water_mask(water_b, water_a)
    assert permanent.sum() == 30                     # intersection cols 0-2
    gross = ix.sar_flood_area_ha(vv, -17.0, 10.0)
    net = ix.sar_flood_area_ha(vv, -17.0, 10.0, exclude_mask=permanent)
    assert gross == 0.5 and net == 0.2               # 50px -> 20px at 10m
    assert ix.flood_mask(vv, -17.0, permanent).sum() == 20


def test_s2_offset_only_from_baseline_04():
    from app.raster import s2_offset
    old = {"properties": {"s2:processing_baseline": "03.00"}}
    new = {"properties": {"s2:processing_baseline": "05.11"}}
    assert s2_offset(old) == 0.0
    assert s2_offset(new) == -0.1
    assert s2_offset({"properties": {}}) == 0.0


def test_removal_signal_impoundment_disappears():
    from app.barrier import assess_barrier
    obs = [
        {"date": "2016", "continuity": 0.02, "impoundment_ratio": 14.0,
         "valid_fraction": 0.99, "water_area_ha": 46.0,
         "upstream_water_ha": 43.0, "downstream_water_ha": 3.0},
        {"date": "2021", "continuity": 0.01, "impoundment_ratio": 11.0,
         "valid_fraction": 0.95, "water_area_ha": 7.0,
         "upstream_water_ha": 6.5, "downstream_water_ha": 0.5},
    ]
    out = assess_barrier(obs)
    assert out["status"] == "Absent"
    assert out["removal_window"] == {"after": "2016", "before_or_on": "2021"}
    # Stable impoundment must NOT trigger the signal.
    obs[1].update(water_area_ha=44.0, upstream_water_ha=41.0)
    assert assess_barrier(obs)["status"] == "Present"
