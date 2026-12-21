---
name: dashcam-toolkit
description: Work with dashcam footage on an SD card or in a folder, including 70mai, Viofo, BlackVue and Nextbase. Use for dash cam and car camera requests, verified imports, card health, joining clips, GPS tracks, GPX, speed subtitles, drive logs, map replays, finding an incident by sight, detecting near misses, cutting moments, emergency clips and evidence packs for insurance or police. For “make a trip memory” or “remember this trip”, create a scenic photo album, widescreen film and vertical dashboard video with gauges together. Make road-trip films, vertical videos, light trails, living postcards, sunset atlases and Dashcam Wrapped recaps. Run, monitor, cancel and resume background exports. Use Road Memory to index footage and search drives, photos, notes and locations. Remove audio, GPS and metadata before sharing.
metadata:
  compatibility: Requires Python 3.8+ and ffmpeg/ffprobe (macOS, Linux or Windows). Optional recognition uses additional local tools.
---

# Dashcam toolkit

One command-line tool, `scripts/dashcam.py` (in the same folder as this SKILL.md file), covers the common dashcam jobs.

- **It is lossless.** It uses ffmpeg stream copy for joining, cutting and stripping, so the picture stays exactly what the camera recorded. Joining 3 clips (1.4 GB) takes about 2 seconds. Creative videos and stamp blurring use re-encoding.
- **It decodes the camera's hidden GPS track.** This gives speed, heading and route without the maker's app.
- **It never changes the original files** unless the user explicitly asks for that.

Use the script rather than writing ffmpeg commands by hand. It knows each camera's file naming, clip timing, emergency-clip pre-roll and GPS format, and it checks every output.

```bash
DASHCAM="<folder containing this SKILL.md>/scripts/dashcam.py"
python3 "$DASHCAM" <command> [options]        # on Windows: py "%DASHCAM%" ...
```

Run it with `python3`, as shown: some skill installers drop the executable bit.

## Workflow

1. **Check the setup:** `python3 "$DASHCAM" doctor`. If ffmpeg is missing, tell the user and ask before installing it, because it changes their system:

   | System | Command |
   |---|---|
   | macOS | `brew install ffmpeg` |
   | Ubuntu / Debian | `sudo apt install ffmpeg` |
   | Fedora | `sudo dnf install ffmpeg` (RPM Fusion) |
   | Windows | `winget install Gyan.FFmpeg` |

   Commands that need a password (`sudo`, installing Homebrew) are for the user to run in their own terminal. Wait for them, then run `doctor` again.

2. **Scan first:** `python3 "$DASHCAM" scan <folder>`. It prints:
   - the camera brand and cameras (front, rear, interior);
   - normal, emergency and parking clips;
   - the drives found;
   - whether GPS and audio are present;
   - where the times come from.

   Add `--clips` for the full list. This tells you what the user has before you promise anything. For example, rear cameras usually have no GPS, and emergency-only folders have no drives.

3. **Do the task** with the matching command below.

4. **Report back:**
   - what was made and where (full paths);
   - sizes;
   - anything the tool warned about, such as a gap in the recording, no GPS, or a missing camera.

   For drives and moments, include the speed and place the tool printed. People usually want to know "how fast was I going".

   After an import, include the suggested next backup date and driving-time limit when available. For a copied folder or an undetected card, pass `--card-size GB` if you know the original capacity. The estimate doesn't schedule a reminder.

## Which command

