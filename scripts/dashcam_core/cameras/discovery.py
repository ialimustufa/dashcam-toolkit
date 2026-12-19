"""Discover recordings and probe them concurrently."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Sequence

from ..common import OUTPUT_DIR_NAME, OUTPUT_MARKER, die, warn
from .model import CAMERA_ORDER, VIDEO_EXTS, Clip
from .profiles import parse_clip


def iter_videos(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() in VIDEO_EXTS else []
    found = []
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not d.startswith(".")
            and d != OUTPUT_DIR_NAME
            and not (Path(dirpath) / d / OUTPUT_MARKER).exists()
        )
        for fn in sorted(filenames):
            if fn.startswith(".") or Path(fn).suffix.lower() not in VIDEO_EXTS:
                continue
            found.append(Path(dirpath) / fn)
    return found


def scan(paths: Sequence[Path], quiet: bool = False) -> tuple[list[Clip], list[Clip]]:
    """Return (good clips sorted by time, broken clips)."""
    clips: list[Clip] = []
    for p in paths:
        if not p.exists():
            die(f"not found: {p}")
        clips += [parse_clip(f) for f in iter_videos(p)]
    # ffprobe every clip in parallel; dashcam folders can hold hundreds of files.
    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
        list(pool.map(lambda c: c.meta, clips))
    good = [c for c in clips if c.ok]
    broken = [c for c in clips if not c.ok]
    if broken and not quiet:
        warn(
            f"{len(broken)} file(s) couldn't be read and were skipped (often the last clip before the "
            f"power was cut): "
            + ", ".join(c.path.name for c in broken[:5])
            + (" ..." if len(broken) > 5 else "")
        )
    good.sort(key=lambda c: (c.start, CAMERA_ORDER.get(c.camera, 9), c.path.name))
    return good, broken
