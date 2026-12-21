# FAQ

## Does it reduce the quality?

Joins, lossless cuts and audio removal preserve the original compressed video. Films and `privacy --blur-stamp` render new video frames. See [how it works](reference/how-it-works.md).

## Does it upload my footage anywhere?

The toolkit processes recordings and CLIP searches locally. Installation downloads the toolkit from GitHub. Opting into CLIP downloads the model and its dependencies. A [replay page](guides/replay.md) can request map tiles from Esri for the displayed area. Use `--no-map` to disable them. If you use an AI agent to review footage, check what that agent sends to its provider.

## Do I need CLIP for Trip Memory?

No. Press Enter at the installer prompt to keep standard photo selection, both films and the index. The [optional add-on](getting-started/install.md#optional-clip-add-on) adds scenic ranking and search by description or example image. It uses about 1.1 GB on Apple Silicon. Allow 3 GB free for setup.

## Which dashcams does it work with?

Any camera that records ordinary video files. 70mai is tested in detail, including its GPS track; Viofo, BlackVue and Nextbase file naming is supported; other cameras work generically. See [Camera formats](reference/cameras.md).

## Why don't my joined videos show the map in the 70mai app?

The maker's app reads a hidden GPS track that ffmpeg can't copy into new files. Instead, `trips` puts the speed, heading and position in the video as subtitles, saves the route as a `.gpx` file for Google Earth and other map apps, and `replay` shows the video on a map. The speed and location stamp on the picture is always kept.

## How does it find near misses without a G-sensor?

From the GPS speed and heading, which the camera records once a second. A fast drop in speed is hard braking; a fast change of direction at speed is a sharp turn or swerve. It's averaged over 2 seconds, so it catches driving events well but reads short jolts lower than a G-sensor would. See [Near misses](guides/near-misses.md).

## The replay page shows the map but no video

The browser can't play the video's format. Most dashcams record HEVC (H.265), which Safari plays, and Chrome and Edge play where the computer supports it. Firefox usually can't.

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
