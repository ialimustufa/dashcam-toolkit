# Trip memories

When someone asks to make a trip memory or remember an outing, create the entire set without asking which format they want. A request specifically for one film, an album only, an index or a backup takes precedence.

## Find the outing

1. Check the mounted card, library and any existing Road Memory for the named trip. Identify the camera dates, destinations and drive legs, including the return and stops between legs. Scope to the requested outing. If two different trips still fit, ask which one.
2. Reuse its archive or choose a local `--memory` directory for this trip. Keep the card read-only. Pass only matching clip files or folders to `index` because date filters apply to exports. Include the front and rear cameras. Leave raw video in place unless a backup was requested.
3. Look for a 70mai `GPSData*.txt` log. If one covers the outing, give `trip-memory` that file with `--gps-log` and the exact trip window. Use camera-local timestamps and an exclusive end time. Use dates for whole days only. This can recover distance when clips have rolled off the card. Check the track against the known stops. For trips selected by drive number, omit `--gps-log`. The toolkit automatically uses verified cached or discovered logs within each drive window and fills missing intervals from clip GPS. Describe distances as GPS estimates and flag missing legs.

## Choose the scenery yourself

- Inspect contact sheets with the image viewer. Write them to local temporary storage with `sheet FILES --out TEMP --camera front`. Cover all legs, then sample promising clips at 1–5 second intervals. Check the rear for views that only open up after a bend. With offline sources, inspect the cached gallery instead.
- Use `index FILES --memory DIR --every 10` for an initial pass if needed. Re-index just the best clips at `--every 1` or `--every 2` to capture short reveals. Match the reviewed times and cameras to frame IDs with `ask --memory DIR --from START --to END --limit 5000 --json`. A frame ID must come from that archive.
- Aim for up to 24 distinct photographs. Lead with the strongest landscape. Look for open water, ridges, ghats, winding roads, forest, bridges and changing light. Skip fuel and service stops, parking, queues, glare, obstructed views and repeated compositions. Avoid paired front and rear duplicates. Never fill a quota. Automated colour and quality scores cannot decide whether a view is scenic.
- Choose up to 12 well-spaced front highlights with room for motion on either side. Check nearby frames for passing obstructions. Give them short accurate captions. Keep big reveals at real speed and use 2–5× for connecting roads. Keep occasional rear photographs as stills. Build a temporary JSON list in album order, replacing the sample IDs below. Mark still-only choices explicitly.

```json
[
  {"id": "FRAME_ID_1", "caption": "Above the lake", "factor": 1},
  {"id": "FRAME_ID_2", "caption": "Looking back across the valley", "film": false},
  {"id": "FRAME_ID_3", "caption": "Forest bends", "factor": 3}
]
```

## Render and check

```bash
python3 "$DASHCAM" trip-memory --memory "$MEMORY" --from "$START" --to "$END" \
  --title "$TITLE" --picks "$PICKS" --out "$OUTPUT" --json
```

Add `--gps-log "$LOG"` when applicable. Use the returned directory because existing exports get a numbered sibling. A previously reviewed scenic collection can replace the JSON list with `--collection NAME`. Use `--album-only` only for an explicitly limited request.

Open the local page and check a selection of photos and film frames. Check the returned film list, warnings, duration, dimensions and audio streams with ffprobe. Both cuts target 45 seconds at 30 fps and use real moving clips without cabin audio. A shorter film is fine for sparse footage.

- `index.html` opens the scenic slideshow, both videos and a link to the separate searchable `archive.html`. Keep the directory together.
- `widescreen.mp4` is the 1920×1080 cinematic cut with a moving title and, on longer cuts with GPS, an animated route at the close.
- `dashboard.mp4` is the 1080×1920 coastal-drive style cut with a paired rear inset where available, speed, GPS-derived G-force, clock, distance, speed chart and route. Check that the gauges follow the moving footage.

Resolve render errors before declaring success. Without GPS, deliver the clock and scene version and explain which gauges are absent. With offline originals, preserve the available album and index, look for verified library copies, and identify any missing films. Never substitute a slideshow for the original footage. Link the page and both actual films in the response. Keep the private index and route local.
