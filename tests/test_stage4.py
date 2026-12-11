"""Stage-4 tests: channel continuity, OSM reach geometry, result cache."""
import numpy as np
from app.barrier import assess_barrier, observation_from_water_mask
from app.reach import reaches_from_way


def _river(impounded=False, gap=False):
    water = np.zeros((100, 100), bool)
    water[:, 48:52] = True                 # narrow free-flowing channel
    if impounded:
        water[:45, 30:70] = True           # upstream reservoir
    if gap:
        water[45:60, :] = False            # dry reach below barrier
    return water


def test_narrow_river_continuity_high_when_free_flowing():
    obs = observation_from_water_mask(_river(), np.ones((100, 100), bool), "t")
    assert obs["continuity"] >= 0.9        # old transect metric read ~0.04


def test_impounded_river_present_then_absent():
    valid = np.ones((100, 100), bool)
    before = observation_from_water_mask(_river(impounded=True, gap=True), valid, "2018")
    after = observation_from_water_mask(_river(), valid, "2021")
    out = assess_barrier([before, after])
    assert before["impoundment_ratio"] >= 1.8
    assert out["status"] == "Absent"
    assert out["removal_window"] == {"after": "2018", "before_or_on": "2021"}


def test_stable_impoundment_stays_present():
    valid = np.ones((100, 100), bool)
    obs = [observation_from_water_mask(_river(impounded=True, gap=True), valid, d)
           for d in ("2018", "2021")]
    assert assess_barrier(obs)["status"] == "Present"


def test_dry_downstream_ratio_capped_not_none():
    water = np.zeros((50, 50), bool); water[:20, 20:30] = True
    up = np.zeros((50, 50), bool); up[:25] = True
    obs = observation_from_water_mask(water, np.ones((50, 50), bool), "t",
                                      upstream_mask=up, downstream_mask=~up)
    assert obs["impoundment_ratio"] == 99.0


def test_reach_polygons_from_centreline():
    # River flowing south->north past the site at (0,0)-ish.
    geom = [{"lat": 48.0 + i * 0.002, "lon": 2.0} for i in range(-5, 6)]
    reach = reaches_from_way(geom, 48.0, 2.0, 1000)
    assert reach and reach["centreline_distance_m"] < 50
    up_lats = [p[1] for p in reach["upstream_polygon"]]
    down_lats = [p[1] for p in reach["downstream_polygon"]]
    assert min(up_lats) < 48.0 <= max(down_lats)   # upstream = earlier nodes


def test_result_cache_repeat_question_fast():
    import time
    from app.models import SiteCreate
    from app.service import create_site
    req = SiteCreate(location={"lat": -8.2192, "lon": 114.3691},
                     question="Was the dam removed?", radius_m=500)
    create_site(req)
    t0 = time.time(); create_site(req); elapsed = time.time() - t0
    assert elapsed < 1.0                   # cached path, spec allows 15 s


def test_stitch_ways_across_segments():
    from app.reach import stitch_ways
    def way(i, pts):
        return {"id": i, "geometry": [{"lat": a, "lon": b} for a, b in pts]}
    ways = [way(1, [(0, 0), (0.001, 0)]), way(2, [(0.001, 0), (0.002, 0)]),
            way(3, [(-0.001, 0), (0, 0)]), way(4, [(1, 1), (1.001, 1)])]
    geom = stitch_ways(ways, ways[0])
    assert [round(p["lat"], 3) for p in geom] == [-0.001, 0, 0.001, 0.002]
