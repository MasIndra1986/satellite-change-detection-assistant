"""Development-site validation against documented European barrier removals.

Sites/dates come from public inventories (Dam Removal Europe case studies,
RESTORE, national project pages; URLs in SITES). Coordinates are the dam or
nearest named locality from OpenStreetMap/Nominatim. The pipeline itself
never sees the recorded removal date except as event_date metadata: status
and removal window are derived only from the imagery composites.
Run: PYTHONPATH=<pylibs> python3 scripts/development_sites.py
Writes outputs/development/{results.json,summary.md,<site>/...artefacts}.
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.models import SiteCreate          # noqa: E402
from app.outputs import write_outputs      # noqa: E402
from app.service import create_site        # noqa: E402
from app.barrier import assess_barrier     # noqa: E402

SITES = [
    dict(name="vezins-france", label="Vezins Dam, Sélune, France",
         lat=48.5806193, lon=-1.2326480, radius_m=3000,
         recorded_removal="2019-04-01/2020-12-31",
         period_before=("2016-06-01", "2016-09-30"),
         period_after=("2021-06-01", "2021-09-30"),
         source="https://www.ern.org/selune-libre-vezins/"),
    dict(name="sindi-estonia", label="Sindi Dam, Pärnu, Estonia",
         lat=58.4075128, lon=24.6583155, radius_m=2000,
         recorded_removal="2018-10-01/2019-12-31",
         period_before=("2017-06-01", "2017-09-30"),
         period_after=("2021-06-01", "2021-09-30"),
         source="https://damremoval.eu/sindi-dam-estonia/"),
    dict(name="yecla-spain", label="Yecla de Yeltes Dam, Huebra, Spain",
         lat=40.940833, lon=-6.471389, radius_m=2000,
         recorded_removal="2018-04-01/2018-12-31",
         period_before=("2017-06-01", "2017-09-30"),
         period_after=("2020-06-01", "2020-09-30"),
         source="https://www.nature.com/articles/d41586-018-05182-1"),
    dict(name="tikkurila-finland", label="Tikkurila Dam, Keravanjoki, Finland",
         lat=60.2923492, lon=25.0377634, radius_m=1000,
         recorded_removal="2019-06-03",
         period_before=("2018-06-01", "2018-09-30"),
         period_after=("2021-06-01", "2021-09-30"),
         source="https://damremoval.eu/portfolio/tikkurila-dam-vantaa-finland/"),
    dict(name="inturia-spain", label="Inturia Dam, Leitzaran, Spain",
         lat=43.119552, lon=-1.940475, radius_m=1500,
         recorded_removal="2013-01-01/2016-12-31 (staged)",
         period_before=("2015-07-01", "2015-10-31"),
         period_after=("2018-06-01", "2018-09-30"),
         source="https://www.restorerivers.eu/wiki/index.php?title=Case_study:Inturia_dam_removal"),
]


def main():
    out_root = Path("outputs/development")
    out_root.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[1:] or [s["name"] for s in SITES]
    results = []
    for site in [s for s in SITES if s["name"] in wanted]:
        cache = out_root / site["name"] / "result.json"
        if cache.exists():
            results.append(json.loads(cache.read_text()))
            print(site["name"], "cached", flush=True)
            continue
        req = SiteCreate(
            location={"lat": site["lat"], "lon": site["lon"]},
            question="Was the river barrier removed, and when?",
            radius_m=site["radius_m"],
            period_before={"start": site["period_before"][0],
                           "end": site["period_before"][1]},
            period_after={"start": site["period_after"][0],
                          "end": site["period_after"][1]},
            event_date=site["recorded_removal"][:10])
        record = create_site(req)
        artefacts = write_outputs(record, out_root / site["name"])
        barrier = record["barrier"]
        obs = barrier["observations"]
        expected_before, expected_after = "Present", "Absent"
        row = {
            **{k: site[k] for k in ("name", "label", "lat", "lon", "radius_m",
                                    "recorded_removal", "source")},
            "period_before": site["period_before"],
            "period_after": site["period_after"],
            "data_source": record["evidence"]["data_source"],
            "scenes_before": {k: [s.get("id") for s in v] if isinstance(v, list) else v
                              for k, v in record["evidence"]["scenes"]["before"].items()
                              if k.startswith("sentinel")},
            "scenes_after": {k: [s.get("id") for s in v] if isinstance(v, list) else v
                             for k, v in record["evidence"]["scenes"]["after"].items()
                             if k.startswith("sentinel")},
            "observations": obs,
            "status": barrier["status"],
            "removal_window": barrier["removal_window"],
            "needs_review": barrier["needs_review"],
            "expected_before": expected_before, "expected_after": expected_after,
            "before_correct": obs[0]["status"] == expected_before,
            "after_correct": barrier["status"] == expected_after,
            "indicators": record["indicators"],
            "artefacts": artefacts,
        }
        results.append(row)
        (out_root / site["name"] / "result.json").write_text(json.dumps(row, indent=2))
        print(site["name"], row["data_source"][:40], obs[0]["status"],
              "->", obs[1]["status"], "window", barrier["removal_window"],
              "water", obs[0]["water_area_ha"], "->", obs[1]["water_area_ha"])
    # merge with any cached sites not run this time
    done = {r["name"] for r in results}
    for site in SITES:
        cache = out_root / site["name"] / "result.json"
        if site["name"] not in done and cache.exists():
            results.append(json.loads(cache.read_text()))
    for r in results:  # recompute verdict from stored observations
        verdict = assess_barrier([dict(o) for o in r["observations"]])
        r["observations"] = verdict["observations"]
        r["status"] = verdict["status"]
        r["removal_window"] = verdict["removal_window"]
        r["needs_review"] = verdict["needs_review"]
        r["before_correct"] = r["observations"][0]["status"] == "Present"
        r["after_correct"] = verdict["status"] == "Absent"
    results.sort(key=lambda r: [s["name"] for s in SITES].index(r["name"]))
    (out_root / "results.json").write_text(json.dumps(results, indent=2))
    n = len(results)
    before_ok = sum(r["before_correct"] for r in results)
    after_ok = sum(r["after_correct"] for r in results)
    uncertain = sum(o["status"] == "Uncertain" for r in results
                    for o in r["observations"])
    lines = ["# Development-site validation (honest summary)", "",
             f"Sites: {n} documented European barrier removals "
             f"(France, Estonia, Spain x2, Finland).", "",
             "| Site | Recorded removal | Before (exp. Present) | "
             "After (exp. Absent) | Removal window | Water ha before→after |",
             "|---|---|---|---|---|---|"]
    for r in results:
        o = r["observations"]
        lines.append(f"| {r['label']} | {r['recorded_removal']} | "
                     f"{o[0]['status']} | {r['status']} (obs {o[1]['status']}) | "
                     f"{r['removal_window']} | {o[0]['water_area_ha']}→"
                     f"{o[1]['water_area_ha']} |")
    lines += ["", f"Before-period Present accuracy: {before_ok}/{n}. "
              f"After-period Absent accuracy: {after_ok}/{n}. "
              f"Uncertain observations: {uncertain}/{2*n} (counted as "
              "not-correct above, never hidden).",
              "", "Caveats: coordinates are dam/locality points from public "
              "inventories + OpenStreetMap; reach split is the documented "
              "principal-axis proxy; small weirs (Tikkurila) and staged "
              "removals (Inturia, partly pre-Sentinel-2) are expected to be "
              "hard at 10 m and may legitimately return Uncertain + "
              "needs_review. Association is not causality."]
    (out_root / "summary.md").write_text("\n".join(lines) + "\n")
    print(f"before {before_ok}/{n} after {after_ok}/{n} uncertain {uncertain}/{2*n}")


if __name__ == "__main__":
    main()
