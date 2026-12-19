"""Drive, moment, log, replay and diagnostic command handlers."""

from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Tuple

from . import jobs, pipeline
from .cameras import CAMERA_ORDER, Clip, scan
from .common import (
    default_out,
    die,
    dms,
    ensure_output_dir,
    file_stamp,
    fmt_time,
    human_dur,
    human_size,
    info,
    maps_link,
)
from .editing import clips_at, concat_files, extract_window, parse_when, snapshot
from .evidence import group_events
from .ffmpeg import media_duration, require_ffmpeg
from .gps import gps_for_window, track_distance_km, write_gpx
from .health import card_space, health_report, recording_hours
from .joining import join_drive
from .motion import Manoeuvre, all_gps, find_manoeuvres, gps_runs, mark_saved
from .replay import write_replay
from .sheets import nice_interval, write_sheets
from .telemetry import Timeline, add_telemetry, telemetry_srt
from .trips import group_trips, trip_gps


def cmd_trips(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    kinds = ("normal", "event", "parking") if args.all_kinds else ("normal",)
    trips = group_trips(clips, args.gap, kinds)
    if not trips:
        info(
            "No normal recordings found."
            + ("" if args.all_kinds else " Use --all-kinds to include emergency and parking clips.")
        )
        return 1
    cams = [args.camera] if args.camera != "all" else None
    info(f"{len(trips)} drive(s), split where recording stops for more than {args.gap:g} min:")
    for t in trips:
        gps = bool(trip_gps(t))
        info(
            f"  {t.index:>3}  {t.label()}  {human_dur(t.duration):>9}  {'+'.join(t.cameras):<12} "
            f"{len(t.clips):>3} clips  {human_size(t.size):>8}  {'GPS' if gps else ''}"
        )
    if args.list:
        return 0
    out_dir = pipeline.output_folder(args, paths, "trips")
    info(f"\nWriting to {out_dir}")
    failures = 0
    for i, t in enumerate(trips):
        jobs.progress(10 + 85 * i / len(trips), f"Joining drive {t.index}")
        trip_points = None if args.no_telemetry else trip_gps(t)
        for cam in cams or t.cameras:
            failures += join_drive(t, cam, out_dir, args.mute, trip_points)[1]
        if not args.no_gpx:
            pts = trip_gps(t)
            if pts:
                gpx = out_dir / f"{t.start:%Y-%m-%d_%H-%M}_to_{t.end:%H-%M}.gpx"
                if not gpx.exists():
                    write_gpx(pts, gpx, f"Drive {t.label()}")
                    info(f"  GPS   {gpx.name}  ({track_distance_km(pts):.1f} km, {len(pts)} points)")
    has_gps = any(trip_gps(t) for t in trips)
    if has_gps and not args.no_telemetry:
        info(
            "\nSpeed and position are in each video as a subtitle track: turn on subtitles in your player to see them."
        )
    if has_gps and not args.no_gpx:
        info(
            "Each drive's route is also saved as a .gpx file (for maps, Google Earth, Strava and similar)."
        )
    return 1 if failures else 0


def cmd_moment(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    when = parse_when(args.at, clips)
    ws = when - dt.timedelta(seconds=args.before)
    we = when + dt.timedelta(seconds=args.after)
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    if args.camera != "all":
        cams = [args.camera]
    out_dir = pipeline.output_folder(args, paths, "moments")
    info(f"Moment {fmt_time(when)}  (from {ws:%H:%M:%S} to {we:%H:%M:%S})")
    made = 0
    for i, cam in enumerate(cams):
        jobs.progress(15 + 80 * i / len(cams), f"Cutting {cam} footage")
        cclips = clips_at(clips, cam, ws, we)
        if not cclips:
            info(f"  {cam}: no footage at this time")
            continue
        out = out_dir / f"{file_stamp(when)}_{cam}{cclips[0].path.suffix.lower()}"
        files = [out] if args.no_snapshot else [out, out.with_suffix(".jpg")]
        with jobs.stage(f"moment-{cam}", *files) as render:
            if not render:
                made += 1
                continue
            ok, covered, used, timeline = extract_window(cclips, ws, we, out, args.mute)
            if ok:
                made += 1
                info(
                    f"  {cam}: {out.name}  ({human_dur(covered)} from {', '.join(c.path.name for c in used)})"
                )
                if not args.no_telemetry:
                    tele = gps_for_window(
                        clips, timeline[0][1], timeline[-1][1] + dt.timedelta(seconds=timeline[-1][2])
                    )
                    if tele and add_telemetry(out, used[0], telemetry_srt(timeline, tele)):
                        info("         telemetry: speed and position added as a subtitle track")
                if covered < (we - ws).total_seconds() - 2:
                    info(
                        f"         note: only {human_dur(covered)} of the {human_dur((we - ws).total_seconds())} asked for was recorded"
                    )
                if not args.no_snapshot:
                    src = next((c for c in used if c.start <= when <= c.end), used[0])
                    jpg = out.with_suffix(".jpg")
                    if snapshot(src, (when - src.start).total_seconds(), jpg):
                        info(f"         snapshot: {jpg.name}")
            else:
                info(f"  {cam}: FAILED")
    pts = gps_for_window(clips, when - dt.timedelta(seconds=1), when + dt.timedelta(seconds=1))
    if pts:
        p = min(pts, key=lambda p: abs((p.time - when).total_seconds()))
        info(
            f"\nAt that moment: {p.speed_kmh:.0f} km/h, heading {p.heading:.0f}°, at {dms(p.lon, 'E', 'W')}, "
            f"{dms(p.lat, 'N', 'S')}\n  {maps_link(p.lat, p.lon)}"
        )
    info(f"\nSaved in {out_dir}" if made else "")
    info(
        "Cuts are lossless, so each clip starts at the nearest keyframe at or before the requested time (dashcams: within ~1 s)."
    )
    return 0 if made else 1


def cmd_log(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    trips = group_trips(clips, args.gap)
    if not trips:
        info("No normal recordings found.")
        return 1
    rows = []
    for t in trips:
        pts = trip_gps(t)
        row = {
            "drive": t.index,
            "date": f"{t.start:%Y-%m-%d}",
            "start": f"{t.start:%H:%M}",
            "end": f"{t.end:%H:%M}",
            "duration_min": round(t.duration / 60, 1),
            "cameras": "+".join(t.cameras),
            "clips": len(t.clips),
            "size_gb": round(t.size / 1024**3, 2),
            "distance_km": "",
            "max_speed_kmh": "",
            "avg_speed_kmh": "",
            "start_lat": "",
            "start_lon": "",
            "end_lat": "",
            "end_lon": "",
            "start_map": "",
            "end_map": "",
        }
        if pts:
            dist = track_distance_km(pts)
            span = (pts[-1].time - pts[0].time).total_seconds() / 3600
            row.update(
                {
                    "distance_km": round(dist, 2),
                    "max_speed_kmh": round(max(p.speed_kmh for p in pts)),
                    "avg_speed_kmh": round(dist / span, 1) if span > 0 else "",
                    "start_lat": round(pts[0].lat, 6),
                    "start_lon": round(pts[0].lon, 6),
                    "end_lat": round(pts[-1].lat, 6),
                    "end_lon": round(pts[-1].lon, 6),
                    "start_map": maps_link(pts[0].lat, pts[0].lon),
                    "end_map": maps_link(pts[-1].lat, pts[-1].lon),
                }
            )
        rows.append(row)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    info(
        f"{'#':>3}  {'date':<10} {'time':<11} {'length':>9} {'distance':>9} {'max':>8} {'avg':>8}  cameras"
    )
    for r in rows:
        dist = f"{r['distance_km']:.1f} km" if r["distance_km"] != "" else "-"
        mx = f"{r['max_speed_kmh']} km/h" if r["max_speed_kmh"] != "" else "-"
        avg = f"{r['avg_speed_kmh']} km/h" if r["avg_speed_kmh"] != "" else "-"
        info(
            f"{r['drive']:>3}  {r['date']:<10} {r['start']}-{r['end']:<5} {human_dur(r['duration_min'] * 60):>9} "
            f"{dist:>9} {mx:>8} {avg:>8}  {r['cameras']}"
        )
    total_km = sum(r["distance_km"] for r in rows if r["distance_km"] != "")
    total_s = sum(r["duration_min"] for r in rows) * 60
    info(
        f"\nTotal: {len(rows)} drive(s), {human_dur(total_s)}"
        + (f", {total_km:.1f} km" if total_km else "")
    )
    if not any(r["distance_km"] != "" for r in rows):
        info("No GPS data in these files, so distance and speed are missing.")
    out = (
        Path(args.csv).expanduser()
        if args.csv
        else ensure_output_dir(default_out(paths, "logs")) / "drive-log.csv"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    info(f"Saved: {out}")
    return 0


def cmd_nearmiss(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths, quiet=args.json)
    if not clips:
        die("no readable dashcam videos found")
    points = all_gps(clips)
    if not points:
        info(
            "No GPS track found in this footage. Finding near misses needs a camera that records GPS into its "
            "videos (70mai cameras are supported; for others, see references/formats.md)."
        )
        return 1
    found, peak = find_manoeuvres(points, args.brake_g, args.accel_g, args.turn_g)
    mark_saved(found, clips)
    if args.json:
        print(
            json.dumps(
                {
                    "thresholds_g": {
                        "braking": args.brake_g,
                        "acceleration": args.accel_g,
                        "turning": args.turn_g,
                    },
                    "strongest_g": {k: round(v, 3) for k, (v, _) in peak.items()},
                    "moments": [m.to_dict() for m in found],
                },
                indent=2,
            )
        )
        return 0
    span = sum((r[-1].time - r[0].time).total_seconds() for r in gps_runs(points))
    info(
        f"Checked {human_dur(span)} of GPS track ({track_distance_km(points):.1f} km) for hard braking "
        f"(>= {args.brake_g:.2f} g), sharp acceleration (>= {args.accel_g:.2f} g) and sharp turns or swerves "
        f"(>= {args.turn_g:.2f} g)."
    )
    if found:
        info(f"\n{len(found)} moment(s), strongest first:")
        for k, m in enumerate(found, 1):
            saved = f"saved by the camera ({m.saved_by})" if m.saved_by else "NOT saved by the camera"
            info(f"  {k:>3}  {fmt_time(m.time)}  {m.label}")
            info(f"       {saved}; at {m.lat:.5f},{m.lon:.5f}  {maps_link(m.lat, m.lon)}")
    else:
        info("\nNothing that strong was found.")
    names = {"braking": "braking", "acceleration": "acceleration", "turning": "turning"}
    info(
        "Strongest of each: "
        + ", ".join(
            f"{names[k]} {v:.2f} g" + (f" ({t:%H:%M:%S})" if t else "") for k, (v, t) in peak.items()
        )
        + ("" if found else ". Lower --brake-g, --accel-g or --turn-g to see milder moments.")
    )
    info(
        "Forces come from the GPS speed and heading (once a second) averaged over 2 seconds, so a short jolt "
        "reads lower than the camera's G-sensor would show."
    )
    if not found or not (args.clips or args.reel):
        if found:
            info(
                "\nUse --clips to cut each moment out (lossless), or --reel to also join them into one video."
            )
        return 0

    out_dir = pipeline.output_folder(args, paths, "near-misses")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    if args.camera != "all":
        cams = [args.camera]
    info(f"\nCutting {args.before:g} s before to {args.after:g} s after each moment into {out_dir}")
    reel: Dict[str, List[Tuple[Path, Timeline, Clip, Manoeuvre]]] = {}
    failed = 0
    for i, m in enumerate(sorted(found, key=lambda m: m.time)):
        jobs.progress(10 + 75 * i / len(found), f"Cutting moment {i + 1}/{len(found)}")
        ws, we = m.time - dt.timedelta(seconds=args.before), m.time + dt.timedelta(seconds=args.after)
        note = [(m.start - dt.timedelta(seconds=1), m.end + dt.timedelta(seconds=1), m.label)]
        for cam in cams:
            cclips = clips_at(clips, cam, ws, we)
            if not cclips:
                continue
            out = out_dir / f"{file_stamp(m.time)}_{m.slug}_{cam}{cclips[0].path.suffix.lower()}"
            ok, covered, used, timeline = extract_window(cclips, ws, we, out, mute=args.mute)
            if not ok:
                failed += 1
                info(f"  FAIL  {out.name}")
                continue
            add_telemetry(out, used[0], telemetry_srt(timeline, points, note))
            reel.setdefault(cam, []).append((out, timeline, used[0], m))
            info(f"  {out.name}  ({human_dur(covered)})")
    if args.reel:
        for cam, items in reel.items():
            first, last = items[0][3].time, items[-1][3].time
            name = f"near-misses_{first:%Y-%m-%d}" + (
                f"_to_{last:%Y-%m-%d}" if last.date() != first.date() else ""
            )
            out = out_dir / f"{name}_{cam}{items[0][0].suffix}"
            timeline: Timeline = []
            notes = []
            offset = 0.0
            for f, tl, _, m in items:
                timeline += [(offset + off, start, d) for off, start, d in tl]
                offset += media_duration(f)
                notes.append((m.start - dt.timedelta(seconds=1), m.end + dt.timedelta(seconds=1), m.label))
            srt = telemetry_srt(timeline, points, notes)
            if concat_files([f for f, _, _, _ in items], items[0][2], out, args.mute, offset, srt=srt):
                info(f"  reel  {out.name}  ({len(items)} moments, {human_dur(offset)})")
            else:
                failed += 1
                info(f"  FAIL  {out.name} (the clips couldn't be joined; they're still saved one by one)")
    info("Each clip has the speed, position and what happened as a subtitle track.")
    return 1 if failed else 0


def cmd_sheet(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths, quiet=args.json)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    mine = [c for c in clips if c.camera == cam]
    if not mine:
        die(f"no {cam} camera footage here (cameras found: {', '.join(cams)})")
    start = parse_when(args.start, clips) if args.start else min(c.start for c in mine)
    end = parse_when(args.end, clips) if args.end else max(c.end for c in mine)
    if end <= start:
        die("--to must be after --from")
    # One set of sheets per drive, so a sheet never mixes two drives.
    drives = [
        t
        for t in group_trips(mine, args.gap, ("normal", "event", "parking"))
        if t.end > start and t.start < end
    ]
    if not drives:
        die("no footage in that time range")
    per_sheet = args.cols * args.rows
    covered = sum((min(t.end, end) - max(t.start, start)).total_seconds() for t in drives)
    every = args.every or nice_interval(covered, per_sheet)
    out_dir = pipeline.output_folder(args, paths, "sheets")
    # only the clips these sheets show: reading GPS from a card takes about half a second per clip
    pad = dt.timedelta(seconds=5)
    gps = all_gps([c for c in clips if c.end > start - pad and c.start < end + pad])
    by_sec = {p.time.replace(microsecond=0): p for p in gps}
    sheets = []
    for i, t in enumerate(drives):
        jobs.progress(10 + 85 * i / len(drives), f"Contact sheets {i + 1}/{len(drives)}")
        sheets += write_sheets(
            mine,
            cam,
            max(t.start, start),
            min(t.end, end),
            every,
            args.cols,
            args.rows,
            args.tile_width,
            by_sec,
            out_dir,
            quiet=args.json,
        )
    if args.json:
        print(json.dumps(sheets, indent=2))
        return 0
    info(
        f"\n{len(sheets)} sheet(s). Each picture is labelled with the dashcam time"
        + (" and GPS speed." if gps else ".")
    )
    info(
        "To look closer, run again with --from/--to around a time and a smaller --every (e.g. 1); "
        'then cut the moment with: dashcam.py moment PATH --at "YYYY-MM-DD HH:MM:SS"'
    )
    return 0


def cmd_replay(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    lo = parse_when(args.start, clips) if args.start else None
    hi = parse_when(args.end, clips) if args.end else None
    if lo and hi and hi <= lo:
        die("--to must be after --from")
    trips = group_trips(clips, args.gap, ("normal",))
    if args.drive:
        trips = [t for t in trips if t.index in args.drive]
    trips = [t for t in trips if (lo is None or t.end > lo) and (hi is None or t.start < hi)]
    hide = dt.timedelta(minutes=max(0.0, args.hide_ends or 0.0))
    out_dir = pipeline.output_folder(args, paths, "trips")
    cams = None if args.camera == "all" else [args.camera]
    failures = made_pages = 0
    for i, t in enumerate(trips):
        jobs.progress(10 + 85 * i / len(trips), f"Replay {i + 1}/{len(trips)}")
        ws = max([t.start + hide] + ([lo] if lo else []))
        we = min([t.end - hide] + ([hi] if hi else []))
        if (we - ws).total_seconds() < 2:
            info(f"Drive {t.index}: {t.label()} is too short to replay after trimming it")
            continue
        whole = ws == t.start and we == t.end
        pts = [p for p in trip_gps(t) if ws <= p.time <= we]
        if not pts:
            info(
                f"Drive {t.index}: {t.label()} has no GPS track"
                + ("" if whole else " in that time")
                + ", skipped"
            )
            continue
        info(
            f"Drive {t.index}: {t.label()} ({human_dur(t.duration)})"
            + ("" if whole else f", from {ws:%H:%M:%S} to {we:%H:%M:%S}")
        )
        videos = []
        for cam in cams or t.cameras:
            made, f = join_drive(
                t,
                cam,
                out_dir,
                args.share,
                pts,
                None if whole else ws,
                None if whole else we,
                share=args.share,
            )
            failures += f
            videos += [(cam, path, tl) for path, tl in made]
        found, _ = find_manoeuvres(pts)
        mark_saved(found, clips)
        groups = [g for g in group_events(clips) if ws <= g[0].trigger <= we]
        stem = (
            f"{t.start:%Y-%m-%d_%H-%M}_to_{t.end:%H-%M}"
            if whole
            else f"{ws:%Y-%m-%d_%H-%M-%S}_to_{we:%H-%M-%S}"
        )
        page = out_dir / f"{stem}_replay{'_share' if args.share else ''}.html"
        title = args.title or f"Drive {ws:%d %b %Y, %H:%M}-{we:%H:%M}"
        write_replay(
            page,
            title,
            ws,
            (we - ws).total_seconds(),
            pts,
            videos,
            found,
            [g[0] for g in groups],
            tiles=not args.no_map,
        )
        made_pages += 1
        info(f"  page  {page}")
        info(
            f"        {len(pts)} GPS points, {len(found)} near-miss moment(s), {len(groups)} emergency clip(s)"
        )
    if not made_pages:
        info(
            "No drives with a GPS track found"
            + (" in that time" if lo or hi else "")
            + ". The replay page needs "
            "normal recordings from a camera that saves GPS in its videos (70mai is supported)."
        )
        return 1
    if args.share:
        info(
            "\nThe page and its videos play in any browser. The videos have no audio, GPS track or metadata, but the "
            "page itself shows the route: publish it only if you're happy for people to see where you drove."
        )
    else:
        info(
            "\nOpen the .html file in a browser (Safari plays HEVC dashcam video best; --share makes videos any "
            "browser plays). Keep it in the same folder as the videos."
        )
    info(
        "The map loads tiles from Esri, so it needs the internet; without it the route is drawn on its own."
        if not args.no_map
        else "Map tiles are off: the route is drawn on its own."
    )
    return 1 if failures else 0


def cmd_health(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, broken = scan(paths, quiet=True)
    if not clips and not broken:
        die("no dashcam videos found")
    now = dt.datetime.now()
    if not args.json:
        info(f"Checking {len(clips) + len(broken)} clip(s) in {', '.join(str(p) for p in paths)} ...")
    findings, stats = health_report(clips, broken, args.gap, args.deep, now)
    vol, total, free = card_space(paths[0], args.card_size)
    per_hour = sum(stats["bytes_per_hour"].values())
    hours = recording_hours(total, per_hour)
    problems = [f for f in findings if f.status == "problem"]
    checks = [f for f in findings if f.status == "check"]
    if args.json:
        print(
            json.dumps(
                {
                    "findings": [f.to_dict() for f in findings],
                    "stats": stats,
                    "card": {
                        "path": str(vol) if vol else None,
                        "size_bytes": total,
                        "free_bytes": free,
                        "hours_of_driving": round(hours, 1) if hours else None,
                    },
                    "verdict": "problem" if problems else "check" if checks else "ok",
                },
                indent=2,
                default=str,
            )
        )
        return 0

    span = ""
    if stats["oldest"]:
        span = f", {stats['oldest']:%Y-%m-%d %H:%M} to {stats['newest']:%Y-%m-%d %H:%M}"
    info(f"  {stats['clips']} readable clip(s), {human_size(stats['size_bytes'])}{span}\n")
    label = {"ok": "[ok]     ", "check": "[check]  ", "problem": "[PROBLEM]"}
    for f in findings:
        info(f"  {label[f.status]} {f.title}")
        for d in f.details:
            info(f"              {d}")
    info("")
    if per_hour:
        parts = ", ".join(f"{cam} {v / 1e9:.1f} GB/h" for cam, v in stats["bytes_per_hour"].items())
        info(f"Recording uses about {per_hour / 1e9:.1f} GB per hour of driving ({parts}).")
    if total:
        where = f"Card ({vol}): " if vol else "Card: "
        info(
            f"{where}{total / 1e9:.0f} GB"
            + (f", {human_size(free)} free" if free is not None else "")
            + (
                f". It holds about {hours:.1f} hours of driving before the oldest footage is overwritten "
                "(less if the camera sets space aside for emergency and parking clips)."
                if hours
                else "."
            )
        )
        if free is not None and total and free < 0.05 * total and stats["oldest_normal"]:
            info(
                f"The card is full, so the camera is recording over the oldest footage: anything before "
                f"{stats['oldest_normal']:%Y-%m-%d %H:%M} is already gone."
            )
    elif per_hour:
        info("Give the card's size (e.g. --card-size 64) to see how many hours of driving it holds.")
    if stats["oldest"]:
        age = (now - stats["oldest"]).days
        info(
            f"Oldest footage here: {stats['oldest']:%Y-%m-%d %H:%M} ({age} day{'s' if age != 1 else ''} ago)."
            + (
                f" Oldest normal recording: {stats['oldest_normal']:%Y-%m-%d %H:%M}."
                if stats["oldest_normal"] and stats["oldest_normal"] != stats["oldest"]
                else ""
            )
        )
    info("")
    if not problems and not checks:
        info("Verdict: all good.")
    else:
        bits = ([f"{len(problems)} problem(s)"] if problems else []) + (
            [f"{len(checks)} thing(s) to check"] if checks else []
        )
        info("Verdict: " + ", ".join(bits) + ".")
        titles = " ".join(f.title for f in problems + checks)
        if any(w in titles for w in ("can't be read", "gap", "damaged", "cut short")):
            info(
                "  Gaps while driving, clips cut short and unreadable clips can mean a slow or failing card (or the "
                "camera was busy, e.g. playing footage back in its app). If it keeps happening, back up the footage, "
                "format the card in the camera, and use a high-endurance card (U3/V30)."
            )
        if "clock" in titles:
            info(
                "  Set the camera's clock in its app or menu. Wrong times make footage hard to find and weaker as "
                "evidence."
            )
    return 0
