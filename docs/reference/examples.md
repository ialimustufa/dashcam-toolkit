# Command examples

Run these from the folder containing `scripts/dashcam.py`. On Windows use `py` in place of `python3`. Substitute your card, backup folder, camera dates and drive numbers. Pick the examples you need. For every option, see the [command reference](cli.md).

## Inspect and back up a card

Check the setup, list the drives, then check the recording for gaps or damaged clips. The last command copies and verifies your footage, leaving the originals on the card.

```bash
python3 scripts/dashcam.py doctor
python3 scripts/dashcam.py scan /Volumes/SDCARD
python3 scripts/dashcam.py health /Volumes/SDCARD
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam
```

## Watch a drive

Join clips by drive and camera. With supported GPS data, export a drive log and open a synchronised replay with speed and route.

```bash
python3 scripts/dashcam.py trips ~/Dashcam
python3 scripts/dashcam.py log ~/Dashcam
python3 scripts/dashcam.py replay ~/Dashcam
```

## Find an incident

Make a contact sheet, cut 20 seconds on either side of a moment, collect emergency clips or review hard braking and sharp turns.

```bash
python3 scripts/dashcam.py sheet ~/Dashcam --from "2026-11-19 16:56" --to "2026-11-19 16:58" --every 2
python3 scripts/dashcam.py moment ~/Dashcam --at "2026-11-19 16:57:05" --before 20 --after 20
python3 scripts/dashcam.py events ~/Dashcam --collect
python3 scripts/dashcam.py nearmiss ~/Dashcam --reel
```

Keep evidence packs private. For sharing, make a separate copy and check the stamp, faces and plates yourself.

```bash
python3 scripts/dashcam.py pack ~/Dashcam --at "2026-11-19 16:57:05" --note "At the signal" --zip
python3 scripts/dashcam.py privacy ~/Dashcam/2026-11-19 --blur-stamp
```

## Make a trip memory

Keep the originals connected while both films render. Use the card path directly if you only want the memory. This does **not** back up the original recordings.

```bash
python3 scripts/dashcam.py trip-memory ~/Dashcam --from 2026-11-19 --to 2026-11-19 --title "The lake road"
```

The [album and films](../guides/road-memory.md#trip-memories) work without CLIP. If automatic scenic ranking is enabled, add `--no-ai` to skip it for this trip. Use `--album-only` to skip both films.

## Build and search a local archive

Index once, then browse matches, create a postcard, find sunsets or make a year in review. Keep originals available for video exports.

```bash
python3 scripts/dashcam.py index ~/Dashcam
python3 scripts/dashcam.py ask "night" --gallery
python3 scripts/dashcam.py postcard --style palette --living --share
python3 scripts/dashcam.py sunset --atlas --tz Asia/Kolkata
python3 scripts/dashcam.py wrapped --year 2026 --stories --reel
```

### Optional visual search

Check [CLIP setup and storage](../getting-started/install.md#optional-clip-add-on) without downloading anything.

```bash
python3 scripts/dashcam.py setup-ai
```

If you want the add-on, install and enable it once.

```bash
python3 scripts/dashcam.py setup-ai --install
```

Index photos with the model before searching by description or reference image. Use the same archive for each command.

```bash
python3 scripts/dashcam.py index ~/Dashcam --ai --every 10
python3 scripts/dashcam.py ask "a bridge over open water" --ai --gallery
python3 scripts/dashcam.py ask --like ~/Pictures/lake.jpg --ai --limit 5
```

## Edit a film or light trail

Choose a drive number from `scan`. For the first example, supply your own music file or omit `--music song.mp3`.

```bash
python3 scripts/dashcam.py film ~/Dashcam --title "Goa 2026" --keep "2026-11-19 16:59:10+20" --music song.mp3
python3 scripts/dashcam.py social ~/Dashcam --drive 3 --hide-ends 5 --title "Sea Link at night"
python3 scripts/dashcam.py trails ~/Dashcam --drive 3
```

## Run a long export in the background

Replace `1` with the job ID printed on submission. Use `resume` after an interruption or after reconnecting missing footage for a partial job.

```bash
python3 scripts/dashcam.py jobs submit wrapped --year 2026 --stories --reel
python3 scripts/dashcam.py jobs list
python3 scripts/dashcam.py jobs status 1
python3 scripts/dashcam.py jobs resume 1
```

See [background jobs](../guides/jobs.md) for cancellation, retries and logs.
