# dashcam-toolkit

**Turn a dashcam's SD card into something useful:** whole drives instead of 3-minute pieces, the exact moment something happened, evidence packs for insurance, your route and speed, and clips that are safe to share.

dashcam-toolkit is an [Agent Skill](https://agentskills.io) for Claude Code, OpenAI Codex, Cursor, GitHub Copilot, Gemini CLI and 12 more AI agents. It's also a standalone command-line tool you can run yourself.

[![Release](https://img.shields.io/github/v/release/ialimustufa/dashcam-toolkit)](https://github.com/ialimustufa/dashcam-toolkit/releases)
[![Tests](https://github.com/ialimustufa/dashcam-toolkit/actions/workflows/test.yml/badge.svg)](https://github.com/ialimustufa/dashcam-toolkit/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/github/license/ialimustufa/dashcam-toolkit)](LICENSE)
[![Docs](https://img.shields.io/badge/docs-ialimustufa.github.io-f5b301)](https://ialimustufa.github.io/dashcam-toolkit/)
[![Agent Skill](https://img.shields.io/badge/Agent%20Skill-SKILL.md-blue)](https://agentskills.io)

- **Lossless.** Joining and cutting copy the camera's video bit-for-bit, with no re-encoding. A 9-minute drive is joined in about 2 seconds.
- **Reads the hidden GPS track.** You get speed, heading and route without the maker's app, and drives are exported as GPX for Google Earth, Strava or any map tool.
- **Your originals are never changed** unless you explicitly ask. Every copy is checksum-verified.
- **One file, no dependencies.** It needs only Python 3.8+ and ffmpeg.

**Documentation: [ialimustufa.github.io/dashcam-toolkit](https://ialimustufa.github.io/dashcam-toolkit/)**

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
| *"Back up my dashcam SD card to ~/Dashcam"* | Every clip copied into one folder per day, each copy verified by checksum. Emergency clips are kept apart. Re-run it any time; only new clips are copied. |
| *"Join each drive into one video"* | One video per drive per camera, e.g. `2026-11-19_16-54_to_17-03_front.mp4`, plus the route as a `.gpx` file. |
| *"Get me the clip from 4:57 pm yesterday, 30 seconds either side"* | A cut from every camera, plus a still frame. Clip boundaries are handled for you. It also prints your speed and location at that moment. |
| *"What did the G-sensor save?"* | A list of emergency clips with time, speed and place. It can collect them into one folder per event. |
| *"Someone hit me at 10:13. Make an evidence pack for my insurer."* | A folder (and zip) with the clips, a snapshot, untouched copies of the original files, the GPS route, a `report.md` with time, place, map link and speed, and SHA-256 checksums anyone can verify. |
| *"How far did I drive this week? Top speed?"* | A drive log with distance, max and average speed, and start/end locations, as a table and a CSV. |
| *"Remove the audio before I post this"* / *"Blur the speed and location stamp"* | Copies with the in-car audio, hidden GPS track and metadata removed, optionally with the on-screen stamp blurred. |

## Using it with an agent

The skill is picked up automatically when you talk about dashcam footage, SD cards, incidents or car videos. You can also call it by name: `/dashcam-toolkit` in Claude Code, or `$dashcam-toolkit` in Codex.

Every time, the agent:
1. checks ffmpeg is installed;
2. scans the footage to see what's there (cameras, drives, GPS, emergency clips);
3. does the task;
4. tells you where the results are.

It writes everything into a `dashcam-output/` folder next to your footage. It asks before anything that would overwrite or delete the camera's files.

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
- **The one exception is `privacy --blur-stamp`.** It has to redraw the picture, so it re-encodes at the source bitrate, using the hardware encoder on a Mac.
- **ffmpeg can't copy the camera's hidden GPS track**, so joined and cut files don't carry it. The route is saved as a `.gpx` file instead, and the speed/location stamp drawn on the picture is always kept.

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
scripts/dashcam.py        the tool itself (Python standard library + ffmpeg)
references/               command reference, evidence-pack guide, camera formats
tests/test_dashcam.py     end-to-end tests on generated footage (no real footage needed)
install.sh                one-line installer for 17 AI agents
TODO.md                   roadmap
docs/, mkdocs.yml         the documentation site
```

Run the tests with `python3 -m unittest discover -s tests -v`. They build small fake SD cards with ffmpeg, including a fake 70mai GPS track, and run every command on them.

## Roadmap

These are next: timelapse, front and rear side by side, compressing for WhatsApp, route maps, search by place or speed, GPS for more cameras, and number-plate blurring. See [TODO.md](TODO.md).

## License

[MIT](LICENSE)