| The user wants to... | Command |
|---|---|
| Copy an SD card to the computer / back it up / free the card | `import CARD LIBRARY` (add `--move` only if they want the card emptied) |
| Watch a whole drive as one video instead of 3-minute pieces | `trips FOLDER` |
| Get the bit where something happened ("the guy who cut me off at 5:40") | `moment FOLDER --at "2026-11-19 17:40:12"` |
| Find a moment they can describe but can't time ("when the white bus cut me off", "the toll booth") | `sheet FOLDER`, then look at the sheets (see below), then `moment` |
| Find close calls, hard braking or swerves, especially ones the camera didn't save | `nearmiss FOLDER` (`--clips` to cut each one, `--reel` for one video of all of them) |
| Replay a drive with the route on a map and a speed chart | `replay FOLDER` (one `.html` page per drive, next to the joined videos) |
| A short video of a drive or road trip to watch or share | `film FOLDER` (2 minutes by default; see "Road-trip film" below) |
| A vertical video of a drive for Instagram Reels, YouTube Shorts or TikTok | `social FOLDER --drive N` (45 s by default; see "Vertical video" below) |
| Light trails: night traffic as a long-exposure photo and a short video, for posting | `trails FOLDER` (see "Light trails" below) |
| Make a trip memory, remember this trip, create a travel keepsake | `trip-memory` with reviewed scenes and both films by default. Follow [Trip memories](references/trip-memory.md). |
| Run an export in the background or monitor it | `jobs submit COMMAND ...`, then `jobs status ID` |
| Keep a searchable Road Memory | `index FOLDER`, then `ask WORDS --gallery` |
| Recap a year or month, or request Wrapped | `wrapped --year YYYY --stories --reel` |
| Make a print or a looping postcard | `postcard --style palette --living` |
| Find sunsets, sunrises or the golden hour | `sunset --atlas --tz ZONE` |
| Check the card or camera: missing footage, damaged clips, wrong date, how long the card lasts | `health CARD` |
| See what the G-sensor / emergency button saved | `events FOLDER` (`--collect` to copy them out) |
| Send footage to insurance, police or a lawyer | `pack FOLDER --at "..." --note "..." --zip` |
| Know where and how far they drove, speeds, a GPX for maps | `log FOLDER` (and `trips` writes one `.gpx` per drive) |
| See the speed while watching a joined drive or a cut | nothing extra: `trips` and `moment` add speed, heading and position as a subtitle track |
| Share or post a clip without the in-car audio, GPS or metadata | `privacy FILE_OR_FOLDER` (add `--blur-stamp` to hide the on-screen speed/location) |
| Just remove the sound from dashcam (or any) videos | `privacy FOLDER` (lossless; `--replace` overwrites the originals) |

Every command takes one or more files or folders, searched recursively. Run `python3 "$DASHCAM" <command> --help` for all options, or read `references/commands.md`.

## Times

- **All times are the dashcam's clock, in local time, as shown on the picture's stamp.** When the user reads a time off the video, pass it straight to `--at`. No timezone conversion is needed.
- **`--at` takes several forms:** `"2026-11-19 16:56:11"`, `"2026-11-19 16:56"`, or just `"16:56:11"` when all the footage is from one day. If the footage spans several days and no date is given, the tool refuses and asks for the date. Don't guess the date.
- **If the user describes an event but doesn't give a time,** look for it:
  - in the `events` list (the emergency button and the G-sensor mark the moment);
  - in `nearmiss` (hard braking or a swerve is often the moment itself);
  - on contact sheets: see "Finding a moment by looking" below.

  Then confirm the moment with the user before building an evidence pack.
- **Where the times come from:** for most cameras, the file name. For 70mai emergency clips, the name is the trigger moment and the recording starts about 5.5 seconds earlier. The tool accounts for this. Details: `references/formats.md`.

## Finding a moment by looking (contact sheets)

You can find things in the footage that no metadata records: a vehicle, a sign, a junction, a toll booth.

1. Run `python3 "$DASHCAM" sheet FOLDER`. It writes JPEG grids into `dashcam-output/sheets/`: 16 frames per sheet, each labelled with the dashcam time and the GPS speed (and `EMERGENCY` for emergency clips). It picks the spacing so each drive fits on about 8 sheets and prints it, e.g. "one every 10 s". Use `--camera rear` for the rear camera, and `--from`/`--to` to limit the time.
2. Look at each sheet with your image-viewing tool (for example, read the JPEG file). Note the times of the frames that might match.
3. Zoom in around a candidate: `sheet FOLDER --from "2026-11-19 16:59:10" --to "2026-11-19 16:59:40" --every 1`. Repeat until you have the second.
4. Tell the user what you found and the time, then cut it with `moment` (or `pack` for an incident).

