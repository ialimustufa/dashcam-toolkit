# Background jobs

Run long exports while you keep using the terminal. A local supervisor starts each command in a separate process and records its progress in SQLite. You can close the terminal after submission. Keep the computer awake and leave any required footage connected.

## Submit and monitor

```bash
python3 scripts/dashcam.py jobs submit wrapped --year 2026 --stories --reel
python3 scripts/dashcam.py jobs list
python3 scripts/dashcam.py jobs status 1
```

Use the job number printed by `submit`. The first response confirms submission. Check `status` for the current stage, percentage, attempt number, log location and output folder when available. The percentage reflects completed work and can stay steady during a long encode. Check for `succeeded` before using the files. The last 100 jobs appear in `list`.

Supported commands include `index`, `wrapped`, `postcard`, `sunset`, `trip-memory`, `film`, `social`, `trails`, `trips`, `replay`, `moment`, `sheet` and `nearmiss`. Run imports and privacy operations in the foreground. Multiple submissions can run at once and share your processor, disk and memory.

## Choose a library

By default the job database, logs and intermediate files live under `~/dashcam-memory/jobs/`. They can contain private paths, location data and frames. Keep that directory private even when the final export uses `--share`.

```bash
python3 scripts/dashcam.py jobs --memory ~/RoadArchive --json submit index ~/Dashcam
python3 scripts/dashcam.py jobs --memory ~/RoadArchive --json status 1
```

Use the same jobs `--memory` path to manage each attempt. Archive commands use that library by default. An explicit `--memory` after the export name selects a different archive for the command itself. Likewise, `--json` before `submit` formats the job record and `--json` after the command formats its log when supported.

## Stop or restart

```bash
python3 scripts/dashcam.py jobs cancel 1
python3 scripts/dashcam.py jobs status 1
python3 scripts/dashcam.py jobs resume 1
```

Cancellation asks the supervisor to stop the command and its encoders. Wait for `cancelled`. After a shutdown, the next jobs command marks a job `interrupted` if its supervisor has missed 90 seconds of updates.

A `partial` Trip Memory job has saved the album but is missing at least one requested film. Check the warnings in the job log. If the originals were offline, reconnect them at the same path and run `jobs resume 1` with your job number. This updates the album and finishes the films in the same folder. An explicit `--album-only` request succeeds once the album is ready.

For a partial, failed, cancelled or interrupted job, choose one way to continue.

- **Resume** with `jobs resume 1` to keep the original output folder. Indexing reuses committed clips. Exports with checkpoints reuse completed steps whose files still match their recorded sizes and modification times. The active step starts over. Commands without checkpoints rerun.
- **Retry** with `jobs retry 1` to discard the previous attempt's temporary workspace and checkpoints and run the original command again. Use this if you changed the source footage or archive. Normal output naming and archive caching still apply.

## What resumes

| Export | Completed work kept by resume |
| --- | --- |
| Index | Clips already committed to Road Memory |
| Film and social | Encoded pieces with matching source and output fingerprints |
| Trip memory | Scenic photos, paired camera pieces and completed cuts |
| Wrapped | Photos, story cards, films and reels. The summary and poster are refreshed. |
| Postcards, solar albums and trails | Completed image or video sets |
| Sheet and moment | Completed sheets or per-camera outputs |
| Trips and replay | Existing joined videos under the usual join rules |
| Near misses | The command starts again |

Each attempt has its own log. A successful export clears temporary workspace files. A stopped export can leave partial files in the output folder and retain intermediate renders for resumption.
