"""Synchronize and render vertical front and rear footage."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import jobs, pipeline
from .cameras import Clip, scan
from .common import (
    die,
    human_dur,
    human_size,
    info,
    subtract,
    warn,
)
from .drawing import (
    AMBER,
    Canvas,
    circle,
    clockwise,
    draw_text,
    fill_path,
    measure,
    polyline_stroke,
    rounded_rect,
    slugify,
)
from .editing import Pieces, coverage, parse_when
from .ffmpeg import (
    concat_escape,
    film_encoder,
    hwaccel_args,
    media_duration,
    require_ffmpeg,
    run_ffmpeg,
)
from .film import keyframe_interval, long_stops, parse_keep
from .gauges import (
    C_BG,
    C_LINE,
    C_MUTED,
    C_PANEL,
    C_RED,
    C_TEAL,
    C_TEXT,
    SOC_H,
    SOC_W,
    Field,
    GMeter,
    Speedo,
    badge,
    blit,
    dot,
    fit_size,
    nice_minutes,
    sprite_pixels,
    stamp,
)
from .gps import track_distance_km
from .maps import follow_map, world_px
from .motion import NO_GPS_SECONDS, Track
from .trips import group_trips, trip_gps

SOC_FPS = 30


@dataclass
class SocialPiece:
    front: Clip
    f0: float
    rear: Optional[Clip]
    r0: float
    secs: float
    factor: float
    start: dt.datetime
    out: Path

    def checkpoint(self):
        sources = [self.front.path] + ([self.rear.path] if self.rear else [])
        return f"{self.out.name}-{self.f0}-{self.r0}-{self.secs}-{self.factor}", sources


def paired_pieces(
    front: Pieces, rear: Pieces, a: dt.datetime, b: dt.datetime, factor: float, td: Path, tag: str
) -> List[SocialPiece]:
    """[a, b] cut wherever either camera moves to another clip, so each piece reads one clip from each."""

    def spans(cover):
        return [
            (c, c.start + dt.timedelta(seconds=t0), c.start + dt.timedelta(seconds=t1))
            for c, t0, t1 in cover
        ]

    fs, rs = spans(front), spans(rear)
    cuts = sorted({a, b} | {x for _, s, e in fs + rs for x in (s, e) if a < x < b})
    out = []
    for x, y in zip(cuts, cuts[1:]):
        f = next((s for s in fs if s[1] <= x and y <= s[2]), None)
        if not f or (y - x).total_seconds() < max(0.2, factor / SOC_FPS):
            continue
        r = next((s for s in rs if s[1] <= x and y <= s[2]), None)
        out.append(
            SocialPiece(
                f[0],
                (x - f[0].start).total_seconds(),
                r[0] if r else None,
                (x - r[0].start).total_seconds() if r else 0.0,
                (y - x).total_seconds(),
                factor,
                x,
                td / f"{tag}_{len(out):03d}.mp4",
            )
        )
    return out


_GOPS: Dict[Path, float] = {}


def render_social_piece(pc: SocialPiece, cam_w: int, cam_h: int, pip_w: int, pip_h: int) -> bool:
    """One piece of the camera picture, sped up, with the other camera in the corner."""

    def source(c: Clip, t0: float, hw: List[str]) -> List[str]:
        if c.path not in _GOPS:
            _GOPS[c.path] = keyframe_interval(c)
        keyframes = pc.factor >= SOC_FPS * _GOPS[c.path] * 1.05
        return (
            hw
            + (["-discard:v", "nokey", "-skip_frame", "nokey"] if keyframes else [])
            + ["-ss", f"{t0:.3f}", "-t", f"{pc.secs:.3f}", "-i", str(c.path)]
        )

    speed = f"setpts=(PTS-STARTPTS)/{pc.factor:.4f},fps={SOC_FPS}"
    graph = f"[0:v]{speed},scale={cam_w}:{cam_h}:flags=lanczos,format=yuv420p[v]"
    if pc.rear:
        graph = (
            f"[0:v]{speed},scale={cam_w}:{cam_h}:flags=lanczos[f];"
            f"[1:v]{speed},scale={pip_w}:{pip_h},pad={pip_w + 6}:{pip_h + 6}:3:3:color=0xd8d8d8[r];"
            f"[f][r]overlay={cam_w - pip_w - 22}:16:eof_action=pass,format=yuv420p[v]"
        )
    for hw in [hwaccel_args(), []] if hwaccel_args() else [[]]:
        args = source(pc.front, pc.f0, hw) + (source(pc.rear, pc.r0, hw) if pc.rear else [])
        ok, err = run_ffmpeg(
            args + ["-filter_complex", graph, "-map", "[v]", "-an"] + film_encoder(False) + [str(pc.out)]
        )
        if ok and pc.out.exists() and media_duration(pc.out) > 0:
            return True
    warn(f"skipped part of {pc.front.path.name}: {err.strip()[:200]}")
    return False


def cmd_social(args) -> int:
    require_ffmpeg()
    music = Path(args.music).expanduser() if args.music else None
    if music and not music.is_file():
        die(f"music file not found: {music}")
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    lo = parse_when(args.start, clips) if args.start else None
    hi = parse_when(args.end, clips) if args.end else None
    if lo and hi and hi <= lo:
        die("--to must be after --from")
    trips = group_trips(clips, args.gap, ("normal",))
    if args.drive:
        trips = [t for t in trips if t.index in args.drive]
    hide = dt.timedelta(minutes=max(0.0, args.hide_ends or 0.0))
    found = []
    for t in trips:
        ws = max([t.start + hide] + ([lo] if lo else []))
        we = min([t.end - hide] + ([hi] if hi else []))
        if (we - ws).total_seconds() >= 2:
            found.append((t, ws, we))
    if not found:
        die(
            "no drive to make a video of"
            + (" in that time" if lo or hi else "")
            + (" after leaving out the ends" if hide else "")
        )
    if len(found) > 1:
        die(
            f"{len(found)} drives match. Choose one with --drive N or --from/--to:\n"
            + "\n".join(f"  {t.index}: {t.label()} ({human_dur(t.duration)})" for t, _, _ in found)
        )
    t, ws, we = found[0]
    cam = args.camera if args.camera != "auto" else t.cameras[0]
    if cam not in t.cameras:
        die(f"drive {t.index} has no {cam} camera footage (it has: {', '.join(t.cameras)})")
    other = None if args.no_pip else next((c for c in t.cameras if c != cam), None)
    front = coverage(t.camera_clips(cam), ws, we)
    if not front:
        die(f"the {cam} camera has no footage from {ws:%H:%M:%S} to {we:%H:%M:%S}")
    rear = coverage(t.camera_clips(other), ws, we) if other else []
    near = [
        p for p in trip_gps(t) if ws - dt.timedelta(seconds=3) <= p.time <= we + dt.timedelta(seconds=3)
    ]
    pts = [p for p in near if ws <= p.time <= we]
    if len(pts) < 2:
        die(
            "this needs the GPS track the camera records in its videos (for the gauges and the map), and there "
            "isn't one here. `film` makes a video without it."
        )

    # The plan, as `film` makes it: a timelapse, with chosen moments in real time and long stops left out.
    keeps = sorted(parse_keep(k, t.clips) for k in (args.keep or []))
    keeps = [(max(a, ws), min(b, we)) for a, b in keeps if b > ws and a < we]
    spans = [(ws, we)]
    for k in keeps:
        spans = subtract(spans, k)
    if not args.keep_stops:
        for s in long_stops(pts, 60):
            spans = subtract(spans, s)

    def covered(a: dt.datetime, b: dt.datetime) -> float:
        return sum(
            max(
                0.0,
                (
                    min(c.start + dt.timedelta(seconds=t1), b) - max(c.start + dt.timedelta(seconds=t0), a)
                ).total_seconds(),
            )
            for c, t0, t1 in front
        )

    plan = sorted([("tl", a, b) for a, b in spans] + [("rt", a, b) for a, b in keeps], key=lambda it: it[1])
    tl = sum(covered(a, b) for kind, a, b in plan if kind == "tl")
    rt = sum(covered(a, b) for kind, a, b in plan if kind == "rt")
    budget = args.length - rt
    if tl and budget < 5:
        warn(
            f"--length {args.length:g} leaves under 5 s for the rest of the drive after the real-time moments"
        )
        budget = 5
    factor = max(1.0, tl / budget) if tl else 1.0

    # Layout, top to bottom: title, camera (gauges on it), a bar, the speed chart, then a map that follows the car.
    ref = front[0][0].video or {}
    src_w, src_h = int(ref.get("width") or 1920), int(ref.get("height") or 1080)
    cam_h = min(1000, int(SOC_W * src_h / src_w) // 2 * 2)
    cam_y = 216
    bar_y = cam_y + cam_h
    chart_y = bar_y + 84
    map_y = chart_y + 206
    map_h = SOC_H - map_y
    pip_w = 324 if other else 0
    rref = (rear[0][0].video or {}) if rear else {}
    pip_h = int(pip_w * int(rref.get("height") or 9) / int(rref.get("width") or 16)) // 2 * 2

    title = args.title or "Drive"
    top = max(p.speed_kmh for p in pts)
    km = track_distance_km(pts)
    out_dir = pipeline.output_folder(args, paths, "social")
    out = out_dir / f"{ws:%Y-%m-%d_%H-%M}_{slugify(title)}_vertical.mp4"
    n = 2
    while out.exists():
        out = out_dir / f"{ws:%Y-%m-%d_%H-%M}_{slugify(title)}_vertical-{n}.mp4"
        n += 1
    info(
        f"Making a vertical video of drive {t.index}, {ws:%Y-%m-%d %H:%M:%S}-{we:%H:%M:%S}, from the {cam} camera"
        + (f" with the {other} camera in the corner" if other else "")
    )
    info(
        f"  timelapse at {factor:.0f}x"
        + (f", plus {len(keeps)} moment(s) in real time ({human_dur(rt)})" if keeps else "")
        + "; this re-encodes the video"
    )

    with jobs.workspace(out_dir, prefix=".social-") as tdir:
        td = Path(tdir)
        pieces: List[SocialPiece] = []
        for k, (kind, a, b) in enumerate(plan):
            f = 1.0 if kind == "rt" else factor
            info(f"  {a:%H:%M:%S}-{b:%H:%M:%S}  {'real time' if kind == 'rt' else f'{f:.0f}x'}")
            pieces += paired_pieces(front, rear, a, b, f, td, f"p{k:03d}")
        info(f"  rendering {len(pieces)} piece(s) of footage ...")
        ok = pipeline.pieces(
            pieces, lambda pc: render_social_piece(pc, SOC_W, cam_h, pip_w, pip_h), until=40
        )
        pieces = [pc for pc, good in zip(pieces, ok) if good]
        if not pieces:
            die("none of the footage could be rendered")
        timeline, o = [], 0.0  # (start in the video, length, seconds into the drive, seconds of it)
        for pc in pieces:
            d = media_duration(pc.out)
            timeline.append((o, d, (pc.start - ws).total_seconds(), pc.secs, pc.factor))
            o += d
        total = o
        frames = int(total * SOC_FPS)

        info("  drawing the gauges, chart and map ...")
        track = Track(near, ws)
        peak = max([abs(v) for g in track.g if g for v in g] + [0.0])
        speedo = Speedo(280, top)
        gmeter = GMeter(240, peak)
        mp, z, mox, moy, loaded = follow_map(pts, SOC_W, map_h, not args.no_map, td)
        if not args.no_map and not loaded:
            warn("map tiles couldn't load (offline?), so the route is drawn on its own")

        base = Canvas(SOC_W, SOC_H, C_BG + (255,))
        base.rect(0, cam_y, SOC_W, cam_h, (0, 0, 0, 0))
        # title and the drive's numbers
        size = fit_size(title, 60, SOC_W - 80, True)
        draw_text(base, 40, 118, title, size, C_TEXT + (255,), bold=True)
        parts = [
            (f"{ws:%d %b %Y}, {ws:%H:%M}-{we:%H:%M}", True),
            ("   ", False),
            (f"{km:.1f} km" if km < 100 else f"{km:.0f} km", True),
            ("   top speed ", False),
            (f"{top:.0f} km/h", True),
        ]
        line = "".join(s for s, _ in parts)
        size = fit_size(line, 32, SOC_W - 80, True)
        x = 40.0
        for s, strong in parts:
            x += draw_text(base, x, 174, s, size, (C_TEXT if strong else C_MUTED) + (255,), bold=strong)
        # the G-force meter (its face; the dot moves) on the camera picture
        gx, gy = 16, cam_y + 16
        base.paste(gx, gy, gmeter.w, gmeter.h, bytes(gmeter.face.px))
        sx, sy = (SOC_W - speedo.w) // 2, cam_y + 16
        # the bar under the picture
        base.rect(0, bar_y, SOC_W, 84, C_PANEL + (255,))
        clock = Field(170, 50, 34, C_TEXT + (255,), C_PANEL + (255,), bold=True, anchor="r")
        dist = Field(170, 50, 30, C_MUTED + (255,), C_PANEL + (255,), anchor="r")
        badges = {
            f: badge(
                f"{f:.0f}× timelapse" if f > 1.01 else "real time",
                AMBER if f > 1.01 else (52, 57, 64),
                (26, 26, 26) if f > 1.01 else C_TEXT,
            )
            for f in {pc.factor for pc in pieces}
        }
        # the speed chart
        px0, px1, py0, py1 = 78, SOC_W - 28, chart_y + 54, chart_y + 206 - 44
        dur = (we - ws).total_seconds()
        vmax = speedo.max
        draw_text(base, 28, chart_y + 34, "SPEED", 19, C_MUTED + (255,), bold=True)
        step = 50 if vmax > 200 else 40 if vmax > 100 else 20
        for v in range(0, vmax + 1, step):
            y = py1 - (py1 - py0) * v / vmax
            base.rect(px0, int(y), px1 - px0, 1, C_LINE + (255,))
            draw_text(base, px0 - 12, y + 6, str(v), 18, C_MUTED + (255,), anchor="r")
        m = nice_minutes(dur)
        first = ws.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        first += dt.timedelta(minutes=(-first.minute) % m)
        tick = first
        while tick <= we:
            x = px0 + (px1 - px0) * (tick - ws).total_seconds() / dur
            base.rect(int(x), py1, 1, 6, C_MUTED + (255,))
            draw_text(base, x, py1 + 30, f"{tick:%H:%M}", 18, C_MUTED + (255,), anchor="m")
            tick += dt.timedelta(minutes=m)

        def cx(s: float) -> float:
            return px0 + (px1 - px0) * min(1.0, max(0.0, s / dur))

        cs = [((p.time - ws).total_seconds(), p.speed_kmh) for p in pts]
        runs, gaps = [[cs[0]]], []
        for a, b in zip(cs, cs[1:]):
            if b[0] - a[0] > NO_GPS_SECONDS:
                gaps.append((a[0], b[0]))
                runs.append([])
            runs[-1].append(b)
        if cs[0][0] > NO_GPS_SECONDS:
            gaps.insert(0, (0.0, cs[0][0]))
        if dur - cs[-1][0] > NO_GPS_SECONDS:
            gaps.append((cs[-1][0], dur))
        for a, b in gaps:
            fill_path(base, [rounded_rect(cx(a), py0, cx(b) - cx(a), py1 - py0, 0)], C_MUTED + (30,))
            if cx(b) - cx(a) > 70:
                draw_text(base, (cx(a) + cx(b)) / 2, py1 - 10, "no GPS", 16, C_MUTED + (255,), anchor="m")
        line_pts = [
            [(cx(s), py1 - (py1 - py0) * min(v, vmax) / vmax) for s, v in r] for r in runs if len(r) > 1
        ]
        fill_path(base, [clockwise(r + [(r[-1][0], py1), (r[0][0], py1)]) for r in line_pts], AMBER + (56,))
        fill_path(base, [c for r in line_pts for c in polyline_stroke(r, 3)], AMBER + (255,))
        # the map: the window onto the big map is copied in each frame; these sit on top
        attribution = Field(
            int(measure("Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors", 15) + 16)
            if loaded
            else 10,
            26,
            15,
            C_MUTED + (255,),
            C_BG + (255,),
        )
        attr = attribution(
            "Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors" if loaded else ""
        )
        mini_w, mini_h = 190, 240
        mini = Canvas(mini_w, mini_h, C_PANEL + (255,))
        fill_path(
            mini,
            [
                rounded_rect(0, 0, mini_w, mini_h, 0),
                rounded_rect(1.5, 1.5, mini_w - 3, mini_h - 3, 0)[::-1],
            ],
            (255, 255, 255, 40),
        )
        wxy = [world_px(p.lat, p.lon, 12) for p in pts]
        wx0, wx1 = min(x for x, _ in wxy), max(x for x, _ in wxy)
        wy0, wy1 = min(y for _, y in wxy), max(y for _, y in wxy)
        msc = min((mini_w - 32) / max(wx1 - wx0, 1e-6), (mini_h - 32) / max(wy1 - wy0, 1e-6))
        mox0 = (mini_w - (wx1 - wx0) * msc) / 2
        moy0 = (mini_h - (wy1 - wy0) * msc) / 2

        def mini_xy(lat: float, lon: float) -> Tuple[float, float]:
            x, y = world_px(lat, lon, 12)
            return mox0 + (x - wx0) * msc, moy0 + (y - wy0) * msc

        fill_path(mini, polyline_stroke([mini_xy(p.lat, p.lon) for p in pts], 3), AMBER + (230,))
        fill_path(mini, [circle(*mini_xy(pts[0].lat, pts[0].lon), 5)], C_TEAL + (255,))
        fill_path(mini, [circle(*mini_xy(pts[-1].lat, pts[-1].lon), 5)], C_RED + (255,))
        mini_x, mini_y = SOC_W - mini_w - 16, map_y + 16
        marker, marker_off = (
            sprite_pixels(dot(11, AMBER + (255,), edge_w=4), 17, 17),
            sprite_pixels(dot(10, C_MUTED + (255,), (255, 255, 255, 130), 3), 15, 15),
        )
        gdot, trail = (
            sprite_pixels(dot(8.5, AMBER + (255,)), 13, 13),
            sprite_pixels(dot(3.5, AMBER + (255,), None), 5, 5),
        )
        mdot = sprite_pixels(dot(5.5, (255, 255, 255, 255), AMBER + (255,), 2.5), 10, 10)
        note_cv = Canvas(int(measure("no GPS signal", 24, True) + 36), 44, (0, 0, 0, 0))
        fill_path(note_cv, [rounded_rect(0, 0, note_cv.w, 44, 22)], (14, 16, 19, 210))
        draw_text(note_cv, note_cv.w / 2, 30, "no GPS signal", 24, C_TEXT + (255,), bold=True, anchor="m")
        note = sprite_pixels(note_cv, note_cv.w / 2, 0)
        mark_y = map_y + int(map_h * 0.45)
        base_px = bytes(base.px)

        info(f"  putting it together ({human_dur(total)}, {frames} frames) ...")
        lst = td / "list.txt"
        lst.write_text(
            "ffconcat version 1.0\n" + "".join(f"file {concat_escape(pc.out)}\n" for pc in pieces),
            encoding="utf-8",
        )
        inputs = [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(lst),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            f"{SOC_W}x{SOC_H}",
            "-framerate",
            str(SOC_FPS),
            "-i",
            "-",
        ]
        audio = ["-an"]
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(music)]
            audio = [
                "-map",
                "2:a:0",
                "-af",
                f"afade=t=in:d=1,afade=t=out:st={max(0.0, total - 3):.2f}:d=3",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
            ]
        tmp_out = out.with_name(f".{out.name}.partial.mp4")
        graph = (
            f"[0:v]fps={SOC_FPS},setpts=N/{SOC_FPS}/TB,pad={SOC_W}:{SOC_H}:0:{cam_y}[c];"
            f"[c][1:v]overlay=0:0:shortest=1,format=yuv420p[v]"
        )
        log = (
            tempfile.TemporaryFile()
        )  # not a pipe: one nobody reads until the end fills up and stalls ffmpeg
        proc = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
            + inputs
            + ["-filter_complex", graph, "-map", "[v]"]
            + audio
            + film_encoder(True)
            + [
                "-r",
                str(SOC_FPS),
                "-frames:v",
                str(frames),
                "-t",
                f"{frames / SOC_FPS:.3f}",
                "-map_metadata",
                "-1",
                "-movflags",
                "+faststart",
                str(tmp_out),
            ],
            stdin=subprocess.PIPE,
            stderr=log,
        )
        k = 0
        try:
            for n in range(frames):
                if n % SOC_FPS == 0:
                    jobs.progress(45 + 53 * n / frames, f"Drawing dashboard {n}/{frames}")
                tt = n / SOC_FPS
                while k + 1 < len(timeline) and tt >= timeline[k + 1][0]:
                    k += 1
                o0, d, s0, secs, f = timeline[k]
                s = s0 + min(1.0, max(0.0, (tt - o0) / d)) * secs if d > 0 else s0
                lat, lon, v, gl, gt, km_now, gps = track.at(s)
                fr = bytearray(base_px)
                # map
                wx, wy = world_px(lat, lon, z)
                vx, vy = int(round(wx - mox - SOC_W / 2)), int(round(wy - moy - (mark_y - map_y)))
                vx, vy = max(0, min(mp.w - SOC_W, vx)), max(0, min(mp.h - map_h, vy))
                row = SOC_W * 4
                for yy in range(map_h):
                    so = ((vy + yy) * mp.w + vx) * 4
                    o = ((map_y + yy) * SOC_W) * 4
                    fr[o : o + row] = mp.px[so : so + row]
                mx, my = int(round(wx - mox - vx)), map_y + int(round(wy - moy - vy))
                stamp(fr, marker if gps else marker_off, mx, my)
                if not gps:
                    stamp(fr, note, mx, my + 26)
                blit(fr, mini, mini_x, mini_y)
                ux, uy = mini_xy(lat, lon)
                stamp(fr, mdot, mini_x + int(ux), mini_y + int(uy), 1.0 if gps else 0.5)
                blit(fr, attr, 16, map_y + 14)
                # gauges
                blit(fr, speedo.at(v if gps else None), sx, sy)
                if gps:
                    for j in range(20, 0, -1):
                        q = track.at(s - j * 0.5)
                        if q[6] and q[3] is not None:
                            tx, ty = gmeter.xy(q[3], q[4] or 0)
                            stamp(fr, trail, gx + int(tx), gy + int(ty), 0.55 * (1 - j / 21))
                    if gl is not None:
                        dx, dy = gmeter.xy(gl, gt or 0)
                        stamp(fr, gdot, gx + int(dx), gy + int(dy))
                rb = gmeter.read_box
                blit(fr, gmeter.reading(GMeter.words(gl, gt, gps)), gx + rb[0], gy + rb[1])
                # the bar: speed-up, distance, clock
                bd = badges[f]
                blit(fr, bd, 24, bar_y + (84 - bd.h) // 2)
                now = ws + dt.timedelta(seconds=s + 0.5)  # to the nearest second
                blit(fr, clock(f"{now:%H:%M:%S}"), SOC_W - 24 - clock.w, bar_y + 16)
                blit(fr, dist(f"{km_now:.1f} km"), SOC_W - 24 - clock.w - 24 - dist.w, bar_y + 16)
                # where we are on the chart
                x = int(cx(s))
                for yy in range(py0 - 6, py1 + 1):
                    o = (yy * SOC_W + x) * 4
                    fr[o : o + 8] = b"\xff\xff\xff\xff\xff\xff\xff\xff"
                proc.stdin.write(fr)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        proc.wait()
        log.seek(0)
        err = log.read().decode(errors="replace")
        log.close()
        if proc.returncode != 0 or not tmp_out.exists():
            if tmp_out.exists():
                tmp_out.unlink()
            die(f"couldn't make the video: {err.strip()[:300]}")
        os.replace(tmp_out, out)
    info(
        f"\nDone: {out}  ({human_dur(media_duration(out))}, {human_size(out.stat().st_size)}, {SOC_W}x{SOC_H})"
    )
    info(
        "It has no audio"
        + (" but your music" if args.music else "")
        + ", GPS track or metadata, but the picture "
        "shows the route, the times and the speeds (and the camera's stamp shows the position). "
        + ("" if args.hide_ends else "Use --hide-ends 5 to leave out where the drive starts and ends. ")
        + ("The map is from Esri." if loaded else "")
    )
    if args.music:
        info("Make sure you have the right to use the music if you post the video.")
    return 0
