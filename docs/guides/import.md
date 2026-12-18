# Back up an SD card

Dashcams loop: when the card is full, the oldest footage is recorded over. `import` copies everything off the card into a library on your computer, sorted by day, and checks every copy.

!!! tip "Ask your agent"
    *"Back up my dashcam card to ~/Dashcam"*, or *"...and empty the card afterwards"*.

```bash
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam
```

```text
Scanning /Volumes/SDCARD ...
Importing 128 files from /Volumes/SDCARD to /Users/you/Dashcam (24.1 GB to copy, 412.7 GB free)
  copied  2026-11-19/NO20261119-165401-000825F.MP4  (581.4 MB, verified)
  copied  2026-11-19/NO20261119-165401-000825B.MP4  (180.6 MB, verified)
  ...
Done: 128 copied, 0 already there, 0 failed.
Each day's folder has a SHA256SUMS file. Check it any time with:  cd <day folder> && shasum -a 256 -c SHA256SUMS
```

## The library

```text
~/Dashcam/
├── 2026-11-10/
│   ├── events/              emergency clips, kept apart
│   │   ├── EV20261110-101349-000278F.MP4
│   │   └── EV20261110-101349-000278B.MP4
│   └── SHA256SUMS
└── 2026-11-19/
    ├── NO20261119-165401-000825F.MP4
    ├── NO20261119-165401-000825B.MP4
    ├── ...
    └── SHA256SUMS
```

Parking-mode clips go into a `parking/` folder in the same way.

## How the copies are checked

Each file is:

1. copied to a temporary file and fingerprinted (SHA-256) on the way;
2. flushed to disk and **read back**, and its fingerprint compared with the original's;
3. only then renamed into place, with the original's date kept.

The fingerprints go into the day's `SHA256SUMS`, so you can check the library at any time, for example after moving it to another drive:

```bash
cd ~/Dashcam/2026-11-19 && shasum -a 256 -c SHA256SUMS
```

On Linux, use `sha256sum -c SHA256SUMS`.

## Running it again

For an ordinary import or `--dry-run`, the toolkit skips an existing clip when its name, size and exact modification time match. This saves reading both files in full. Two different recordings with all three values in common can be mistaken for the same clip. The source stays on the card.

When sizes match but modification times differ, the toolkit compares SHA-256 checksums. A different size or checksum gets a new name with a camera prefix and, if needed, a number. The command prints progress before scanning and during checksum comparisons.

Import stops before copying if a source and its destination are the same file. For example, don't use `--move` to import a library's own day folder back into that library.

Ctrl-C or a normal `kill` on macOS and Linux lets the toolkit remove the partial copy as it exits. After a forced stop (`kill -9`) or power loss, run the import again. Before checking free space, the toolkit looks in the destination folders for abandoned `.dashcam-copy-*.partial` files and removes them. A dry run leaves them alone. If a run stopped after saving a copy but before listing it in `SHA256SUMS`, the next import compares that clip with the source by SHA-256 and adds the missing line.

## Emptying the card

```bash
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam --move
```

`--move` deletes each file from the card **only after** its copy has been verified. It compares SHA-256 checksums even when size and modification time match, and checks that neither file changed after comparison. The same full comparison runs with `--move --dry-run` so the preview reflects what would be copied. A file that changes while it's being copied, such as one still being written, is neither saved nor deleted. Import it again once it's complete.

!!! warning
    Many cameras want to format the card themselves. After `--move`, use the camera's own "format card" option rather than formatting it on your computer.

## Options

| Option | What it does |
|---|---|
| `--move` | Delete each file from the card after its copy is verified. |
| `--dry-run` | Show what would be copied, and copy nothing. |
