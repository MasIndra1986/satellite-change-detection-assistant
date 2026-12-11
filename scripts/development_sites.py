"""Development-site validation against documented European barrier
removals, a no-change control, and an insufficient-evidence case.

Sites/dates/coordinates come from public inventories (Dam Removal
Europe, ERN, SEPA, RESTORE, national pages; URL per site). The pipeline
never sees the recorded removal date except as event_date metadata:
status and removal window derive only from imagery composites over a
denser time series of same-season periods per site. Reach polygons are
derived generically from the OSM waterway centreline (app/reach.py).
Run: PYTHONPATH=<pylibs> python3 scripts/development_sites.py [site...]
Writes outputs/development/{results.json,summary.md,<site>/...}.
"""
from __future__ import annotations
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.models import Period, SiteCreate   # noqa: E402
from app.outputs import write_outputs       # noqa: E402
from app.barrier import assess_barrier      # noqa: E402
from app.service import analyse_periods, create_site  # noqa: E402

VERSION = "stage5"
S = lambda y: (f"{y}-06-01", f"{y}-09-30")          # summer window
W = lambda y: (f"{y}-01-01", f"{y}-04-30")          # wet/winter window

SITES = [
    dict(name="vezins-france", label="Vezins Dam, Sélune, France", kind="removal",
         lat=48.5806193, lon=-1.2326480, radius_m=3000,
         recorded_removal="2019-04-01/2020-12-31",
         periods=[S(2016), S(2017), S(2018), S(2021), S(2022)],
         source="https://www.ern.org/selune-libre-vezins/"),
    dict(name="sindi-estonia", label="Sindi Dam, Pärnu, Estonia", kind="removal",
         lat=58.4075128, lon=24.6583155, radius_m=2000,
         recorded_removal="2018-10-01/2019-12-31",
         periods=[S(2017), S(2020), S(2021), S(2022)],
         source="https://damremoval.eu/sindi-dam-estonia/"),
    dict(name="yecla-spain", label="Yecla de Yeltes Dam, Huebra, Spain",
         kind="removal", lat=40.940833, lon=-6.471389, radius_m=2000,
         recorded_removal="2018-04-01/2018-12-31",
         # Wet-season windows: summer composites showed 0 ha water both
         # periods (dry reservoir bed); winter/spring holds the signal.
         periods=[W(2017), ("2018-01-01", "2018-03-31"), W(2020), W(2021)],
         source="https://www.nature.com/articles/d41586-018-05182-1"),
    dict(name="tikkurila-finland", label="Tikkurila Dam, Keravanjoki, Finland",
         kind="removal", lat=60.2923492, lon=25.0377634, radius_m=1000,
         recorded_removal="2019-06-03",
         periods=[S(2018), S(2020), S(2021), S(2022)],
         source="https://damremoval.eu/portfolio/tikkurila-dam-vantaa-finland/"),
    dict(name="inturia-spain", label="Inturia Dam, Leitzaran, Spain",
         kind="removal", lat=43.119552, lon=-1.940475, radius_m=1500,
         recorded_removal="2013-01-01/2016-12-31 (staged)",
         periods=[("2015-07-01", "2015-10-31"), S(2016), S(2017), S(2018)],
         source="https://www.restorerivers.eu/wiki/index.php?title=Case_study:Inturia_dam_removal"),
    dict(name="roche-qui-boit-france", label="La Roche-qui-Boit Dam, Sélune, France",
         kind="removal", lat=48.606205, lon=-1.259041, radius_m=2500,
         recorded_removal="2022-06-20/2023-05-31",
         periods=[S(2020), S(2021), S(2024), S(2025)],
         source="https://www.ern.org/selune-libre/"),
    dict(name="salantai-lithuania", label="Salantai Dam, Salantas, Lithuania",
         kind="removal", lat=56.061597, lon=21.568575, radius_m=1000,
         recorded_removal="2021-09-01/2022-07-01",
         periods=[S(2020), S(2021), S(2023), S(2024)],
         source="https://damremoval.eu/removal-of-salantai-dam/"),
    dict(name="garlogie-uk", label="Garlogie Dam, Leuchar Burn, Scotland UK",
         kind="partial_removal", lat=57.14530, lon=-2.35959, radius_m=1000,
         recorded_removal="2023-08-01/2023-10-03 (partial: centre removed)",
         periods=[S(2022), S(2024), S(2025)],
         source="https://www.sepa.org.uk/news/2023/river-dee-revived-after-one-of-scotlands-biggest-ever-dam-removals/"),
    dict(name="tangevaerket-denmark", label="Tangeværket Dam, Gudenå, Denmark (no-change control)",
         kind="no_change", lat=56.3513111, lon=9.6038750, radius_m=3000,
         recorded_removal="none — operational, concession renewed 2015",
         periods=[S(2020), S(2022), S(2024)],
         source="https://en.wikipedia.org/wiki/Tangev%C3%A6rket_Dam"),
    dict(name="gelt-weir-uk", label="Old Water Weir, River Gelt, England UK (insufficient-evidence case)",
         kind="insufficient", lat=54.871863, lon=-2.6634191, radius_m=500,
         recorded_removal="2024-06-01/2024-06-30 (weir ~1 m x 8 m, sub-pixel)",
         periods=[S(2023), S(2025)],
         source="https://damremoval.eu/portfolio/river-gelt-weirs-england/"),
]

