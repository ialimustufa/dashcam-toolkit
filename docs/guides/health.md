# Check a card's health

Dashcam cards wear out, and a failing card usually doesn't say so: it just stops recording for a few seconds now and then. `health` checks a card (or a copy of one) and tells you if something is wrong before you need the footage.

!!! tip "Ask your agent"
    *"Is my dashcam card OK?"*

```bash
python3 scripts/dashcam.py health /Volumes/SDCARD
```

```text
  [PROBLEM] 1 clip(s) can't be read, 1 of them in the middle of a drive
              NO20261119-165405-000826B.MP4: recorded in the middle of a drive
  [PROBLEM] 1 gap(s) in the recording during a drive, 1 while moving
              2026-11-19 16:54:05: front camera, 4 s missing, at 36 km/h (between NO20261119-165401-000825F.MP4 and NO20261119-165409-000827F.MP4)
  [PROBLEM] The camera's clock may be wrong
              1 clip(s) dated 2015-01-01, e.g. EV20150101-000012-000279F.MP4: the clock was reset or never set
  [ok]      2 emergency clip(s)

Verdict: 3 problem(s).
```

(Shortened, from the test suite's generated footage with one clip deleted, one damaged and one misdated.)

## What it checks

| Check | What it means |
|---|---|
| Clips that can't be read | Usually the last clip before the power was cut, which is normal. In the middle of a drive, it's a card problem. |
| Gaps while driving | Footage missing between clips, with your speed at the time. |
| Clips cut short | The camera stopped a clip early mid-drive, often because the card is slow. |
| The clock | Dates before 2016 or in the future, or the time jumping back: the clock was reset. |
| Emergency clips | Whether the G-sensor is so sensitive that they're filling the card. |

It also says how much space an hour of driving takes, how many hours the card holds before it loops (for a copy, give `--card-size 128`), and how old the oldest footage is. `--deep` also decodes every keyframe to find damaged video.

## If it finds problems

Back up the card with [import](import.md), format it in the camera, and if it happens again, use a high-endurance card (U3/V30). Set the camera's clock in its app or menu: wrong times make footage hard to find and weaker as evidence.

`health` only reads; it never changes the card.
