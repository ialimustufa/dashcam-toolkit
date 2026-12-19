"""Join a drive into playable, compatible media runs."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from .common import human_dur, human_size, info, warn
from .copying import publish_new
from .editing import (
    Pieces,
    concat_files,
    coverage,
    cut_piece,
    encode_share,
    keyframe_before,
)
from .ffmpeg import media_duration, probe
from .gps import GpsPoint
from .telemetry import Timeline, subtitle_args, telemetry_srt
from .trips import Trip


def _stamp(path):
    st = path.stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _recipe(run, mute, points, share):
    """Keep source paths and telemetry out of the receipt, including on shared exports."""
    digest = hashlib.sha256(repr((mute, share, points is not None)).encode())
    for clip, start, end in run:
        digest.update(os.fsencode(clip.path.resolve()))
        digest.update(repr((_stamp(clip.path), clip.start, start, end)).encode())
    if not share:
        for point in points or ():
            digest.update(repr(point).encode())
    return digest.hexdigest()


def _streams_match(path, muted, subtitles):
    streams = probe(path).get("streams", [])
    kinds = [s.get("codec_type") for s in streams]
    return (
        kinds.count("video") == 1
        and (not muted or "audio" not in kinds)
        and kinds.count("subtitle") == int(subtitles)
    )


def _target(folder, stem, suffix, recipe, muted, subtitles):
    """Preserve unknown, modified and legacy outputs. Only reuse a verified match."""
    n = 1
    while True:
        path = folder / (stem + (f"-{n}" if n > 1 else "") + suffix)
        receipt = folder / f".{path.name}.join.json"
        if not os.path.lexists(path) and not os.path.lexists(receipt):
            return path, receipt, False
        if path.is_file() and not path.is_symlink() and not receipt.is_symlink():
            try:
                saved = json.loads(receipt.read_text(encoding="utf-8"))
                if saved == [recipe, _stamp(path)] and _streams_match(path, muted, subtitles):
                    return path, receipt, True
            except (OSError, ValueError):
                pass
        n += 1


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
        stem = f"{rs.strftime(stamp)}_to_{re_.strftime(stamp[9:])}_{cam}{suffix}"
        if not share:
            stem += ("_muted" if mute else "") + ("_no-telemetry" if points is None else "")
        ending = ("_share" if share else "") + ext
        recipe = _recipe(run, mute, points, share)
        whole = [not share and t0 < 0.05 and t1 > c.duration - 0.05 for c, t0, t1 in run]
        starts = [t0 if share else 0.0 if w else keyframe_before(c, t0) for (c, t0, _), w in zip(run, whole)]
        timeline, offset = [], 0.0
        for (c, _, t1), kf, w in zip(run, starts, whole):
            d = c.duration if w else t1 - kf
            timeline.append((offset, c.start + dt.timedelta(seconds=kf), d))
            offset += d
        subtitles = bool(
            points and not share and subtitle_args(Path(stem + ending)) and telemetry_srt(timeline, points)
        )
        out, receipt, reuse = _target(out_dir, stem, ending, recipe, mute or share, subtitles)
        name = out.name
        if reuse:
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
                    ok = encode_share(c, t0, t1, part) if share else cut_piece(c, t0, t1, part, mute, pad=0.0)
                    if not ok:
                        break
                    parts.append(part)
                    d = media_duration(part)
                timeline.append((offset, c.start + dt.timedelta(seconds=kf), d))
                offset += d
            srt = telemetry_srt(timeline, points) if points and ok and not share else ""
            staged = Path(td) / name
            ok = ok and concat_files(
                parts,
                None if share else run[0][0],
                staged,
                mute or share,
                offset,
                srt=srt or None,
                faststart=share,
            )
            if ok:
                ok = _streams_match(staged, mute or share, bool(srt and subtitle_args(staged)))
            if ok:
                ts = re_.timestamp()
                os.utime(staged, (ts, ts))
                publish_new(staged, out)
                try:
                    with receipt.open("x", encoding="utf-8") as file:
                        json.dump([recipe, _stamp(out)], file)
                except OSError as exc:
                    warn(f"Could not save join settings for {name}. {exc}")
        if ok:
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
