# Dashcam Toolkit

![A night drive over Mumbai’s sea link with a speedometer, G-force gauge, speed chart and route map](docs/assets/header.jpg)

Turn a card full of short clips into whole drives, searchable footage and a trip album with two films. Run it locally with an AI agent or from the command line.

[![Release](https://img.shields.io/github/v/release/ialimustufa/dashcam-toolkit)](https://github.com/ialimustufa/dashcam-toolkit/releases)
[![Tests](https://github.com/ialimustufa/dashcam-toolkit/actions/workflows/test.yml/badge.svg)](https://github.com/ialimustufa/dashcam-toolkit/actions/workflows/test.yml)
[![License](https://img.shields.io/github/license/ialimustufa/dashcam-toolkit)](LICENSE)

[Documentation](https://ialimustufa.github.io/dashcam-toolkit/) · [Install](#install) · [Command examples](docs/reference/examples.md) · [Releases](#releases)

[![Mumbai to Lonavala in 60 seconds, from a night drive and light trails to the forest road at Pawna Lake](docs/assets/demo.gif)](https://ialimustufa.github.io/dashcam-toolkit/#demo)

[Watch the one-minute film](https://ialimustufa.github.io/dashcam-toolkit/#demo) · [Try the interactive Coastal Road replay](https://ialimustufa.github.io/dashcam-toolkit/demo/coastal-road/)

## Install

You'll need **Python 3.8+**, **FFmpeg** and **ffprobe**. The [installation guide](docs/getting-started/install.md) covers macOS, Linux, Windows and standalone use.

Run this in Bash to install for detected agents, including Codex, Claude Code, Cursor and GitHub Copilot.

```bash
curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash
```

**Optional CLIP add-on** · The 3.1 installer asks once before downloading local scene recognition. Press **Enter** to skip it. You can still make albums, both films and a searchable index.

| What CLIP adds | Space on an Apple Silicon Mac |
| --- | --- |
| Scenic photo ranking across the trip and visual search by description or example | About **1.1 GB installed** including the 603 MB model files and packages. Allow **3 GB free** during setup. |

CLIP needs `uv` and `curl`. It processes images in batches on Apple Silicon or the CPU. Python, shared caches and your footage use additional space. Other platforms can require more. [Setup and storage details](docs/getting-started/install.md#optional-clip-add-on)

## Start with one drive

Connect your card and try this in a new agent session.

> Make a trip memory of our drive to Lonavala and Pawna Lake. Include the ghat roads, the lake and the way home. Leave the originals on the card.

[Trip Memory](docs/guides/road-memory.md#trip-memories) creates a private page with a scenic slideshow, a widescreen film, a vertical dashboard film and a separate recording index. Keep the originals connected until both films finish. Back up any footage you want to keep before the camera overwrites it.

Prefer the terminal? From a [local checkout](docs/getting-started/install.md#or-use-it-without-an-agent), check your setup and inspect a folder.

```bash
python3 scripts/dashcam.py doctor
python3 scripts/dashcam.py scan ~/Dashcam
```

## What you can do

| Goal | Guides |
| --- | --- |
| Protect your recordings | [Verified backups and timing advice](docs/guides/import.md) · [Card health](docs/guides/health.md) · [Privacy copies](docs/guides/privacy.md) |
| Watch the drive | [Lossless joins](docs/guides/trips.md) · [GPS replay and gauges](docs/guides/replay.md) · [Drive logs and GPX](docs/guides/drive-log.md) |
| Find an incident | [Search by sight](docs/guides/find-by-looking.md) · [Near misses](docs/guides/near-misses.md) · [Emergency clips](docs/guides/events.md) · [Evidence packs](docs/guides/evidence-pack.md) |
| Make something to share | [Road-trip films](docs/guides/film.md) · [Vertical videos](docs/guides/social.md) · [Light trails](docs/guides/light-trails.md) · [Postcards and Wrapped](docs/guides/road-memory.md) |
| Manage a library | [Search photos and notes](docs/guides/road-memory.md#find-a-moment-and-keep-it) · [Resume background exports](docs/guides/jobs.md) · [Full command reference](docs/reference/cli.md) |

**Camera support** · Tested with 70mai footage. Viofo, BlackVue and Nextbase have filename profiles. Other cameras can use generic file and folder detection. GPS features depend on the recording. [Camera compatibility](docs/reference/cameras.md)

## Releases

| Version | Highlights |
| --- | --- |
| [3.1.1](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.1.1) · latest release | Fixes CLIP setup for Git checkouts and symlinks. Restores sparse text recognition for road signs and detailed Tesseract errors. |
| [3.1.0](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.1.0) | Optional local CLIP ranking and visual search, up to 72 trip photos by default, chapter links, better reuse after card remounts and partial status for missing films. |
| [3.0.1](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.0.1) | Safer imports and video reuse, consistent GPS distance estimates and resumable partial trip exports. |
| [3.0](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v3.0.0) | Background jobs, checkpoints and camera adapters. |
| [2.0](https://github.com/ialimustufa/dashcam-toolkit/releases/tag/v2.0.0) | Road Memory, searchable archives, scenic albums and dashboard films. |

[All releases](https://github.com/ialimustufa/dashcam-toolkit/releases) · [Roadmap](TODO.md) · [Development](docs/reference/development.md) · [MIT license](LICENSE)
