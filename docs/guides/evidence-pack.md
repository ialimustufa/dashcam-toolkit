# Evidence pack for an incident

After a collision, a near miss or a dispute, you need to give someone the footage: an insurer, the police, a lawyer. `pack` makes one folder with everything they need, in a form they can trust.

!!! tip "Ask your agent"
    *"Someone reversed into me at 10:13 on the 10th. Make an evidence pack for my insurer."*

```bash
python3 scripts/dashcam.py pack ~/Dashcam --at "2026-11-10 10:13:49" \
    --note "Silver hatchback reversed into my front bumper at the junction" --zip
```

```text
Building evidence pack for 2026-11-10 10:13:49 in .../incidents/incident_2026-11-10_10-13-49
  clip      clip_front.mp4  (2 min)
  snapshot  snapshot.jpg (front camera)
  clip      clip_rear.mp4  (2 min)
  original  originals/EV20261110-101349-000278F.MP4  (verified copy)
  original  originals/EV20261110-101349-000278B.MP4  (verified copy)
  ...
  route     route.gpx
  report    report.md
  checksums SHA256SUMS
  zip       incident_2026-11-10_10-13-49.zip
```

## What's in it

| File | What it is |
|---|---|
| `clip_front.mp4`, `clip_rear.mp4` | The footage from 60 seconds before to 60 seconds after, cut without re-encoding. These are the files to watch and send. |
| `snapshot.jpg` | A still at the moment itself. |
| `originals/` | Byte-for-byte copies of every camera file the clips came from, untouched, verified. |
| `route.gpx` | The GPS track for the window, if the camera records GPS. |
| `report.md` | A one-page summary: date and time, location with a map link, your speed at that moment and over the window, the files and their fingerprints, and how to check them. Your `--note` goes at the top. |
| `SHA256SUMS` | A fingerprint of every file in the pack. |

??? example "Example report.md"

    ```markdown
    # Incident report: 10 November 2026, 10:13:49

    > Silver hatchback reversed into my front bumper at the junction

    ## Summary

    | | |
    |---|---|
    | Date and time | 2026-11-10 10:13:49 (dashcam clock, local time) |
    | Footage in this pack | 10:12:49 to 10:14:49 (2 min) |
    | Location | 51.501220, -0.123010 (51°30.073'N, 0°7.381'W) |
    | Map | https://maps.google.com/?q=51.501220,-0.123010 |
    | Speed at that moment | 7 km/h, heading 94° |
    | Speed in this footage | 5 to 37 km/h |

    ## Clips
    ...
    ## Original files

    Unmodified, byte-for-byte copies of the camera's files.

    | File | Camera | Recorded | SHA-256 |
    |---|---|---|---|
    | originals/EV20261110-101349-000278F.MP4 | front | 2026-11-10 10:13:43 to 10:14:13 | `3f9a1c0d…` |
    ...
    ## How to check nothing was changed

    In a terminal, in this folder, run:  shasum -a 256 -c SHA256SUMS
    ```

## Why it's built this way

**The clips are exact.** They're cut from the camera's video without re-encoding, so nobody can say the picture was altered or enhanced.

**The originals come along.** Anyone who doubts the clips can check them against the camera's own files, which are included unchanged.

**Anyone can verify it.** `SHA256SUMS` lists a fingerprint of every file. Run this in the pack folder, and every line should say `OK`:

=== "macOS / Linux"

    ```bash
    shasum -a 256 -c SHA256SUMS
    ```

=== "Windows (PowerShell)"

    ```powershell
    Get-FileHash .\clip_front.mp4 -Algorithm SHA256
    ```

    Compare the hash with the line for that file in `SHA256SUMS`.

Changing even one byte of a file makes its line fail.

## Before you send it

- **Check the time.** Look at `snapshot.jpg` and make sure it shows the moment you mean. Times are the camera's clock; if the clock was off, say so in your note rather than changing anything.
- **Keep the SD card.** Copy the footage off with [`import`](import.md) and don't format the card until the claim is settled. Your insurer or the police may want the card itself.
- **Send the zip, keep the folder.** Keep your own copy of everything.
- **Don't make it private.** Insurers and the police need the audio (horns, shouts, the impact) and the location. Use [`privacy`](privacy.md) only for public posting.

!!! info "What a pack is not"
    It's a well-organised, verifiable copy of what your camera recorded. It's not a forensic image of the card and not legal advice. If a case goes to court, follow your lawyer's or the police's instructions about the card itself.

## Options

| Option | What it does |
|---|---|
| `--at TIME` | The moment of the incident. Required. |
| `--before SEC` / `--after SEC` | Seconds either side. Default 60 each. Insurers usually want the lead-up. |
| `--note TEXT` | A short description for the top of the report. |
| `--zip` | Also make a `.zip` of the pack, ready to send. |
| `--out DIR` | Where to save. Default `dashcam-output/incidents`. |
