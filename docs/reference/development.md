# Development

The repository: [github.com/ialimustufa/dashcam-toolkit](https://github.com/ialimustufa/dashcam-toolkit).

```text
SKILL.md                  instructions the AI agent follows
scripts/dashcam.py        executable entry point
scripts/dashcam_core/     media engine, archive, creative exports and CLI
  cameras/                camera profiles, discovery and adapter registry
  jobs.py                 local background workers and checkpoints
  addon.py                opt-in CLIP setup and environment selection
  scenic_ai.py            scenic scene scoring and candidate selection
  ai-requirements.in      direct add-on dependencies
  ai-requirements.txt     pinned packages with hashes
references/               details the agent reads when needed
tests/test_dashcam.py     end-to-end tests
tests/test_archive.py     archive, privacy, solar and rendering tests
tests/test_engine.py      independent library imports and package assets
tests/test_cameras.py     adapter registration and GPS decoding
tests/test_jobs.py        background exports, cancellation and resumption
tests/test_install.py     optional setup, consent and noninteractive installs
tests/test_ai.py          scene selection and local AI tests
install.sh                the one-line installer
docs/, mkdocs.yml         this site
TODO.md                   roadmap
```

## Updating the optional add-on

After changing `ai-requirements.in`, regenerate the lock file from the repository root and review the dependency and hash changes before committing both files.

```bash
uv pip compile --universal --generate-hashes --python-version 3.13 --only-binary=:all: -o scripts/dashcam_core/ai-requirements.txt scripts/dashcam_core/ai-requirements.in
```

Run the installer tests without downloading the model.

```bash
python3 -m unittest discover -s tests -p test_install.py -v
```

## Engine boundaries

`app.py` combines command registrations and turns application errors into exit codes. The entry script sets the process signal handler. Camera discovery, GPS, editing and rendering can be imported directly with `scripts/` on the Python import path.

```python
from pathlib import Path
from dashcam_core import cameras, gps, trips

clips, broken = cameras.scan([Path("footage")])
for drive in trips.group_trips(clips, gap_min=5):
    points = trips.trip_gps(drive)
    if points:
        print(drive.label(), round(gps.track_distance_km(points), 1), "km")
```

| Area | Modules |
| --- | --- |
| Footage discovery and metadata | `cameras/`, `ffmpeg.py` |
| Drive analysis | `gps.py`, `motion.py`, `trips.py`, `health.py` |
| Lossless editing and metadata | `editing.py`, `joining.py`, `telemetry.py`, `privacy.py` |
| Media graphics | `drawing.py`, `gauges.py`, `maps.py`, `studio.py` |
| Recording archive | `archive.py`, `card_logs.py`, `memory.py`, `vision.py` |
| Export workflows | `library.py`, `exports.py`, `trip_memory.py`, `trip_films.py` |
| Background execution | `jobs.py`, `pipeline.py` |

New export commands should reserve the destination once with `jobs.destination`, report milestones through `jobs.progress` and wrap reusable files in `jobs.stage`. Use `jobs.workspace` for intermediate files that must survive a restart. Register safe worker commands in `jobs.COMMANDS`. Check the [jobs guide](../guides/jobs.md) for lifecycle and storage details.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The tests need ffmpeg, but no real footage. They build small fake SD cards: 70mai-style names, front and rear cameras, an emergency clip, and a fake 70mai GPS track inserted into the files. Then they run every command and check the results, including that joined video is packet-for-packet identical to the source. They run on GitHub Actions on Ubuntu, with Python 3.10 and 3.13.

## Adding a camera

Sample files make this straightforward: see [Camera formats → Adding a camera](cameras.md#adding-a-camera). If you can share a normal clip and an emergency clip (and the SD card's folder layout), [open an issue](https://github.com/ialimustufa/dashcam-toolkit/issues).

## This site

The site is built with [Material for MkDocs](https://squidfunk.github.io/mkdocs-material/) and published to GitHub Pages on every push to `main`. To preview it locally:

```bash
python3 -m venv .venv && .venv/bin/pip install -r docs/requirements.txt
.venv/bin/mkdocs serve
```
