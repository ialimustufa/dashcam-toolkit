# Command line

```text
python3 scripts/dashcam.py <command> [options]
```

On Windows, use `py` instead of `python3`. Every command has `--help`, and `--version` prints the version.

**Paths.** Commands that take `PATHS` accept any mix of files and folders. Folders are searched recursively for `.mp4 .mov .m4v .mkv .ts .mts .m2ts .avi` files. Hidden files and folders, and `dashcam-output` folders, are skipped.

**Output.** Results go into `dashcam-output/<task>/` next to the footage, unless you give `--out`. How existing files are handled depends on the command.

**Exit code.** 0 means success; 1 means something failed (the reason is printed).

## doctor

Check that Python 3.8+, `ffmpeg` and `ffprobe` are installed. Prints the install command for your system if not.

## scan

```text
scan PATHS [--gap MIN] [--clips] [--json]
```

Summarise footage: brand, cameras, time span, clip kinds, GPS, audio, video formats and drives.

| Option | |
|---|---|
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
| `--clips` | Also list every clip. |
| `--json` | Print `{"clips": [...], "broken": [...]}`. Each clip has `path`, `start`, `end`, `duration_s`, `camera`, `kind`, `brand`, `time_source`, `video`, `resolution`, `fps`, `audio`, `gps_points` and `size`. |

Unreadable clips (often the last one before a power cut) are reported and left out.

## import

```text
import SOURCE DEST [--move] [--dry-run] [--card-size GB]
```

Copy footage into `DEST/YYYY-MM-DD/`, with emergency clips in `events/` and parking clips in `parking/`. Every new copy is verified by SHA-256 and listed in the day's `SHA256SUMS`. Repeat imports skip matching names, sizes and modification times. With `--move`, skips require matching SHA-256 checksums. [Guide](../guides/import.md)

