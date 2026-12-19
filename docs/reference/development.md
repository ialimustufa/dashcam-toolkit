# Development

The repository: [github.com/ialimustufa/dashcam-toolkit](https://github.com/ialimustufa/dashcam-toolkit).

```text
SKILL.md                  instructions the AI agent follows
scripts/dashcam.py        CLI entry point and media tools
scripts/dashcam_core/     archive, search, solar calculations, gallery and creative exports
references/               details the agent reads when needed
tests/test_dashcam.py     end-to-end tests
tests/test_archive.py     archive, privacy, solar and rendering tests
install.sh                the one-line installer
docs/, mkdocs.yml         this site
TODO.md                   roadmap
```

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
