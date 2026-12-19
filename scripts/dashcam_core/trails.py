"""Select and composite night traffic light trails."""

from __future__ import annotations

import datetime as dt
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence

from . import jobs, pipeline
from .cameras import CAMERA_ORDER, Clip, scan
from .common import die, fmt_time, info, warn
from .drawing import AMBER, Canvas, draw_text, write_pam
from .editing import parse_when
from .ffmpeg import film_encoder, hwaccel_args, require_ffmpeg, run_ffmpeg
from .film import long_stops
from .gauges import C_TEXT, SOC_H, SOC_W, fit_size
from .gps import GpsPoint
from .health import speed_near
from .trips import group_trips, trip_gps

TRAIL_CURVE = (
    "0/0 0.8/0 0.92/0.85 1/1"  # only lights build up: lit paint, the road and the sky stay as they are
)
TRAIL_LEAD, TRAIL_HOLD = (
    1.5,
    3.0,
)  # seconds of plain footage before the trails start, and of the finished picture
TRAIL_DARK = 90  # mean brightness (0-255) of night footage: lit roads ~40-70, day 110+
TRAIL_W = 1920
TRAIL_LOOK = (
    "lenscorrection=k1=-0.12:k2=-0.02,hqdn3d=3:3:4:4"  # eases a wide lens's bulge, drops sensor noise
)
TRAIL_GRADE = "eq=contrast=1.08:brightness=-0.02:saturation=1.2,vignette=PI/5"


@dataclass
class TrailShot:
    clip: Clip
    t0: float  # where the trails start, in seconds into the clip
    secs: float  # how long they build up
    stopped: bool
    trail: float = 0.0  # share of the picture the trails cover
    dark: float = 255.0  # mean brightness of the first frame

    @property
    def time(self) -> dt.datetime:
        return self.clip.start + dt.timedelta(seconds=self.t0)


def trail_shot(clips: Sequence[Clip], t: dt.datetime, secs: float, stopped: bool) -> Optional[TrailShot]:
    """The shot starting at t, from a clip that holds all of it and the plain footage before it.
    shortcut: a shot never spans two clips, so a few moments near clip ends can't be used; fine with 1-3 min clips."""
    for c in clips:
        t0 = (t - c.start).total_seconds()
        if t0 >= TRAIL_LEAD and t0 + secs <= c.duration - 0.3:
            return TrailShot(c, t0, secs, stopped)
    return None


def trail_candidates(
    points: Sequence[GpsPoint], clips: Sequence[Clip], secs: Optional[float]
) -> List[TrailShot]:
    """Moments worth trying: every stop long enough (the car stands still while the traffic streaks past), and one
    moment a minute of driving at 30 km/h or more (the road itself streaks past)."""
    shots: List[TrailShot] = []
    stop_s, move_s = secs or 8, secs or 5
    for a, _ in long_stops(points, stop_s + 6):  # long_stops leaves out 3 s at each end
        shot = trail_shot(clips, a, stop_s, True)
        if shot:
            shots.append(shot)
    last = None
    for i, p in enumerate(points):
        if last is not None and (p.time - last).total_seconds() < 60:
            continue
        run = [q for q in points[i : i + int(move_s) + 3] if (q.time - p.time).total_seconds() <= move_s]
        if len(run) >= move_s and min(q.speed_kmh for q in run) >= 30:
            shot = trail_shot(clips, p.time, move_s, False)
            if shot:
                shots.append(shot)
                last = p.time
    return shots


def score_trail(shot: TrailShot) -> TrailShot:
    """How dark the shot is and how much of the picture its trails cover, from a small, quick render."""
    w, h = 192, 128
    # pick out the lights before shrinking the picture: shrunk first, small headlights fall below the threshold
    small = f"scale={w}:{h}:flags=area,format=gray"
    graph = (
        f"[0:v]scale=640:-2,format=gbrp,split[a][b];[a]trim=end_frame=1,{small}[first];"
        f"[b]curves=all='{TRAIL_CURVE}',lagfun=decay=1,{small}[acc]"
    )
    with tempfile.TemporaryDirectory() as td:
        first, acc = Path(td) / "first.pgm", Path(td) / "acc.pgm"
        for hw in [hwaccel_args(), []] if hwaccel_args() else [[]]:
            ok, _ = run_ffmpeg(
                hw
                + [
                    "-ss",
                    f"{shot.t0:.3f}",
                    "-t",
                    f"{shot.secs:.3f}",
                    "-i",
                    str(shot.clip.path),
                    "-filter_complex",
                    graph,
                    "-map",
                    "[first]",
                    str(first),
                    "-map",
                    "[acc]",
                    "-update",
                    "1",
                    str(acc),
                ]
            )
            if ok and first.exists() and acc.exists():
                a, b = first.read_bytes()[-w * h :], acc.read_bytes()[-w * h :]
                shot.dark = sum(a) / len(a)
                shot.trail = sum(1 for x, y in zip(a, b) if y > x + 60) / len(a)
                break
    return shot


