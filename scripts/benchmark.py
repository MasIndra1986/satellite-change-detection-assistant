"""Cold vs cached two-period question timing (spec: cold <=180 s,
cached <=15 s). Run: PYTHONPATH=<pylibs> python3 scripts/benchmark.py"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.models import SiteCreate
from app.service import answer_question, create_site

CASES = [
    ("banyuwangi-500m", -8.2192, 114.3691, 500,
     ("2025-11-01", "2025-11-30"), ("2026-12-01", "2026-12-11")),
    ("tikkurila-1000m", 60.2923492, 25.0377634, 1000,
     ("2018-06-01", "2018-09-30"), ("2021-06-01", "2021-09-30")),
]

def main():
    rows = []
    for name, lat, lon, radius, before, after in CASES:
        req = SiteCreate(location={"lat": lat, "lon": lon},
                         question="Was the river barrier removed, and when?",
                         radius_m=radius,
                         period_before={"start": before[0], "end": before[1]},
                         period_after={"start": after[0], "end": after[1]})
        t0 = time.time(); record = create_site(req)
        ans = answer_question(record, req.question); cold = time.time() - t0
        t0 = time.time(); record2 = create_site(req)
        answer_question(record2, req.question); cached = time.time() - t0
        row = {"case": name, "radius_m": radius, "cold_seconds": round(cold, 2),
               "cached_seconds": round(cached, 3),
               "cold_within_180s": cold <= 180, "cached_within_15s": cached <= 15,
               "data_source": record["evidence"]["data_source"][:60],
               "answer": ans["answer"][:120]}
        rows.append(row); print(json.dumps(row))
    Path("outputs/benchmark.json").write_text(json.dumps(rows, indent=2))

if __name__ == "__main__":
    main()
