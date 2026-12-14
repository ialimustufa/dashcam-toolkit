# Find a moment

You know roughly when something happened: someone cut you off, a deer crossed, a beautiful view. `moment` cuts the footage around that time from every camera and saves a still frame.

Don't know the time? [Find it by looking](find-by-looking.md), or let [`nearmiss`](near-misses.md) find hard braking and swerves.

!!! tip "Ask your agent"
    *"Get me the clip from 4:57 pm yesterday, 30 seconds either side"*.

```bash
python3 scripts/dashcam.py moment ~/Dashcam --at "2026-11-19 16:57:05"
```

```text
Moment 2026-11-19 16:57:05  (from 16:56:35 to 16:57:35)
  front: 2026-11-19_16-57-05_front.mp4  (61 s from NO20261119-165401-000825F.MP4, NO20261119-165701-000826F.MP4)
         telemetry: speed and position added as a subtitle track
         snapshot: 2026-11-19_16-57-05_front.jpg
  rear: 2026-11-19_16-57-05_rear.mp4  (61 s from NO20261119-165401-000825B.MP4, NO20261119-165701-000826B.MP4)
         telemetry: speed and position added as a subtitle track
         snapshot: 2026-11-19_16-57-05_rear.jpg

At that moment: 36 km/h, heading 90°, at 0°7.410'W, 51°30.102'N
  https://maps.google.com/?q=51.501700,-0.123504
```

The moment in this example falls on the boundary between two clips. `moment` takes the end of one and the start of the next and joins them, so you get one continuous video.

## Saying when

Use the time on the video's stamp: it's the camera's clock.

| You write | Means |
|---|---|
| `"2026-11-19 16:57:05"` | That second |
| `"2026-11-19 16:57"` | 16:57:00 |
| `"16:57:05"` | That time, if all the footage is from one day |
| `"19-11-2026 16:57"` | Day first works too |

If the footage covers several days and you leave out the date, `moment` stops and asks for it rather than guessing.

## How much

`--before` and `--after` set the seconds either side, 30 by default:

```bash
python3 scripts/dashcam.py moment ~/Dashcam --at "16:57:05" --before 60 --after 10
```

If the camera wasn't recording for part of that window, you get what exists, and it tells you: *"only 17 s of 20 s recorded"*. Normal recording is used first; emergency clips fill any gaps.

## Precision

Cuts are lossless, so they start on a keyframe. Dashcams write one every second, so a clip can start up to a second before the time you asked for. It never starts late.

## Options

| Option | What it does |
|---|---|
| `--at TIME` | The moment. Required. |
| `--before SEC` / `--after SEC` | Seconds either side. Default 30 each. |
| `--camera front\|rear\|interior\|all` | Only this camera. |
| `--mute` | Leave out the audio. |
| `--no-snapshot` | Don't save a still. |
| `--no-telemetry` | Don't add the speed and position subtitle track. |
| `--out DIR` | Where to save. Default `dashcam-output/moments`. |