def trail_caption(w: int, h: int, title: Optional[str], sub: str, top: Optional[int]) -> Canvas:
    """The words on the finished picture: bottom left over a dark fade, or centred below `top`."""
    cv = Canvas(w, h, (0, 0, 0, 0))
    if top is None:
        fade = 340
        for k in range(fade):
            cv.rect(0, h - fade + k, w, 1, (0, 0, 0, int(175 * (k / fade) ** 1.6)))
        x, y, anchor = 80, h - 70, "l"
    else:
        x, y, anchor = w // 2, top + (190 if title else 120), "m"
    size = 36 if title else 46
    draw_text(cv, x, y, sub, size, AMBER + (255,), bold=not title, anchor=anchor)
    if title:
        draw_text(
            cv,
            x,
            y - size - 34,
            title,
            fit_size(title, 66, w - 160, True),
            C_TEXT + (255,),
            bold=True,
            anchor=anchor,
        )
    return cv


def render_trails(shot: TrailShot, out_dir: Path, stem: str, title: Optional[str]) -> List[Path]:
    """The finished picture (JPEG) and a vertical and a horizontal video: plain footage, the trails building up,
    then the picture held with the caption."""
    v = shot.clip.video or {}
    sw, sh = int(v.get("width") or 1920), int(v.get("height") or 1080)
    usable = int(sh * 0.9) // 2 * 2  # leave out the stamp (time, speed, position), as film does
    ph = round(usable * TRAIL_W / sw / 2) * 2
    fg_h = round(ph * SOC_W / TRAIL_W / 2) * 2
    fg_y = (SOC_H - fg_h) // 2 - 140
    lead = min(TRAIL_LEAD, shot.t0)
    done = lead + shot.secs
    t = shot.time
    sub = f"{t.day} {t:%b %Y} \u00b7 {t:%H:%M}"
    finals = [out_dir / f"{stem}{ext}" for ext in (".jpg", "_vertical.mp4", "_horizontal.mp4")]
    # made under hidden names and renamed once all three are done, so a failed run leaves no broken files
    still, tall, wide = (p.with_name(f".{p.name}.partial{p.suffix}") for p in finals)
    fade = f"format=rgba,fade=t=in:st={done:.2f}:d=0.6:alpha=1"
    graph = (
        f"[0:v]crop={sw}:{usable}:0:0,scale={TRAIL_W}:{ph},{TRAIL_LOOK},format=gbrp,setpts=PTS-STARTPTS,"
        f"split[live][hi];[hi]trim=start={lead:.3f},setpts=PTS-STARTPTS,curves=all='{TRAIL_CURVE}',lagfun=decay=1,"
        f"tpad=start_duration={lead:.3f}:color=black[acc];"
        # fps: blend's output has no frame rate, and tpad's hold would come out half as long
        f"[live][acc]blend=all_mode=lighten:shortest=1,fps={shot.clip.fps:g},{TRAIL_GRADE},format=yuv420p,"
        f"split=3[still][h0][v0];"
        f"[h0]tpad=stop_mode=clone:stop_duration={TRAIL_HOLD},"
        f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080:(iw-ow)/2:ih-oh[h1];"
        f"[1:v]{fade}[hc];[h1][hc]overlay=0:0:shortest=1,format=yuv420p[H];"
        f"[v0]tpad=stop_mode=clone:stop_duration={TRAIL_HOLD},split[va][vb];[va]scale={SOC_W}:{fg_h}[fg];"
        f"[vb]scale={SOC_W}:{SOC_H}:force_original_aspect_ratio=increase,crop={SOC_W}:{SOC_H},gblur=sigma=40,"
        f"eq=brightness=-0.22:saturation=0.8[bg];[bg][fg]overlay=0:{fg_y}[v1];"
        f"[2:v]{fade}[vc];[v1][vc]overlay=0:0:shortest=1,format=yuv420p[V]"
    )
    with tempfile.TemporaryDirectory() as td:
        caps: List[str] = []
        for name, cv in (
            ("h", trail_caption(1920, 1080, title, sub, None)),
            ("v", trail_caption(SOC_W, SOC_H, title, sub, fg_y + fg_h)),
        ):
            write_pam(cv, Path(td) / f"{name}.pam")
            caps += [
                "-loop",
                "1",
                "-framerate",
                f"{shot.clip.fps:g}",
                "-t",
                f"{done + TRAIL_HOLD:.3f}",
                "-i",
                str(Path(td) / f"{name}.pam"),
            ]
        tail = (
            ["-ss", f"{shot.t0 - lead:.3f}", "-t", f"{done:.3f}", "-i", str(shot.clip.path)]
            + caps
            + [
                "-filter_complex",
                graph,
                "-map",
                "[still]",
                "-update",
                "1",
                "-q:v",
                "2",
                str(still),
                "-map",
                "[H]",
            ]
            + film_encoder(True)
            + ["-movflags", "+faststart", str(wide), "-map", "[V]"]
            + film_encoder(True)
            + ["-movflags", "+faststart", str(tall)]
        )
        err = ""
        for hw in [hwaccel_args(), []] if hwaccel_args() else [[]]:
            ok, err = run_ffmpeg(hw + tail)
            if ok and all(p.exists() for p in (still, tall, wide)):
                for p, final in zip((still, tall, wide), finals):
                    os.replace(p, final)
                return finals
    for p in (still, tall, wide):
        if p.exists():
            p.unlink()
    warn(f"couldn't make the light trails at {fmt_time(t)}: {err.strip()[:300]}")
    return []


