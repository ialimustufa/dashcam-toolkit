# FAQ

## Does it reduce the quality?

No. Joining, cutting and stripping copy the camera's video exactly; nothing is re-encoded. The one exception is `privacy --blur-stamp`, which has to redraw the picture. See [How it works](reference/how-it-works.md).

## Does it upload my footage anywhere?

No. Everything runs on your computer. There's no account and no network access, except the installer downloading the tool from GitHub.

## Which dashcams does it work with?

Any camera that records ordinary video files. 70mai is tested in detail, including its GPS track; Viofo, BlackVue and Nextbase file naming is supported; other cameras work generically. See [Camera formats](reference/cameras.md).

## Why don't my joined videos show the map in the 70mai app?

The maker's app reads a hidden GPS track that ffmpeg can't copy into new files. `trips` saves the route as a `.gpx` file instead, which works in Google Earth and most map apps. The speed and location stamp on the picture is always kept.

## Why are the joined or private files smaller than the originals?

On cameras like 70mai, the hidden GPS track takes about 88 MB per 3-minute front clip, and it isn't copied. `privacy` also drops the audio.

## The times are off by a few hours

All times are the camera's clock, as stamped on the picture. If the camera's clock or timezone was set wrong, the times are wrong the same way. Many cameras set their clock from the phone app or GPS; check the camera's settings.

## Why does a cut start a second early?

Lossless cuts have to start on a keyframe, and dashcams write one every second. The cut starts at the keyframe just before your time, never after it.

## Is an evidence pack accepted by insurers and courts?

It's a well-organised, verifiable copy of what your camera recorded: exact clips, untouched originals, and checksums anyone can verify. Insurers usually just want the footage, and the pack makes that easy. For court, follow your lawyer's or the police's instructions; they may want the SD card itself.

## Does it work on Windows?

Yes: install Python and ffmpeg (for example with `winget`), and run `py scripts\dashcam.py`. The one-line installer needs bash (WSL or Git Bash); otherwise use `npx skills add ialimustufa/dashcam-toolkit -g`.

## Can it do X?

Have a look at the [roadmap](roadmap.md). If what you need isn't there, [open an issue](https://github.com/ialimustufa/dashcam-toolkit/issues). If you use it through an AI agent, the agent can often do it with ffmpeg directly: the skill gives it the clip times and the rules.
