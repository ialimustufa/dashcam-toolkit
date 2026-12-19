# Roadmap

Version 2.0 adds a searchable Road Memory archive, trip albums and films, Dashcam Wrapped, postcards and solar galleries. These ideas remain open. Sample footage is welcome.

## Next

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
