# Command reference

Run every command as `python3 scripts/dashcam.py <command> ...`. Commands that take `PATHS` accept any mix of files and folders; folders are searched recursively for `.mp4 .mov .m4v .mkv .ts .mts .m2ts .avi`. Hidden files and folders, and any `dashcam-output` folder, are skipped.

Unless `--out` is given, results go into `dashcam-output/<task>/` inside the folder given (or next to the file given). See each command for how it handles existing files.

The exit code is 0 on success and normally 1 on failure. Errors go to stderr. A foreground `trip-memory` export returns 3 if the album was saved but at least one requested film is missing. Read the JSON output even on exit 3. Check `result.complete`, `result.films` and `result.warnings` before reporting what is ready. A successful `--album-only` request returns 0.

## jobs

```text
jobs [--memory DIR] [--json] submit COMMAND [ARGS ...]
jobs [--memory DIR] [--json] list
jobs [--memory DIR] [--json] status|cancel|resume|retry ID
```

Run `index`, `wrapped`, `postcard`, `sunset`, `trip-memory`, `film`, `social`, `trails`, `trips`, `replay`, `moment`, `sheet` or `nearmiss` locally in the background. For example, `jobs --json submit film ~/Dashcam --length 60` returns a job ID. Check `jobs status ID` for progress, log and output location. A successful submission means the worker has been launched. Wait for `succeeded` to use the full export. A `partial` Trip Memory job saved its album but still needs one or both films. Check the log, reconnect any missing originals and run `jobs resume ID`.

Use `cancel` to stop a running job, `resume` to reuse completed stages with unchanged inputs, and `retry` to start a new attempt from scratch. A cancelled or failed job can retain private intermediate media. Use the same jobs directory for each command. It defaults to `~/dashcam-memory/jobs/` and is separate from the exported files.

## doctor

Checks Python (3.8+), `ffmpeg` and `ffprobe`. Prints an install command for this OS when something is missing.

## scan PATHS

Summary of the footage:
- the number of clips and their total size;
- the camera brand and cameras (front/rear/interior);
- the time span;
- normal / emergency / parking / other clip counts;
- whether there's GPS and audio;
- the video formats;
- where the times come from;
- the list of drives.

Options:
- `--gap MIN`: a pause longer than this ends a drive. The default is 5.
- `--clips`: also list every clip with its start time, kind, camera and length.
- `--json`: prints `{"clips": [...], "broken": [...]}`. Each clip has these fields: `path`, `start`, `end`, `duration_s`, `camera`, `kind`, `brand`, `time_source`, `video`, `resolution`, `fps`, `audio`, `gps_points`, `size` (bytes). This is the building block for anything the toolkit doesn't do yet.

A clip that ffprobe can't read is reported as a warning and left out. A half-written last clip after a power cut is the usual case.

## import SOURCE DEST

Use `--remember` to index the destination after a successful copy. `--memory DIR` chooses the archive. Dry runs skip indexing.

After a successful import, report the next backup date and driving-time limit. The estimate uses the card capacity and all normal recordings in the source, including skipped matches. It budgets half the estimated recording time and recommends at most seven days between backups. It doesn't create a reminder.

Copies every clip from an SD card or folder into a library: `DEST/YYYY-MM-DD/<file>`.
- Emergency clips go into `events/` and parking clips into `parking/` inside each day.
- Each copy is written to a temporary file, flushed to disk, read back and compared by SHA-256, and only then renamed into place.
- The file's modified time is kept.
- Every day folder gets a `SHA256SUMS` file. To check it: `cd DAY && shasum -a 256 -c SHA256SUMS`, or `sha256sum -c` on Linux.

Behaviour on re-runs and clashes:
- Ordinary imports and `--dry-run` skip a matching name, size and exact modification time without hashing. This can miss different content with identical metadata. Equal sizes with different timestamps trigger a full SHA-256 comparison. With `--move` (including `--move --dry-run`), every skipped file requires a full match.
- A different size or checksum gets a camera prefix and, if needed, a number. Import stops if a source and its destination are the same file.
- Unreadable clips (often the last clip after a power cut) are still copied as-is, with a note.
- Before checking free space, a repeat import cleans up abandoned `.dashcam-copy-*.partial` files in its destination folders. A dry run leaves them alone.
- A file that changes while it's being copied isn't saved, and `--move` doesn't delete it. A repeat import adds any `SHA256SUMS` line that an interrupted run left out.

