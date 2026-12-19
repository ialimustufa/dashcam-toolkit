"""Organise emergency events and verified incident packs."""

from __future__ import annotations

import datetime as dt
import shutil
from pathlib import Path
from typing import List, Sequence

from . import __version__
from .cameras import CAMERA_ORDER, Clip, scan
from .common import (
    OUTPUT_MARKER,
    default_out,
    die,
    dms,
    ensure_output_dir,
    file_stamp,
    fmt_time,
    human_dur,
    info,
    maps_link,
    warn,
)
from .copying import (
    append_checksums,
    cleanup_copies,
    copy_name,
    sha256_file,
    verified_copy,
)
from .editing import clips_at, extract_window, parse_when, snapshot
from .ffmpeg import require_ffmpeg
from .gps import gps_for_window, speed_range, write_gpx


def group_events(clips: Sequence[Clip]) -> List[List[Clip]]:
    evs = sorted((c for c in clips if c.kind == "event"), key=lambda c: c.trigger)
    groups: List[List[Clip]] = []
    for c in evs:
        if groups and abs((c.trigger - groups[-1][0].trigger).total_seconds()) <= 3:
            groups[-1].append(c)
        else:
            groups.append([c])
    return groups


def cmd_events(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    groups = group_events(clips)
    if not groups:
        info(
            "No emergency clips found. They're recognised by their name (e.g. 70mai 'EV...') or by a folder "
            "named Event, Emergency, EMR, Locked, RO or Protected."
        )
        return 0
    info(f"{len(groups)} emergency clip(s):")
    for k, g in enumerate(groups, 1):
        g.sort(key=lambda c: CAMERA_ORDER.get(c.camera, 9))
        pts = gps_for_window(g, min(c.start for c in g), max(c.end for c in g))
        line = f"  {k:>3}  {fmt_time(g[0].trigger)}  {'+'.join(c.camera for c in g):<12} {human_dur(max(c.duration for c in g)):>6}"
        if pts:
            speeds = [p.speed_kmh for p in pts]
            near = min(pts, key=lambda p: abs((p.time - g[0].trigger).total_seconds()))
            line += f"  {speed_range(speeds, '-')}  at {near.lat:.5f},{near.lon:.5f}"
        info(line)
        for c in g:
            info(f"         {c.path}")
    if args.collect:
        out_dir = ensure_output_dir(
            Path(args.out).expanduser() if args.out else default_out(paths, "events")
        )
        failed = 0
        for g in groups:
            folder = out_dir / file_stamp(g[0].trigger)
            cleanup_copies(folder)
            entries = []
            for c in g:
                dst = folder / copy_name(c, g)
                if dst.exists() and dst.stat().st_size == c.size:
                    continue
                ok, digest = verified_copy(c.path, dst)
                if ok:
                    entries.append((digest, dst.name))
                else:
                    failed += 1
            if entries:
                append_checksums(folder / "SHA256SUMS", entries)
        info(
            f"\nCopied into {out_dir} (one folder per event, verified"
            + (f"; {failed} failed)" if failed else ")")
        )
        return 1 if failed else 0
    info("\nUse --collect to copy them into one folder per event.")
    return 0


def cmd_pack(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    when = parse_when(args.at, clips)
    ws = when - dt.timedelta(seconds=args.before)
    we = when + dt.timedelta(seconds=args.after)
    base = Path(args.out).expanduser() if args.out else default_out(paths, "incidents")
    folder = ensure_output_dir(base) / f"incident_{file_stamp(when)}"
    cleanup_copies(folder / "originals")
    if folder.exists() and any(folder.iterdir()):
        die(f"{folder} already exists; remove it or use --out")
    (folder / "originals").mkdir(parents=True, exist_ok=True)
    info(f"Building evidence pack for {fmt_time(when)} in {folder}")

    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    rows, originals, notes = [], [], []
    for cam in cams:
        cclips = clips_at(clips, cam, ws, we)
        if not cclips:
            continue
        out = folder / f"clip_{cam}{cclips[0].path.suffix.lower()}"
        ok, covered, used, _ = extract_window(cclips, ws, we, out, mute=False)
        if ok:
            rows.append((out.name, cam, covered, used))
            info(f"  clip      {out.name}  ({human_dur(covered)})")
            src = next((c for c in used if c.start <= when <= c.end), used[0])
            if not (folder / "snapshot.jpg").exists() and snapshot(
                src, (when - src.start).total_seconds(), folder / "snapshot.jpg"
            ):
                info(f"  snapshot  snapshot.jpg ({cam} camera)")
        for c in used:
            if c not in originals:
                originals.append(c)
    if not rows:
        die("no footage covers that time")
    copy_failed = 0
    for c in originals:
        name = copy_name(c, originals)
        ok, _ = verified_copy(c.path, folder / "originals" / name)
        info(f"  original  originals/{name}  ({'verified copy' if ok else 'COPY FAILED'})")
        if not ok:
            copy_failed += 1
            notes.append(f"Copying {c.path.name} failed.")
        if c.audio is None:
            notes.append(
                f"{c.path.name} has no audio track; it may have been edited before this pack was made."
            )

    pts = gps_for_window(clips, ws, we)
    at = min(pts, key=lambda p: abs((p.time - when).total_seconds())) if pts else None
    if pts:
        write_gpx(pts, folder / "route.gpx", f"Incident {fmt_time(when)}")
        info("  route     route.gpx")

    # Checksums for everything in the pack, so anyone can confirm nothing changed afterwards.
    entries = []
    for f in sorted(folder.rglob("*")):
        if f.is_file() and f.name not in ("SHA256SUMS", OUTPUT_MARKER) and not f.name.startswith("."):
            entries.append((sha256_file(f), str(f.relative_to(folder))))
    hashes = dict((rel, d) for d, rel in entries)

    r = [f"# Incident report: {when:%d %B %Y, %H:%M:%S}", ""]
    if args.note:
        r += [f"> {args.note}", ""]
    r += [
        "## Summary",
        "",
        "| | |",
        "|---|---|",
        f"| Date and time | {fmt_time(when)} (dashcam clock, local time) |",
        f"| Footage in this pack | {ws:%H:%M:%S} to {we:%H:%M:%S} ({human_dur((we - ws).total_seconds())}) |",
    ]
    if at:
        r += [
            f"| Location | {at.lat:.6f}, {at.lon:.6f} ({dms(at.lat, 'N', 'S')}, {dms(at.lon, 'E', 'W')}) |",
            f"| Map | {maps_link(at.lat, at.lon)} |",
            f"| Speed at that moment | {at.speed_kmh:.0f} km/h, heading {at.heading:.0f}° |",
            f"| Speed in this footage | {speed_range([p.speed_kmh for p in pts], ' to ')} |",
        ]
    else:
        r += ["| Location / speed | not available (no GPS data in these files) |"]
    r += ["", "## Clips", "", "| File | Camera | Length | Cut from |", "|---|---|---|---|"]
    for name, cam, covered, used in rows:
        r.append(f"| {name} | {cam} | {human_dur(covered)} | {', '.join(c.path.name for c in used)} |")
    r += [
        "",
        "The clips are cut without re-encoding: the picture is exactly as the camera recorded it. "
        "Each clip starts at the nearest keyframe (within about a second) before the requested time.",
        "",
        "## Original files",
        "",
        "Unmodified, byte-for-byte copies of the camera's files.",
        "",
        "| File | Camera | Recorded | SHA-256 |",
        "|---|---|---|---|",
    ]
    for c in originals:
        rel = f"originals/{copy_name(c, originals)}"
        r.append(
            f"| {rel} | {c.camera} | {fmt_time(c.start)} to {c.end:%H:%M:%S} | `{hashes.get(rel, '')}` |"
        )
    r += [
        "",
        "## How to check nothing was changed",
        "",
        "The `SHA256SUMS` file lists a fingerprint of every file in this pack. In a terminal, in this folder, run:",
        "",
        "```",
        "shasum -a 256 -c SHA256SUMS",
        "```",
        "",
        "Every line should end in `OK`. Any change to a file, however small, makes its line fail.",
        "",
    ]
    if notes:
        r += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]
    r += [
        f"_Made with dashcam-toolkit {__version__} on {dt.datetime.now():%Y-%m-%d %H:%M}. "
        "Times come from the dashcam's clock, which may differ slightly from the real time._",
        "",
    ]
    (folder / "report.md").write_text("\n".join(r), encoding="utf-8")
    entries.append((sha256_file(folder / "report.md"), "report.md"))
    (folder / "SHA256SUMS").write_text(
        "".join(f"{d}  {rel}\n" for d, rel in sorted(entries, key=lambda e: e[1])), encoding="utf-8"
    )
    info("  report    report.md")
    info("  checksums SHA256SUMS")
    if args.zip:
        archive = shutil.make_archive(str(folder), "zip", root_dir=folder.parent, base_dir=folder.name)
        info(f"  zip       {Path(archive).name}")
    if copy_failed:
        warn(f"{copy_failed} original file(s) couldn't be copied; the pack is incomplete")
        return 1
    info(f"\nDone. Pack is in {folder}")
    return 0
