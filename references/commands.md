# Command reference

Run every command as `python3 scripts/dashcam.py <command> ...`. Commands that take `PATHS` accept any mix of files and folders; folders are searched recursively for `.mp4 .mov .m4v .mkv .ts .mts .m2ts .avi`. Hidden files and folders, and any `dashcam-output` folder, are skipped.

Unless `--out` is given, results go into `dashcam-output/<task>/` inside the folder given (or next to the file given). Re-running a command skips outputs that already exist, so it's safe to repeat.

The exit code is 0 on success and 1 if anything failed. Errors go to stderr.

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

Copies every clip from an SD card or folder into a library: `DEST/YYYY-MM-DD/<file>`.
- Emergency clips go into `events/` and parking clips into `parking/` inside each day.
- Each copy is written to a temporary file, flushed to disk, read back and compared by SHA-256, and only then renamed into place.
- The file's modified time is kept.
- Every day folder gets a `SHA256SUMS` file. To check it: `cd DAY && shasum -a 256 -c SHA256SUMS`, or `sha256sum -c` on Linux.

Behaviour on re-runs and clashes:
- Files already in the library with the same name and size are skipped, so re-running after adding new footage only copies the new clips. With `--move`, a skipped file is removed from the source only if its content matches the library copy.
- Unreadable clips (often the last clip after a power cut) are still copied as-is, with a note.
- If two cameras produced the same file name, the copy gets a camera prefix.
- Free space is checked before anything is copied.

Options:
- `--move`: delete each source file only after its copy is verified. Use it only when the user wants the card emptied.
- `--dry-run`: list what would be copied, and copy nothing.

## trips PATHS

Joins each drive into one video per camera, plus a `.gpx` of the route.
- **Output names:** `2026-11-19_16-54_to_17-03_front.mp4` and `2026-11-19_16-54_to_17-03.gpx`.
- **How it joins:** lossless concat. Video packets are identical to the camera's (verified with framemd5). The result's length is checked against the clips' total.
- **What counts as a drive:** clips of normal recording with no pause longer than `--gap` minutes. If a camera's clips change format part-way (a resolution or codec change), that drive is written as several numbered parts.

Options:
- `--gap MIN`: default 5.
- `--camera front|rear|interior|unknown|all`: default all.
- `--mute`: leave out the audio.
- `--list`: only list the drives; join nothing.
- `--all-kinds`: also include emergency and parking clips (by default they're left out because they duplicate normal recording).
- `--no-gpx`: don't write the route.
- `--out DIR`.

## moment PATHS --at TIME

Cuts the footage around a moment from every camera, and saves a still of the moment.
- **Accepted times:** `YYYY-MM-DD HH:MM[:SS]`, `YYYY/MM/DD ...`, `DD-MM-YYYY ...`, or just `HH:MM[:SS]` when all the footage is from one day.
- **Clip boundaries:** handled automatically. It cuts the pieces from each clip and joins them, losslessly. Normal recording is preferred; emergency clips fill gaps.
- **Partial coverage:** if the recording covers only part of the window, it says so, e.g. "only 17 s of 20 s recorded".
- **GPS:** prints the speed, heading and location at that moment when the clip has GPS.
- **Output:** `2026-11-19_16-57-05_front.mp4` and `.jpg`, plus the same for the other cameras.

Options:
- `--before SEC` / `--after SEC`: default 30 each.
- `--camera`.
- `--mute`.
- `--no-snapshot`.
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