def cmd_trails(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    mine = sorted((c for c in clips if c.camera == cam), key=lambda c: c.start)
    if not mine:
        die(f"no {cam} camera footage here (cameras found: {', '.join(cams)})")
    shots: List[TrailShot] = []
    if args.at:
        for text in args.at:
            t = parse_when(text, clips)
            v = speed_near(clips, t)
            secs = args.seconds or (5 if v and v >= 3 else 8)
            c = next(
                (c for c in mine if c.start <= t and (t - c.start).total_seconds() + 2 <= c.duration - 0.3),
                None,
            )
            if c is None:
                die(
                    f"no {cam} camera footage at {fmt_time(t)} (with at least 2 s after it in the same clip)"
                )
            t0 = (t - c.start).total_seconds()
            shot = score_trail(TrailShot(c, t0, min(secs, c.duration - 0.3 - t0), v is not None and v < 3))
            if shot.dark > TRAIL_DARK:
                warn(
                    f"{fmt_time(t)} looks like daylight; light trails need the dark (streetlights, headlights)"
                )
            shots.append(shot)
    else:
        drives = group_trips(clips, args.gap)
        if args.drive:
            drives = [t for t in drives if t.index in args.drive]
        if not drives:
            die("no drives match")
        driving = [c for t in drives for c in t.clips]
        lo = parse_when(args.start, driving) if args.start else None
        hi = parse_when(args.end, driving) if args.end else None
        if lo and hi and hi <= lo:
            die("--to must be after --from")
        hide = dt.timedelta(minutes=max(0.0, args.hide_ends))
        if (lo or hi) and hide:
            info(
                f"Leaving out the first and last {args.hide_ends:g} min of each drive (--hide-ends 0 to keep them)"
            )
        found: List[TrailShot] = []
        for t in drives:
            ws = max([t.start + hide] + ([lo] if lo else []))
            we = min([t.end - hide] + ([hi] if hi else []))
            pts = [p for p in trip_gps(t) if ws <= p.time <= we]
            found += trail_candidates(pts, t.camera_clips(cam), args.seconds)
        if not found:
            die(
                "found no stops or stretches of driving to try (they come from the GPS track). "
                "Pick a moment yourself with --at TIME"
            )
        info(f"Trying {len(found)} moments (stops and stretches of driving) ...")
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as pool:
            found = list(pool.map(score_trail, found))
        night = [s for s in found if s.dark <= TRAIL_DARK and s.trail >= 0.002]
        if not night:
            die(
                "light trails need the dark, and none of these moments was at night (or nothing bright moved). "
                "Pick a moment yourself with --at TIME"
            )
        best = {k: max((s.trail for s in night if s.stopped == k), default=1.0) for k in (True, False)}
        # stops and moving shots each ranked against their own best, so both kinds are picked (moving ones streak more)
        for s in sorted(night, key=lambda s: -s.trail / best[s.stopped]):
            if len(shots) < args.count and all(abs((s.time - o.time).total_seconds()) >= 60 for o in shots):
                shots.append(s)
        shots.sort(key=lambda s: s.time)
    out_dir = pipeline.output_folder(args, paths, "light-trails")
    made = 0
    for i, s in enumerate(shots):
        jobs.progress(15 + 80 * i / len(shots), f"Light trails {i + 1}/{len(shots)}")
        v = speed_near(clips, s.time)
        how = "standing still" if s.stopped else (f"at {v:.0f} km/h" if v is not None else "moving")
        info(f"\n{fmt_time(s.time)}, {how}: trails over {s.secs:g} s cover {s.trail:.0%} of the picture")
        stem = f"{s.time:%Y-%m-%d_%H-%M-%S}_light-trails"
        files = [out_dir / f"{stem}{ext}" for ext in (".jpg", "_vertical.mp4", "_horizontal.mp4")]
        with jobs.stage(stem, *files) as render:
            if render:
                files = render_trails(s, out_dir, stem, args.title)
        for f in files:
            info(f"  {f}")
        made += bool(files)
    if not made:
        die("couldn't make any light trails")
    info(
        f"\n{made} light trail shot(s): a photo, and a vertical and a horizontal video (no audio) of the trails "
        f"building up."
    )
    info(
        "The camera's stamp (time, speed, position) is cropped off. Before you post one, check for readable number "
        "plates, and that it doesn't show where you live or work."
    )
    return 0
