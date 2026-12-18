# Share footage privately

Before a clip goes on social media, a forum or a group chat, think about what's in it besides the picture:

- **Audio**: everything said in the car, phone calls, music.
- **A hidden GPS track**: where you were, second by second, including where the drive started (often home).
- **Metadata**: the camera model and other details.
- **The stamp on the picture**: date, time, speed and often coordinates.

`privacy` makes shareable copies without these.

!!! tip "Ask your agent"
    *"Remove the audio from this clip before I post it"* or *"Blur the speed and location on the video"*.

```bash
python3 scripts/dashcam.py privacy ~/Dashcam/dashcam-output/moments/2026-11-19_16-57-05_front.mp4
```

```text
1 clip(s): audio removed, GPS track and location data removed, picture untouched
  DONE  2026-11-19_16-57-05_front.mp4

Finished: 1 done, 0 skipped, 0 failed.
Private copies are in /Users/you/Dashcam/dashcam-output/private
```

It works on single files or whole folders, keeping the sub-folders.

## Running it again

The hidden `.dashcam-privacy/` folder stores the source and output checksums and the settings used for each copy. If the files and settings still match, the toolkit checks the video and audio tracks and skips the copy. Changing `--keep-audio`, `--blur-stamp` or the blur height rebuilds it from the original.

If you have an export from an older version, a changed file or a missing checksum record, choose a fresh `--out` folder. **Do not share a file marked as failed.** The previous copy may still have sound or a visible stamp.

## What's removed

| | Default | With `--keep-audio` | With `--blur-stamp` |
|---|:---:|:---:|:---:|
| Audio | removed | kept | removed |
| Hidden GPS track | removed | removed | removed |
| Metadata (except the recording date) | removed | removed | removed |
| Stamp on the picture | kept | kept | **blurred** |
| Picture quality | identical | identical | re-encoded |

Without `--blur-stamp`, the picture is copied untouched, so it takes seconds and the quality is exactly the same. Each copy is checked: the same length as the original, and no audio left.

## Blurring the stamp

The date, speed and coordinates are drawn into the picture itself, so the only way to hide them is to redraw that part of every frame:

```bash
python3 scripts/dashcam.py privacy clip.mp4 --blur-stamp
```

The toolkit prints the filename before encoding starts. For longer clips it also shows the percentage encoded as FFmpeg reports progress. `DONE` means the output passed the checks.

After a forced stop (`kill -9`) or power loss, FFmpeg can keep running in the background, and a hidden `.privacy-…` folder stays in the output folder. The next privacy run removes it.

This blurs a strip across the bottom of the picture, 10% of its height by default, which fits 70mai cameras. Check a frame of the result, and adjust for your camera:

```bash
python3 scripts/dashcam.py privacy clip.mp4 --blur-stamp --stamp-height 0.14
```

!!! warning "Blurring re-encodes the video"
    Redrawing the picture means compressing it again. The toolkit uses the original's bitrate and, on a Mac, the hardware encoder, so the difference is hard to see, but it isn't bit-for-bit identical any more. Never blur footage you're giving to an insurer or the police.

## Overwriting the originals

To strip the audio from your whole library in place, for example to save space:

```bash
python3 scripts/dashcam.py privacy ~/Dashcam/2026-11-19 --replace
```

Each new file is written next to the original, checked, and only then swapped in. If anything fails, the original stays as it was. But once replaced, the audio and the GPS track are gone for good. Make sure you won't need them, for example for an insurance claim, before you do this.

??? info "Smaller files"
    Dropping the audio saves about 0.5 MB per minute on a typical dashcam. Dropping the hidden GPS track saves much more on cameras like 70mai, which use about 88 MB per 3-minute front clip for it. In one test, a 24 GB folder became 19 GB.

## Not just for dashcams

`privacy` works on any video: phone clips, GoPro footage, screen recordings. It's the quickest way to remove the sound from a video without losing quality.

## Options

| Option | What it does |
|---|---|
| `--keep-audio` | Keep the sound. |
| `--blur-stamp` | Blur the strip at the bottom of the picture (re-encodes). |
| `--stamp-height F` | Height of the blurred strip, as a fraction of the picture. Default 0.10. |
| `--replace` | Overwrite the originals, after checking each new file. |
| `--out DIR` | Where to save. Default `dashcam-output/private`. |
