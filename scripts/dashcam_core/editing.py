"""Select time windows and produce verified media cuts and concatenations."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from .cameras import Clip
from .common import die, subtract, warn
from .ffmpeg import audio_count, concat_escape, hwaccel_args, media_duration, run_ffmpeg
from .telemetry import Timeline, hevc_tag, subtitle_args


def keyframe_before(clip: Clip, t: float) -> float:
    """Time of the keyframe at or before t: where a lossless cut starting at t really begins."""
    if t <= 0.05:
        return 0.0
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-read_intervals",
            f"{max(0.0, t - 4):.3f}%{t + 0.5:.3f}",
            "-show_entries",
            "packet=pts_time,flags",
            "-of",
            "csv=p=0",
            str(clip.path),
        ],
        capture_output=True,
        text=True,
    )
    best = None
    for line in r.stdout.splitlines():
        parts = line.split(",")
        if len(parts) >= 2 and "K" in parts[1]:
            try:
                pt = float(parts[0])
            except ValueError:
                continue
            if pt <= t + 0.001 and (best is None or pt > best):
                best = pt
    return best if best is not None else t


def compatible_runs(clips: Sequence[Clip], with_audio: bool) -> List[List[Clip]]:
    runs: List[List[Clip]] = []
    for c in clips:
        if runs and runs[-1][-1].compat_key(with_audio) == c.compat_key(with_audio):
            runs[-1].append(c)
        else:
            runs.append([c])
    return runs


def extradata_hash(path: Path) -> str:
    """Fingerprint of the video's codec setup data (SPS/PPS etc.)."""
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_data_hash",
            "sha256",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=extradata_hash",
            "-of",
            "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    return r.stdout.strip()


def concat_files(
    parts: Sequence[Path],
    ref: Optional[Clip],
    out: Path,
    mute: bool,
    expected: float,
    srt: Optional[str] = None,
    faststart: bool = False,
) -> bool:
    """Join files losslessly with ffmpeg's concat demuxer; checks the result's length.
    `ref`: the camera's clip the parts came from (for the HEVC tag), or None for files this tool encoded.
    `srt`: optional telemetry subtitles to add as a subtitle track (the video is still copied as is).
    `faststart`: put the index at the front, so a browser can start playing before it has the whole file."""
    tmp_out = out.with_name(f".{out.name}.partial{out.suffix}")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as lst:
        lst.write("ffconcat version 1.0\n")
        for p in parts:
            lst.write(f"file {concat_escape(p)}\n")
        list_path = lst.name
    srt_path = None
    try:
        maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0?"])
        # By default the concat demuxer rewrites H.264 to repeat its setup data in every keyframe.
        # When every clip has identical setup data that isn't needed, so packets stay bit-identical.
        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
            same_setup = len(set(pool.map(extradata_hash, parts))) == 1
        demux = ["-f", "concat", "-safe", "0"] + (["-auto_convert", "0"] if same_setup else [])
        extra_in, extra_out = [], []
        if srt and subtitle_args(out):
            with tempfile.NamedTemporaryFile("w", suffix=".srt", delete=False, encoding="utf-8") as sf:
                sf.write(srt)
                srt_path = sf.name
            extra_in, extra_out = ["-i", srt_path], ["-map", "1:0"] + subtitle_args(out)
        ok, err = run_ffmpeg(
            demux
            + ["-i", list_path]
            + extra_in
            + maps
            + extra_out[:2]
            + ["-c", "copy"]
            + extra_out[2:]
            + (hevc_tag(ref, out) if ref else [])
            + (["-movflags", "+faststart"] if faststart else [])
            + [str(tmp_out)]
        )
        if ok:
            got = media_duration(tmp_out)
            if abs(got - expected) > max(2.0, 0.01 * expected):
                ok, err = False, f"joined video is {got:.1f}s long, expected {expected:.1f}s"
        if ok and mute and audio_count(tmp_out):
            ok, err = False, "audio still present"
        if ok:
            os.replace(tmp_out, out)
            return True
        warn(err or "ffmpeg failed")
        return False
    finally:
        os.unlink(list_path)
        if srt_path:
            os.unlink(srt_path)
        if tmp_out.exists():
            tmp_out.unlink()


def cut_piece(clip: Clip, t0: float, t1: float, out: Path, mute: bool, pad: float = 1.0) -> bool:
    """Lossless cut. Starts at the keyframe at or before t0 (dashcams: every ~1 s); `pad` extra seconds at the end."""
    maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0?"])
    length = min(t1 - t0 + pad, clip.duration - t0)
    ok, err = run_ffmpeg(
        ["-ss", f"{t0:.3f}", "-i", str(clip.path), "-t", f"{length:.3f}"]
        + maps
        + ["-c", "copy", "-avoid_negative_ts", "make_zero"]
        + hevc_tag(clip, out)
        + [str(out)]
    )
    if not ok:
        warn(err)
    return ok


SHARE_HEIGHT = 720


def encode_share(clip: Clip, t0: float, t1: float, out: Path) -> bool:
    """Re-encode part of a clip as H.264 that any browser plays: at most 720 pixels high, no audio, no GPS
    or other data tracks, no metadata. The cut is frame-accurate, so it starts exactly at t0.
    A light denoise first: sensor noise (worst at night) otherwise takes most of the bits. About 0.75 Mb/s
    for 5 MP night footage, a fifth of a plain encode, with the stamp still sharp."""
    vf = f"hqdn3d=2:1.5:6:4.5,scale=-2:'min({SHARE_HEIGHT},ih)':flags=lanczos,format=yuv420p"
    ok, err = run_ffmpeg(
        hwaccel_args()
        + [
            "-ss",
            f"{t0:.3f}",
            "-i",
            str(clip.path),
            "-t",
            f"{t1 - t0:.3f}",
            "-map",
            "0:v:0",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-tune",
            "film",
            "-crf",
            "30",
            "-an",
            "-sn",
            "-dn",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            str(out),
        ]
    )
    if not ok:
        warn(err)
    return ok


