# Satellite Change Detection Assistant

Evidence-first satellite change indicators and river-barrier assessment for
a site + question: MNDWI water area (ha), Sentinel-1 flood area (ha), NDVI,
NDBI, dNBR, NDTI, NDCI, plus barrier status Present/Absent/Uncertain with a
removal window. Answers are derived only from computed before/after
evidence; insufficient valid data returns `Uncertain` with
`needs_review: true`. No hard-coded answers, no location-specific branches.

## Run

```bash
docker compose up --build
# viewer + API at http://localhost:8000
```

Local dev (Python 3.11+):

```bash
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
pytest -q            # offline; uses labelled synthetic scenes
```

No credentials are needed: Planetary Computer STAC search is public and
raster access uses its public SAS token endpoint. Set
`SATASSIST_OFFLINE=1` to force the labelled synthetic demo data.

## API

- `POST /sites` — create/analyze a site. Body: `location {lat, lon}` **or**
  `site_id`, `question` (required), `radius_m` 50–5000 (default 500),
  `period_before`/`period_after` `{start, end}`, `event_date`,
  `zones[]` (`{name, polygon?}`; zones named *upstream*/*downstream*
  define barrier reaches), `indicators[]`, `language`.
- `GET /sites/{id}/indicators` — before/after/delta per indicator + valid fraction.
- `GET /sites/{id}/evidence` — scenes used, method, calibrated thresholds,
  zone aggregation, limitations, needs_review.
- `GET /sites/{id}/outputs` — writes COG (MNDWI before/after), GeoJSON
  water polygons, PNG before/after chip and `answers.jsonl` under
  `outputs/{site_id}/`, returns their paths.
- `POST /ask` — evidence-first answer; barrier/dam/weir questions return
  the barrier assessment (status, removal window, association vs causality).
- `GET /` — web viewer. `GET /health` — liveness.

## Data & method (summary)

Per period: up to 3 Sentinel-2 L2A scenes (cloud < 60%) and 2 Sentinel-1
RTC scenes from Microsoft Planetary Computer, SAS-signed COG window reads
clipped to the AOI, SCL cloud/shadow masking, per-band nan-median
compositing on a common ~10 m grid. MNDWI/SAR thresholds are
Otsu-calibrated within documented clamps and reported in the evidence.
If real raster access is unavailable the pipeline falls back to clearly
labelled `SYNTHETIC_DEMO` arrays (see `data_source`). Full details,
formulas, barrier rules, failure cases: `docs/method-note.md`.

## Layout

- `app/indices.py` — index math from band arrays (unit-tested)
- `app/raster.py` — STAC search, SAS signing, COG AOI reads, compositing
- `app/barrier.py` — barrier presence/removal logic (channel continuity)
- `app/reach.py` — upstream/downstream reach polygons from OSM centrelines
- `app/outputs.py` — COG / GeoJSON / PNG / JSONL writers
- `app/synthetic.py` — labelled synthetic scene generator (offline fallback)
- `app/service.py` — analysis + evidence-first answering
- `app/main.py` — FastAPI endpoints; `static/index.html` — viewer
- `tests/` — index, API, barrier, calibration, zone and output tests

## Data sources, licences, attribution

- **Sentinel-1 / Sentinel-2** data: © European Union, Copernicus Sentinel
  data, free and open under the Copernicus Sentinel Data Legal Notice;
  accessed via **Microsoft Planetary Computer** (STAC API + SAS token
  endpoint), subject to the Planetary Computer terms of use. Scene IDs
  used for each analysis are listed in the evidence payload.
- **OpenStreetMap** waterway centrelines for reach polygons:
  © OpenStreetMap contributors, ODbL.
- **Libraries**: FastAPI, Uvicorn, Pydantic, NumPy, httpx, rasterio/GDAL,
  Pillow — all open source (MIT/BSD/Apache/X11-style licences).
- No personal credentials, API keys or private data are used or shipped.

## Development validation & submission
- `scripts/development_sites.py` — ten development sites (7 documented
  European removals, 1 partial removal, no-change control,
  insufficient-evidence case); results in `outputs/development/`
  (summary + artefacts). Stage 5: before Present 3/7, final Absent 5/7.
- `scripts/benchmark.py` — cold vs cached two-period timing
  (`outputs/benchmark.json`).
- `scripts/make_submission.py` — builds `dist/*.zip` submission bundle.
- `docs/demo-video-script.md` — ≤5-minute demo narration + checklist.
- `docs/demo-video.mp4` — rendered demo video, ~95 s: hook, a real
  live recording of the viewer answering the Vezins question
  (`scripts/record_demo.py` drives the actual UI against the live API;
  waiting time sped up and labelled), plain-words verdict with the
  water-area series (summer composites; the 2017–2018 drop is
  reservoir emptying before 2019–2020 dismantling), comparator,
  honest validation, a real sub-pixel Gelt weir returning Uncertain,
  and a try-it ending. Piper en_US-lessac-medium narration at a calm
  explaining pace, loudnorm -16 LUFS, burned-in captions wrapped to
  fit. Public link: https://youtu.be/E9u_1dsENgg
  (re-upload pending owner approval of this cut)
- Code: https://github.com/MasIndra1986/satellite-change-detection-assistant