| Option | |
|---|---|
| `--move` | Delete each source file after its copy is verified. |
| `--dry-run` | Show what would be copied. |
| `--card-size GB` | Override the detected card capacity for the [next backup estimate](../guides/import.md#when-to-back-up-again). Use this for a copied folder. |

## trips

```text
trips PATHS [--gap MIN] [--camera CAM] [--mute] [--list] [--all-kinds] [--no-gpx] [--no-telemetry] [--out DIR]
```

Join each drive into one video per camera, losslessly, with the speed and position as a subtitle track, and save its route as GPX. [Guide](../guides/trips.md)

| Option | |
|---|---|
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
| `--camera` | `front`, `rear`, `interior`, `unknown` or `all` (default). |
| `--mute` | Leave out the audio. |
| `--list` | Only list the drives. |
| `--all-kinds` | Include emergency and parking clips. |
| `--no-gpx` | Don't save the route. |
| `--no-telemetry` | Don't add the subtitle track. |
| `--out DIR` | Default `dashcam-output/trips`. |

## moment

```text
moment PATHS --at TIME [--before SEC] [--after SEC] [--camera CAM] [--mute] [--no-snapshot] [--no-telemetry] [--out DIR]
```

Cut the footage around a moment from every camera, losslessly, with a still frame and the GPS reading at that moment. [Guide](../guides/moment.md)

| Option | |
|---|---|
| `--at TIME` | `YYYY-MM-DD HH:MM[:SS]`, `YYYY/MM/DD ...`, `DD-MM-YYYY ...`, or `HH:MM[:SS]` if all the footage is from one day. |
| `--before SEC`, `--after SEC` | Default 30 each. |
| `--camera` | Only this camera. |
| `--mute` | Leave out the audio. |
| `--no-snapshot` | Don't save a still. |
| `--no-telemetry` | Don't add the speed and position subtitle track. |
| `--out DIR` | Default `dashcam-output/moments`. |

## events

```text
events PATHS [--collect] [--out DIR]
```

List emergency clips, grouping front and rear clips of the same trigger, with speed and location. [Guide](../guides/events.md)

| Option | |
|---|---|
| `--collect` | Copy each event into its own folder, verified, with `SHA256SUMS`. |
| `--out DIR` | Default `dashcam-output/events`. |

## pack

```text
pack PATHS --at TIME [--before SEC] [--after SEC] [--note TEXT] [--zip] [--out DIR]
```

Evidence pack: lossless clips, a snapshot, verified original files, `route.gpx`, `report.md` and `SHA256SUMS`. [Guide](../guides/evidence-pack.md)

| Option | |
|---|---|
| `--at TIME` | The moment of the incident. |
| `--before SEC`, `--after SEC` | Default 60 each. |
| `--note TEXT` | A description for the top of the report. |
| `--zip` | Also make a zip. |
| `--out DIR` | Default `dashcam-output/incidents`. |

## privacy

```text
privacy PATHS [--keep-audio] [--blur-stamp] [--stamp-height F] [--replace] [--out DIR]
```

Shareable copies without audio, the hidden GPS track or metadata (the recording date is kept). Lossless unless `--blur-stamp`. Changing settings refreshes a verified copy. Use a fresh `--out` folder if an existing file can't be verified. [Guide](../guides/privacy.md)

| Option | |
|---|---|
| `--keep-audio` | Keep the sound. |
| `--blur-stamp` | Blur the bottom strip of the picture. Re-encodes at the source bitrate. |
| `--stamp-height F` | Fraction of the picture's height to blur, 0.02 to 0.5. Default 0.10. |
| `--replace` | Overwrite the originals after checking each new file. |
| `--out DIR` | Default `dashcam-output/private`. |

## log

```text
log PATHS [--gap MIN] [--csv FILE] [--json]
```

One row per drive: times, length, cameras, clips, size, distance, max and average speed, and start and end points with map links. [Guide](../guides/drive-log.md)

| Option | |
|---|---|
| `--csv FILE` | Default `dashcam-output/logs/drive-log.csv`. |
| `--json` | Print JSON; no CSV. |
| `--gap MIN` | Default 5. |

## nearmiss

```text
nearmiss PATHS [--brake-g G] [--accel-g G] [--turn-g G] [--clips | --reel] [--before SEC] [--after SEC]
               [--camera CAM] [--mute] [--json] [--out DIR]
```

Find hard braking, sharp acceleration, sharp turns and swerves in the GPS track, strongest first, and whether the camera saved each one. [Guide](../guides/near-misses.md)

| Option | |
|---|---|
| `--brake-g G` | Braking threshold in g. Default 0.3. |
| `--accel-g G` | Acceleration threshold in g. Default 0.3. |
| `--turn-g G` | Sideways force for turns and swerves. Default 0.4. |
| `--clips` | Cut each moment out, from every camera. |
| `--reel` | As `--clips`, and join them into one video per camera. |
| `--before SEC` / `--after SEC` | Default 10 each. |
| `--camera` | Only this camera. |
| `--mute` | Leave out the audio. |
| `--json` | Print `{"thresholds_g", "strongest_g", "moments"}`. Each moment has `kind`, `time`, `g`, `start`, `end`, `speed_from_kmh`, `speed_to_kmh`, `direction`, `lat`, `lon`, `saved_by_camera` and `description`. |
| `--out DIR` | Default `dashcam-output/near-misses`. |

## sheet

```text
sheet PATHS [--from TIME] [--to TIME] [--every SEC] [--camera CAM] [--cols N] [--rows N]
            [--tile-width PX] [--gap MIN] [--json] [--out DIR]
```

Contact sheets: JPEG grids of frames, each labelled with the dashcam time and GPS speed, for finding a moment by eye. [Guide](../guides/find-by-looking.md)

| Option | |
|---|---|
| `--from TIME` / `--to TIME` | Only this stretch. |
| `--every SEC` | Seconds between frames. Default: chosen to fit each drive on about 8 sheets. |
| `--camera` | `auto` (default: front, or the only camera), `front`, `rear`, `interior` or `unknown`. |
| `--cols N` / `--rows N` | Default 4 × 4. |
| `--tile-width PX` | Default 384. |
| `--gap MIN` | Default 5. |
| `--json` | Print the sheets with every frame's `time`, `speed_kmh`, `clip` and `offset_s`. |
| `--out DIR` | Default `dashcam-output/sheets`. |

## replay

```text
replay PATHS [--drive N ...] [--from TIME] [--to TIME] [--hide-ends MIN] [--title TEXT] [--share] [--camera CAM]
       [--no-map] [--gap MIN] [--out DIR]
```

A web page per drive with the video, a map, a speedometer, a G-force meter and a chart in sync, next to the joined videos. Joins drives that haven't been joined yet. [Guide](../guides/replay.md)

| Option | |
|---|---|
| `--drive N ...` | Only these drives (numbers from `trips --list`). |
| `--from TIME`, `--to TIME` | Only this part, and only the drives at that time. |
| `--hide-ends MIN` | Leave out the first and last MIN minutes of each drive, so the page doesn't show where it starts and ends. |
| `--title TEXT` | A title for the page. Default "Drive" and the date and time, which are shown under any title. |
| `--share` | Re-encode the videos as H.264 (720p at most) with no audio, GPS track or metadata, for putting the page online. |
| `--camera` | Only this camera. Default all. |
| `--no-map` | Don't load online map tiles; draw the route on its own. |
| `--gap MIN` | Default 5. |
| `--out DIR` | Default `dashcam-output/trips`. |

## film

```text
film PATHS [--drive N ...] [--from TIME] [--to TIME] [--length SECONDS] [--keep TIME[+SECONDS] ...]
           [--title TEXT] [--music FILE] [--camera CAM] [--frame 16:9|full] [--keep-stops] [--gap MIN] [--out DIR]
```

One short film: a title card, the drives as a timelapse, chosen moments in real time, a date card before a later drive, and the route drawn at the end. Re-encoded as H.264. [Guide](../guides/film.md)

| Option | |
|---|---|
| `--drive N ...`, `--from`, `--to` | What to include. Default: all the drives. |
| `--length SECONDS` | Default 120, title and route included. |
| `--keep TIME[+SECONDS]` | Play this moment in real time (default 15 s). Repeat for more. |
| `--title TEXT` | Default "Road trip" (several days) or "Drive". |
| `--music FILE` | Looped under the film and faded out. |
| `--camera` | Default front, or the only one. |
| `--frame` | `16:9` (default) leaves out the camera's stamp; `full` keeps the whole picture. |
| `--keep-stops` | Don't leave out stops of a minute or more. |
| `--gap MIN` | Default 5. |
| `--out DIR` | Default `dashcam-output/films`. |

## social

```text
social PATHS [--drive N] [--from TIME] [--to TIME] [--hide-ends MIN] [--length SECONDS] [--keep TIME[+SECONDS] ...]
             [--title TEXT] [--music FILE] [--camera CAM] [--no-pip] [--keep-stops] [--no-map] [--gap MIN] [--out DIR]
```

A vertical video (1080x1920) of one drive for Reels, Shorts or TikTok: the camera with a G-force meter, speedometer and the other camera on it, a speed chart and a map that follows the car. Re-encoded as H.264. [Guide](../guides/social.md)

| Option | |
|---|---|
| `--drive N`, `--from`, `--to` | The drive, or part of it. If more than one drive matches, it lists them. |
| `--hide-ends MIN` | Leave out the first and last MIN minutes of the drive. |
| `--length SECONDS` | Default 45. |
| `--keep TIME[+SECONDS]` | Play this moment in real time (default 15 s). Repeat for more. |
| `--title TEXT` | Default "Drive". |
| `--music FILE` | Looped under the video and faded out. |
| `--camera` | The main camera. Default front. |
| `--no-pip` | Don't show the other camera in the corner. |
| `--keep-stops` | Don't leave out stops of a minute or more. |
| `--no-map` | Don't download map tiles; draw the route on its own. |
| `--gap MIN` | Default 5. |
| `--out DIR` | Default `dashcam-output/social`. |

## trails

```text
trails PATHS [--at TIME ...] [--count N] [--seconds S] [--title TEXT] [--drive N] [--from TIME] [--to TIME]
             [--hide-ends MIN] [--camera CAM] [--gap MIN] [--out DIR]
```

Light trails: night traffic as a long-exposure photo, and a vertical and a horizontal video of the trails building up. Without `--at`, it tries every stop and a moment each minute of driving, and keeps the best. Re-encoded as H.264. [Guide](../guides/light-trails.md)

| Option | |
|---|---|
| `--at TIME` | Make one at this moment instead of picking. Repeat for more. |
| `--count N` | How many to pick. Default 3. |
| `--seconds S` | How long the trails build up. Default 8 standing still, 5 moving. |
| `--title TEXT` | Shown above the date and time on the finished picture. |
| `--drive N`, `--from`, `--to` | Where to look. |
| `--hide-ends MIN` | When picking, leave out the first and last MIN minutes of each drive. Default 3. |
| `--camera` | Default front. |
| `--gap MIN` | Default 5. |
| `--out DIR` | Default `dashcam-output/light-trails`. |

## remember

```text
remember PATHS [--memory DIR] [--every SECONDS] [--drive N] [--camera CAM] [--gap MIN]
```

Road memory: saves each drive's contact sheets, GPS track and a `notes.md` for notes on what was seen. Drives already saved are skipped, and notes are never overwritten. [Guide](../guides/road-memory.md)

| Option | |
|---|---|
| `--memory DIR` | Default `~/dashcam-memory`. |
| `--every SECONDS` | Seconds between frames on the sheets. Default 10. |
| `--drive N` | Only these drives. |
| `--camera` | Default front. |
| `--gap MIN` | Default 5. |

## recall

```text
recall [WORDS ...] [--memory DIR] [--json]
```

Searches road memory for notes with all the words (any case), and prints each with its date, time, speed, a map link and its contact sheet. With no words, lists every note. Exit code 1 if nothing matches. [Guide](../guides/road-memory.md)

| Option | |
|---|---|
| `--memory DIR` | Default `~/dashcam-memory`. |
| `--json` | The notes as JSON. |

## health

```text
health PATHS [--deep] [--card-size GB] [--gap MIN] [--json]
```

Checks a card or a copy of one: unreadable clips, gaps while driving, clips cut short, the clock and emergency clips, plus space per hour and how many hours the card holds. Read-only. [Guide](../guides/health.md)

| Option | |
|---|---|
| `--deep` | Also decode every keyframe to find damaged video. |
| `--card-size GB` | The card's size, when checking a copy on the computer. |
| `--gap MIN` | Default 5. |
| `--json` | Findings, stats, card and verdict as JSON. |
