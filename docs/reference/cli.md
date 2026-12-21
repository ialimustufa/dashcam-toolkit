# Command line

For ready-to-run workflows see [command examples](examples.md). The [Bash installer](../getting-started/install.md#optional-clip-add-on) handles `--with-ai` and `--no-ai` at installation time.

```text
python3 scripts/dashcam.py <command> [options]
```

On Windows, use `py` instead of `python3`. Every command has `--help`, and `--version` prints the version.

**Paths.** Commands that take `PATHS` accept any mix of files and folders. Folders are searched recursively for `.mp4 .mov .m4v .mkv .ts .mts .m2ts .avi` files. Hidden files and folders, and `dashcam-output` folders, are skipped.

**Output.** Results go into `dashcam-output/<task>/` next to the footage, unless you give `--out`. How existing files are handled depends on the command.

**Exit codes.** A successful command returns 0. A failure normally returns 1. `trip-memory` returns 3 when the album was saved but at least one requested film is missing. The JSON result still includes the output directory, completed films and warnings. A successful `--album-only` export returns 0.

## jobs

```text
jobs [--memory DIR] [--json] submit COMMAND [ARGS ...]
jobs [--memory DIR] [--json] list
jobs [--memory DIR] [--json] status|cancel|resume|retry ID
```

Run `index`, `wrapped`, `postcard`, `sunset`, `trip-memory`, `film`, `social`, `trails`, `trips`, `replay`, `moment`, `sheet` or `nearmiss` locally in the background. For example, `jobs --json submit film ~/Dashcam --length 60` returns a job ID. Check `jobs status ID` for progress, log and output location. A successful submission means the worker has been launched. Wait for `succeeded` to use the full export. A `partial` Trip Memory job saved its album but still needs one or both films. Check the log, reconnect any missing originals and run `jobs resume ID`.

Use `cancel` to stop a running job, `resume` to reuse completed stages with unchanged inputs, and `retry` to start a new attempt from scratch. A cancelled or failed job can retain private intermediate media. Use the same jobs directory for each command. It defaults to `~/dashcam-memory/jobs/` and is separate from the exported files.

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
import SOURCE DEST [--move] [--dry-run] [--card-size GB] [--remember] [--memory DIR]
```

Copy footage into `DEST/YYYY-MM-DD/`, with emergency clips in `events/` and parking clips in `parking/`. Every new copy is verified by SHA-256 and listed in the day's `SHA256SUMS`. Repeat imports skip matching names, sizes and modification times. With `--move`, skips require matching SHA-256 checksums. [Guide](../guides/import.md)

| Option | |
|---|---|
| `--move` | Delete each source file after its copy is verified. |
| `--dry-run` | Show what would be copied. |
| `--card-size GB` | Override the detected card capacity for the [next backup estimate](../guides/import.md#when-to-back-up-again). Use this for a copied folder. |
| `--remember` | Index the library after a successful import. `--memory DIR` chooses the archive. |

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

## setup-ai

```text
setup-ai [--prompt | --install | --disable | --enable]
```

With no flags, show CLIP ViT-B/16 features, storage and installation status. `--prompt` asks in a terminal and defaults to skipping. It preserves an existing installation. `--install` installs and enables the add-on directly. `--disable` and `--enable` change automatic trip ranking without removing files or downloading again.

Setup requires `uv` and `curl` and verifies pinned package and model hashes. Allow at least 3 GB free during setup on a Mac. The add-on uses about 1.1 GB on Apple Silicon including 603 MB of model files and packages, excluding Python and shared caches. Other platforms may need more.

On `index`, `ask` and `trip-memory`, use `--ai` for the installed add-on or `--model DIR` for an existing local CLIP environment. Choose `--device auto|mps|cpu` and `--batch-size N` (1–64, default 16). Automatic processing tries Apple GPU first and falls back to CPU. Index and search require an explicit model choice for AI. Reuse the same archive and model for both.

## index

```text
index [PATHS] [--every SECONDS] [--lite | --deep] [--ocr] [--ai | --model DIR]
      [--status] [--resume] [--rebuild] [--verify] [--cache-mb MB] [--gps-log FILE]
```

Build or inspect `~/dashcam-memory/road.sqlite3`. Every archive command accepts `--memory DIR`, `--gap MIN`, `--tz ZONE`, `--location LAT,LON` and `--json`. Indexing commits one clip at a time. Default sampling is 30 seconds, deep sampling is 5 seconds and lite mode skips photos. `--resume` revisits registered paths. `--verify` reports database integrity and source availability. `--cache-mb` trims reproducible previews.

## ask

```text
ask [WORDS ...] [--like PHOTO] [--ai | --model DIR] [--limit N] [--gallery] [--clip]
    [--save NAME | --saved NAME] [--id ID] [--note TEXT] [--capsule]
    [--add-to NAME | --favorite] [--remove-from NAME]
```

Search by notes, tags, time and speed. Default limit 100. Use a single frame ID for edits. A capsule keeps a full-size cropped image. An excerpt needs available video. No matches returns exit code 1 unless saving a new search.

The selection commands share `--year YYYY`, `--month YYYY-MM`, `--from`, `--to`, `--drive N ...`, `--out DIR`, `--title TEXT`, `--share`, `--hide-ends MIN` and repeatable `--hide-zone LAT,LON,KM`. An end date includes that day. An end timestamp is exclusive. `ask`, `postcard` and `sunset` also accept `--camera`, `--near LAT,LON --radius KM`, `--id ID`, `--collection NAME`, `--on-this-day` and `--firsts`. Share mode removes private metadata. Inspect visible details before sharing.

## postcard

```text
postcard [PATHS] [--at TIME] [--style STYLE] [--format FORMAT] [--caption TEXT]
         [--best N | --one-per-drive | --daily | --monthly] [--preview] [--living] [--original]
```

Default is one classic print. Styles include `classic`, `polaroid`, `cinematic`, `minimal`, `retro`, `editorial`, `explorer`, `coordinates`, `monochrome`, `triptych`, `palette`, `then-now` and `diptych`. Formats are `print`, `portrait`, `square`, `phone` and `desktop`. Preview creates a selection gallery. Living postcards require a single-photo bordered style and the original video.

## sunset

```text
sunset [PATHS] [--sunset | --sunrise | --golden-hour | --blue-hour | --twilight]
       [--best N] [--look silhouette|dramatic|reflection] [--calendar] [--atlas]
       [--film] [--vertical] [--timelapse]
```

Save up to five ranked sunset photos by default. Choose the camera time zone. `--atlas` shows all candidates. `--calendar` shows daily picks. Without GPS or a manual location, matches are visual estimates.

## trip-memory

```text
trip-memory [PATHS] [--from DATE] [--to DATE] [--drive N ...] [--title TITLE]
            [--ai | --no-ai | --model DIR] [--device auto|mps|cpu] [--batch-size N]
            [--picks FILE] [--collection NAME] [--best N] [--album-only]
            [--gps-log FILE] [--memory DIR] [--out DIR] [--every SECONDS] [--json]
```

Build a private offline `index.html` with up to 72 scenic JPEGs by default (adjust with `--best N`), `widescreen.mp4` and `dashboard.mp4`. The searchable `archive.html` covers the selected trip. Date bounds include both days. A timestamp upper bound is exclusive. Supplying paths indexes those files before filtering the export. For a full library, scope the trip with dates or drive IDs.

Use `--picks` for a reviewed JSON list of frame IDs from `ask --json` or objects such as `{"id":"FRAME_ID","caption":"The ridge","chapter":"Ghat roads","factor":1,"film":true}`. Album order follows the list. Give consecutive photos the same optional `chapter` name to add a heading and a jump link. Set `--best` high enough to include all reviewed picks. The films use up to 12 chronological highlights. A saved `--collection` limits photo choices. Without either option the tool ranks distinct moving views. The enabled add-on also compares landscape and obstruction descriptions and samples nearby footage. Use `--no-ai` for standard ranking. Use `--album-only` to omit video. The optional 70mai V02 `--gps-log` needs explicit start and end bounds and matching clip GPS. It cannot be combined with drive numbers.

Read `memory.json` for the delivered files, warnings and recorded GPS estimate. Without online clips, available photos and previews still work. Without a GPS track the dashboard shows the camera clock and scenes. This private export includes locations and does not accept `--share`.

## wrapped

```text
wrapped [PATHS] [--gps-log FILE] [--best N] [--film] [--reel] [--stories] [--photos]
```

Create an offline recap, poster, JSON statistics and CSV drive list. Select up to 12 highlights by default. Mixed-camera highlights lead with the front view and include at most two rear cuts. Use `--camera front` or `--camera rear` to restrict highlights without changing the statistics. Optional outputs include silent landscape and portrait films, vertical story cards and individual photos.

Wrapped and Trip Memory use verified 70mai `GPSData*.txt` logs for distance, including travel before the oldest surviving clip on a recorded day. Clip GPS fills gaps within and outside the log without counting overlapping time twice. `index`, `import --remember`, `trip-memory` and `wrapped` cache matched fixes locally. For a log stored separately, pass `--gps-log FILE` to `index` or `wrapped`. Repeat the option for multiple files. Use `--from` and `--to` to isolate an outing, or `--drive` for only the selected drive windows.

In `wrapped.json`, `km` is the GPS estimate and `distance_source` tells you where it came from. The `card_log_km` and `clip_km` fields may overlap. Never add them together. The per-drive CSV, speed, daylight and GPS coverage describe recorded clips.

All three creative commands accept optional footage paths and `--every SECONDS`. Without paths they use the existing archive. Exports default to `MEMORY/dashcam-output/COMMAND` with a numbered suffix if needed.

[Road Memory guide](../guides/road-memory.md)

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
