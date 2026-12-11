import numpy as np
import pytest
from app import indices as ix


def test_ndvi_known_values():
    nir = np.array([[0.5, 0.1]])
    red = np.array([[0.1, 0.1]])
    out = ix.ndvi(nir, red)
    assert out[0, 0] == pytest.approx(0.6667, abs=1e-3)
    assert out[0, 1] == pytest.approx(0.0)


def test_mndwi_water_positive_land_negative():
    green = np.array([[0.10, 0.07]])
    swir1 = np.array([[0.01, 0.22]])
    out = ix.mndwi(green, swir1)
    assert out[0, 0] > 0  # water
    assert out[0, 1] < 0  # land


def test_nan_propagates_and_valid_fraction():
    out = ix.ndvi(np.array([[np.nan, 0.5]]), np.array([[0.1, 0.1]]))
    assert np.isnan(out[0, 0])
    assert ix.valid_fraction(out) == 0.5


def test_area_ha():
    mask = np.zeros((10, 10), dtype=bool)
    mask[:5, :] = True  # 50 px * 100 m2 = 0.5 ha
    assert ix.area_ha(mask, 10.0) == pytest.approx(0.5)


def test_sar_flood_area():
    vv = np.array([[-22.0, -11.0], [-20.0, -9.0]])
    assert ix.sar_flood_area_ha(vv, -17.0) == pytest.approx(0.02)


def test_dnbr_sign():
    before = np.array([[0.6]])
    after = np.array([[0.1]])
    assert ix.dnbr(before, after)[0, 0] == pytest.approx(0.5)


def test_otsu_bimodal():
    values = np.concatenate([np.full(100, -22.0), np.full(100, -10.0)])
    t = ix.otsu_threshold(values)
    assert -22.0 < t < -10.0