Things move fast between frames: a car that cuts in can appear and disappear within 5 seconds, so step down to `--every 1` or `2` around anything promising. `--json` lists every frame's time, clip and speed if you need them.

## Near misses

`nearmiss` reads the GPS speed and heading (once a second) and finds:

| Kind | What it means | Default threshold |
|---|---|---|
| Hard braking | speed falling fast | 0.3 g (about 11 km/h lost per second) |
| Sharp acceleration | speed rising fast | 0.3 g |
| Sharp turn | turning hard at speed (over 15 km/h) | 0.4 g sideways |
| Swerve | a sharp turn one way and back within about 4 seconds | 0.4 g sideways |

- Each moment says whether an emergency clip already covers it ("saved by the camera") or not. The unsaved ones are the point: the G-sensor often misses a hard stop.
- Forces are averaged over 2 seconds, so a short jolt (a pothole, a bump) reads lower than the camera's G-sensor shows, and a crash at low speed may not show at all. It finds driving events, not impacts.
- If nothing is found, the tool prints the strongest braking, acceleration and turning it saw. Lower `--brake-g`, `--accel-g` or `--turn-g` to see milder moments.
- `--clips` cuts each moment from every camera (10 s before and after by default) with a subtitle naming what happened; `--reel` also joins them into one video per camera.
- It needs GPS in the files (70mai today). Without it, say so; `sheet` is the fallback.

## Drive replay page

`replay FOLDER` joins each drive (reusing the files `trips` already made) and writes `<drive>_replay.html` next to them. The page plays the video with a G-force meter and a speedometer on it, a moving dot on a map (dark, streets or satellite), the drive's records (top speed, hardest braking, sharpest turn...), a speed or G-force chart and a list of near misses and emergency clips. Clicking the map, the chart, a record or a moment jumps the video there; Front/Rear switch camera at the same moment, "Both" shows the other camera in the corner, and 1x-8x plays faster. Where GPS drops out (a tunnel) it says "no GPS".