Options:
- `--move`: delete each source file only after its copy is verified. Use it only when the user wants the card emptied.
- `--dry-run`: list what would be copied, and copy nothing.
- `--card-size GB`: original card capacity for the backup estimate, e.g. `--card-size 256`. Auto-detection runs at the root of a mounted card.

## trips PATHS

Joins each drive into one video per camera, plus a `.gpx` of the route.
- **Repeat runs** reuse verified joins after a card remount or Finder tag change. Keep the hidden `.join.json` receipts. An older receipt upgrades on an exact match. An unverifiable export stays in place and a numbered sibling is created.
- **Output names:** `2026-11-19_16-54_to_17-03_front.mp4` and `2026-11-19_16-54_to_17-03.gpx`.
- **How it joins:** lossless concat. Video packets are identical to the camera's (verified with framemd5). The result's length is checked against the clips' total.
- **What counts as a drive:** clips of normal recording with no pause longer than `--gap` minutes. If a camera's clips change format part-way (a resolution or codec change), that drive is written as several numbered parts.
- **Emergency clips fill gaps:** some cameras (70mai) pause the normal recording while they save an emergency clip. Where an emergency or parking clip covers a hole in a drive, the missing part is cut out of it (losslessly, from the keyframe before, so up to a second repeats) and joined in. The output says how many: `joining 31 clip(s), 9 of them emergency footage filling a gap`. `replay`, `film` and `health` use the same footage.
- **Telemetry:** when the footage has GPS, every joined video (rear included) gets a subtitle track with the time, speed, heading and position once a second, e.g. `16:59:24   31 km/h   0° N` over `51.50070, -0.12460`. Players show it when subtitles are turned on. It's `mov_text` in MP4/MOV and SRT in MKV; the video and audio are still copied untouched.

