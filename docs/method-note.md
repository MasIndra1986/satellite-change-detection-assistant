# Method Note — Satellite Change Detection Assistant

## 1. Framing
Each analysis binds a location (lat/lon, or a known `site_id`), a radius
(50–5000 m), a before/after period pair (optionally anchored by an event
date), optional zones (GeoJSON-like polygon rings), and a natural-language
question. The system is evidence-first: every number in an answer is
computed from imagery for that AOI and periods, the scenes and thresholds
used are returned in the evidence payload, and when the usable evidence is
insufficient the answer is **Uncertain** with `needs_review: true`. There
are no hard-coded answers and no location-specific branches; the same code
path serves every site.

## 2. Data access
Scene discovery uses the Microsoft Planetary Computer STAC API
(`sentinel-2-l2a`, `sentinel-1-rtc`), which is public. Asset hrefs point to
Azure Blob containers; read access uses Planetary Computer's public SAS
token endpoint (`/api/sas/v1/token/{account}/{container}`), cached in
memory — no personal credentials are required or stored. Raster windows
are read with rasterio over HTTP range requests on the cloud-optimized
GeoTIFFs, clipped to the AOI bounding box and resampled (bilinear) onto a
common square grid of roughly 10 m pixels (clamped to 32–512 px per side).
Sentinel-2 digital numbers are scaled with each asset's published
`raster:bands` scale/offset (0.0001 / −0.1); Sentinel-1 RTC gamma-0 linear
power is converted to dB as `10·log10`. If real access fails (offline,
no scenes, network error), the pipeline falls back to deterministic,
clearly labelled `SYNTHETIC_DEMO` arrays and says so in `data_source`;
partial real composites list exactly which bands were synthetic-filled.

## 3. Compositing and quality gates
Per period, up to three Sentinel-2 scenes with scene cloud cover below 60%
(least cloudy first) and up to two Sentinel-1 scenes are combined by
per-band nan-median, which suppresses residual cloud and speckle.
Sentinel-2 SCL classes for no-data, saturated/defective, cloud shadow,
medium/high-probability cloud, thin cirrus and snow are masked to NaN
before compositing. NaNs propagate through every index; each indicator
reports its valid-pixel fraction, and below 0.60 it is marked
`insufficient_data` and cannot support a confident answer.

## 4. Indicators
- **MNDWI water area (ha)** — (Green−SWIR1)/(Green+SWIR1), Xu (2006).
- **Sentinel-1 flood area (ha)** — VV backscatter below a dB threshold;
  smooth water reflects radar away from the sensor. Permanent water is not
  subtracted from a separate reference layer in this version, so the value
  is total open-water extent seen by SAR; the before/after delta is the
  flood-relevant quantity.
- **NDVI** vegetation vigour, **NDBI** built-up extent, **dNBR** burn
  severity (NBR_before − NBR_after), **NDTI** turbidity, **NDCI**
  chlorophyll. Areas use the grid pixel size; index indicators report
  AOI means. Zone polygons, when supplied, get their own water-area
  before/after/delta aggregation by ray-casting rasterization.

## 5. Threshold calibration
Fixed literature thresholds (MNDWI > 0; VV < −17 dB) are starting points.
For each analysis the threshold is recalibrated with Otsu's method on the
pooled before/after distribution, then clamped to a documented range
(MNDWI −0.10…0.30; VV −20…−14 dB) so calibration can adapt to local water
colour or incidence geometry without running away on unimodal scenes.
The Otsu value, clamp and final threshold are recorded in the evidence
payload for reviewer scrutiny. Thresholds are not validated against
ground truth; that limitation is stated in every payload.

## 6. River-barrier assessment
The required use case is barrier (dam/weir) presence and removal,
especially on European rivers. From each period's water mask we derive:
channel **continuity** (water fraction of the central transect band
crossing the site), **impoundment ratio** (upstream water area /
downstream water area), reach water areas, and valid fraction. Reaches
come from caller-supplied zones named upstream/downstream when present;
otherwise the AOI is split across the water mask's principal (flow) axis
and the wetter half is treated as the impounded side — labelled
`proxy_principal_axis` in the output. An observation is **Present** when
continuity ≤ 0.45 and impoundment ≥ 1.8, **Absent** when continuity
≥ 0.70 and impoundment ≤ 1.4, otherwise **Uncertain**. The removal
window is [last Present observation, first later Absent observation].
Fewer than two usable observations, low valid fraction, or conflicting
metrics return Uncertain + `needs_review`. The payload separates
**association** (metric deltas across the window) from **causality**,
which imagery alone cannot establish.

## 7. Outputs
`GET /sites/{id}/outputs` writes, per site: MNDWI before/after
cloud-optimized GeoTIFFs (tiled, deflate, overviews, EPSG:4326), water
polygons as GeoJSON, a side-by-side false-colour (NIR/Red/Green) PNG
before/after chip, and an `answers.jsonl` record with indicators, barrier
assessment, data source and review flag. The web viewer at `GET /` posts
to `/ask` and renders the answer, review warning and full evidence JSON.

## 8. Failure cases and limitations
Persistent cloud (tropics, winter high latitudes) can leave a period with
no usable optical composite; SAR still contributes. Narrow barriers
(< 1–2 pixels) and turbid or vegetation-covered water weaken MNDWI.
The principal-axis reach proxy can mislabel upstream/downstream on
meandering or multi-channel reaches — supply zone polygons for
decision-grade work. Two-period analyses bound a removal window only to
the period gap; denser time series would narrow it. Areas inherit grid
resampling error (~1 pixel along shorelines).

