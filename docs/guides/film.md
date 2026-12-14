# Make a road-trip film

`film` turns a drive, or a whole road trip, into one short film you'd actually watch: a title card, the drive as a timelapse, the best moments at normal speed, and the route drawn at the end, coloured by speed.

!!! tip "Ask your agent"
    *"Make a 2-minute film of our Goa trip, with the ghat road in real time"*. The agent looks through contact sheets to find the moments worth keeping, then makes the film.

```bash
python3 scripts/dashcam.py film ~/Dashcam --title "Goa 2026" --keep "2026-11-19 16:59:10+20" --music song.mp3
```

![Four stills from a film: the title card, the Coastal Road tunnel, the Bandra-Worli Sea Link at night, and the route](../assets/film.jpg)

*A 45-second film of a real night drive along Mumbai's Coastal Road and over the Bandra-Worli Sea Link, with the tunnel and the Sea Link's cables kept in real time:*

```bash
python3 scripts/dashcam.py film /Volumes/70MAI --from "2026-11-23 00:58" --to "2026-11-23 01:08" --length 45 \
    --title "Coastal Road to Sea Link" --keep "2026-11-23 00:59:20+8" --keep "2026-11-23 01:06:04+10"
```

## What goes in

- **Length:** `--length` seconds (default 120). The speed-up is chosen to fit and printed, e.g. "timelapse at 14x".
- **Moments in real time:** `--keep "TIME+SECONDS"` (15 s if you leave out `+SECONDS`). Repeat it for more. Find them with [contact sheets](find-by-looking.md).
- **Which drives:** `--drive` (numbers from `trips --list`) or `--from`/`--to`. A drive that starts 30 minutes or more after the last gets a card with its date.
- **Stops** of a minute or more are left out (`--keep-stops` keeps them).
- **Music:** `--music FILE`, looped and faded out. You need the rights to it if you post the film.
- **Camera:** front by default; `--camera rear` for the rear one.

## Privacy

The film is cropped to 16:9 and leaves out the bottom of the picture, where the camera prints the time, speed and GPS position. `--frame full` keeps the whole picture. The route at the end has no map and no coordinates.

## Quality and speed

The film is re-encoded as H.264 at 1080p, 30 fps, about 7 Mb/s, so it plays and uploads anywhere. It's for watching, not evidence: use [moment](moment.md) or an [evidence pack](evidence-pack.md) for that.

Rendering takes about a minute per 10 minutes of 5 MP footage on a recent Mac. Above about 30x only keyframes are decoded, so long road trips render quickly.
