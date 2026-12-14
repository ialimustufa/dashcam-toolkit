# Roadmap

Version 1.2 covers import, trips (with telemetry subtitles), moment, events, evidence packs, privacy, the drive log, near misses, contact sheets for finding a moment by eye, the drive replay page, road-trip films and card health checks. These are next, roughly in order. Ideas and sample footage are welcome: open an issue.

## Next

- [ ] **cleanup**: find what can go. That means duplicate imports, parking clips with nothing happening, and footage older than N days that isn't an event. The list must be reviewed before anything is deleted.
- [ ] **search**: find footage by place ("near this address or coordinate"), by speed ("over 80 km/h") or by time of day, using the GPS track.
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
- [ ] Read 70mai's `GPSDataNNNNNN.txt` log: one line per second with time, position and more, for the whole card at once (reading GPS from every clip on an SD card takes about 2 s per 3-minute clip). On the card tested, it lagged the footage by hours, so it needs care.
- [ ] Remember GPS tracks between runs, so commands on a big SD card don't re-read every clip.
- [ ] Decode the rest of the 70mai GPS block. It holds more values that change about 4 to 5 times a second (a float at 0x15d, integers at 0x161, 0x165 and 0x169, and a status string at about 0x1dd), possibly the G-sensor. Tests so far found no link to the GPS motion, so `nearmiss` doesn't use them yet.

## Ideas

- [ ] **stamp-reader**: read the on-screen time and speed with OCR, for cameras whose files carry no GPS, or to check a camera's clock. On 70mai, it would also pin each clip's start to the frame (the file name is only good to about a second).
- [ ] **plate-blur**: blur number plates and faces before sharing (needs a detection model, so probably an optional extra).
- [ ] **place names**: reverse geocoding for the report and log (a street and town instead of coordinates). This needs an online service, so it must be opt-in.
- [ ] **exact cuts**: frame-accurate cut points, by re-encoding only the first second.
- [ ] Windows: test natively, not just under WSL.
- [ ] Move the docs site from Material for MkDocs to its successor, Zensical, before Material's end of life (May 2027).
