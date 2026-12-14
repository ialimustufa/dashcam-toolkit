# Find a moment by looking

Sometimes you remember *what* happened but not *when*: "the white bus that cut me off", "the toll booth", "where the road was flooded". Nothing in the files records that, so `sheet` makes contact sheets: grids of frames, each labelled with the dashcam time and your speed. Your AI agent looks through them, finds the frame, zooms in to the second and cuts the clip.

!!! tip "Ask your agent"
    *"Find when the white bus cut me off on Tuesday and cut that bit out"* or *"When did I go through the toll booth?"*

## How the agent does it

1. **A first pass over the whole drive.** `sheet` picks the spacing so each drive fits on about 8 sheets of 16 frames: a frame every 10 seconds for a 20-minute drive, every 30 seconds for an hour.
2. **It reads the sheets** like you would, and notes the times of the frames that might match.
3. **It zooms in** on a candidate: one frame a second across a minute or so, until it has the moment.
4. **It tells you what it found** and cuts it with [`moment`](moment.md), or builds an [evidence pack](evidence-pack.md).

You can do the same yourself and open the sheets in any image viewer.

```bash
python3 scripts/dashcam.py sheet ~/Dashcam/2026-11-19
```

```text
front camera, 2026-11-19 16:54:01 to 17:03:01: 54 frames, one every 10 s ...
  /Users/you/Dashcam/2026-11-19/dashcam-output/sheets/2026-11-19_16-54-01_to_16-56-31_front_every10s.jpg
  /Users/you/Dashcam/2026-11-19/dashcam-output/sheets/2026-11-19_16-56-41_to_16-59-11_front_every10s.jpg
  /Users/you/Dashcam/2026-11-19/dashcam-output/sheets/2026-11-19_16-59-21_to_17-01-51_front_every10s.jpg
  /Users/you/Dashcam/2026-11-19/dashcam-output/sheets/2026-11-19_17-02-01_to_17-02-51_front_every10s.jpg

4 sheet(s). Each picture is labelled with the dashcam time and GPS speed.
```

Then, around something interesting:

```bash
python3 scripts/dashcam.py sheet ~/Dashcam/2026-11-19 --from "2026-11-19 16:59:14" --to "2026-11-19 16:59:33" --every 1
```

Each frame is labelled like `16:59:25  23 KM/H`, the same time as the camera's own stamp. Frames from emergency clips are marked `EMERGENCY`. Gaps in the recording are skipped, and a sheet never mixes two drives.

!!! note "Quick"
    It jumps straight to each frame rather than decoding the whole video: about 4 seconds for 60 frames of 5-megapixel HEVC on a recent Mac.

## Options

| Option | What it does |
|---|---|
| `--from TIME`, `--to TIME` | Only this stretch, e.g. `"2026-11-19 16:58"`. |
| `--every SEC` | Seconds between frames. Default: chosen to fit each drive on about 8 sheets. |
| `--camera front\|rear\|...` | Which camera. Default: front, or the only camera. |
| `--cols N`, `--rows N` | Frames across and down. Default 4 × 4. |
| `--tile-width PX` | Width of each frame. Default 384. |
| `--json` | Print every sheet with each frame's time, speed, clip and position in the clip. |
| `--out DIR` | Where to save. Default `dashcam-output/sheets`. |

## Tips

- Fast events need small steps. A car cutting in can come and go within 5 seconds, so zoom in with `--every 1` or `2` around anything promising.
- The rear camera often shows what happened behind you: add `--camera rear`.
- If you already have a rough time ("around 5 pm"), give `--from` and `--to` to skip the rest of the day.
