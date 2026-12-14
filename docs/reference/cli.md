# Command line

```text
python3 scripts/dashcam.py <command> [options]
```

On Windows, use `py` instead of `python3`. Every command has `--help`, and `--version` prints the version.

**Paths.** Commands that take `PATHS` accept any mix of files and folders. Folders are searched recursively for `.mp4 .mov .m4v .mkv .ts .mts .m2ts .avi` files. Hidden files and folders, and `dashcam-output` folders, are skipped.

**Output.** Results go into `dashcam-output/<task>/` next to the footage, unless you give `--out`. Running a command again skips results that already exist.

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
import SOURCE DEST [--move] [--dry-run]
```

Copy footage into `DEST/YYYY-MM-DD/`, with emergency clips in `events/` and parking clips in `parking/`. Every copy is verified by SHA-256 and listed in the day's `SHA256SUMS`. Files already there (same name and size) are skipped. [Guide](../guides/import.md)

| Option | |
|---|---|
| `--move` | Delete each source file after its copy is verified. |
| `--dry-run` | Show what would be copied. |

## trips

```text
trips PATHS [--gap MIN] [--camera CAM] [--mute] [--list] [--all-kinds] [--no-gpx] [--out DIR]
```

Join each drive into one video per camera, losslessly, and save its route as GPX. [Guide](../guides/trips.md)

| Option | |
|---|---|
| `--gap MIN` | Minutes without recording that end a drive. Default 5. |
| `--camera` | `front`, `rear`, `interior`, `unknown` or `all` (default). |
| `--mute` | Leave out the audio. |
| `--list` | Only list the drives. |
| `--all-kinds` | Include emergency and parking clips. |
| `--no-gpx` | Don't save the route. |
| `--out DIR` | Default `dashcam-output/trips`. |

## moment

```text
moment PATHS --at TIME [--before SEC] [--after SEC] [--camera CAM] [--mute] [--no-snapshot] [--out DIR]
```

Cut the footage around a moment from every camera, losslessly, with a still frame and the GPS reading at that moment. [Guide](../guides/moment.md)

| Option | |
|---|---|
| `--at TIME` | `YYYY-MM-DD HH:MM[:SS]`, `YYYY/MM/DD ...`, `DD-MM-YYYY ...`, or `HH:MM[:SS]` if all the footage is from one day. |
| `--before SEC`, `--after SEC` | Default 30 each. |
| `--camera` | Only this camera. |
| `--mute` | Leave out the audio. |
| `--no-snapshot` | Don't save a still. |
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

Shareable copies without audio, the hidden GPS track or metadata (the recording date is kept). Lossless unless `--blur-stamp`. [Guide](../guides/privacy.md)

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
