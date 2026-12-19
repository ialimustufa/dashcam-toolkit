# Camera formats

How the toolkit recognises clips, works out their times, and reads GPS. Read this when a camera isn't recognised, times look off, or GPS is missing.

## File names

| Brand | Example | Kind | Camera | Status |
|---|---|---|---|---|
| 70mai | `NO20261119-165401-000825F.MP4` | `NO` normal, `EV` emergency, `PA` parking | `F` front, `B` rear | tested on real footage (`PA` not yet confirmed) |
| BlackVue | `20261119_165401_NF.mp4` | `N` normal, `E` event, `M` manual, `P` parking | `F` / `R` / `I` | from the maker's naming, untested |
| Viofo | `2026_1119_165401_0001F.MP4` | from the folder (`RO` = protected) | `F` / `R` / `I` | from the maker's naming, untested |
| Nextbase | `261119_165401_001_FH.MP4` | from the folder (`Protected`) | `F` / `R` | from the maker's naming, untested |
| anything else | any name with `YYYYMMDD HHMMSS` in it, separators optional | from the folder | from the folder | generic |

**Folder names fill in what the file name doesn't say.** The last three folder levels are checked:
- `Event`, `Events`, `EMR`, `Emergency`, `RO`, `Locked`, `Protected`, `Manual`, `SOS` → emergency;
- `Parking`, `Park` → parking;
- `Normal`, `Loop`, `Video`, `Movie` → normal;
- `Front`/`F`, `Back`/`Rear`/`B`/`R`, `Inside`/`Interior`/`Cabin` → camera.

An unknown type code in a recognised name becomes kind `other`, so it's never mistaken for normal recording.

**The 70mai SD card layout** is `Normal/Front`, `Normal/Back`, `Event/Front`, `Event/Back` (or `Events/...`), and sometimes `Parking/...`.

## Times

**For a recognised name, the file name gives the start time** of normal clips, to the second. The fallbacks, in order:
- the video's `creation_time` metadata, converted to local time;
- the file's modified time minus the clip's length. Cameras set this when a clip ends. On FAT/exFAT cards it's in 2-second steps.

**`scan` prints which source was used.**

**Emergency clips on 70mai are named after the trigger moment.** The recording starts 5–6 s before that. This was measured against the on-screen clock on three real clips. The toolkit uses 5.5 s, which puts the start within half a second.
- The event list shows the trigger moment, which is the file name time.
- Cuts use the true start.
- Other brands' emergency clips are assumed to start at their file name time until tested.

**70mai normal clips start 0.2–1.2 s after their file name time.** Measured on four real clips (a sequence of normal, emergency, normal, plus one mid-drive): the on-screen clock on the first frame read 0.2 s past the name in one and 1.2 s past it in the other two normal clips. Nothing in the file is more precise: there's no creation time inside the video, and the card's file times go in 2-second steps. So:
- Times the toolkit gives (sheets, near misses, moments) can be up to about 1 s behind the stamp burned into the picture. The speeds still match the picture, because the GPS is stored per frame.
- Where emergency footage fills a gap in a joined drive, up to about 1.5 s can repeat, or about 0.5 s be skipped, at the switch.

**The on-screen stamp is the ground truth.** To check a camera:
1. Grab a frame at a known offset: `ffmpeg -ss 30 -i CLIP -frames:v 1 f.jpg`.
2. Compare the stamp with the clip's start from `scan --clips` plus 30 s.

## 70mai video

| | Front | Rear |
|---|---|---|
| Video | HEVC 2592x1944, 30 fps, about 23 Mbps | HEVC 1920x1080, 25 fps, about 8 Mbps |
| Audio | AAC 16 kHz mono, 64 kbps | the same |

- Keyframes come every second.
- Normal clips are 180 s and follow each other with no gap; emergency clips are 30 s.
- **An emergency clip interrupts the normal recording.** When the G-sensor or the button triggers, the current normal clip stops about 1 s after the trigger, the emergency clip (from 5.5 s before the trigger to about 24.5 s after) is saved in `Event/`, and the next normal clip starts where the emergency clip ends. The clip numbers skip one: `NO…832F` (cut short), `EV…833F`, `NO…834F`. So the normal folder alone has a gap of about 24 s at every emergency clip. The toolkit fills those gaps from the emergency clips (see "Drives" in `commands.md`).
- The card also holds `GPSData000001.txt`, a running GPS log (`$V02` header, then Unix time, fix, latitude, longitude and further fields per second, with the clip's name). Wrapped and trip memories align the log to the camera clock using clip names and check it against moving GPS fixes in the videos before using it for distance.
- There's no `creation_time` metadata.

**HEVC output is tagged `hvc1`** so QuickTime, Photos and iOS will play it.

## 70mai GPS track (Novatek "freeGPS")

**Only the front camera's files carry GPS.** The rear's `gps ` box is empty.

**The index:**
- A `gps ` box inside `moov`: an 8-byte header (version and a date-like word), then one big-endian `(offset, size)` pair per video frame.
- Each pair points to a 16 KB block in the file that starts with `size` + `freeGPS `.

**Fields inside a block (little-endian):**

| Offset | Type | Meaning |
|---|---|---|
| `0x1e` | char | status: `A` = valid fix, `V` = no fix |
| `0x1f` | int32 | latitude as NMEA `ddmm.mmmmm × 100000`; negative is south |
| `0x23` | int32 | longitude, the same encoding; negative is west |
| `0x27` | int32 | heading, in degrees |
| `0x2b` | int32 | speed, in km/h |
| `0x2f` | int32 | altitude, in metres |

**How the values are read and checked:**
- The blocks have no timestamp. A block's time is the clip's start + frame index / fps.
- Values change once a second, so the toolkit reads one block per second of video.
- Points without a fix are skipped.
- If any point has impossible values (latitude or longitude out of range, or a speed of 400 km/h or more), the file's GPS is treated as an unknown layout and ignored, rather than guessed at.
- The decoder was verified against the picture's stamp: the time, speed and coordinates all match.

**ffmpeg can't copy this track**, so any re-muxed file (joined, cut or private) loses it. That's why `trips` and `pack` write `.gpx` files. The track takes about 88 MB per 3-minute front clip, which is why muted or private copies are noticeably smaller.

**Other cameras:** Viofo and other Novatek-based cameras use similar `freeGPS` blocks, but the layout varies by firmware. Until tested, the toolkit only trusts tracks that pass the checks above, and reports "no GPS" otherwise. GoPro GPMF, BlackVue's separate `.gps` NMEA files and Nextbase's embedded GPS aren't read yet (see TODO.md).

## Adding a camera

1. Get one normal clip and one emergency clip from the camera, front and rear if it has both, along with the SD card's folder layout.
2. **Naming:**
   - Add a regex to `PROFILES` in `scripts/dashcam.py`, using the named groups `date`/`time` (or the Viofo/Nextbase-style `y`/`md`/`yymmdd`), `kind`, `seq` and `cam`.
   - Add the brand's type codes to `KIND_CODES`.
3. **Timing:** check the start time and any emergency pre-roll against the stamp, as described under Times.
4. **GPS:** look for a `gps ` box (`atoms` listing) or `freeGPS` blocks (`grep -c freeGPS`). Decode one block and compare it with the stamp.
5. **Tests:** add a parsing test to `tests/test_dashcam.py`.
