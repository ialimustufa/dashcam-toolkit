# Make light trails

`trails` turns night traffic into a long-exposure photo, like a camera on a tripod with the shutter open: headlights, taillights and streetlights become streaks of light. You get the photo and a short video of the trails building up, in vertical (for Reels, Shorts or TikTok) and horizontal.

- **At a stop**, the car stands still while the traffic streaks past, so the buildings and parked cars stay sharp.
- **On the move**, the streetlights stream past on both sides: a warp-speed look.

!!! tip "Ask your agent"
    *"Make light trails from last night's drive"*. The agent runs `trails`, shows you the photos, and can make more at moments you pick.

![Four light-trail photos from a night drive in Mumbai: the Coastal Road tunnel with its signs streaking overhead, the Sea Link toll plaza, and two stretches of the Coastal Road](../assets/light-trails.jpg)

*A real night drive along Mumbai's Coastal Road. `trails` picked the tunnel (top left) and the two stretches of road by itself. The Sea Link toll plaza (top right) was found in [road memory](road-memory.md) and made with `--at`:*

```bash
python3 scripts/dashcam.py trails /Volumes/70MAI --from "2026-11-23 00:58" --to "2026-11-23 01:08" --hide-ends 0 \
    --count 6 --title "Mumbai Coastal Road"
python3 scripts/dashcam.py trails /Volumes/70MAI --at "2026-11-23 01:07:22" --title "Mumbai Coastal Road"
```

## How it picks the moments

Without `--at`, it uses the GPS track to try every stop (8 seconds of it) and one moment a minute of driving at 30 km/h or more (5 seconds). It scores how much of the picture the lights pass over, skips anything that isn't dark, and keeps the best three (`--count`). Stops and moving shots are ranked separately, so you get both kinds when the drive has them.

To choose yourself, give the moment: `--at "2026-11-23 01:00:02"` (repeat it for more). [Contact sheets](find-by-looking.md) help find a good one. `--seconds` sets how long the trails build up.

## What you get

For each moment, in `dashcam-output/light-trails/`:

| File | |
|---|---|
| `<date>_<time>_light-trails.jpg` | The finished photo, 1920 pixels wide. |
| `..._vertical.mp4` | 1080x1920: the picture across the middle on a blurred copy of itself, with the caption under it. |
| `..._horizontal.mp4` | 1920x1080, with the caption at the bottom left. |

Each video is 1.5 seconds of plain footage, then the trails building up, then the finished picture held for 3 seconds while the caption fades in: `--title` if you give one, and the date and time. About 10 to 13 seconds, with no audio.

![Three frames of the vertical video in the tunnel: plain footage, the first trails, and the finished picture with the caption "Mumbai Coastal Road, 23 Nov 2026 · 01:00"](../assets/light-trails-video.jpg)

*The vertical video from the tunnel: plain footage, the trails starting, and the finished picture with its caption.*

## How it looks good

- **Only lights build up.** Pixels near white are kept at their brightest and laid over the live picture, so a white car passing under a streetlight doesn't leave a smear.
- **The camera's stamp is cropped off** (the bottom tenth of the picture), the wide lens's bulge is eased, and noise is reduced before the trails are made.
- **A light grade:** a little more contrast and colour, and a soft vignette.

## Privacy

- When picking, it leaves out the first and last 3 minutes of each drive (`--hide-ends`), where you live or park.
- Nearby cars' number plates can be readable, at stops especially. Check before you post.
- The picture can show where you are, even without the stamp.

## Speed

Trying 30 moments of a 30-minute drive takes about 30 seconds, and each shot about 10 seconds, with 5 MP footage on a recent Mac.
