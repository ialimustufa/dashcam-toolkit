# Roadmap

[Version 3.1.1](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.1.1) is the latest release. Trip Memory creates a scenic album, a searchable recording index and two silent films. All four work without an AI model. Keep the source videos connected until rendering finishes.

| Version | Status | Focus |
| --- | --- | --- |
| 3.1.1 | Released | CLIP setup for skipped agent folders and restored sparse text recognition for road signs |
| 3.1.0 | Released | Scenic albums, optional local visual search and more reliable reuse of recordings |
| **3.2.0** | **Next** | Independent edits for the widescreen story and the vertical dashboard film |
| 3.3.0 | Planned | Card detection, backup planning and storage estimates |
| 4.0.0 | Longer term | An offline timeline and collections across trips |

## 3.1.0 — Released

- **More of the journey.** Trip Memory selects up to 72 distinct photos by default, spreading picks across drives and ten-minute stretches. Reviewed selections take priority. Chapter links help readers navigate reviewed albums.
- **Optional scenic ranking.** The installer offers [CLIP ViT-B/16](https://huggingface.co/openai/clip-vit-base-patch16/tree/main) once for all agents. Press Enter to skip it. The add-on takes about 1.1 GB on Apple Silicon, including 603 MB of model files and the packages. Allow 3 GB free during setup on a Mac.
- **Local visual search.** Search indexed images by description or example. CLIP considers both exterior cameras, looks for distinct views such as ridges, bridges and coastline, and penalises repetitive stops. It processes batches on Apple Silicon or CPU and reuses cached image features.
- **Reliable re-runs.** New join receipts and archive fingerprints tolerate card remounts and metadata changes. Older receipts upgrade on an exact match. The toolkit preserves unverifiable older videos, which can mean one extra copy.
- **Clear completion status.** Missing requested films produce a partial result in both the terminal and background jobs. The Windows launcher waits for the add-on process and returns its exit status. Setup verifies pinned package and model hashes.

### Scenic selection follow-up

Keep these checks open until measured on independent trips. Use synthetic fixtures in automated tests and keep personal footage local.

- [ ] Compare standard and CLIP albums against a 3.0.1 baseline in a blind review. Aim for 10 keepers among the first 12 on trips with enough good views. Count duplicates as misses.
- [ ] Review the six-minute service stop with and without GPS. Target zero stop photos in the highlights and preserve the entire stop in the index. Check the ghats, lake, forest bends and distinct rear views.
- [ ] Review real coastal, desert, winter, sparse and night drives. Tune the balance of scene match, composition, uniqueness, lighting, visibility and motion on separate trips.
- [ ] Compare ViT-B/16 with ViT-B/32 and ViT-L/14 on the same frames before offering another model. Measure first and repeat runs, peak memory, storage and cache reuse on Apple Silicon and CPU.
- [ ] Exercise interrupted downloads, offline search after card removal and native Windows cancellation. Confirm that switching models keeps cached results separate.

## 3.2.0 — Cinematic storytelling and a redesigned dashboard

**Goal** — The two videos should give someone a reason to watch both. For example, hold on Pawna Lake as it appears between the trees in widescreen. In the dashboard film, stay with the sequence of bends leading down to the water.

Version 3.1.0 uses a shared shot plan for both cuts. Build a private list of candidate sequences for the two editors, including motion that missed the album. Record the camera, time range, quality, scene, duplicate group and reasons for selection. A great bend can make a compelling driving clip even when no single frame stands out. Both cuts must work with standard selection and reuse saved scene analysis when available.

### Two edits from one outing

| Decision | Cinematic film · 1920×1080 | Dashboard film · 1080×1920 |
| --- | --- | --- |
| Selection | Strong landscapes, reveals, changing light and a memorable final view | Connected bends, elevation changes when reliable, bridges, tunnels and clear motion |
| Story | Establish the setting, build toward a reveal, then close on the return or last good view. Follow the actual light and time of day. | Progress chronologically through the drive. Keep the approach, turn and exit together. |
| Pacing | Hold key views at real speed for roughly 4–7 seconds. Shorten connecting roads. | Stay near real time through manoeuvres. Speed up uneventful links and show the playback factor. |
| Styling | Gentle colour and exposure matching across cuts, minimal titles and a short route ending when available | Give the road and speed priority. Keep the rear inset, route, distance, speed trace and GPS-derived G-force readable at phone size. |

### Build in order

1. **Separate the edit plans.** Sample more closely around scene changes and bends within a per-drive decoding budget. Give each cut its own source ranges, speed factors, durations and frame counts. Share decoded work only for identical ranges and settings. Honour explicit picks and still-only exclusions. Support old archives by rebuilding missing candidates from available sources.
2. **Make the widescreen story.** Group consecutive views into sequences. Use the scene labels, lighting and camera times to choose an opening, a scenic peak and a closing shot when the footage allows. Check frames around each reveal for trucks and glare. Match adjacent shots without clipping bright skies or crushing shadows. Keep a short trip short.
3. **Build the driving sequence and dashboard.** Rank continuous sections using heading changes, trustworthy altitude and motion. Redraw the vertical layout around the road. Match the rear camera, speed, route marker and estimated G-force to source time through every cut and speed change. Hide unavailable readings, break traces at GPS gaps and omit a missing rear view.
4. **Resume each film independently.** Include the cut, source fingerprints, timing, visual settings and relevant GPS inputs in checkpoints. Preserve a completed widescreen film if the dashboard fails. Keep `partial` until both requested films are ready.

### Release checks

- [ ] In a fixture with a lake reveal and a separate hairpin sequence, the cinematic cut holds the reveal and the dashboard retains the full turn. Compare source intervals and watch both films. Shared highlights are fine when the footage is sparse.
- [ ] Validate each film independently at 30 fps with no audio, the expected dimensions and a target near 45 seconds when coverage permits. Check that opening and closing titles fit on a phone.
- [ ] With synthetic timecodes and known camera offsets, verify source-time alignment within one output frame at 1×, 2× and 5× and immediately after cuts. Compare telemetry against interpolated source samples. Do not claim frame-level accuracy for real cameras with coarse timestamps.
- [ ] Test front-only footage, missing GPS, a mid-shot GPS gap, a rear dropout and an overnight drive. Never invent a route, elevation change, time of day or speed.
- [ ] Build both films from standard and CLIP selections. Reuse cached analysis without running the model again. Confirm a 3.0.1 archive with available clips can still produce both edits.
- [ ] Interrupt the dashboard render, then resume. Verify the completed widescreen file is unchanged. Editing one cut invalidates only the affected work.

**Code and tests** — Split planning in `trip_memory.py` and rendering in `trip_films.py`. Reuse `motion.py`, `gauges.py` and the shared GPS calculation. Extend archive and job tests with per-cut timing and recovery cases.

## After 3.2.0

- **3.3.0 — Card detection and storage.** On insertion, identify new drives, preserve GPS logs and previews, and suggest likely outings. Estimate temporary space, final size and processing time before rendering. Show reclaimable space from abandoned jobs for review. Report completion and the next backup estimate. Leave original footage untouched by default.
- **4.0.0 — Local driving history.** Browse an offline timeline, find similar scenes across trips and turn saved searches into collections, bridge compilations or a mountains-only annual recap. Show which memories can play offline and which edits need a reconnected source.

For each release, run the full automated suite, test clean installation and upgrades, build the documentation and update the agent instructions. Compare the 3.2 films against 3.1.0 on the same trips.

## Other backlog

- [ ] **cleanup**: find what can go. That means duplicate imports, parking clips with nothing happening, and footage older than N days that isn't an event. The list must be reviewed before anything is deleted.
- [ ] **Address search**. Resolve street names for `ask --near` with an opt-in geocoder. Coordinate, speed and time filters already work offline.
- [ ] **share**: compress a clip for WhatsApp, email or social media (size or length target), optionally with `privacy` applied.
- [ ] **dual-view**: front and rear side by side or picture-in-picture, in sync.
- [ ] **route-map**: a picture (PNG) of a drive's route, coloured by speed, for reports and sharing. The replay page already shows the route on an interactive map.
- [ ] **film captions**: the speed, place or date drawn on the film's timelapse, and a picture-in-picture rear view.
- [ ] `--from`/`--to` for `nearmiss`, `events` and `log`, `--drive` and `--from`/`--to` for `trips` (like `replay`), and `--out` for `log` (it has `--csv`), like the other commands. On a big card, `trips` can only join everything at once.
- [ ] **gps-export**: GPX, KML or CSV straight from clips, without joining anything, and a speed graph.

## Cameras

- [ ] Verify Viofo, Nextbase and BlackVue naming and timing with real sample files.
- [ ] Read GPS from more cameras: Viofo and other Novatek layouts, BlackVue `.gps` NMEA files, Nextbase, and GoPro GPMF (GoPros are often used as dashcams).
- [ ] Confirm the 70mai parking-mode prefix (`PA`?) and its timing.
- [ ] Emergency-clip pre-roll for brands other than 70mai.
- [ ] Let standalone media commands reuse the GPS cache from a matching Road Memory library.
- [ ] Decode the rest of the 70mai GPS block. It holds more values that change about 4 to 5 times a second (a float at 0x15d, integers at 0x161, 0x165 and 0x169, and a status string at about 0x1dd), possibly the G-sensor. Tests so far found no link to the GPS motion, so `nearmiss` doesn't use them yet.

## Ideas

- [ ] **stamp-reader**: read the on-screen time and speed with OCR, for cameras whose files carry no GPS, or to check a camera's clock. On 70mai, it would also pin each clip's start to the frame (the file name is only good to about a second).
- [ ] **plate-blur**: blur number plates and faces before sharing (needs a detection model, so probably an optional extra).
- [ ] **place names**: reverse geocoding for the report and log (a street and town instead of coordinates). This needs an online service, so it must be opt-in.
- [ ] **exact cuts**: frame-accurate cut points, by re-encoding only the first second.
- [ ] Windows: test natively, not just under WSL.
- [ ] Move the docs site from Material for MkDocs to its successor, Zensical, before Material's end of life (May 2027).
