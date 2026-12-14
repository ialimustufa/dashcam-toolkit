# Make a vertical video for social media

`social` turns a drive into a vertical video (1080x1920) for Reels, Shorts or TikTok, laid out like the [replay page](replay.md). The drive plays as a timelapse with the best moments at normal speed, and the dashboard moves with it:

- **On the video:** the G-force meter (top left), the speedometer (top) and the rear camera (top right).
- **Under the video:** whether it's sped up ("23x timelapse" or "real time"), the distance so far and the clock.
- **The speed chart** for the whole drive, with a line at the current moment.
- **A map that follows the car**, with a small map of the whole route in the corner.

!!! tip "Ask your agent"
    *"Make a vertical video of last night's drive over the Sea Link for Instagram, without showing where I live"*. The agent picks the drive, looks through contact sheets for moments worth playing in real time, and makes the video.

![Three frames of a vertical video: in the Coastal Road tunnel with no GPS signal, on the Coastal Road at 23x, and braking on the Bandra-Worli Sea Link in real time](../assets/social.jpg)

*A 45-second video of a real night drive along Mumbai's Coastal Road and over the Bandra-Worli Sea Link. The tunnel exit and the Sea Link's cables play in real time:*

```bash
python3 scripts/dashcam.py social /Volumes/70MAI --from "2026-11-23 00:53" --to "2026-11-23 01:08" --hide-ends 5 \
    --title "Mumbai Coastal Road Drive" --keep "2026-11-23 00:59:46+8" --keep "2026-11-23 01:06:22+12"
```

## What goes in

- **One drive:** `--drive N` (from `trips --list`) or `--from`/`--to`. If more than one drive matches, `social` lists them and asks you to choose.
- **Length:** `--length` seconds (default 45). The speed-up is chosen to fit.
- **Moments in real time:** `--keep "TIME+SECONDS"` (15 s if you leave out `+SECONDS`), as in [film](film.md). Repeat it for more.
- **Stops** of a minute or more are left out (`--keep-stops` keeps them).
- **Title:** `--title`. The date, time, distance and top speed go under it.
- **Music:** `--music FILE`, looped and faded out. Without it the video is silent. You need the rights to the music if you post the video.
- **Cameras:** the front camera with the rear one in the corner. `--camera rear` swaps them, `--no-pip` leaves out the corner.

The video needs the GPS track your camera records in its videos, for the gauges and the map. For a camera without GPS, make a [film](film.md) instead.

## Privacy

The video has no audio (unless you add music), no GPS track and no metadata. The picture still shows the route, the times and the speeds, and the camera's stamp shows the position.

- `--hide-ends 5` leaves out the first and last 5 minutes of the drive, so the video doesn't show where you live.
- The map tiles come from [Esri](https://www.esri.com), which needs the internet and tells Esri roughly where the drive was. `--no-map` draws the route on its own instead.

## Quality and speed

The video is H.264 at 30 fps, about 5 Mb/s (28 MB for 45 s), ready to upload. A 45-second video of a 10-minute drive with 5 MP footage takes about 2½ minutes on a recent Mac.

Where the GPS drops out, in a tunnel for example, the gauges say "no GPS signal" and the map marker greys out.
