"""Inspect the runtime and report available footage."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__
from .cameras import CAMERA_ORDER, scan
from .common import fmt_time, human_dur, human_size, info
from .ffmpeg import install_hint, require_ffmpeg
from .gps import read_gps
from .trips import group_trips


def cmd_doctor(args) -> int:
    info(f"dashcam-toolkit {__version__}")
    info(
        f"Python      {platform.python_version()}  {'ok' if sys.version_info >= (3, 8) else 'too old: needs 3.8+'}"
    )
    good = True
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if path:
            r = subprocess.run([tool, "-version"], capture_output=True, text=True)
            first = r.stdout.splitlines()[0] if r.stdout else tool
            info(f"{tool:<11} ok  ({first.split(' Copyright')[0]})")
        else:
            info(f"{tool:<11} MISSING")
            good = False
    if not good:
        info(f"\nInstall ffmpeg with:  {install_hint()}")
        return 1
    info("\nAll set.")
    return 0


def cmd_scan(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, broken = scan(paths)
    if args.json or args.clips:
        # every clip's GPS gets listed: read them side by side (cached for the loops below)
        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
            list(pool.map(read_gps, clips))
    if args.json:
        out = []
        for c in clips:
            gps = read_gps(c)
            out.append(
                {
                    "path": str(c.path),
                    "start": c.start.isoformat(),
                    "end": c.end.isoformat(),
                    "duration_s": round(c.duration, 3),
                    "camera": c.camera,
                    "kind": c.kind,
                    "brand": c.profile,
                    "time_source": c.time_source,
                    "video": c.vcodec,
                    "resolution": c.resolution,
                    "fps": round(c.fps, 3),
                    "audio": c.audio is not None,
                    "gps_points": len(gps) if gps else 0,
                    "size": c.size,
                }
            )
        print(json.dumps({"clips": out, "broken": [str(c.path) for c in broken]}, indent=2))
        return 0
    if not clips:
        info("No readable dashcam videos found.")
        return 1
    total = sum(c.size for c in clips)
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    brands = sorted({c.profile for c in clips})
    info(
        f"Found {len(clips)} clip{'' if len(clips) == 1 else 's'} ({human_size(total)}) in {', '.join(str(p) for p in paths)}"
    )
    info(f"Camera brand (from file names): {', '.join(brands)}")
    info(f"Cameras: {', '.join(cams)}")
    info(f"Recorded: {clips[0].start:%Y-%m-%d %H:%M} to {max(c.end for c in clips):%Y-%m-%d %H:%M}")
    info("")
    for kind in ("normal", "event", "parking"):
        ks = [c for c in clips if c.kind == kind]
        if not ks:
            continue
        per_cam = ", ".join(
            f"{cam} {sum(1 for c in ks if c.camera == cam)}"
            for cam in cams
            if any(c.camera == cam for c in ks)
        )
        label = {"normal": "Normal recording", "event": "Emergency clips", "parking": "Parking clips"}[kind]
        info(
            f"  {label:<17} {len(ks):>4} clip{' ' if len(ks) == 1 else 's'}  ({per_cam}), {human_dur(sum(c.duration for c in ks) / max(1, len(set(c.camera for c in ks))))} of footage"
        )
    gps_cams = [cam for cam in cams if any(read_gps(c) for c in clips if c.camera == cam)]
    info("")
    info(
        f"GPS data:   {'yes, ' + ' and '.join(gps_cams) + ' camera' if gps_cams else 'none found in the files'}"
    )
    info(f"Audio:      {'yes' if any(c.audio for c in clips) else 'no'}")
    info(
        "Video:      "
        + ", ".join(sorted({f"{c.camera} {c.vcodec} {c.resolution} {c.fps:g} fps" for c in clips}))
    )
    sources = sorted({c.time_source for c in clips})
    info(f"Times from: {', '.join(sources)}")
    if "file modified time" in sources:
        info("            (some clips had no time in their name; their times may be off)")
    trips = group_trips(clips, args.gap)
    if trips:
        info(f"\nDrives ({len(trips)}, split where recording stops for more than {args.gap:g} min):")
        for t in trips:
            info(
                f"  {t.index:>3}  {t.label()}  {human_dur(t.duration):>9}  {'+'.join(t.cameras):<12} "
                f"{len(t.clips):>3} clips  {human_size(t.size)}"
            )
    if args.clips:
        info("\nClips:")
        for c in clips:
            gps = read_gps(c)
            info(
                f"  {fmt_time(c.start)}  {c.kind:<7} {c.camera:<8} {human_dur(c.duration):>7}  "
                f"{'gps' if gps else '   '}  {c.path.name}"
            )
    return 0
