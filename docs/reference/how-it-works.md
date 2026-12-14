# How it works

## Lossless editing

A dashcam stores compressed video (H.264 or H.265/HEVC). Re-encoding it, which most video editors do on export, decompresses and compresses it again, losing a little detail each time and taking a long time.

dashcam-toolkit uses ffmpeg's **stream copy** instead. It moves the compressed video into a new file without decoding it:

- **Joining** (`trips`, and `moment` across clip boundaries) uses ffmpeg's concat demuxer. The joined file's video packets are the camera's packets, in order.
- **Cutting** (`moment`, `pack`) copies the packets from the keyframe before the start time to the end time.
- **Stripping** (`privacy`) copies the video and leaves the audio and data tracks out.

The tests prove it: they compare the MD5 of every video packet (ffmpeg's `framemd5`) in the output with the camera's files, and they must be identical.

Only `privacy --blur-stamp` re-encodes, because it has to change the picture.

### Keyframes

Compressed video stores a full picture (a keyframe) every so often, and only changes in between. A stream-copy cut can only start on a keyframe. Dashcams write one every second, so a cut starts at most a second before the time you asked for.

### Apple compatibility

HEVC video in MP4 needs the `hvc1` tag for QuickTime, Photos and iPhones to play it. The toolkit sets it on every HEVC file it writes.

## Checks on every output

| Command | Check |
|---|---|
| `trips` | The joined video's length matches the clips' total (within 1%, or 2 s for short drives). Written to a temporary file first, then renamed. |
| `moment`, `pack` | Each piece is cut, then joined, in a temporary folder. |
| `privacy` | Same length as the original (within 1 s), and no audio left unless kept. With `--replace`, the original is only swapped out after the check. |
| `import`, `events --collect`, `pack` originals | Copied with a SHA-256 fingerprint, flushed to disk, read back and compared before being renamed into place. |

## Times

Every clip needs a start time to work out drives and moments. In order of preference:

1. **The file name**, e.g. `NO20261119-165401-…` is 2026-11-19 16:54:01. Exact for normal clips.
2. **For 70mai emergency clips**, the file name is the trigger moment, and recording starts about 5.5 s earlier. This was measured against the on-screen clock.
3. **The video's `creation_time` metadata**, converted to local time.
4. **The file's modified time** minus the clip's length (cameras set it when a clip ends).

`scan` shows which was used. All times are the camera's clock in local time, like the stamp on the picture; nothing is converted to another timezone except GPX files, which use UTC as the format requires.

## Drives

Clips are sorted by start time. A drive is a run of normal-recording clips (any camera) with no pause longer than `--gap` minutes, 5 by default. Within a drive, each camera's clips are joined separately.

## GPS

Some cameras store GPS readings inside each video file in a format only the maker's app reads. For 70mai cameras, the toolkit finds the index of 16 KB `freeGPS` blocks inside the file's `moov` box, reads one block per second of video, and decodes the fix status, latitude, longitude, heading, speed and altitude. The format is documented in [Camera formats](cameras.md#70mai-gps-track-novatek-freegps).

If the values don't make sense (an unknown layout), the toolkit reports no GPS rather than guessing.

## Output folders

Results go into `dashcam-output/` next to the footage. A marker file, `.dashcam-output`, is put in it, and scans skip any folder with that marker or that name, so results are never processed as footage, even if you move them.

## Requirements

- Python 3.8 or newer, standard library only.
- ffmpeg and ffprobe, any recent version. The tests run on the versions from Homebrew and Ubuntu.
- macOS, Linux or Windows. Tested on macOS and Ubuntu.
