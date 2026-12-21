# Watch whole drives

Dashcams split every drive into short clips, usually 1 or 3 minutes. `trips` puts them back together: one video per drive and camera, with your speed and position as subtitles, plus the route as a GPX file.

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
  joining 3 clip(s) -> 2026-11-19_16-54_to_17-03_rear.mp4 ...
  DONE  2026-11-19_16-54_to_17-03_rear.mp4  (9 min, 531.7 MB)
  GPS   2026-11-19_16-54_to_17-03.gpx  (1.2 km, 540 points)

Speed and position are in each video as a subtitle track: turn on subtitles in your player to see them.
Each drive's route is also saved as a .gpx file (for maps, Google Earth, Strava and similar).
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

## Speed and position as subtitles

Joined videos can't keep the camera's hidden GPS track (ffmpeg can't copy it). Instead, `trips` adds it as a **subtitle track**: once a second, the time, speed, heading and position.

```text
16:59:24   31 km/h   0° N
51.50070, -0.12460
```

Turn on subtitles in your player to see it: in QuickTime, **View > Subtitles**; in VLC, **Subtitle > Sub Track**. It's a separate track, so the video is still the camera's, untouched, and you can turn it off. The rear camera's video gets the front camera's GPS too. Use `--no-telemetry` to leave it out.

Joined videos use `_muted` and `_no-telemetry` in their names when you request those options. The toolkit checks the inputs, settings and video tracks before reusing a join. Older exports stay in place, including any audio or location data they contain. To skip the separate route file as well, add `--no-gpx`. Check which files you select before sharing.

Keep the hidden `.join.json` receipt beside each video. Running `trips` again with the same footage, settings and output folder should print `skip` after a card remount or a Finder tag change. If the joined video's file details change, the toolkit checks its full SHA-256 checksum once and refreshes the receipt on a match.

An older receipt upgrades automatically when its original checks still pass. If those checks already fail, the old receipt has no checksum to verify the video. The toolkit preserves the old file and writes a numbered copy with a new receipt. Later runs can reuse that copy.

## The route

`trips` also saves each drive's route as a `.gpx` file. Open it in [Google Earth](https://earth.google.com), [gpx.studio](https://gpx.studio), Strava, or any map app. Each point has the time, speed and heading. Use `--no-gpx` to skip it.

To watch the drive with the route on a map, see [Replay a drive](replay.md).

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
| `--no-telemetry` | Don't add the speed and position subtitle track. |
| `--out DIR` | Where to save. Default `dashcam-output/trips`. |