EXPECTED = {"removal": ("Present", "Absent"),
            # Partial removal (centre only, sides retained): impoundment
            # legitimately remains, so Present is the correct final read.
            "partial_removal": ("Present", "Present"),
            "no_change": ("Present", "Present"),
            "insufficient": ("Uncertain", "Uncertain")}


def run_site(site, out_root):
    cache = out_root / site["name"] / "result.json"
    if cache.exists():
        row = json.loads(cache.read_text())
        if row.get("version") == VERSION:
            verdict = assess_barrier([dict(o) for o in row["observations"]])
            row["observations"] = verdict["observations"]
            row["status"] = verdict["status"]
            row["removal_window"] = verdict["removal_window"]
            row["needs_review"] = verdict["needs_review"]
            row["before_correct"] = row["observations"][0]["status"] == row["expected_before"]
            row["after_correct"] = row["status"] == row["expected_after"]
            print(site["name"], "cached", flush=True)
            return row
    periods = [Period(start=a, end=b) for a, b in site["periods"]]
    req = SiteCreate(
        location={"lat": site["lat"], "lon": site["lon"]},
        question="Was the river barrier removed, and when?",
        radius_m=site["radius_m"],
        period_before=periods[0], period_after=periods[-1],
        event_date=site["recorded_removal"][:10]
        if site["recorded_removal"][:4].isdigit() else None)
    series = analyse_periods(req, periods)
    record = create_site(req)          # artefacts from first vs last period
    artefacts = write_outputs(record, out_root / site["name"])
    barrier = series["barrier"]
    obs = barrier["observations"]
    exp_before, exp_after = EXPECTED[site["kind"]]
    row = {
        "version": VERSION,
        **{k: site[k] for k in ("name", "label", "kind", "lat", "lon",
                                "radius_m", "recorded_removal", "source")},
        "periods": site["periods"],
        "data_source": series["data_source"],
        "scenes": series["scenes"],
        "reach": series["reach"],
        "mndwi_threshold": series["mndwi_threshold"],
        "observations": obs,
        "status": barrier["status"],
        "removal_window": barrier["removal_window"],
        "needs_review": barrier["needs_review"],
        "expected_before": exp_before, "expected_after": exp_after,
        "before_correct": obs[0]["status"] == exp_before,
        "after_correct": barrier["status"] == exp_after,
        "indicators": record["indicators"],
        "artefacts": artefacts,
    }
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(row, indent=2))
    print(site["name"], series["data_source"], [o["status"] for o in obs],
          "->", barrier["status"], "window", barrier["removal_window"],
          "water", [o["water_area_ha"] for o in obs], flush=True)
    return row


def main():
    out_root = Path("outputs/development")
    out_root.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[1:] or [s["name"] for s in SITES]
    todo = [s for s in SITES if s["name"] in wanted]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda s: run_site(s, out_root), todo))
    done = {r["name"] for r in results}
    for site in SITES:
        cache = out_root / site["name"] / "result.json"
        if site["name"] not in done and cache.exists():
            row = json.loads(cache.read_text())
            if row.get("version") == VERSION:
                results.append(row)
    results.sort(key=lambda r: [s["name"] for s in SITES].index(r["name"]))
    (out_root / "results.json").write_text(json.dumps(results, indent=2))
    removals = [r for r in results if r["kind"] == "removal"]
    n = len(removals)
    before_ok = sum(r["before_correct"] for r in removals)
    after_ok = sum(r["after_correct"] for r in removals)
    uncertain = sum(o["status"] == "Uncertain" for r in results
                    for o in r["observations"])
    total_obs = sum(len(r["observations"]) for r in results)
    lines = ["# Development-site validation (honest summary)", "",
             f"Sites: {len(results)} ({n} documented European barrier removals, "
             "1 partial removal, 1 no-change control, "
             "1 insufficient-evidence case) across "
             "France, Estonia, Spain, Finland, Lithuania, UK, Denmark. "
             "Denser same-season time series per site; reach polygons from "
             "the OSM waterway centreline where available.", "",
             "| Site | Kind | Recorded removal | Obs statuses | Final "
             "(expected) | Removal window | Water ha series |",
             "|---|---|---|---|---|---|---|"]
    for r in results:
        o = r["observations"]
        lines.append(
            f"| {r['label']} | {r['kind']} | {r['recorded_removal']} | "
            f"{' → '.join(x['status'] for x in o)} | {r['status']} "
            f"(exp. {r['expected_after']}) | {r['removal_window']} | "
            f"{' → '.join(str(x['water_area_ha']) for x in o)} |")
    lines += ["", f"Removal sites: before-period Present {before_ok}/{n}, "
              f"final Absent {after_ok}/{n}. Uncertain observations: "
              f"{uncertain}/{total_obs} (counted as not-correct above, "
              "never hidden).",
              "", "Caveats: coordinates are dam/locality points from public "
              "inventories + OpenStreetMap (Salantai is a representative "
              "point ~120 m from the former outlet; Garlogie removal was "
              "partial, dam sides retained; La Roche-qui-Boit shares the "
              "Sélune project with Vezins). Small weirs and staged removals "
              "are hard at 10 m and may legitimately return Uncertain + "
              "needs_review. Association is not causality."]
    (out_root / "summary.md").write_text("\n".join(lines) + "\n")
    print(f"removals before {before_ok}/{n} after {after_ok}/{n} "
          f"uncertain {uncertain}/{total_obs}")


if __name__ == "__main__":
    main()
