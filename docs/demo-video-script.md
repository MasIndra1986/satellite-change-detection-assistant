# Demo video script (≤5 minutes)

Target runtime 4:30. Screen recording of the local viewer + terminal.
No credentials on screen. Narration in English, burned-in captions.

| Time | Visual | Narration |
|---|---|---|
| 0:00–0:25 | Title card: project name, "evidence-first" | "Satellite Change Detection Assistant. It answers questions about change at a place — including whether a river barrier was removed — using only computed satellite evidence. If the evidence is weak, it says Uncertain." |
| 0:25–0:55 | Terminal: `docker compose up`, viewer opens | "One command starts the API and viewer on port 8000. No credentials, no GPU: Sentinel-1 and Sentinel-2 come from the public Microsoft Planetary Computer catalogue." |
| 0:55–1:40 | Viewer: enter Vezins coordinates, before 2016 / after 2021, question "Was the dam removed?" | "We ask about the Vezins dam on the Sélune in France, removed in 2019–2020. The service composites up to three Sentinel-2 and two Sentinel-1 scenes per period, masks clouds, and calibrates water thresholds only when the scene is demonstrably bimodal." |
| 1:40–2:30 | Before/after chip + indicator table | "MNDWI water area drops as the reservoir drains. Sentinel-1 flood area is reported minus permanent water, so the river itself is not counted as flood. Every number shows its valid-pixel fraction." |
| 2:30–3:20 | Barrier panel: observations, status, removal window | "Barrier status comes from channel continuity and the upstream/downstream impoundment ratio. Present before, Absent after, with the removal window between the observations. Association is reported separately from causality — imagery alone cannot prove cause." |
| 3:20–4:00 | Evidence JSON: scene IDs, thresholds, limitations; outputs folder COG/GeoJSON/PNG/JSONL | "Every answer carries its evidence: scene IDs, thresholds with their calibration diagnostics, method, and limitations. Outputs are COG rasters, GeoJSON water polygons, a before/after PNG and JSONL answers." |
| 4:00–4:30 | Development summary table; tests passing | "On five documented European removals we report accuracy honestly, including Uncertain results. Twenty-four automated tests cover the indices, the bimodality gate, flood-minus-permanent-water, the API and the barrier logic. No hard-coded answers anywhere." |

## Recording checklist
- [ ] Fresh `docker compose up --build`; viewer at http://localhost:8000
- [ ] Pre-warm the Vezins query once (cached run ≤15 s on camera)
- [ ] 1080p, captions on, no personal data/notifications visible
- [ ] Export MP4 ≤5:00, link it in the submission README
