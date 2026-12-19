# ![dashcam-toolkit: your dashcam's SD card, made useful. A night drive over a sea bridge with a speedometer, G-force meter, speed chart and route map on screen.](docs/assets/header.jpg)

**Turn a dashcam's SD card into something useful:** whole drives instead of 3-minute pieces, the moment something happened (even if you can only describe it), the near misses your camera didn't save, a replay of each drive on a map, a two-minute film of a road trip, a vertical video for Reels and Shorts, light trails from night drives, a searchable archive, Dashcam Wrapped, living postcards and a sunset atlas, evidence packs for insurance, a health check for the card, and clips that are safe to share.

dashcam-toolkit is an [Agent Skill](https://agentskills.io) for Claude Code, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI and 12 more AI agents. It's also a standalone command-line tool you can run yourself.

[![Release](https://img.shields.io/github/v/release/ialimustufa/dashcam-toolkit)](https://github.com/ialimustufa/dashcam-toolkit/releases)
[![Tests](https://github.com/ialimustufa/dashcam-toolkit/actions/workflows/test.yml/badge.svg)](https://github.com/ialimustufa/dashcam-toolkit/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/github/license/ialimustufa/dashcam-toolkit)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-ialimustufa.github.io-f5b301)](https://ialimustufa.github.io/dashcam-toolkit/)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-SKILL.md-blue)](https://agentskills.io)

[![Dashcam Toolkit demo showing GPS replay, Mumbai light trails, the Lonavala forest road, a moving postcard and Dashcam Wrapped](docs/assets/demo.gif)](https://ialimustufa.github.io/dashcam-toolkit/#demo)

[Watch the full 60-second demo from Mumbai to Lonavala](https://ialimustufa.github.io/dashcam-toolkit/#demo)

- **Lossless.** Joining and cutting copy the camera's video bit-for-bit, with no re-encoding. A 9-minute drive is joined in about 2 seconds. Creative videos and stamp blurring use re-encoding.
- **Reads the hidden GPS track.** You get speed, heading and route without the maker's app: as live subtitles in every joined video, as a map replay, and as GPX for Google Earth, Strava or any map tool.
- **Finds what you didn't save.** It spots hard braking and swerves in the GPS track, and your agent can look through contact sheets of the footage to find "the bit where the bus cut me off".
- **Catches a failing card early.** It finds gaps in the recording, damaged clips and a wrong clock before you need the footage.
- **Your originals are never changed** unless you explicitly ask. Every copy is checksum-verified.
- **Local by default.** Python 3.8+, FFmpeg and ffprobe cover the core features. OCR and semantic search are optional.

**Documentation: [ialimustufa.github.io/dashcam-toolkit](https://ialimustufa.github.io/dashcam-toolkit/)**

## New in 3.0

Start a film or recap in the background, check progress and resume an interrupted export. Version 3 also separates the media engine from the command line and gives each camera profile its own naming, timing and GPS rules.

```bash
python3 scripts/dashcam.py jobs submit wrapped --year 2026 --stories --reel
python3 scripts/dashcam.py jobs list
python3 scripts/dashcam.py jobs status 1
```

Use the number returned by `submit`. [Background jobs](docs/guides/jobs.md) explains cancellation, progress, retries and which steps can be reused.

## Quick start

**1. Install ffmpeg:**

```bash
brew install ffmpeg            # macOS
sudo apt install ffmpeg        # Ubuntu / Debian
```

On Windows: `winget install Gyan.FFmpeg`. Python 3 is already on macOS and Linux; on Windows, get it from [python.org](https://www.python.org/downloads/).

**2. Install the skill** for every AI agent on your machine:

```bash
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash
```

**3. Ask your agent.** Start a new session and say what you want:

> I just copied my dashcam card to ~/Desktop/dash-cam. Join each drive into one video.

## What you can ask for

| Ask your agent... | What you get |
|---|---|
| *"Back up my dashcam SD card to ~/Dashcam"* | Copies new clips by day, verifies each copy and keeps emergency clips separate. Estimates when to back up again from your card size and driving history. |
| *"Join each drive into one video"* | One video per drive per camera, e.g. `2026-11-19_16-54_to_17-03_front.mp4`, with your speed, heading and position as a subtitle track, plus the route as a `.gpx` file. |
| *"Find when the white bus cut me off"* / *"When did I pass the toll booth?"* | The agent makes contact sheets (grids of frames labelled with time and speed), looks through them, zooms in to the second, and cuts the clip. |
| *"Did I have any close calls this week?"* | Hard braking, sharp acceleration, sharp turns and swerves found from the GPS track, strongest first, each marked as saved by the camera or not. It can cut each one and join them into a reel. |
| *"Show me yesterday's drive on a map"* | A page per drive: the video (both cameras), a dot moving along the route on a map, a speedometer, a G-force meter and a chart, all in sync. Click anywhere on the map or chart to jump there. `--share` makes one you can put online. |
| *"Make a 2-minute film of our Goa trip, with the ghat road in real time"* | A title card, the drives as a timelapse, the moments you (or the agent) picked at normal speed, and the route drawn at the end. Long stops are left out, the stamp with your position is cropped off, and you can add music. |
| *"Make a vertical video of last night's drive for Instagram"* | A 1080x1920 video for Reels, Shorts or TikTok laid out like the replay page: the G-force meter, speedometer and rear camera on the video, a speed chart and a map that follows the car. A timelapse with the moments you pick in real time. |
| *"Make light trails from last night's drive"* | Night traffic as a long-exposure photo, plus a vertical and a horizontal video of the trails building up. It tries every stop and stretch of road, keeps the best three, and crops off the camera's stamp. |
| *"Make a trip memory"* | A [scenic album](docs/guides/road-memory.md#trip-memories) with two films, widescreen and vertical with a dashboard, plus a searchable recording index. |
| *"Index this drive"* | [Road Memory 2.0](docs/guides/road-memory.md) indexes your clips, GPS, photos and notes. Search by time, place, colour or text and save favourites even after the card is gone. |
| *"Make my Dashcam Wrapped for this year"* | A recap with a recording calendar, driving personality, poster, story cards and an optional highlight film. Verified 70mai GPS logs recover distance even when earlier footage has been overwritten. |
| *"Send me a postcard from the coast"* | A printable photo or silent looping video. Pick a time, pair the front and rear views, or revisit the same spot on two dates. |
| *"Show me the best sunsets on this trip"* | A ranked photo album, solar calendar or time-lapse using the camera clock, GPS, heading and sky colour. |
| *"Is my dashcam card OK?"* | Clips that can't be read, gaps in the recording while driving, clips cut short, a wrong clock, and how many hours of driving the card holds before it loops. |
| *"Get me the clip from 4:57 pm yesterday, 30 seconds either side"* | A cut from every camera, plus a still frame. Clip boundaries are handled for you. It also prints your speed and location at that moment. |
| *"What did the G-sensor save?"* | A list of emergency clips with time, speed and place. It can collect them into one folder per event. |
| *"Someone hit me at 10:13. Make an evidence pack for my insurer."* | A folder (and zip) with the clips, a snapshot, untouched copies of the original files, the GPS route, a `report.md` with time, place, map link and speed, and SHA-256 checksums anyone can verify. |
| *"How far did I drive this week? Top speed?"* | A drive log with distance, max and average speed, and start/end locations, as a table and a CSV. |
| *"Remove the audio before I post this"* / *"Blur the speed and location stamp"* | Copies with the in-car audio, hidden GPS track and metadata removed, optionally with the on-screen stamp blurred. |

[![A drive replay page: the front camera with a G-force meter, a speedometer and the rear camera on it, the route on a map, the drive's records and a speed chart, in sync](docs/assets/replay.jpg)](https://ialimustufa.github.io/dashcam-toolkit/demo/coastal-road/)

*A replay page (`replay`) of a real night drive over Mumbai's Coastal Road and the Bandra-Worli Sea Link. [Open the live page](https://ialimustufa.github.io/dashcam-toolkit/demo/coastal-road/).*

## Using it with an agent

The skill is picked up automatically when you talk about dashcam footage, SD cards, incidents or car videos. You can also call it by name: `/dashcam-toolkit` in Claude Code, or `$dashcam-toolkit` in Codex.

Every time, the agent:
1. checks ffmpeg is installed;
2. scans the footage to see what's there (cameras, drives, GPS, emergency clips);
3. does the task;
4. tells you where the results are.

Most exports go into `dashcam-output/` next to your footage. Road Memory and creative exports use `~/dashcam-memory/` by default. It asks before anything that would overwrite or delete the camera's files.

## Using the tool directly

You don't need an AI agent: `scripts/dashcam.py` is a normal command-line tool.

```bash
python3 scripts/dashcam.py doctor                                    # check ffmpeg and Python
python3 scripts/dashcam.py scan ~/Desktop/dash-cam                   # what's on the card
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam          # verified backup, one folder per day
python3 scripts/dashcam.py trips ~/Dashcam                           # one video per drive, plus .gpx
python3 scripts/dashcam.py moment ~/Dashcam --at "2026-11-19 16:57:05" --before 20 --after 20
python3 scripts/dashcam.py events ~/Dashcam --collect                # emergency clips, one folder per event
python3 scripts/dashcam.py pack ~/Dashcam --at "2026-11-10 10:13:49" --note "Hit from behind at the signal" --zip
python3 scripts/dashcam.py log ~/Dashcam                             # distance and speed per drive, as CSV
python3 scripts/dashcam.py nearmiss ~/Dashcam --reel                 # hard braking and swerves, cut into a reel
python3 scripts/dashcam.py sheet ~/Dashcam --from "2026-11-19 16:58" --to "2026-11-19 17:00" --every 2
python3 scripts/dashcam.py replay ~/Dashcam                          # a map + video + speed page per drive
python3 scripts/dashcam.py film ~/Dashcam --title "Goa 2026" --keep "2026-11-19 16:59:10+20" --music song.mp3
python3 scripts/dashcam.py social ~/Dashcam --drive 3 --hide-ends 5 --title "Sea Link at night"  # vertical video
python3 scripts/dashcam.py trails ~/Dashcam --drive 3                # light trails: photo + vertical and horizontal video
python3 scripts/dashcam.py index ~/Dashcam                           # build Road Memory
python3 scripts/dashcam.py ask "night" --gallery                     # browse an offline gallery
python3 scripts/dashcam.py trip-memory --from 2026-11-19 --to 2026-11-19 --title "The lake road"
python3 scripts/dashcam.py wrapped --year 2026 --stories --reel
python3 scripts/dashcam.py postcard --style palette --living --share
python3 scripts/dashcam.py sunset --atlas --tz Asia/Kolkata
python3 scripts/dashcam.py health /Volumes/SDCARD                    # gaps, damaged clips, clock, hours it holds
python3 scripts/dashcam.py privacy ~/Dashcam/2026-11-19 --blur-stamp # shareable copies
```

Every command has `--help`. The full reference is in [references/commands.md](references/commands.md).

<details>
<summary><b>Example: scan</b></summary>

```text
Found 12 clips (2.6 GB) in /Users/you/Desktop/dash-cam
Camera brand (from file names): 70mai
Cameras: front, rear
Recorded: 2026-11-10 10:12 to 2026-11-19 17:03

  Normal recording     6 clips  (front 3, rear 3), 9 min of footage
  Emergency clips      6 clips  (front 3, rear 3), 1 min 30 s of footage

GPS data:   yes, front camera
Audio:      yes
Video:      front hevc 2592x1944 30 fps, rear hevc 1920x1080 25 fps
Times from: file name, file name (emergency clip pre-roll)

Drives (1, split where recording stops for more than 5 min):
    1  2026-11-19 16:54-17:03      9 min  front+rear     6 clips  2.2 GB
```
</details>

<details>
<summary><b>Example: near misses</b></summary>

```text
Checked 19 s of GPS track (0.1 km) for hard braking (>= 0.30 g), sharp acceleration (>= 0.30 g) and sharp turns or swerves (>= 0.40 g).

1 moment(s), strongest first:
    1  2026-11-19 16:54:07  Hard braking 0.45 g: 36 to 0 km/h in 3 s
       NOT saved by the camera; at 51.50170,-0.12331  https://maps.google.com/?q=51.501700,-0.123310
Strongest of each: braking 0.45 g (16:54:07), acceleration 0.00 g, turning 0.00 g
```

(From the test suite's generated footage.) Forces come from the GPS speed and heading, averaged over 2 seconds.
</details>

<details>
<summary><b>Example: card health</b></summary>

```text
  [PROBLEM] 1 clip(s) can't be read, 1 of them in the middle of a drive
              NO20261119-165405-000826B.MP4: recorded in the middle of a drive
  [check]   1 gap(s) in the recording while driving
              2026-11-19 16:54:05: front camera, 4 s missing, at 36 km/h (between NO20261119-165401-000825F.MP4 and NO20261119-165409-000827F.MP4)
  [PROBLEM] The camera's clock may be wrong
              1 clip(s) dated 2015-01-01, e.g. EV20150101-000012-000279F.MP4: the clock was reset or never set
  [ok]      2 emergency clip(s)

Verdict: 2 problem(s), 1 thing(s) to check.
  Gaps while driving, clips cut short and unreadable clips can mean a slow or failing card (or the camera was busy,
  e.g. playing footage back in its app). If it keeps happening, back up the footage, format the card in the camera,
  and use a high-endurance card (U3/V30).
  Set the camera's clock in its app or menu. Wrong times make footage hard to find and weaker as evidence.
```

(Shortened, from the test suite's generated footage with one clip deleted, one damaged and one misdated.) It also says how much space an hour of driving takes and how many hours the card holds before it loops: about 4 hours on a 64 GB card for a 5 MP front and 1080p rear camera.
</details>

<details>
<summary><b>Example: evidence pack</b></summary>

```text
incident_2026-11-10_10-13-49/
├── clip_front.mp4          lossless cut, 60 s either side
├── clip_rear.mp4
├── snapshot.jpg            the moment itself
├── originals/              byte-for-byte copies of the camera's files
├── route.gpx               GPS track for the window
├── report.md               time, place + map link, speed, files, SHA-256, how to verify
└── SHA256SUMS              run: shasum -a 256 -c SHA256SUMS
```
</details>

## Supported cameras

| Camera | Status |
|---|---|
| **70mai** (files named like `NO20261119-165401-000825F.MP4`) | Tested on real footage: naming, front and rear, emergency clips (including their pre-roll), GPS track |
| **Viofo, BlackVue, Nextbase** | File naming supported from the makers' documentation; not yet tested with real files |
| **Anything else** | Works generically. Times come from the file name, the video's metadata or the file date, and folders named `Front`, `Rear`, `Event`, `Parking`, `RO`, `Protected` etc. are understood. |

Have a different camera? Sample clips make it easy to add. See [references/formats.md](references/formats.md#adding-a-camera) and open an issue.

## How it stays lossless

- **Joining** uses ffmpeg's concat demuxer and **cutting** uses stream copy. Neither decodes the video. The tests check that the joined file's video packets are identical (framemd5) to the camera's.
- **Cuts start on a keyframe.** Dashcams write one every second, so a cut can start up to a second before the time you asked for.
- **Two things re-encode, because they have to make new pictures:** `privacy --blur-stamp` (at the source bitrate, with the hardware encoder on a Mac) and `film`, `social` and `trails` (H.264 for watching and sharing). None is meant as evidence.
- **ffmpeg can't copy the camera's hidden GPS track**, so joined and cut files get a subtitle track with the speed, heading and position instead (the video itself is untouched), and the route is saved as a `.gpx` file. The speed/location stamp drawn on the picture is always kept.

## Privacy

Dashcam footage contains your voice, your passengers' conversations, where you live and where you go. The toolkit never uploads anything; everything runs on your computer. Before posting a clip publicly, run `privacy`. It removes:
- the audio;
- the hidden GPS track;
- metadata;

and with `--blur-stamp`, the on-screen speed and coordinates too.

## Installing

The one-line installer finds the AI agents on your machine and copies the skill into each one's skills folder. It needs only `curl` and `bash`. Run it again to update. Add options after `bash -s --`:

```bash
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --agent codex     # one agent only
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --list            # what's detected
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash -s -- --uninstall       # remove it
```

Other options:
- `--all` installs for every supported agent, even ones not detected.
- `--dry-run` shows what would happen.

The installer never overwrites a git clone, a symlink, or a different skill with the same name.

<details>
<summary><b>Supported agents and where the skill goes</b></summary>

| Agent | `--agent` name | Skill folder |
|---|---|---|
| Claude Code | `claude-code` | `~/.claude/skills/` |
| OpenAI Codex | `codex` | `~/.agents/skills/` |
| Cursor | `cursor` | `~/.cursor/skills/` |
| GitHub Copilot | `github-copilot` | `~/.copilot/skills/` |
| Gemini CLI | `gemini-cli` | `~/.gemini/skills/` |
| OpenCode | `opencode` | `~/.config/opencode/skills/` |
| Windsurf | `windsurf` | `~/.codeium/windsurf/skills/` |
| Goose | `goose` | `~/.config/goose/skills/` |
| Amp | `amp` | `~/.config/agents/skills/` |
| Roo Code | `roo` | `~/.roo/skills/` |
| Kiro | `kiro-cli` | `~/.kiro/skills/` |
| Continue | `continue` | `~/.continue/skills/` |
| Qwen Code | `qwen-code` | `~/.qwen/skills/` |
| Kilo Code | `kilo` | `~/.kilo/skills/` |
| Augment | `augment` | `~/.augment/skills/` |
| Trae | `trae` | `~/.trae/skills/` |
| Cline | `cline` | `~/.agents/skills/` |

If none is found, the skill goes to the shared `~/.agents/skills/` folder.
</details>

**Other ways to install:**
- With the [`skills` CLI](https://github.com/vercel-labs/skills) (also on Windows): `npx skills add ialimustufa/dashcam-toolkit -g`
- With git, cloning straight into a skills folder and updating with `git pull`:
  `git clone https://github.com/ialimustufa/dashcam-toolkit ~/.claude/skills/dashcam-toolkit`

## What's in this repo

```text
SKILL.md                  instructions the AI agent follows
scripts/dashcam.py        executable entry point
scripts/dashcam_core/     media engine, archive, creative exports and CLI
  cameras/                camera profiles, discovery and adapter registry
  jobs.py                 local background workers and checkpoints
references/               command reference, evidence-pack guide, camera formats
tests/test_dashcam.py     end-to-end tests on generated footage (no real footage needed)
tests/test_archive.py     archive, privacy, solar and rendering tests
tests/test_engine.py      independent library imports and package assets
tests/test_cameras.py     adapter registration and GPS decoding
tests/test_jobs.py        background exports, cancellation and resumption
install.sh                one-line installer for 17 AI agents
TODO.md                   roadmap
docs/, mkdocs.yml         the documentation site
```

Run the tests with `python3 -m unittest discover -s tests -v`. They build small fake SD cards with ffmpeg, including a fake 70mai GPS track, and run every command on them.

## Roadmap

These are next: front and rear side by side, compressing for WhatsApp, a route map image, search by place or speed, GPS for more cameras, and number-plate blurring. See [TODO.md](TODO.md).

## License

[MIT](LICENSE)
