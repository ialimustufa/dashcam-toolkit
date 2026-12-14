# Replay a drive

`replay` makes one web page per drive: the video, a dot moving along your route on a map, and a speed chart, all in step. Near misses and emergency clips are marked on the map and the chart.

![The replay page: the front-camera video, the route on an OpenStreetMap map and the speed chart](../assets/replay.jpg)

*Made from generated test footage, on a made-up route in London.*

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

- **Click the route, the speed chart or a moment** to jump the video there. Moments jump to 5 seconds before, and play.
- **Front / Rear** switches camera at the same moment.
- **Follow** keeps the map centred on the dot.

The page uses the videos that [`trips`](trips.md) made, in the same folder. If a drive hasn't been joined yet, `replay` joins it first. Keep the page next to the videos.

## Which browser

Most dashcams record HEVC (H.265). **Safari** plays it on any Mac. **Chrome** and **Edge** play it where the computer can decode HEVC in hardware: most Macs, and many recent Windows PCs. **Firefox** usually can't; the page says so if the video won't play.

## Privacy

- The page contains your route, so treat it like the footage: don't publish it.
- The map comes from [OpenStreetMap](https://www.openstreetmap.org), which needs the internet. The map tiles your browser downloads show roughly where the drive was. With `--no-map`, the page doesn't load anything from the internet and draws the route on its own instead. It does the same automatically when you're offline.

## Options

| Option | What it does |
|---|---|
| `--drive N [N ...]` | Only these drives, numbered as in `trips --list`. |
| `--camera front\|rear\|...` | Only this camera. Default all. |
| `--no-map` | Don't load the online map. |
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
| `--out DIR` | Where the videos and page go. Default `dashcam-output/trips`; use the same `--out` you gave `trips`. |
