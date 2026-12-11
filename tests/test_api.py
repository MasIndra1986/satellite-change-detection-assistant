from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)
PAYLOAD = {
    "location": {"lat": -8.2192, "lon": 114.3691},
    "question": "Did flood water area increase after the event?",
    "radius_m": 500,
    "period_before": {"start": "2026-11-01", "end": "2026-11-15"},
    "period_after": {"start": "2026-12-01", "end": "2026-12-10"},
    "event_date": "2026-11-20",
    "zones": [{"name": "riverside"}],
    "language": "en",
}


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_create_site_and_read_back():
    r = client.post("/sites", json=PAYLOAD)
    assert r.status_code == 201
    site_id = r.json()["site_id"]
    ind = client.get(f"/sites/{site_id}/indicators")
    assert ind.status_code == 200
    indicators = ind.json()["indicators"]
    for key in ["mndwi_water_area", "sentinel1_flood_area", "ndvi", "ndbi", "dnbr", "ndti", "ndci"]:
        assert key in indicators
        assert indicators[key]["delta"] is not None
    ev = client.get(f"/sites/{site_id}/evidence")
    assert ev.status_code == 200
    assert "SYNTHETIC" in ev.json()["data_source"]
    assert "method" in ev.json()


def test_ask_evidence_first():
    r = client.post("/ask", json=PAYLOAD)
    assert r.status_code == 200
    body = r.json()
    assert body["answer"]
    assert "evidence" in body
    assert set(body["indicators_used"]) <= {"mndwi_water_area", "sentinel1_flood_area"}


def test_radius_validation():
    bad = dict(PAYLOAD, radius_m=10)
    assert client.post("/sites", json=bad).status_code == 422
    bad = dict(PAYLOAD, radius_m=6000)
    assert client.post("/sites", json=bad).status_code == 422


def test_question_and_location_required():
    assert client.post("/sites", json={"location": PAYLOAD["location"]}).status_code == 422
    assert client.post("/ask", json={"question": "flood?"}).status_code == 422


def test_unknown_site_404():
    assert client.get("/sites/nope/indicators").status_code == 404
    assert client.get("/sites/nope/evidence").status_code == 404