## 9. Reproducibility
`docker compose up` serves API + viewer on port 8000 (Python 3.12,
4 vCPU/16 GB, no GPU). `pytest -q` runs offline (`SATASSIST_OFFLINE=1`)
against labelled synthetic scenes; the same tests exercise barrier logic,
calibration clamps, zone rasterization and output writers. A two-period
real analysis is dominated by COG window reads (tens of seconds cold,
cache-warm thereafter).

## 10. Stage-3 additions
**Flood minus permanent water.** The Sentinel-1 flood indicator subtracts
a permanent-water reference layer (optical MNDWI water present in *both*
periods) from the SAR open-water mask, per specification; gross SAR water
and the excluded permanent area are reported alongside the net flood area.
**Bimodality gate.** Otsu calibration is accepted only on demonstrably
bimodal scenes: Pearson bimodality coefficient BC=(skew²+1)/kurtosis
> 0.60, Otsu effectiveness eta ≥ 0.50, minority class ≥ 2%. On unimodal
scenes (land-only, water-only, uniform backscatter) the documented fixed
threshold is kept and the rejected Otsu value plus diagnostics are
reported, so thresholds cannot drift. **Development validation** on five
documented European removals (Vezins FR, Sindi EE, Yecla de Yeltes ES,
Tikkurila FI, Inturia ES) is in `outputs/development/summary.md` with
per-site COG/GeoJSON/PNG/JSONL artefacts; Uncertain outcomes are counted
as not-correct, never hidden.

## 11. Stage-4 additions
**Channel continuity.** Continuity is now measured along the channel:
water pixels are projected onto the water mask's principal (flow) axis
and continuity is the fraction of along-axis bins through the site that
contain water in the channel corridor. The earlier whole-transect water
fraction read ~0.02 for any narrow river and could never signal Absent.
Present = impoundment ratio ≥ 1.8 with continuity ≤ 0.75 (a reservoir
itself fills along-channel bins); Absent = continuity ≥ 0.70 with
impoundment ≤ 1.4. Removal signals also fire on impoundment collapse
(upstream-reach water loss ≥ 80% with total water loss ≥ 30%).
**Reach polygons.** When no upstream/downstream zones are supplied,
reaches are derived generically from the nearest OpenStreetMap waterway
centreline (official OSM API map call, Overpass mirrors as fallback;
ways stitched across segments, split at the site, buffered 75–300 m;
© OpenStreetMap contributors, ODbL). Caller zones still win; the
principal-axis proxy remains the labelled fallback.
**Denser time series.** `analyse_periods` evaluates 2–5 same-season
periods per site with pooled threshold calibration; synthetic-filled
periods are excluded from calibration and marked insufficient, never
used as evidence. Wet-season windows are used where summer reservoirs
run dry (Yecla de Yeltes).
**Validation.** Ten development sites (8 documented removals across
France, Estonia, Spain, Finland, Lithuania, UK; 1 no-change control in
Denmark; 1 sub-pixel insufficient-evidence weir in England):
before-period Present 5/8, final Absent 3/8, Uncertain 21/37
observations; the no-change control stayed Present and the
insufficient case stayed Uncertain. Small/staged/partial removals
remain hard at 10 m — see `outputs/development/summary.md`.
**Speed.** Composites and whole-question results are cached in memory;
COG reads are semaphore-bounded and scenes/bands/periods run in
parallel. Measured two-period questions (`scripts/benchmark.py`,
`outputs/benchmark.json`): cold within the 180 s budget, cached
effectively instant (≤ 15 s budget).

## 12. Stage-5 additions
**Shadow-water rescue.** Optical water is MNDWI above the calibrated
threshold OR AWEIsh (Feyisa et al. 2014: Blue + 2.5·Green −
1.5·(NIR+SWIR1) − 0.25·SWIR2) > 0 with NDVI < 0.30. AWEIsh keeps water
in topographic/tree shadow (steep gorges, small tree-lined lakes)
separable where MNDWI drops below threshold; the NDVI guard stops
shadowed forest being promoted to water. Rescued hectares are reported
in the evidence method string.
**Centreline-distance reaches.** Reach masks are rasterised by
distance to the OSM centreline segments, not polygon fill: buffered
polygons around meandering centrelines self-intersect and ray-casting
dropped whole downstream lobes (downstream water exactly 0 ha at sites
with a clear downstream river). Degenerate masks (<1% of AOI) fall back
to the labelled proxy split.
**Partial periods.** A period missing only Sentinel-1 (or other
non-optical bands) keeps its real optical water evidence in time-series
assessment; only synthetic-filled optical periods are excluded. The
Sentinel-1 flood indicator is marked insufficient_data when VV was
synthetic-filled. Synthetic fallback scenes are generated at the real
grid size (a 64 px synthetic period previously centre-cropped real
512 px composites to a corner).
**Validation (stage 5).** Ten sites: 7 full removals, 1 partial removal
(Garlogie, centre only — impoundment legitimately remains Present),
1 no-change control (Present), 1 sub-pixel insufficient case
(Uncertain). Full removals: before Present 3/7, final Absent 5/7,
Uncertain 22/37 observations. Tikkurila and Yecla de Yeltes now reach
Absent; Inturia (staged, gorge) and Salantai (small) remain Uncertain.
Yecla's 2020 wet-season composite shows an anomalous 45 ha water spike
(flood/other water in AOI) — flagged here, not hidden; its final
Absent rests on the last usable observation plus needs_review.
