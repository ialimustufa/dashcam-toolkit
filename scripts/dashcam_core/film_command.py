"""Sequence road-trip film production and audio mixing."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import List

from . import jobs, pipeline
from .cameras import CAMERA_ORDER, Clip, scan
from .common import (
    die,
    human_dur,
    human_size,
    info,
    subtract,
    warn,
)
from .drawing import drawable, slugify
from .editing import coverage, parse_when
from .ffmpeg import (
    FILM_FPS,
    concat_escape,
    film_encoder,
    frame_filter,
    media_duration,
    require_ffmpeg,
    run_ffmpeg,
)
from .film import (
    Piece,
    footage_pieces,
    keyframe_interval,
    long_stops,
    parse_keep,
    render_piece,
    render_route,
    render_still,
    title_card,
)
from .gps import gps_for_window, track_distance_km
from .trips import group_trips


def cmd_film(args) -> int:
    require_ffmpeg()
    music = Path(args.music).expanduser() if args.music else None
    if music and not music.is_file():
        die(f"music file not found: {music}")
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    drives = group_trips(clips, args.gap)
    if args.drive:
        drives = [t for t in drives if t.index in args.drive]
    if not drives:
        die("no drives match")
    driving = [c for t in drives for c in t.clips]  # a time without a date means a day with these drives
    lo = parse_when(args.start, driving) if args.start else None
    hi = parse_when(args.end, driving) if args.end else None
    if lo and hi and hi <= lo:
        die("--to must be after --from")
    windows = []
    for t in drives:
        a, b = max(t.start, lo) if lo else t.start, min(t.end, hi) if hi else t.end
        if b > a and t.camera_clips(cam):
            windows.append((t, a, b))
    if not windows:
        die(f"no normal recording from the {cam} camera in that range to make a film from")
    cover = coverage([c for t, _, _ in windows for c in t.camera_clips(cam)])
    mine = [c for c, _, _ in cover]
    keeps = sorted(parse_keep(k, [c for t, _, _ in windows for c in t.clips]) for k in (args.keep or []))
    points = [p for _, a, b in windows for p in gps_for_window(clips, a, b)]

    def covered(a: dt.datetime, b: dt.datetime) -> float:
        return sum(
            max(
                0.0,
                (
                    min(c.start + dt.timedelta(seconds=t1), b) - max(c.start + dt.timedelta(seconds=t0), a)
                ).total_seconds(),
            )
            for c, t0, t1 in cover
        )

    # Plan: timelapse for the drives, real time for the kept moments, a card when a later drive starts.
    plan: List[tuple] = []
    used_keeps = set()
    stops = [] if args.keep_stops else long_stops(points, 60)
    skipped_stops = 0.0
    for n, (t, a, b) in enumerate(windows):
        if n and (a - windows[n - 1][2]).total_seconds() >= 30 * 60:
            plan.append(("card", a, a))
        spans = [(a, b)]
        inside = [(ks, ke) for ks, ke in keeps if ke > a and ks < b]
        for ks, ke in inside:
            spans = subtract(spans, (ks, ke))
            used_keeps.add((ks, ke))
        for s in stops:
            before = sum(covered(x, y) for x, y in spans)
            spans = subtract(spans, s)
            skipped_stops += before - sum(covered(x, y) for x, y in spans)
        items = [("tl", x, y) for x, y in spans] + [("rt", max(ks, a), min(ke, b)) for ks, ke in inside]
        plan += sorted(items, key=lambda it: it[1])
    for k in keeps:
        if k not in used_keeps:
            warn(f"--keep {k[0]:%Y-%m-%d %H:%M:%S} isn't inside the drives being filmed; left out")
    tl = sum(covered(x, y) for kind, x, y in plan if kind == "tl")
    rt = sum(covered(x, y) for kind, x, y in plan if kind == "rt")
    title_s, card_s = 4.0, 2.0
    route_s = 5.0 if len(points) > 1 else 0.0
    budget = args.length - title_s - route_s - rt - card_s * sum(1 for p in plan if p[0] == "card")
    if tl and budget < 10:
        warn(
            f"--length {args.length:g} leaves under 10 s for the drive itself"
            + (f" after the kept moments ({human_dur(rt)})" if rt else "")
            + "; the film will be longer"
        )
        budget = 10
    factor = max(1.0, tl / budget) if tl else 1.0

    # Title card text.
    first, last = windows[0][1], windows[-1][2]
    days = (
        f"{first:%d %b %Y}"
        if first.date() == last.date()
        else (
            f"{first:%d}-{last:%d %b %Y}"
            if (first.year, first.month) == (last.year, last.month)
            else f"{first:%d %b} - {last:%d %b %Y}"
        )
    )
    title = drawable(args.title or "") or ("Road trip" if first.date() != last.date() else "Drive")
    driving = sum((b - a).total_seconds() for _, a, b in windows)
    stat = (
        [
            f"{track_distance_km(points):.0f} km"
            if track_distance_km(points) >= 10
            else f"{track_distance_km(points):.1f} km"
        ]
        if points
        else []
    )
    stat += [human_dur(driving)] + ([f"top {max(p.speed_kmh for p in points):.0f} km/h"] if points else [])
    lines = [
        "   ".join(stat),
        days.upper() + (f"   {first:%H:%M}-{last:%H:%M}" if first.date() == last.date() else ""),
    ]

    ref = mine[0].video or {}
    src_w, src_h = int(ref.get("width") or 1920), int(ref.get("height") or 1080)
    H = min(1080, src_h // 2 * 2)
    if args.frame == "16:9":
        W = int(round(H * 16 / 9 / 2)) * 2
    else:
        W = int(round(H * src_w / src_h / 2)) * 2

    def vf(c: Clip) -> str:  # per clip: a camera's resolution setting can change between drives
        size = c.video or {}
        return frame_filter(
            int(size.get("width") or src_w),
            int(size.get("height") or src_h),
            W,
            H,
            keep_stamp=args.frame == "full",
        )

    gop = keyframe_interval(mine[0])

    out_dir = pipeline.output_folder(args, paths, "films")
    out = out_dir / f"{first:%Y-%m-%d}_{slugify(title)}.mp4"
    n = 2
    while out.exists():
        out = out_dir / f"{first:%Y-%m-%d}_{slugify(title)}-{n}.mp4"
        n += 1
    info(f"Making a film of {len(windows)} drive(s), {human_dur(driving)}, from the {cam} camera")
    if skipped_stops >= 1:
        info(f"  leaving out {human_dur(skipped_stops)} of standing still (--keep-stops to keep it)")
    info(
        f"  timelapse at {factor:.0f}x"
        + (f", plus {len(used_keeps)} moment(s) in real time ({human_dur(rt)})" if used_keeps else "")
        + "; this re-encodes the video"
    )
    with jobs.workspace(out_dir, prefix=".film-") as tdir:
        td = Path(tdir)
        parts: List[Path] = []
        if render_still(title_card(W, H, title.upper(), lines), title_s, td / "a_title.mp4"):
            parts.append(td / "a_title.mp4")
        slots: List[List[Piece]] = []
        for k, (kind, a, b) in enumerate(plan):
            if kind == "card":
                cv = title_card(W, H, f"{a:%d %b}".upper(), [f"{a:%H:%M}"])
                p = td / f"b_{k:04d}_card.mp4"
                slots.append([Piece(mine[0], 0, 0, 0, p)] if render_still(cv, card_s, p) else [])
                continue
            f = 1.0 if kind == "rt" else factor
            what = "real time" if kind == "rt" else f"{f:.0f}x"
            info(f"  {a:%H:%M:%S}-{b:%H:%M:%S}  {what}  ({human_dur(covered(a, b))} of footage)")
            slots.append(footage_pieces(cover, a, b, f, td, f"c_{k:04d}"))
        todo = [pc for slot in slots for pc in slot if pc.factor]
        info(f"  rendering {len(todo)} piece(s) ...")
        results = pipeline.pieces(todo, lambda pc: render_piece(pc, vf(pc.clip), gop), until=72)
        done = {id(pc): ok for pc, ok in zip(todo, results)}
        parts += [pc.out for slot in slots for pc in slot if not pc.factor or done.get(id(pc))]
        if route_s:
            header = f"{lines[0]}".upper()
            if render_route(points, W, H, header, td / "z_route.mp4"):
                parts.append(td / "z_route.mp4")
        if not parts:
            die("nothing could be rendered")
        jobs.progress(82, "Encoding the final film")
        total = sum(media_duration(p) for p in parts)
        lst = td / "list.txt"
        lst.write_text(
            "ffconcat version 1.0\n" + "".join(f"file {concat_escape(p)}\n" for p in parts),
            encoding="utf-8",
        )
        args_ff = ["-f", "concat", "-safe", "0", "-i", str(lst)]
        maps = ["-map", "0:v:0"]
        audio = ["-an"]
        if music:
            args_ff += ["-stream_loop", "-1", "-i", str(music)]
            maps += ["-map", "1:a:0"]
            audio = [
                "-af",
                f"afade=t=in:d=1,afade=t=out:st={max(0.0, total - 3):.2f}:d=3",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
            ]
        info(f"  putting it together ({human_dur(total)}) ...")
        tmp_out = out.with_name(f".{out.name}.partial.mp4")
        ok, err = run_ffmpeg(
            args_ff
            + maps
            + film_encoder(True)
            + ["-r", str(FILM_FPS)]
            + audio
            + ["-movflags", "+faststart", str(tmp_out)]
        )
        if not ok:
            if tmp_out.exists():
                tmp_out.unlink()
            die(f"couldn't make the film: {err.strip()[:300]}")
        os.replace(tmp_out, out)
    info(f"\nDone: {out}  ({human_dur(media_duration(out))}, {human_size(out.stat().st_size)})")
    if args.music:
        info("Make sure you have the right to use the music if you post the film.")
    return 0
