# Drive log and GPS routes

Many dashcams record a GPS track inside each video file: position, speed and heading, once a second. Normally only the maker's app can read it. dashcam-toolkit decodes it, so you can see where you went and how fast, and export it.

!!! tip "Ask your agent"
    *"How far did I drive this week, and what was my top speed?"* or *"Make a spreadsheet of my drives"*.

```bash
python3 scripts/dashcam.py log ~/Dashcam
```

```text
  #  date       time           length  distance      max      avg  cameras
  1  2026-11-18 08:12-08:47    35 min   18.4 km  72 km/h 31.5 km/h  front+rear
  2  2026-11-18 18:05-18:58    53 min   19.1 km  64 km/h 21.6 km/h  front+rear
  3  2026-11-19 16:54-17:03     9 min    1.2 km  44 km/h 7.9 km/h  front+rear

Total: 3 drive(s), 1 h 37 min, 38.7 km
Saved: /Users/you/Dashcam/dashcam-output/logs/drive-log.csv
```

## The CSV

One row per drive, ready for Excel, Numbers or Google Sheets:

| Column | |
|---|---|
| `drive`, `date`, `start`, `end`, `duration_min` | When |
| `cameras`, `clips`, `size_gb` | What was recorded |
| `distance_km`, `max_speed_kmh`, `avg_speed_kmh` | From the GPS track |
| `start_lat`, `start_lon`, `end_lat`, `end_lon` | Where it started and ended |
| `start_map`, `end_map` | Google Maps links |

Use `--json` to print the same data as JSON instead.

## Routes as GPX

[`trips`](trips.md) saves each drive's route as a `.gpx` file, and [evidence packs](evidence-pack.md) include the route around the incident. GPX opens in Google Earth, [gpx.studio](https://gpx.studio), Strava, Komoot, QGIS and most map apps. Every point has the time, speed and heading.

## Speed and location at one moment

[`moment`](moment.md) prints your speed, heading and position at the moment you ask about, with a map link. The same appears in an evidence pack's report.

## How accurate is it?

The numbers are what your camera's GPS recorded:

- **Position**: usually within a few metres in open sky. It's worse in tunnels, under bridges and between tall buildings, and the first fix after starting the car can take a minute.
- **Speed**: GPS speed is usually more accurate than the car's speedometer, which tends to read a little high.
- **Distance**: the toolkit adds up the track, ignoring impossible jumps (faster than 300 km/h) and gaps longer than 30 seconds, so a GPS glitch doesn't add phantom kilometres.

## Which cameras have GPS

- **70mai** cameras with GPS (built in or the GPS mount): supported and tested. Only the front camera's files carry the track.
- **Others**: if a camera's GPS format isn't recognised, the toolkit says "no GPS" rather than guessing. See [Camera formats](../reference/cameras.md).

`scan` tells you whether your footage has GPS.

## Options

| Option | What it does |
|---|---|
| `--csv FILE` | Where to save the CSV. Default `dashcam-output/logs/drive-log.csv`. |
| `--json` | Print JSON instead of a table, and don't write a CSV. |
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
