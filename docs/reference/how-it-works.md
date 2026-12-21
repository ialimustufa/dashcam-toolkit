# How it works

## Lossless editing

A dashcam stores compressed video (H.264 or H.265/HEVC). Re-encoding it, which most video editors do on export, decompresses and compresses it again, losing a little detail each time and taking a long time.

dashcam-toolkit uses ffmpeg's **stream copy** instead. It moves the compressed video into a new file without decoding it:

- **Joining** (`trips`, and `moment` across clip boundaries) uses ffmpeg's concat demuxer. The joined file's video packets are the camera's packets, in order.
- **Cutting** (`moment`, `pack`) copies the packets from the keyframe before the start time to the end time.
- **Stripping** (`privacy`) copies the video and leaves the audio and data tracks out.

The tests prove it: they compare the MD5 of every video packet (ffmpeg's `framemd5`) in the output with the camera's files, and they must be identical.

Only `privacy --blur-stamp` re-encodes, because it has to change the picture.

### Keyframes

Compressed video stores a full picture (a keyframe) every so often, and only changes in between. A stream-copy cut can only start on a keyframe. Dashcams write one every second, so a cut starts at most a second before the time you asked for.

### Apple compatibility

HEVC video in MP4 needs the `hvc1` tag for QuickTime, Photos and iPhones to play it. The toolkit sets it on every HEVC file it writes.

## Checks on every output

| Command | Check |
|---|---|
| `trips` | The joined video's length matches the clips' total (within 1%, or 2 s for short drives). Written to a temporary file first, then renamed. |
| `moment`, `pack` | Each piece is cut, then joined, in a temporary folder. |
| `privacy` | Same length as the original (within 1 s), and no audio left unless kept. With `--replace`, the original is only swapped out after the check. |
| `import`, `events --collect`, `pack` originals | Copied with a SHA-256 fingerprint, flushed to disk, read back and compared before being renamed into place. |

## Times

Every clip needs a start time to work out drives and moments. In order of preference:

1. **The file name**, e.g. `NO20261119-165401-…` is 2026-11-19 16:54:01. Exact for normal clips.
2. **For 70mai emergency clips**, the file name is the trigger moment, and recording starts about 5.5 s earlier. This was measured against the on-screen clock.
3. **The video's `creation_time` metadata**, converted to local time.
4. **The file's modified time** minus the clip's length (cameras set it when a clip ends).

`scan` shows which was used. All times are the camera's clock in local time, like the stamp on the picture; nothing is converted to another timezone except GPX files, which use UTC as the format requires.

## Drives

Clips are sorted by start time. A drive is a run of normal-recording clips (any camera) with no pause longer than `--gap` minutes, 5 by default. Within a drive, each camera's clips are joined separately.

Some cameras, 70mai among them, stop the normal recording while they save an emergency clip, so the normal clips alone have a gap of about 24 seconds at every bump the G-sensor felt: exactly the moments you'd want. Each drive therefore takes in the emergency (and parking) clips that cover a hole in its recording. When joining, normal clips are used whole and only the missing part of an emergency clip is cut out, from the keyframe before it, so at most a second repeats. The speed subtitles, the replay page, the film and the health check all see the same continuous footage.

## GPS

Some cameras store GPS readings inside each video file in a format only the maker's app reads. For 70mai cameras, the toolkit finds the index of 16 KB `freeGPS` blocks inside the file's `moov` box, reads one block per second of video, and decodes the fix status, latitude, longitude, heading, speed and altitude. The format is documented in [Camera formats](cameras.md#70mai-gps-track-novatek-freegps).

If the values don't make sense (an unknown layout), the toolkit reports no GPS rather than guessing.

### Telemetry subtitles

ffmpeg can't carry the camera's GPS blocks into a joined or cut file, so the toolkit writes them back as a subtitle track: one cue per GPS reading, timed against the output video. For a join, each clip's readings are offset by where that clip starts in the joined file. For a cut, the start is the keyframe the cut really begins on, not the time asked for, so the subtitles stay in step with the picture. The track is `mov_text` in MP4 and MOV files and SRT in MKV; the video and audio are copied untouched.

### Near misses

`nearmiss` takes the 1-per-second speed and heading, splits the track wherever readings are missing, and removes one-point glitches (a reading far from both neighbours). Then, over every 2-second window:

- **braking or acceleration** = change in speed ÷ time, in g (1 g = 9.81 m/s²);
- **sideways force** = turn rate (radians per second) × speed (m/s), in g, only above 15 km/h, where GPS heading is steady.

Windows over the threshold are grouped into moments; a hard stop is widened to the whole slow-down for the "36 to 0 km/h in 3 s" description. A sharp turn with a strong turn the other way within about 4 seconds is a swerve. A moment counts as "saved by the camera" if an emergency clip covers its time.

## Contact sheets

`sheet` asks ffmpeg for one frame at each time, scaled down, as raw pixels (several at once), and lays them out itself. The labels are drawn with a small built-in pixel font, because ffmpeg's text filter isn't included in every build.

## Replay page

The page is a single HTML file with the GPS track, the video timelines and the moments embedded as JSON. Each joined video's timeline maps its playback position to the dashcam clock, which is how the map, the chart and both cameras stay in step even across a gap in the recording. The map is [Leaflet](https://leafletjs.com) (loaded from unpkg with an integrity hash) with Esri's tiles (dark, streets and satellite). OpenStreetMap's own tiles are offered only when the page is on a website, because their servers refuse requests from a page opened as a file, which is how a replay is usually opened. If a tile server refuses every tile the page tries the next; if Leaflet can't load at all, the page draws the route itself.

The G-forces are worked out for each GPS point from the speed and heading one second either side, as [near misses](../guides/near-misses.md) does: forward g from the change in speed, sideways g from the turn rate times the speed. One-point GPS glitches are removed first, and sideways g is only measured above 15 km/h, where the heading is steady. The rear camera in the corner is a second video element kept within about half a second of the main one.

`--share` re-encodes each piece of the drive separately, with a frame-accurate start, then joins them without re-encoding again, so the page's timeline is exact.

## Road-trip film

`film` is the one command that makes new pictures. It plans the film first: the drives minus long stops (from the GPS speed) and minus the `--keep` moments, then a single speed-up so the timelapse fills what's left of `--length`. Each clip's part is rendered separately (three at a time, with hardware decoding on a Mac) as a near-lossless intermediate, then everything is joined and encoded once as H.264. When the speed-up is high enough that one keyframe per film frame is enough (dashcams write one a second, so about 30x), only keyframes are decoded, which is many times faster. The title, date cards and route are drawn by the tool itself with the same pixel font as the contact sheets, so no ffmpeg text support is needed.

## Vertical video

`social` uses the same plan and speed-up as `film`, but renders each piece of footage with the other camera already in its corner, so the two stay in step. The dashboard is drawn by the tool itself, frame by frame, and piped to ffmpeg as RGBA to lay over the camera picture: text comes from a small TrueType reader (Arial on a Mac or Windows, DejaVu Sans or Liberation Sans on Linux; the pixel font if there's none), and the gauges, route and chart are anti-aliased polygons. Things that change are drawn once per value and reused (the speedometer once per km/h, the clock once per second), so a frame is mostly copying. The map is one large image, downloaded from Esri once at a zoom where the route spans about two screens; each frame shows the window around the car.

## Light trails

`trails` finds candidate moments in the GPS track: stops where the car stood still for at least 14 seconds (8 seconds of each, starting 3 seconds after the car stopped) and one moment a minute where the speed stays at 30 km/h or more for 5 seconds. Each is rendered small with ffmpeg and scored: the share of the picture where the built-up lights end up brighter than the first frame, and the first frame's mean brightness (over 90 out of 255 counts as daylight and is skipped). Stops and moving shots are each ranked against their own best.

The trails themselves are one ffmpeg filter graph. The stamp strip is cropped off and the picture scaled to 1920 wide, its lens bulge eased (`lenscorrection`) and noise reduced (`hqdn3d`). A copy goes through a curve that keeps only pixels near white, and `lagfun` holds each pixel at its brightest; that is laid over the live picture with a "lighten" blend, so lights leave trails while everything else stays as it is. Then a light grade, and the vertical and horizontal layouts, with the caption drawn by the tool (as for `social`) and faded in.

## Road Memory 2.0

Indexing records clip metadata, original locations, GPS, sampled frames, annotations, collections and saved searches in SQLite. Completed clips survive interruptions. A file signature lets repeat indexing skip probing and decoding. For a new location, a catalog key combines timestamp, camera, kind, size and three small file samples. Evidence and import verification use separate full-file checksums.

Road Memory and `trips` identify source files by size, modification time and a digest of up to 64 KiB each from the beginning, middle and end. Changes to the device number, inode or metadata change time alone do not invalidate the recording. An edit outside these samples can go undetected if both size and modification time are preserved. For older archives, the toolkit checks the stored clip ID before accepting a reconnected file and upgrades its signature on the next index pass. If a card mounts at a different path, index that path to register it.

Drive boundaries are derived from the catalog when queried. One GPS point per second is preferred across cameras. Wrapped merges overlapping recording intervals, excludes parking and splits duration at the hour. Clip statistics reject GPS steps over two seconds apart or faster than 300 km/h. For the distance estimate and route drawing, Wrapped prefers the 70mai card log within its daily time window. It aligns Unix timestamps to camera-local filenames and checks at least ten distinct moving seconds against the footage. Median position error must be at most 60 metres. The private archive keeps multiple fixes per second and skips overlapping copies. The log estimate excludes stationary drift, jumps and gaps over 30 seconds. Coordinates rounded to hundredths of a degree provide rough visit counts.

Frame ranking uses edges, contrast, saturation, clipping, symmetry and sky colour. Solar ranking adds estimated elevation and camera alignment, reversing heading for rear cameras. The time zone is applied to the camera clock at query time. A matching light window cannot establish that the sun was visible. [Examples and limits](../guides/road-memory.md)

## Card health

`health` works from what `scan` already reads (file names, durations, sizes) plus the GPS track. A gap is a hole of more than 2 seconds between one clip's end and the next clip's start from the same camera, within a drive; the GPS speed either side says whether the car was moving. An unreadable clip counts as mid-drive when the next clip from the same camera starts within one clip length of it. The hours a card holds are its size divided by the footage written per hour of driving, measured from the clips. `--deep` decodes every keyframe with ffmpeg and reports any error it prints.

## Output folders

Results go into `dashcam-output/` next to the footage. A marker file, `.dashcam-output`, is put in it, and scans skip any folder with that marker or that name, so results are never processed as footage, even if you move them.

## Requirements

- Python 3.8 or newer. Only optional OCR and CLIP features need extra tools or packages.
- ffmpeg and ffprobe, any recent version. The tests run on the versions from Homebrew and Ubuntu.
- macOS, Linux or Windows. Tested on macOS and Ubuntu.
