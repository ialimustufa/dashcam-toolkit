"""Build and mux timed GPS subtitle tracks."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from pathlib import Path
from typing import List, Sequence, Tuple

from .cameras import Clip
from .common import warn
from .ffmpeg import media_duration, run_ffmpeg
from .gps import GpsPoint

# Where each stretch of an output video came from: (offset in the output, real start time, seconds).
Timeline = List[Tuple[float, dt.datetime, float]]


def compass(heading: float) -> str:
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int(((heading % 360) + 22.5) // 45) % 8]


def srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def telemetry_srt(
    timeline: Timeline,
    points: Sequence[GpsPoint],
    notes: Sequence[Tuple[dt.datetime, dt.datetime, str]] = (),
) -> str:
    """Subtitles showing the time, speed, heading and position, once a second, aligned to the video.
    `notes`: (from, to, text) shown as an extra first line during that time."""
    cues = []
    for off, abs0, dur in timeline:
        seg_end = abs0 + dt.timedelta(seconds=dur)
        seg = [p for p in points if abs0 <= p.time < seg_end]
        for i, p in enumerate(seg):
            rel = (p.time - abs0).total_seconds()
            nxt = (seg[i + 1].time - abs0).total_seconds() if i + 1 < len(seg) else dur
            end = min(nxt, rel + 1.5, dur)
            if end - rel < 0.05:
                continue
            text = (
                f"{p.time:%H:%M:%S}   {p.speed_kmh:.0f} km/h   {p.heading:.0f}° {compass(p.heading)}\n"
                f"{p.lat:.5f}, {p.lon:.5f}"
            )
            note = next((n for a, b, n in notes if a <= p.time <= b), "")
            if note:
                text = f"{note}\n{text}"
            cues.append((off + rel, off + end, text))
    return "".join(f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n\n" for n, (a, b, t) in enumerate(cues, 1))


def subtitle_args(out: Path) -> List[str]:
    """Output options for a telemetry subtitle track in this container, or [] if it can't hold one."""
    suffix = out.suffix.lower()
    if suffix in (".mp4", ".mov", ".m4v"):
        codec = "mov_text"
    elif suffix == ".mkv":
        codec = "srt"
    else:
        return []
    return [
        "-c:s",
        codec,
        "-metadata:s:s:0",
        "language=eng",
        "-metadata:s:s:0",
        "title=Telemetry",
        "-metadata:s:s:0",
        "handler_name=Telemetry",
        "-disposition:s:0",
        "default",
    ]


def add_telemetry(video: Path, ref: Clip, srt: str) -> bool:
    """Add a telemetry subtitle track to an existing video, copying everything else unchanged."""
    args = subtitle_args(video)
    if not args or not srt.strip():
        return False
    tmp = video.with_name(f".{video.stem}.telemetry{video.suffix}")
    with tempfile.TemporaryDirectory() as td:
        srt_path = Path(td) / "telemetry.srt"
        srt_path.write_text(srt, encoding="utf-8")
        ok, err = run_ffmpeg(
            [
                "-i",
                str(video),
                "-i",
                str(srt_path),
                "-map",
                "0",
                "-map",
                "-0:s?",
                "-map",
                "1:0",
                "-c",
                "copy",
            ]
            + args
            + hevc_tag(ref, video)
            + [str(tmp)]
        )
    if ok and abs(media_duration(tmp) - media_duration(video)) <= 1.0:
        os.replace(tmp, video)
        return True
    if tmp.exists():
        tmp.unlink()
    if not ok:
        warn(f"couldn't add the telemetry track: {err}")
    return False


def hevc_tag(clip: Clip, out: Path) -> List[str]:
    if clip.vcodec == "hevc" and out.suffix.lower() in (".mp4", ".mov", ".m4v"):
        return ["-tag:v", "hvc1"]  # needed for QuickTime / Photos / iOS playback
    return []
