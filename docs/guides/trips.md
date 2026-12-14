# Watch whole drives

Dashcams split every drive into short clips, usually 1 or 3 minutes. `trips` puts them back together: one video per drive and camera, plus the route as a GPX file.

!!! tip "Ask your agent"
    *"Join each drive into one video"* or *"Make yesterday's drive into a single front-camera video"*.

```bash
python3 scripts/dashcam.py trips ~/Dashcam/2026-11-19
```

```text
1 drive(s), split where recording stops for more than 5 min:
    1  2026-11-19 16:54-17:03      9 min  front+rear     6 clips    2.2 GB  GPS

Writing to /Users/you/Dashcam/2026-11-19/dashcam-output/trips
  joining 3 clip(s) -> 2026-11-19_16-54_to_17-03_front.mp4 ...
  DONE  2026-11-19_16-54_to_17-03_front.mp4  (9 min, 1.4 GB)
  GPS   2026-11-19_16-54_to_17-03.gpx  (1.2 km, 540 points)
  joining 3 clip(s) -> 2026-11-19_16-54_to_17-03_rear.mp4 ...
  DONE  2026-11-19_16-54_to_17-03_rear.mp4  (9 min, 531.7 MB)
```

## What counts as a drive

Clips of normal recording that follow each other, with no pause longer than 5 minutes. A stop for fuel or coffee longer than that starts a new drive. Change it with `--gap`:

```bash
python3 scripts/dashcam.py trips ~/Dashcam --gap 20      # treat stops of up to 20 min as one drive
python3 scripts/dashcam.py trips ~/Dashcam --list        # just show the drives
```

Emergency and parking clips are left out by default, because emergency clips repeat footage that's already in the normal recording. Add `--all-kinds` to include them.

## Lossless, and fast

The clips are joined without re-encoding: the video in the joined file is the camera's video, packet for packet. That's why a 9-minute drive takes about 2 seconds, and why the joined file is the same size as the clips together.

If a camera's clips change format part-way, for example after you changed the resolution, that drive is written as numbered parts (`_part1`, `_part2`).

## The route

Joined videos can't keep the camera's hidden GPS track (ffmpeg can't copy it), so `trips` saves each drive's route as a `.gpx` file. Open it in [Google Earth](https://earth.google.com), [gpx.studio](https://gpx.studio), Strava, or any map app. Each point has the time, speed and heading. Use `--no-gpx` to skip it.

The speed and location stamp drawn on the picture is part of the video, so it's always kept.

## Options

| Option | What it does |
|---|---|
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
| `--camera front\|rear\|interior\|all` | Only join this camera. Default all. |
| `--mute` | Leave out the audio. |
| `--list` | Only list the drives. |
| `--all-kinds` | Also include emergency and parking clips. |
| `--no-gpx` | Don't save the route. |
| `--out DIR` | Where to save. Default `dashcam-output/trips`. |