Options:
- `--gap MIN`: default 5.
- `--camera front|rear|interior|unknown|all`: default all.
- `--mute`: leave out the audio.
- `--list`: only list the drives; join nothing.
- `--all-kinds`: also count emergency and parking clips as drives of their own (by default they're only used to fill gaps in normal recording).
- `--no-gpx`: don't write the route.
- `--no-telemetry`: don't add the subtitle track.
- `--out DIR`.

## moment PATHS --at TIME

Cuts the footage around a moment from every camera, and saves a still of the moment.
- **Accepted times:** `YYYY-MM-DD HH:MM[:SS]`, `YYYY/MM/DD ...`, `DD-MM-YYYY ...`, or just `HH:MM[:SS]` when all the footage is from one day.
- **Clip boundaries:** handled automatically. It cuts the pieces from each clip and joins them, losslessly. Normal recording is preferred; emergency clips fill gaps.
- **Partial coverage:** if the recording covers only part of the window, it says so, e.g. "only 17 s of 20 s recorded".
- **GPS:** prints the speed, heading and location at that moment when the clip has GPS.
- **Output:** `2026-11-19_16-57-05_front.mp4` and `.jpg`, plus the same for the other cameras.
- **Telemetry:** each cut gets the same subtitle track as `trips`, lined up with where the cut really starts (the keyframe).

Options:
- `--before SEC` / `--after SEC`: default 30 each.
- `--camera`.
- `--mute`.
- `--no-snapshot`.
- `--no-telemetry`.
- `--out DIR`.

## events PATHS

Lists emergency clips (G-sensor, emergency button, locked or protected files).
- Front and rear clips of the same trigger are grouped together.
- Each event shows its time, cameras, length, speed range and location.

Options:
- `--collect`: copy each event's files into `events/<date_time>/`, with verified copies and a `SHA256SUMS`.
- `--out DIR`.

## pack PATHS --at TIME

Evidence pack for one incident: `incidents/incident_<date_time>/`. It contains:
- `clip_front.mp4`, `clip_rear.mp4`, ...: lossless cuts of `--before`/`--after` seconds (default 60 each). These are the files to watch and send.
- `snapshot.jpg`: a still at the moment, from the front camera if there is one.
- `originals/`: byte-for-byte, verified copies of every camera file the clips came from.
- `route.gpx`: the GPS track for the window, if there is GPS.
- `report.md`: the date and time; the location with a map link; the speed at the moment and the speed range; the clips; the originals with SHA-256; how to verify; the user's `--note` at the top.
- `SHA256SUMS`: every file in the pack.

Options:
- `--zip`: also make `incident_<date_time>.zip` next to the folder.
- `--note TEXT`.
- `--out DIR`.

Read `evidence.md` before using this command.

## privacy PATHS

Makes copies that are safe to share. By default it removes:
- the audio;
- the hidden GPS track;
- all metadata (title, encoder, device, chapters). The recording date is kept, if the file had one.

The picture is copied untouched, so this is lossless and takes seconds.
- **Output:** copies go into `dashcam-output/private/`, keeping the sub-folders.
- **Re-running:** the hidden `.dashcam-privacy/` folder stores checksums and settings. Changing audio or blur settings rebuilds a verified copy. If the previous copy can't be verified, use a fresh `--out` folder. Never share an output marked as failed.
- **Checks:** each output is checked for length and no audio.
- **File times:** the file's modified time is kept.

Options:
- `--keep-audio`: keep the sound.
- `--blur-stamp`: blur the bottom strip of the picture, where the speed, coordinates and time stamp are. This re-encodes the video, at the source bitrate with the hardware encoder on Macs, so say so.
- `--stamp-height F`: how much of the picture to blur, as a fraction of its height. Default 0.10, which fits 70mai. Check a frame afterwards for other cameras.
- `--replace`: overwrite the originals. Each new file is written beside the original, checked, then swapped in; a failure leaves the original as it was. Only use it when the user clearly asked to overwrite.
- `--out DIR`.

This also works on videos that aren't from a dashcam. It's the replacement for the old video-audio-remover skill.

## log PATHS

One row per drive, with these columns:
- drive number, date, start and end;
- length in minutes, cameras, clip count, size;
- distance in km, max and average speed in km/h;
- start and end coordinates, with Google Maps links.

Distance comes from the GPS track. Jumps faster than 300 km/h and gaps over 30 s are ignored.

Options:
- `--csv FILE`: where to save the CSV. The default is `dashcam-output/logs/drive-log.csv`.
- `--json`: print JSON and write no CSV.
- `--gap MIN`.

## nearmiss PATHS

Finds hard braking, sharp acceleration, sharp turns and swerves in the GPS track, ranked strongest first.
- **How:** the change in GPS speed (and heading, for turns) over 2 seconds, converted to g. One-point GPS glitches and gaps in the track are ignored. Turns are only measured above 15 km/h, where the heading is steady.
- **Kinds:** `hard braking`, `sharp acceleration`, `sharp turn` (left or right), `swerve` (a sharp turn and back within about 4 s).
- **Each moment shows:** the time, the force, the speeds before and after (or the speed, for turns), the place with a map link, and whether an emergency clip already covers it ("saved by the camera").
- **Limits:** a 2-second average reads lower than a G-sensor for short jolts, and low-speed knocks may not show. It needs GPS in the files.
- **Calibration:** the tool always prints the strongest braking, acceleration and turning it found, so thresholds can be adjusted.

Options:
- `--brake-g G` (default 0.3), `--accel-g G` (default 0.3), `--turn-g G` (default 0.4).
- `--clips`: cut each moment from every camera into `dashcam-output/near-misses/`, e.g. `2026-11-19_16-59-25_hard-braking_front.mp4`. Each cut has the telemetry subtitles, with the description of the moment on top while it happens.
- `--reel`: as `--clips`, then join the cuts into `near-misses_<date>_front.mp4` (one per camera).
- `--before SEC` / `--after SEC`: default 10 each.
- `--camera`, `--mute`, `--out DIR`.
- `--json`: print `{"thresholds_g", "strongest_g", "moments": [...]}`; each moment has `kind`, `time`, `g`, `start`, `end`, `speed_from_kmh`, `speed_to_kmh`, `direction`, `lat`, `lon`, `saved_by_camera`, `description`.

## sheet PATHS

Contact sheets: JPEG grids of frames, each labelled with the dashcam time and GPS speed, for finding a moment by eye.
- **Output:** `dashcam-output/sheets/2026-11-19_16-54-01_to_16-56-31_front_every10s.jpg` and so on. A header line on each sheet gives the date, camera, time range and spacing. One set per drive; gaps in the recording are skipped. Frames from emergency clips are marked `EMERGENCY`.
- **Spacing:** by default it's chosen so each drive fits on about 8 sheets (2, 5, 10, 15, 20, 30, 60 s ...). It's printed.
- **Speed:** about 0.1 s per frame on a recent Mac (it seeks to each frame rather than decoding everything).
- The labels are drawn by the tool itself, so this works with any ffmpeg build.

Options:
- `--from TIME` / `--to TIME`: only this stretch (same formats as `--at`).
- `--every SEC`: seconds between frames.
- `--camera auto|front|rear|interior|unknown`: default `auto` (front, or the only camera).
- `--cols N` / `--rows N`: default 4 x 4.
- `--tile-width PX`: default 384.
- `--gap MIN`, `--out DIR`.
- `--json`: print the sheets with every frame's `time`, `speed_kmh`, `clip` and `offset_s`.

## replay PATHS

One page per drive: `<drive>_replay.html` next to the joined videos in `dashcam-output/trips/`. Drives that haven't been joined yet are joined first (as `trips` does); existing joins are reused.
- **The page:** the video with Front/Rear buttons, "Both" (the other camera in the corner), 1x-8x speed, "Gauges" and "Full screen"; on the video, a G-force meter (friction circle, last 10 s as a trail) at the top left and a speedometer at the top; a map (dark, streets or satellite) with the route and a moving dot; the drive's records (top speed, hardest braking and acceleration, sharpest turn, average moving speed, time stopped, time without GPS); a speed or G-force chart; and a list of near misses (`nearmiss` defaults) and emergency clips. Clicking the map, the chart, a record or a moment jumps the video there. Keys: space, arrows (5 s, shift 30 s), C, B, G (gauges), F (full screen), 1-4.
- **G-forces** come from the GPS speed and heading, 1 s either side of each point (as `nearmiss` measures them). Each point in the page's data is `[seconds, lat, lon, km/h, heading, forward g, sideways g]`; forward is negative when braking, sideways negative turning left.
- **No GPS** (a tunnel): more than 5 s without a point shows "no GPS", a dashed line on the map and a hatched band on the chart.
- **Self-contained:** the data is inside the HTML; only the map library (Leaflet, from unpkg with an integrity hash) and the map tiles (Esri dark, streets and satellite; OpenStreetMap too when the page is on a website) come from the internet. If a tile server refuses every tile, the page tries the next one. Without any, the route is drawn on its own. OpenStreetMap's tiles aren't offered for a page opened as a file: their servers refuse it ("Access blocked"), and CARTO's now need a key.
- **Playback:** the browser must support the video's codec. HEVC works in Safari, and in Chrome or Edge where the computer supports it. `--share` videos are H.264 and play everywhere.

Options:
- `--drive N [N ...]`: only these drives (numbers as in `trips --list`).
- `--from TIME`, `--to TIME`: only this part, and only the drives at that time. The videos are joined for just that part (named with seconds, e.g. `2026-11-23_00-58-12_to_01-08-30_front.mp4`) and the page is `<from>_to_<to>_replay.html`.
- `--hide-ends MIN`: leave out the first and last MIN minutes of every drive, so the page doesn't show where it starts and ends (home). Combine with `--from`/`--to`.
- `--title TEXT`: the page's title, e.g. "Mumbai Coastal Road Drive". Default "Drive" and the date and time; the date and time are shown under any title.
- `--share`: for putting the page online. Each piece is re-encoded frame-accurately as H.264 (at most 720p, light denoise, CRF 30, fast start; about 0.75 Mb/s for 5 MP night footage) with no audio, subtitle/GPS track or metadata, as `..._<camera>_share.mp4`; the page is `..._replay_share.html`. Remind the user the page still shows the route, times and speeds, and the camera's stamp shows the position.
- `--no-map`: don't load the online map (private and offline).
- `--camera CAM`: only this camera (`front`, `rear`, `interior` or `unknown`; default all).
- `--gap MIN`, `--out DIR` (use the same `--out` as `trips` if you gave one there).

## film PATHS

One short film, `dashcam-output/films/<date>_<title>.mp4`: a title card, the drives as a timelapse, the `--keep` moments in real time, a date card before each drive that starts 30 minutes or more after the last, and the route drawn at the end, coloured by speed.
- **The speed-up** is chosen so the film comes out at `--length` seconds (title 4 s and route 5 s included) and is printed, e.g. "timelapse at 14x". Stops of a minute or more are left out first. Above about 30x only keyframes are decoded (dashcams write one a second), which is much faster.
- **Re-encoded:** H.264 High, 30 fps, CRF 22 capped at 8 Mb/s, `+faststart`. Up to 1080 lines high; from a 4:3 camera the 16:9 frame keeps the road and loses sky.
- **The stamp is left out** by default (the bottom tenth of the picture, where the time, speed and position are printed). The route drawing has no map and no coordinates.
- **No sound** unless `--music` is given: the file is looped, faded in and out, and cut to the film's length.
- **Re-running** makes a new file (`-2`, `-3`, ...) instead of skipping, since the options may have changed.

Options:
- `--drive N [N ...]`, `--from TIME`, `--to TIME`: what to include (default: all the drives).
- `--length SECONDS`: default 120. If the kept moments leave less than 10 s for the drive itself, the film runs longer and says so.
- `--keep "TIME[+SECONDS]"`: play this moment in real time, `SECONDS` long (default 15). Repeat for more. A time without a date is read against the drives being filmed.
- `--title TEXT`: default "Road trip" (several days) or "Drive". Letters, digits and simple punctuation; other characters are dropped.
- `--music FILE`: any audio file ffmpeg reads.
- `--camera`: default front, or the only one.
- `--frame 16:9|full`: `full` keeps the camera's whole picture and its stamp.
- `--keep-stops`: don't leave out stops.
- `--gap MIN`, `--out DIR`.

## social PATHS

A vertical video (1080x1920, 30 fps) of one drive for Reels, Shorts or TikTok, `dashcam-output/social/<date>_<time>_<title>_vertical.mp4`, laid out like the replay page:
- **Top:** the title, then the date and time, distance and top speed.
- **The camera picture** at full width, with the G-force meter (top left; the dot and a 10 s trail), the speedometer (top) and the other camera (top right) on it.
- **A bar:** "21x timelapse" or "real time", the distance so far and the clock.
- **The speed chart** for the whole window, no-GPS stretches shaded, with a line at the current moment.
- **A map that follows the car** (Esri dark map, zoomed so the route spans about two screens), the route in amber, dashed across gaps, with a small map of the whole route in the corner. Without GPS the marker greys out and says "no GPS signal".

How it's made:
- **The plan** is the same as `film`'s: the window minus long stops and the `--keep` moments, one speed-up so it comes out at `--length`. Each piece of footage is rendered with the other camera already in the corner, then joined.
- **The dashboard is drawn by the tool**, frame by frame: text with a small TrueType reader (Arial, DejaVu Sans or Liberation Sans; the pixel font if none is found) and anti-aliased shapes, piped to ffmpeg as RGBA and laid over the camera. No ffmpeg text or subtitle support is needed.
- **G-forces, gaps and distance** come from the GPS track as on the replay page (a gap is more than 5 s without a point).
- **Re-encoded:** H.264 High, CRF 22 capped at 8 Mb/s, `+faststart`, no metadata. No sound unless `--music`.
- **Speed:** about 2½ minutes for 45 s from a 10-minute drive of 5 MP footage on a recent Mac.

Options:
- `--drive N` or `--from TIME`/`--to TIME`: one drive. If more than one matches, it lists them and stops.
- `--hide-ends MIN`: leave out the first and last MIN minutes of the drive (home).
- `--length SECONDS`: default 45. At least 5 s is kept for the timelapse after the `--keep` moments.
- `--keep "TIME[+SECONDS]"`: real time (default 15 s). Repeat for more.
- `--title TEXT`: default "Drive".
- `--music FILE`: looped, faded in and out.
- `--camera`: the main camera (default front). `--no-pip`: leave out the other camera.
- `--no-map`: no map tiles (no internet needed; the route is drawn on a plain background).
- `--keep-stops`, `--gap MIN`, `--out DIR`.

## trails PATHS

Light trails: night traffic as a long-exposure photo, and a short video of the trails building up. For each shot, in `dashcam-output/light-trails/`:
- `<date>_<time>_light-trails.jpg`: the finished picture, 1920 wide (a 4:3 camera gives 1920x1296).
- `..._vertical.mp4` (1080x1920: the picture across the middle on a blurred copy of itself, the caption under it) and `..._horizontal.mp4` (1920x1080, caption bottom left). 1.5 s of plain footage, the trails building up for `--seconds`, then the picture held for 3 s while the caption (`--title`, the date and the time) fades in. No audio.

How it's made:
- **Picking moments** (without `--at`): every stop of 14 s or more in the GPS track (8 s of it, from 3 s after the car stops) and one moment a minute where the speed stays at 30 km/h or more for 5 s. Each is rendered small and scored by the share of the picture that lights pass over; moments that aren't dark (mean brightness over 90 of 255) are dropped. Stops and moving shots are each ranked against their own best, and the top `--count` at least a minute apart are made. A shot never spans two clips.
- **The trails:** pixels near white (above about 80% brightness) are kept at their brightest over the shot (ffmpeg `lagfun`) and laid over the live picture with "lighten", so headlights, taillights and streetlights leave trails while lit paint and the road don't. Before that, the bottom tenth (the stamp) is cropped off, the lens bulge eased (`lenscorrection`) and noise reduced; after it, a light grade (contrast, saturation, vignette).
- **Re-encoded:** H.264 High, CRF 22 capped at 8 Mb/s, `+faststart`. The caption is drawn by the tool (as for `social`).
- **Speed:** trying 30 moments takes about 30 s; each shot about 10 s to make (5 MP footage, recent Mac).

Options:
- `--at TIME`: make one at this moment instead of picking (repeat for more). It warns if the moment looks like daylight.
- `--count N`: how many to pick (default 3). `--seconds S`: how long the trails build (default 8 standing still, 5 moving).
- `--title TEXT`: shown above the date and time.
- `--drive N`, `--from TIME`/`--to TIME`: where to look. `--hide-ends MIN`: leave out the first and last MIN minutes of each drive when picking (default 3).
- `--camera`, `--gap MIN`, `--out DIR`.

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

## health PATHS

Reads a card or folder and prints findings marked `[ok]`, `[check]` or `[PROBLEM]`, then a verdict. Exits 0 either way.
- **Unreadable clips:** a problem when one sits in the middle of a drive (the next clip starts right after it); a check when it's the last before the camera stopped (usually the power was cut while saving).
- **Gaps during drives:** more than 2 s missing between clips of the same camera, less than `--gap` minutes apart, with the GPS speed either side. Emergency and parking clips fill the gaps they cover, as in `trips`. The same gap on every camera at once is listed once. Gaps explained by an unreadable clip aren't counted twice.
  - While moving (5 km/h or more, or no GPS): a check, or a problem from 3 gaps on.
  - While stopped: listed as ok (usually the engine was switched off).
- **A camera that recorded less than the others** during a drive (under 90%).
- **Clips cut short** mid-drive: under 90% of that camera's usual length, with the next normal clip starting within 2 s and no emergency clip in between (a camera that pauses for an emergency clip cuts the normal clip short by design). A problem from 3 on.
- **Clock:** dates before 2016 or more than a day in the future; the time going back more than 10 minutes between clips numbered close together; overlapping clips; times taken from files' modified dates.
- **Emergency clips:** a check when there are more than 6 per hour of driving.
- **Space:** GB per hour of driving for each camera; with the card's size (read from the card itself when `PATH` is on a removable volume, or `--card-size`), the hours of driving it holds before looping. Oldest footage, ignoring wrong dates.

Options:
- `--deep`: also decode every keyframe of every clip (3 at a time) and report the ones ffmpeg finds damaged.
- `--card-size GB`: the card's size, for a copy on the computer.
- `--json`: `findings` (status, title, details), `stats`, `card` and `verdict` (`ok`, `check` or `problem`).
- `--gap MIN`.
