# Emergency clips

When the G-sensor feels a bump or you press the emergency button, the camera saves a short protected clip, usually 30 seconds, that the loop won't record over. `events` lists them, with where and how fast you were going.

!!! tip "Ask your agent"
    *"What did the G-sensor save this week?"* or *"Collect all the emergency clips into one folder"*.

```bash
python3 scripts/dashcam.py events ~/Dashcam
```

```text
3 emergency clip(s):
    1  2026-11-10 10:12:53  front+rear     30 s  10-29 km/h  at 51.50070,-0.12460
    2  2026-11-10 10:13:49  front+rear     30 s  5-44 km/h  at 51.50122,-0.12301
    3  2026-11-10 10:14:50  front+rear     30 s  5-33 km/h  at 51.50190,-0.12010

Use --collect to copy them into one folder per event.
```

Front and rear clips from the same trigger are grouped as one event. The time shown is the trigger moment.

!!! note "Clips start before the trigger"
    Emergency clips include a few seconds from before the trigger, so you see what led up to it. On 70mai cameras the recording starts about 5.5 seconds before the time in the file name, and the toolkit allows for that when it cuts.

## Collect them

```bash
python3 scripts/dashcam.py events ~/Dashcam --collect
```

Each event gets its own folder, with checksum-verified copies of the camera's files and a `SHA256SUMS`:

```text
dashcam-output/events/
├── 2026-11-10_10-12-53/
│   ├── EV20261110-101253-000276F.MP4
│   ├── EV20261110-101253-000276B.MP4
│   └── SHA256SUMS
└── 2026-11-10_10-13-49/
    └── ...
```

## Lots of false alarms?

Potholes and speed bumps trigger the G-sensor too. If most events are nothing, lower the G-sensor sensitivity in the camera's settings, so real events stand out and the protected space doesn't fill up.

For anything that matters, make an [evidence pack](evidence-pack.md) instead: it includes the normal recording around the event as well.

## Options

| Option | What it does |
|---|---|
| `--collect` | Copy each event's files into its own folder, verified. |
| `--out DIR` | Where to collect them. Default `dashcam-output/events`. |
