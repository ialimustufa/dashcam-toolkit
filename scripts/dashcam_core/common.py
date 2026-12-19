"""User messages, formatting, output directories and timeline operations."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from typing import List, NoReturn, Sequence, Tuple

OUTPUT_DIR_NAME = "dashcam-output"  # default output folder; never scanned as footage
OUTPUT_MARKER = ".dashcam-output"  # marker file placed in every output folder we create


def info(msg: str = "") -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"warning: {msg}", file=sys.stderr, flush=True)


class DashcamError(Exception):
    """An actionable media or input error. Only the CLI chooses an exit code."""


def die(msg: str) -> NoReturn:
    raise DashcamError(msg)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_dur(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 10 and seconds % 60:
        return f"{minutes} min {seconds % 60} s"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def fmt_time(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def file_stamp(t: dt.datetime, seconds: bool = True) -> str:
    return t.strftime("%Y-%m-%d_%H-%M-%S" if seconds else "%Y-%m-%d_%H-%M")


def dms(value: float, pos: str, neg: str) -> str:
    """Degrees and decimal minutes, like the dashcam's own stamp: 0°7.476'W."""
    hemi = pos if value >= 0 else neg
    value = abs(value)
    deg = int(value)
    return f"{deg}°{(value - deg) * 60:.3f}'{hemi}"


def maps_link(lat: float, lon: float) -> str:
    return f"https://maps.google.com/?q={lat:.6f},{lon:.6f}"


def ensure_output_dir(path: Path) -> Path:
    """Create an output folder and mark it, so `scan` never treats our own output as footage."""
    path.mkdir(parents=True, exist_ok=True)
    anchor = next((p for p in [path, *path.parents] if p.name == OUTPUT_DIR_NAME), path)
    marker = anchor / OUTPUT_MARKER
    if not marker.exists():
        try:
            marker.write_text(
                "Created by dashcam-toolkit. Folders with this file are not scanned as footage.\n"
            )
        except OSError:
            pass
    return path


def default_out(paths: Sequence[Path], sub: str) -> Path:
    base = (paths[0] if paths[0].is_dir() else paths[0].parent).resolve()
    # Working on our own output (e.g. making a private copy of a moment): stay in that dashcam-output folder.
    existing = next((p for p in [base, *base.parents] if p.name == OUTPUT_DIR_NAME), None)
    return (existing or base / OUTPUT_DIR_NAME) / sub


def subtract(spans: List[Tuple[dt.datetime, dt.datetime]], cut: Tuple[dt.datetime, dt.datetime]):
    out = []
    for a, b in spans:
        if cut[1] <= a or cut[0] >= b:
            out.append((a, b))
            continue
        if cut[0] > a:
            out.append((a, cut[0]))
        if cut[1] < b:
            out.append((cut[1], b))
    return out