Pieces = List[Tuple["Clip", float, float]]


def coverage(
    clips: Sequence[Clip], ws: Optional[dt.datetime] = None, we: Optional[dt.datetime] = None
) -> Pieces:
    """One camera's footage between ws and we (default: all of it) as non-overlapping (clip, from, to)
    pieces in time order. Normal recording is used whole; emergency and parking clips only fill what it
    lacks (on 70mai cameras the normal recording stops while an emergency clip is saved)."""
    rank = {"normal": 0, "event": 1, "parking": 2}
    pieces = []
    for c in clips:
        t0 = 0.0 if ws is None else max(0.0, (ws - c.start).total_seconds())
        t1 = c.duration if we is None else min(c.duration, (we - c.start).total_seconds())
        if t1 - t0 >= 0.5:
            pieces.append((c, t0, t1))
    pieces.sort(key=lambda x: (rank.get(x[0].kind, 3), x[0].start + dt.timedelta(seconds=x[1])))
    chosen: Pieces = []
    spans: List[Tuple[dt.datetime, dt.datetime]] = []
    for c, t0, t1 in pieces:
        free = [(c.start + dt.timedelta(seconds=t0), c.start + dt.timedelta(seconds=t1))]
        for sp in spans:
            free = subtract(free, sp)
        least = 0.5 if c.kind == "normal" else 1.0  # not worth cutting a sliver out of an emergency clip
        for a, b in free:
            if (b - a).total_seconds() >= least:
                chosen.append((c, (a - c.start).total_seconds(), (b - c.start).total_seconds()))
                spans.append((a, b))
    chosen.sort(key=lambda x: x[0].start + dt.timedelta(seconds=x[1]))
    return chosen


def extract_window(
    clips: Sequence[Clip], ws: dt.datetime, we: dt.datetime, out: Path, mute: bool
) -> Tuple[bool, float, List[Clip], Timeline]:
    """Cut [ws, we] out of one camera's clips (joining across clip boundaries).
    Returns (ok, seconds covered, source clips used, timeline of the result)."""
    chosen = coverage(clips, ws, we)
    if not chosen:
        return False, 0.0, [], []
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(f".{out.name}.partial{out.suffix}")
    timeline: Timeline = []
    if len(chosen) == 1:
        c, t0, t1 = chosen[0]
        ok = cut_piece(c, t0, t1, tmp_out, mute)
        if ok:
            timeline = [
                (0.0, c.start + dt.timedelta(seconds=keyframe_before(c, t0)), media_duration(tmp_out))
            ]
    else:
        runs = compatible_runs([c for c, _, _ in chosen], with_audio=not mute)
        if len(runs) > 1:
            warn("the clips around this moment have different formats; using the longest matching part")
            best = max(runs, key=lambda r: sum(c.duration for c in r))
            chosen = [x for x in chosen if x[0] in best]
        with tempfile.TemporaryDirectory() as td:
            parts = []
            ok = True
            for k, (c, t0, t1) in enumerate(chosen):
                part = Path(td) / f"part{k}{out.suffix}"
                ok = ok and cut_piece(c, t0, t1, part, mute, pad=1.0 if k == len(chosen) - 1 else 0.0)
                parts.append(part)
            if ok:
                offset = 0.0
                for (c, t0, _), part in zip(chosen, parts):
                    d = media_duration(part)
                    timeline.append((offset, c.start + dt.timedelta(seconds=keyframe_before(c, t0)), d))
                    offset += d
                ok = concat_files(parts, chosen[0][0], tmp_out, mute, offset)
    if ok and tmp_out.exists():
        os.replace(tmp_out, out)
    elif tmp_out.exists():
        tmp_out.unlink()
    return ok, sum(t1 - t0 for _, t0, t1 in chosen), [c for c, _, _ in chosen], timeline


def snapshot(clip: Clip, offset: float, out: Path) -> bool:
    ok, _ = run_ffmpeg(
        ["-ss", f"{max(0.0, offset):.3f}", "-i", str(clip.path), "-frames:v", "1", "-q:v", "2", str(out)]
    )
    return ok


def parse_when(text: str, clips: Sequence[Clip]) -> dt.datetime:
    text = text.strip().replace("T", " ")
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
    ):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = dt.datetime.strptime(text, fmt).time()
        except ValueError:
            continue
        days = sorted({c.start.date() for c in clips} | {c.end.date() for c in clips})
        if len(days) == 1:
            return dt.datetime.combine(days[0], t)
        die(
            f"'{text}' has no date and the footage spans several days ({', '.join(map(str, days[:6]))}). "
            "Give the date too, e.g. 2026-11-19 16:56:11"
        )
    die(f"couldn't read the time '{text}'. Use YYYY-MM-DD HH:MM[:SS], e.g. 2026-11-19 16:56:11")


def clips_at(clips: Sequence[Clip], camera: str, ws: dt.datetime, we: dt.datetime) -> List[Clip]:
    """Clips of one camera that overlap the window: normal recording first, emergency clips to fill gaps."""
    mine = [c for c in clips if c.camera == camera and c.end > ws and c.start < we]
    order = {"normal": 0, "event": 1, "parking": 2}
    return sorted(mine, key=lambda c: (c.start, order.get(c.kind, 3)))
