# Near misses

Your camera's G-sensor saves a clip when it feels a bump. It often misses the moments you'd actually want: the hard stop when the car in front braked, the swerve around a cyclist. `nearmiss` finds them in the GPS track instead, and tells you which ones the camera didn't save.

!!! tip "Ask your agent"
    *"Did I have any close calls this week?"* or *"Find every time I braked hard and put them in one video"*.

```bash
python3 scripts/dashcam.py nearmiss ~/Dashcam
```

```text
Checked 19 s of GPS track (0.1 km) for hard braking (>= 0.30 g), sharp acceleration (>= 0.30 g) and sharp turns or swerves (>= 0.40 g).

1 moment(s), strongest first:
    1  2026-11-19 16:54:07  Hard braking 0.45 g: 36 to 0 km/h in 3 s
       NOT saved by the camera; at 51.50170,-0.12331  https://maps.google.com/?q=51.501700,-0.123310
Strongest of each: braking 0.45 g (16:54:07), acceleration 0.00 g, turning 0.00 g
```

## What it looks for

| Kind | What it means | Default |
|---|---|---|
| Hard braking | Speed falling fast | 0.3 g, about 11 km/h lost every second |
| Sharp acceleration | Speed rising fast | 0.3 g |
| Sharp turn | Turning hard at more than 15 km/h | 0.4 g sideways |
| Swerve | A sharp turn one way and back within about 4 seconds | 0.4 g sideways |

In calm everyday driving, braking stays under about 0.2 g. 0.3 g is a firm stop; an emergency stop on a dry road is 0.7 g or more.

Every moment shows whether an emergency clip already covers it. **"NOT saved by the camera"** is the useful part: that footage will be looped over when the card fills up, so cut it out now.

## Cut them out

```bash
python3 scripts/dashcam.py nearmiss ~/Dashcam --clips     # one clip per moment and camera
python3 scripts/dashcam.py nearmiss ~/Dashcam --reel      # ...and one video of all of them
```

Clips go into `dashcam-output/near-misses/`, named like `2026-11-19_16-59-25_hard-braking_front.mp4`, 10 seconds either side (`--before`, `--after`). Like every cut, they're lossless. Each has a subtitle track with the speed and position, and the description of the moment while it happens.

## Not finding anything?

The tool always prints the strongest braking, acceleration and turning it saw, so you can tell how far below the threshold your driving was. To see milder moments:

```bash
python3 scripts/dashcam.py nearmiss ~/Dashcam --brake-g 0.2 --turn-g 0.25
```

## How accurate is it?

The camera records GPS speed and heading once a second. `nearmiss` works out the force from the change over 2 seconds and ignores one-off GPS glitches and gaps in the track. That makes it reliable for braking, accelerating and swerving, but:

- a short jolt (a pothole, a speed bump) reads lower than the camera's G-sensor would show;
- a knock at low speed may not show at all: it finds driving events, not impacts;
- it needs GPS in the files. Today that's 70mai cameras; see [Camera formats](../reference/cameras.md).

For a moment you remember but `nearmiss` doesn't show, [look for it on contact sheets](find-by-looking.md).

## Options

| Option | What it does |
|---|---|
| `--brake-g G`, `--accel-g G`, `--turn-g G` | Thresholds in g. Defaults 0.3, 0.3 and 0.4. |
| `--clips` | Cut each moment out, from every camera. |
| `--reel` | Cut each moment out and join them into one video per camera. |
| `--before SEC`, `--after SEC` | How much to keep around each moment. Default 10 each. |
| `--camera front\|rear\|...` | Only this camera. |
| `--mute` | Leave out the audio. |
| `--json` | Print the moments as JSON. |
| `--out DIR` | Where to save. Default `dashcam-output/near-misses`. |
