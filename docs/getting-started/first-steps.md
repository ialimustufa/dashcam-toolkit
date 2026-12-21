# First steps

## Check the setup

```bash
python3 scripts/dashcam.py doctor
```

```text
dashcam-toolkit 3.1.1
Python      3.13.1  ok
ffmpeg      ok  (ffmpeg version 8.1)
ffprobe     ok  (ffprobe version 8.1)

All set.
```

If something is missing, `doctor` prints the install command for your system.

## Copy the footage off the card

Put the SD card in your computer. You can work on the card directly, but it's slower and the camera will eventually loop over the footage, so it's better to copy it first. The toolkit does that with checks: see [Back up an SD card](../guides/import.md).

```bash
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam
```

## See what you have

`scan` reads every clip in a folder, and in its sub-folders, and tells you what's there:

```bash
python3 scripts/dashcam.py scan ~/Dashcam
```

```text
Found 12 clips (2.6 GB) in /Users/you/Dashcam
Camera brand (from file names): 70mai
Cameras: front, rear
Recorded: 2026-11-10 10:12 to 2026-11-19 17:03

  Normal recording     6 clips  (front 3, rear 3), 9 min of footage
  Emergency clips      6 clips  (front 3, rear 3), 1 min 30 s of footage

GPS data:   yes, front camera
Audio:      yes
Video:      front hevc 2592x1944 30 fps, rear hevc 1920x1080 25 fps
Times from: file name, file name (emergency clip pre-roll)

Drives (1, split where recording stops for more than 5 min):
    1  2026-11-19 16:54-17:03      9 min  front+rear     6 clips  2.2 GB
```

Add `--clips` to list every clip, or `--json` for machine-readable output.

## Where results go

The examples above leave your originals intact. Most video exports go into a `dashcam-output` folder next to your footage, with a subfolder per task.

```text
~/Dashcam/
├── 2026-11-19/                  your footage
└── dashcam-output/
    ├── trips/                   joined drives and .gpx routes
    ├── moments/                 cuts around a moment, with stills
    ├── events/                  collected emergency clips
    ├── incidents/               evidence packs
    ├── logs/                    drive-log.csv
    └── private/                 shareable copies
```

Later scans skip `dashcam-output`, so results are never mistaken for footage. Use `--out` on supported commands to change the destination.

[Road Memory](../guides/road-memory.md) keeps a private index and previews in `~/dashcam-memory/` by default. Use `--memory DIR` to select another archive. An index cannot replace a backup of your recordings.

## About times

All times are **the dashcam's clock in local time**, the same as the date and time stamped on the picture. When you read a time off the video, use it as it is:

```bash
python3 scripts/dashcam.py moment ~/Dashcam --at "2026-11-19 16:57:05"
```

You can leave out the date when all the footage is from one day. If the camera's clock was wrong, the times will be wrong the same way, so check it against something you know.

Next: [Using it with an AI agent](agents.md), or jump to the [guides](../guides/trips.md).
