"""Join a drive into playable, compatible media runs."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from .common import human_dur, human_size, info
from .editing import (
    Pieces,
    concat_files,
    coverage,
    cut_piece,
    encode_share,
    keyframe_before,
)
from .ffmpeg import media_duration
from .gps import GpsPoint
from .telemetry import Timeline, telemetry_srt
from .trips import Trip


def join_drive(
    t: Trip,
    cam: str,
    out_dir: Path,
    mute: bool,
    points: Optional[Sequence[GpsPoint]],
    ws: Optional[dt.datetime] = None,
    we: Optional[dt.datetime] = None,
    share: bool = False,
) -> Tuple[List[Tuple[Path, Timeline]], int]:
    """Join one camera's footage of a drive losslessly: one file, or one per part where the format changes.
    Normal clips are joined whole; where an emergency clip fills a hole, the part of it that's missing
    is cut out (from a keyframe) and joined in. Files that already exist are kept.
    `points`: GPS track to add as a telemetry subtitle track. `ws`/`we`: only this part of the drive.
    `share`: re-encode as H.264 for any browser instead (no audio, GPS track or metadata; see encode_share).
    Returns ([(video, timeline)], failures)."""
    pieces = coverage(t.camera_clips(cam), ws, we)
    made: List[Tuple[Path, Timeline]] = []
    failures = 0
    if not pieces:
        return made, 0
    runs: List[Pieces] = []
    for pc in pieces:
        if runs and (share or runs[-1][-1][0].compat_key(not mute) == pc[0].compat_key(not mute)):
            runs[-1].append(pc)
        else:
            runs.append([pc])
    first = next(c for c, _, _ in pieces)
    stamp = "%Y-%m-%d_%H-%M-%S" if ws or we else "%Y-%m-%d_%H-%M"
    for k, run in enumerate(runs):
        rs = run[0][0].start + dt.timedelta(seconds=run[0][1])
        re_ = run[-1][0].start + dt.timedelta(seconds=run[-1][2])
        suffix = f"_part{k + 1}" if len(runs) > 1 else ""
        ext = ".mp4" if share else first.path.suffix.lower()
        name = f"{rs.strftime(stamp)}_to_{re_.strftime(stamp[9:])}_{cam}{suffix}{'_share' if share else ''}{ext}"
        out = out_dir / name
        whole = [not share and t0 < 0.05 and t1 > c.duration - 0.05 for c, t0, t1 in run]
        starts = [
            t0 if share else 0.0 if w else keyframe_before(c, t0) for (c, t0, _), w in zip(run, whole)
        ]
        if out.exists():
            timeline, offset = [], 0.0
            for (c, _, t1), kf, w in zip(run, starts, whole):
                d = c.duration if w else t1 - kf
                timeline.append((offset, c.start + dt.timedelta(seconds=kf), d))
                offset += d
            info(f"  skip  {name} (already exists)")
            made.append((out, timeline))
            continue
        cut = sum(1 for c, _, _ in run if c.kind != "normal")
        info(
            f"  {'encoding' if share else 'joining'} {len(run)} clip(s)"
            + (f", {cut} of them emergency footage filling a gap" if cut else "")
            + f" -> {name} ..."
        )
        with tempfile.TemporaryDirectory(dir=out_dir, prefix=".join-") as td:
            parts, timeline, offset, ok = [], [], 0.0, True
            for i, ((c, t0, t1), kf, w) in enumerate(zip(run, starts, whole)):
                if w:
                    parts.append(c.path)
                    d = c.duration
                else:
                    part = Path(td) / f"piece{i:04d}{ext}"
                    ok = (
                        encode_share(c, t0, t1, part)
                        if share
                        else cut_piece(c, t0, t1, part, mute, pad=0.0)
                    )
                    if not ok:
                        break
                    parts.append(part)
                    d = media_duration(part)
                timeline.append((offset, c.start + dt.timedelta(seconds=kf), d))
                offset += d
            srt = telemetry_srt(timeline, points) if points and ok and not share else ""
            ok = ok and concat_files(
                parts,
                None if share else run[0][0],
                out,
                mute or share,
                offset,
                srt=srt or None,
                faststart=share,
            )
        if ok:
            ts = re_.timestamp()
            os.utime(out, (ts, ts))
            info(f"  DONE  {name}  ({human_dur(offset)}, {human_size(out.stat().st_size)})")
            made.append((out, timeline))
        else:
            failures += 1
            info(f"  FAIL  {name}")
    if len(runs) > 1:
        info(
            f"  note: {cam} camera changed format during drive {t.index}, so it was saved in {len(runs)} parts"
        )
    return made, failures
