import json
import numpy as np
from fastapi.testclient import TestClient
from app.barrier import assess_barrier, observation_from_water_mask
from app.main import app
from app.outputs import water_geojson, write_outputs
from app.raster import grid_size, median_composite
from app.service import calibrate_threshold, zone_mask

client = TestClient(app)


def _obs(date, cont, imp, valid=0.95):
    return {"date": date, "continuity": cont, "impoundment_ratio": imp,
            "valid_fraction": valid, "water_area_ha": 10.0,
            "upstream_water_ha": 8.0, "downstream_water_ha": 2.0}


def test_barrier_removal_window():
    r = assess_barrier([_obs("2020-01-01", 0.2, 4.0), _obs("2021-06-01", 0.9, 1.1)])
    assert r["status"] == "Absent"
    assert r["removal_window"] == {"after": "2020-01-01", "before_or_on": "2021-06-01"}
    assert "Not established" in r["causality"]


def test_barrier_insufficient_is_uncertain():
    r = assess_barrier([_obs("2020-01-01", 0.2, 4.0, valid=0.3)])
    assert r["status"] == "Uncertain" and r["needs_review"] is True


def test_observation_from_mask():
    water = np.zeros((20, 20), dtype=bool)
    water[:10, 8:12] = True   # ponded upstream half
    water[10:, 9:11] = True   # narrow downstream channel
    o = observation_from_water_mask(water, np.ones_like(water), "2020", 10.0)
    assert o["impoundment_ratio"] > 1.5
    assert 0 <= o["continuity"] <= 1


def test_median_composite_and_grid():
    scenes = [{"a": np.array([[1.0, np.nan]])}, {"a": np.array([[3.0, 5.0]])}]
    out = median_composite(scenes)
    assert out["a"][0, 0] == 2.0 and out["a"][0, 1] == 5.0
    assert grid_size(500) == 100 and grid_size(5000) == 512


def test_calibration_clamped():
    values = np.concatenate([np.full(200, -0.9), np.full(200, 0.9)])
    thr, note = calibrate_threshold(values, 0.0, (-0.10, 0.30))
    assert -0.10 <= thr <= 0.30 and "Otsu" in note


def test_zone_mask_polygon():
    bbox = [0.0, 0.0, 1.0, 1.0]
    mask = zone_mask([[0, 0], [0.5, 0], [0.5, 1], [0, 1]], bbox, (10, 10))
    assert mask[:, :5].all() and not mask[:, 5:].any()


def test_outputs_written(tmp_path):
    payload = {"location": {"lat": -8.2192, "lon": 114.3691},
               "question": "Is there a dam barrier here?", "radius_m": 500,
               "zones": [{"name": "upstream",
                          "polygon": [[114.36, -8.23], [114.37, -8.23],
                                      [114.37, -8.21], [114.36, -8.21]]}]}
    r = client.post("/sites", json=payload)
    assert r.status_code == 201
    site_id = r.json()["site_id"]
    out = client.get(f"/sites/{site_id}/outputs").json()["outputs"]
    for path in out.values():
        assert __import__("pathlib").Path(path).exists()
    gj = json.loads(open(out["water_after_geojson"]).read())
    assert gj["type"] == "FeatureCollection"
    lines = open(out["answers_jsonl"]).read().strip().splitlines()
    assert json.loads(lines[0])["site_id"] == site_id
    ask = client.post("/ask", json=payload).json()
    assert "barrier" in ask and ask["barrier"]["status"] in (
        "Present", "Absent", "Uncertain")