- The page loads map tiles from Esri (and OpenStreetMap when it's on a website), which needs the internet and tells their servers roughly where the drive was. `--no-map` draws the route on its own instead (works offline).
- The page contains the GPS track, so treat it like the footage. To put one online, use `--share` (H.264 videos any browser plays, no audio, GPS track or metadata), `--hide-ends 5` so it doesn't show where the drive starts and ends (home), `--from`/`--to` for just the part worth showing, and `--title` to name it. Tell the user the page still shows the route, times and speeds, and the stamp in the picture shows the position.
- Safari plays HEVC (most dashcams) best. Chrome and Edge play it where the computer supports HEVC; Firefox often can't, and the page says so.
- Keep the page in the same folder as the videos it plays.

## Road-trip film

`film FOLDER` turns drives into one short film (`--length`, default 120 s): a title card, the drive as a timelapse, chosen moments in real time, a card with the date when a later drive starts, and the route drawn at the end, coloured by speed. It skips stops of a minute or more (`--keep-stops` keeps them).

1. **Ask what to include** if it isn't clear: which drives (`--drive` with numbers from `trips --list`, or `--from`/`--to`), how long, a title (`--title "Goa 2026"`), and music. Music must be a file the user gives you (`--music song.mp3`); remind them they need the rights to it if they post the film.
2. **Pick the moments worth seeing at normal speed:** a view, a city arriving, a ghat road, something funny. Find them with `sheet` (see "Finding a moment by looking"), then pass each one as `--keep "TIME+SECONDS"` (15 s if `+SECONDS` is left out), e.g. `--keep "2026-11-19 16:59:10+20"`. Three to six moments is plenty for 2 minutes. Without `--keep`, the whole film is timelapse.
3. **Run it, then report** the path, length and the speed-up it printed (e.g. "timelapse at 14x").

- It's re-encoded (H.264, 1080p, 30 fps, about 7 Mb/s), so it plays and uploads anywhere. Say so: it's not for evidence; use `moment` or `pack` for that.
- By default it crops to 16:9 and leaves out the bottom tenth of the picture, where the camera prints the time, speed and GPS position. `--frame full` keeps the whole picture, stamp included.
- Speed: about 1 minute of rendering per 10 minutes of 5 MP footage on a recent Mac. Above about 30x it decodes only keyframes, so long road trips render quickly. Run long ones in the background.
- One camera per film (`--camera rear` for the rear one).

## Vertical video for social media

`social FOLDER` makes a 1080x1920 video of one drive, laid out like the replay page: the title, date, distance and top speed at the top; the camera with the G-force meter (top left), the speedometer (top) and the other camera (top right) on it; a bar with the speed-up, the distance so far and the clock; the speed chart with a moving line; and a map that follows the car, with the whole route in a corner. Tunnels show "no GPS signal". It needs the camera's GPS track; without one, use `film`.

1. **One drive:** `--drive N` or `--from`/`--to`. If several match it lists them; ask the user which.
2. **Privacy first:** unless the user says otherwise, add `--hide-ends 5` so the video doesn't show where the drive starts and ends (usually home). The picture shows the route, times and speeds, and the camera's stamp shows the position; tell the user before they post it.
3. **Moments in real time**, picked as for `film` with `sheet`: `--keep "TIME+SECONDS"`. One or two is plenty for 45 s (`--length`).
4. **Run it** (it takes a few minutes; run it in the background) and report the path, length and the speed-up it printed.

- `--title`, `--music FILE` (the user's own file; remind them about the rights), `--camera rear` (rear as the main picture), `--no-pip`, `--no-map` (no Esri map tiles: the route on its own, works offline), `--keep-stops`.
- No audio unless `--music`, no GPS track, no metadata. H.264, 30 fps, about 5 Mb/s (28 MB for 45 s).

## Light trails

`trails FOLDER` turns night traffic into a long-exposure photo and a short video of the trails building up: 1.5 s of plain footage, the trails building for 5 to 8 s, then the finished picture held for 3 s with the date and time (and `--title`). Each shot gives `<time>_light-trails.jpg` (1920 wide), `_vertical.mp4` (1080x1920) and `_horizontal.mp4` (1920x1080), with no audio.

- **It picks the moments itself.** It tries every stop (the car stands still and the traffic streaks past, so buildings stay sharp) and one moment a minute of driving at 30 km/h or more (the streetlights streak past: a warp-speed look). It scores how much the lights move and keeps the best `--count` (3), ranking stops and moving shots separately so both kinds come out. It needs the GPS track to find them, and the dark: daylight moments are skipped.
- **`--at TIME`** makes one at a moment you choose (repeat for more), for example one found on a contact sheet. `--seconds` sets how long the trails build (default 8 s standing still, 5 s moving).
- **Only lights build up**, so lit car paint doesn't smear. The lens bulge is eased, the picture graded a little, and the camera's stamp cropped off. When picking, it leaves out the first and last 3 minutes of each drive (`--hide-ends`), where people live and park.
- Show the user the photos and let them choose. Before they post one, mention readable number plates of nearby cars (at stops especially) and whether the place gives away where they live or work. It's re-encoded (H.264), so not for evidence.

## Background jobs

For large exports or indexing runs, use `python3 "$DASHCAM" jobs --memory DIR --json submit COMMAND ...`. Use the same jobs directory for `list`, `status ID`, `cancel ID`, `resume ID` and `retry ID`. Omit `--memory DIR` for the default archive. Keep imports, privacy operations and evidence packs in the foreground.

Report the job number and check status until completion unless asked only to start it. A queued job has no finished output yet. A `partial` Trip Memory job saved the album but lacks one or both films. Check the warnings, reconnect missing originals and resume the job before reporting the full trip complete. On a failure check the attempt log. Use `resume` for unchanged inputs to reuse verified steps, or `retry` for a fresh export after changing inputs. Cancellation stops the running command and its encoders. Logs and intermediate files can contain sensitive footage and locations. Keep them private.

## Trip memories

Optional local scenic ranking uses CLIP ViT-B/16. The installer offers it separately and defaults to skipping. Show `setup-ai` before an opt-in. Explain that the add-on uses about 1.1 GB on Apple Silicon including 603 MB of model files and packages. Allow 3 GB free for setup on Mac. Other platforms may need more. Only run `setup-ai --install` if the user requests installation. When enabled, use the automatic shortlist to guide visual review. Honour `--no-ai` and reviewed choices. For local semantic search, use `index --ai` and `ask --ai` with the same archive.

For a trip memory, automatically deliver **the scenic album, 16:9 cinematic film and 9:16 dashboard film** in a single private offline page with a separate searchable index. Follow [Trip memories](references/trip-memory.md) before rendering. Build a generous album (up to 72 photos by default). Combine strong automatic suggestions with your own visual review of missing stretches, especially ghat climbs, lake reveals and the return. Group long trips into named chapters. Omit service stops, near-duplicates and filler. Keep the originals in place. Use `trip-memory` even when the user does not mention the videos. Respect explicit requests for fewer outputs. An ordinary backup, archive update or search keeps its own workflow.

## Road Memory 2.0

Use `index FOLDER` for a local archive, or `import SOURCE DEST --remember` to index verified copies. The default database is `~/dashcam-memory/road.sqlite3`. Use the same `--memory DIR` on every command when the user chooses another archive. `index --status` shows counts, `index --resume` revisits registered paths, and `index --verify` checks database integrity and source availability. Default sampling is every 30 seconds. Use `--every 5` for more detail or `--lite` for GPS and metadata only.

1. For "when did I pass…" search `ask WORDS --json`, optionally with `--month YYYY-MM`, `--camera front` or `--near LAT,LON --radius KM`. Use `ask --gallery` to inspect matches. The default search covers notes, tags, dates and speed. It cannot identify arbitrary objects. Inspect `sheet` on the source if needed and only annotate what you see.
2. Use `ask --id ID --note "what you saw"`, `--add-to NAME` or `--favorite`. A note replaces the existing annotation. `--capsule` saves a full-size cropped photo that survives removal of the card. `--clip` cuts a short muted excerpt from an online source. Use `--save NAME` and `--saved NAME` for recurring text searches.
3. `postcard`, `sunset` and `wrapped` use the archive or accept paths directly. Use `--tz` for the camera clock. A sunset match estimates the light window. Check the photo before describing it. For Wrapped, report `km` as a GPS estimate with its `distance_source`. It automatically uses verified 70mai card logs. If the log is elsewhere, pass `--gps-log FILE`. Check the dates or use precise `--from` and `--to` bounds for one outing. Coverage is the fraction of recorded time with clip GPS. Never describe it as a fraction of the whole trip. Automatic highlights favour the front camera and include at most two rear shots when both views are available. Use `--camera front` for a front-only cut. Use `--stories` for vertical cards, `--reel` for a portrait film, `--film` for landscape.
4. Keep the database and private galleries local. Use `--share` for public exports and review visible details including plates, faces and stamps. `--hide-zone LAT,LON,KM` excludes stills in sensitive places and those without GPS. Wrapped still includes calendar dates. Do not publish without permission.

## Card health

`health CARD` checks a card (or a folder copied from one) and prints a verdict:

| Check | What it means |
|---|---|
| Clips that can't be read | Usually the last clip before the power was cut (normal). In the middle of a drive, it's a card problem. |
| Gaps in the recording while driving | Missing footage between clips, with the speed at the time. Three or more point to the card. Pauses while stopped are listed separately as fine (engine off). |
| Clips cut short mid-drive | The camera stopped a clip early and started a new one straight away: often a slow card. Clips cut short by an emergency clip (70mai) aren't counted. |
| The camera's clock | Dates before 2016 or in the future, or the clock jumping back: the clock was reset (often after the battery ran flat). |
| Emergency clips | How many, and whether the G-sensor is so sensitive that they're filling the card. |

It also says how much space an hour of driving takes, how many hours the card holds before it loops (on the card itself; for a copy, pass `--card-size 128`), and how old the oldest footage is. `--deep` also decodes every keyframe to find damaged video (a minute or so per hour of footage). `--json` gives the findings as data.

- When it finds gaps or damaged clips mid-drive, tell the user plainly: the card may be failing. Suggest backing up with `import`, formatting the card in the camera, and a high-endurance card if it happens again.
- A wrong clock matters for evidence: suggest setting it in the camera's app or menu.
- It only reads; it never changes the card.

## Guardrails

- **The originals are evidence.**
  - Every command writes new files. By default they go into `dashcam-output/<task>/` next to the footage; `--out DIR` sends them elsewhere.
  - Later scans skip that folder, so outputs never get mistaken for footage.
  - Don't edit, rename or re-encode the camera's files.
- **Only two options change or remove originals:**
  - `privacy --replace` overwrites the camera's files.
  - `import --move` deletes each file from the card after its copy is verified.

  Use either only when the user has clearly asked for it. If they haven't, ask. Overwriting removes the audio and the GPS track for good.
- **Footage is personal data.** Speech, location and plates are all in it.
  - Never upload it anywhere.
  - Before the user shares footage publicly, suggest `privacy`.
  - The on-screen stamp shows speed and coordinates, so suggest `--blur-stamp` when the location matters.
- **For incidents, keep a clean chain of evidence.** `pack` copies the untouched originals into `originals/` with SHA-256 checksums and writes a `report.md`. See `references/evidence.md` before making one. It covers what to say to the user and what the report claims and doesn't claim.
- **Don't run several heavy commands at once on the same SD card.** Cards are slow. On folders of many GB, run commands in the background and wait for them to finish rather than polling.
- **Disk space:**
  - `trips`, `import` and `events --collect` need about as much free space as the footage they copy. Check `df -h` first on big jobs; `import` checks this itself.
  - `moment` and `pack` clips are small.

## Lossless, and the one exception

- **Lossless (stream copy):**
  - Joining and cutting (`trips`, `moment`, `pack`) keep every video packet bit-for-bit identical to the camera's.
  - `privacy` without blur is also lossless.
  - Cuts start on a keyframe. Dashcams write one every second, so a cut can begin up to a second before the requested time.
- **Re-encoded:**
  - `privacy --blur-stamp`. It uses the hardware encoder on a Mac and x265/x264 elsewhere, at the source bitrate.
  - `film`, `social` and `trails`, which are H.264 at up to 8 Mb/s, made for watching and sharing.

  Say so when you use either.
- **Emergency clips fill gaps in joined drives.** 70mai cameras stop the normal recording while they save an emergency clip, leaving about 24 s missing from `Normal/` each time. `trips`, `replay` and `film` cut the missing part out of the emergency clip and join it in (up to a second repeats at the join). The output says "N of them emergency footage filling a gap".
- **Joined files can't keep the hidden GPS track** (ffmpeg can't copy it). Instead, `trips` and `moment` add the speed, heading and position as a subtitle track, once a second; turn on subtitles in the player to see it. The video itself is untouched. `--no-telemetry` leaves the track out, and `trips` also saves each drive's route as a `.gpx` file.

## Cameras

- **70mai:** verified on real footage, including the GPS track.
- **Viofo, BlackVue, Nextbase:** file naming is supported, and the folder names `Front`/`Back`/`Event`/`Parking` and similar are understood.
- **Any other camera:** treated generically, with times taken from the file name, the video's metadata, or the file's modified time.

If a camera isn't recognised, or its times look wrong, see `references/formats.md`.

## Not built in yet

These are listed in the repo's TODO.md: side-by-side front and rear, compressing for WhatsApp/email, a route map image, number-plate blurring, and search by place or speed.

For these, use ffmpeg directly. `scan --json` gives every clip's path, start/end time and camera to build on. Keep the same rules: work on copies, and say when something is re-encoded.

## References

- `references/commands.md`: every command, its options, and exactly what it writes.
- `references/evidence.md`: incident packs for insurance and police (what to tell the user, how checksums work).
- `references/formats.md`: camera file naming, folder layouts, clip timing, the 70mai GPS format, and how to add a camera.
