# Replay a drive

`replay` makes one web page per drive: the video, a dot moving along your route on a map, a speedometer, a G-force meter and a chart, all in step. Near misses and emergency clips are marked on the map and the chart.

[![The replay page: the front camera with a G-force meter, a speedometer and the rear camera on it, the route on a map, the drive's records and a speed chart](../assets/replay.jpg)](../demo/coastal-road/index.html)

*A real drive at night: Mumbai's Coastal Road, through its tunnel, and the Bandra-Worli Sea Link. **[Open the live page](../demo/coastal-road/index.html)** and press play. It was made with `--share`, and it starts and ends well inside the drive, so it doesn't show where the drive began or ended.*

!!! tip "Ask your agent"
    *"Show me yesterday's drive on a map"* or *"Make a replay of my drive to work"*.

```bash
python3 scripts/dashcam.py replay ~/Dashcam/2026-11-19
```

```text
Drive 1: 2026-11-19 16:54-17:03 (9 min)
  skip  2026-11-19_16-54_to_17-03_front.mp4 (already exists)
  skip  2026-11-19_16-54_to_17-03_rear.mp4 (already exists)
  page  /Users/you/Dashcam/2026-11-19/dashcam-output/trips/2026-11-19_16-54_to_17-03_replay.html
        540 GPS points, 1 near-miss moment(s), 0 emergency clip(s)
```

Open the `.html` file in your browser.

- **Front / Rear** switches camera at the same moment. **Both** shows the other camera in the corner; click it to swap.
- **1x 2x 4x 8x** plays faster, to skim a long drive.
- **The map** shows the route and a dot moving along it, on a dark map, a street map or satellite pictures (the button at the top right). Click the route to jump there. **Follow** keeps the dot in view.
- **The gauges** sit on the video, like a car's dashboard: the G-force meter at the top left and the speedometer at the top. The G-force meter shows the force on the car right now, with a trail of the last 10 seconds: braking pushes the dot up, accelerating down, and turning to the left or right. The speedometer marks the drive's top speed in red. **Gauges** hides them.
- **Full screen** shows the video full screen with the gauges and the other camera.
- **This drive** lists the top speed, the hardest braking, the hardest acceleration, the sharpest turn, the average speed while moving and the time stopped. Click one to see it.
- **The chart** shows the speed, or the G-forces, over the whole drive. Click it to jump there.
- **Moments** lists the near misses and emergency clips. They jump to 5 seconds before, and play.
- **Keys:** ++space++ plays or pauses, ++left++ and ++right++ skip 5 seconds (30 with ++shift++), ++c++ switches camera, ++b++ shows both, ++g++ hides the gauges, ++f++ goes full screen, ++1++ to ++4++ set the speed.

Where the GPS drops out, in a tunnel for example, the speed reads "no GPS", a dashed line joins the two ends on the map and the chart is hatched. The page says how long it lasted.

G-forces are worked out from the GPS speed and heading over 2 seconds, the same way as [near misses](near-misses.md). A short jolt, such as a pothole, reads lower than the camera's G-sensor would show.

The page uses the videos that [`trips`](trips.md) made, in the same folder. If a drive hasn't been joined yet, `replay` joins it first. With `--from`, `--to` or `--hide-ends` it joins just that part, and with `--share` it makes its own smaller copies. Keep the page next to the videos.

## Which browser

Most dashcams record HEVC (H.265). **Safari** plays it on any Mac. **Chrome** and **Edge** play it where the computer can decode HEVC in hardware: most Macs, and many recent Windows PCs. **Firefox** usually can't; the page says so if the video won't play. With `--share` the videos are H.264, which every browser plays.

## Put a replay online

`--share` makes a page you can publish: the videos are re-encoded as H.264 (720p at most, small enough to upload), with no audio, no GPS track and no metadata. Choose what it shows:

- `--hide-ends 5` leaves out the first and last 5 minutes of each drive, so the page doesn't show where you live, or wherever the drive started and ended.
- `--from` and `--to` keep just the part worth showing. With them, only the drives at that time are replayed.
- `--title` names the page. The date and time are still shown under the title.

```bash
python3 scripts/dashcam.py replay /Volumes/70MAI --from "2026-11-23 00:53" --to "2026-11-23 01:08" --hide-ends 5 \
    --title "Mumbai Coastal Road Drive" --share
```

That's how the [live page](../demo/coastal-road/index.html) above was made. Upload the page and its `_share.mp4` videos to the same folder of any web host, such as GitHub Pages.

The page still shows the route, the times and the speeds, and the camera's stamp in the picture shows the date, speed and position. Only share it if you're happy for people to see that.

## Privacy

- The page contains your route, so treat it like the footage. Publish only a `--share` page, after checking what it shows.
- The map needs the internet. The dark map, the street map and the satellite pictures come from [Esri](https://www.esri.com); on a website, [OpenStreetMap](https://www.openstreetmap.org/copyright) is offered too. The map tiles your browser downloads show roughly where the drive was. With `--no-map`, the page doesn't load anything from the internet and draws the route on its own instead. It does the same automatically when you're offline.

## Options

| Option | What it does |
|---|---|
| `--drive N [N ...]` | Only these drives, numbered as in `trips --list`. |
| `--from TIME`, `--to TIME` | Only this part, and only the drives at that time. |
| `--hide-ends MIN` | Leave out the first and last MIN minutes of each drive. |
| `--title TEXT` | A title for the page. Default "Drive" and the date and time. |
| `--share` | Videos any browser plays, with no audio, GPS track or metadata, for putting the page online. |
| `--camera front\|rear\|...` | Only this camera. Default all. |
| `--no-map` | Don't load the online map. |
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
| `--out DIR` | Where the videos and page go. Default `dashcam-output/trips`; use the same `--out` you gave `trips`. |
