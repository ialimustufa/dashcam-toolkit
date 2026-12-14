# Back up an SD card

Dashcams loop: when the card is full, the oldest footage is recorded over. `import` copies everything off the card into a library on your computer, sorted by day, and checks every copy.

!!! tip "Ask your agent"
    *"Back up my dashcam card to ~/Dashcam"*, or *"...and empty the card afterwards"*.

```bash
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam
```

```text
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

Files already in the library (same name and size) are skipped, so you can import the same card every week and only new clips are copied. Before copying, it checks there's enough free space.

## Emptying the card

```bash
python3 scripts/dashcam.py import /Volumes/SDCARD ~/Dashcam --move
```

`--move` deletes each file from the card **only after** its copy has been verified. Files that were already in the library are deleted from the card only if their content matches. If anything fails, the card's file stays.

!!! warning
    Many cameras want to format the card themselves. After `--move`, use the camera's own "format card" option rather than formatting it on your computer.

## Options

| Option | What it does |
|---|---|
| `--move` | Delete each file from the card after its copy is verified. |
| `--dry-run` | Show what would be copied, and copy nothing. |
