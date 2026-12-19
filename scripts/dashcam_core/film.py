"""Plan and render road-trip footage, titles and routes."""

from __future__ import annotations

import datetime as dt
import math
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence, Tuple

from .cameras import Clip
from .common import warn
from .drawing import AMBER, GREY, WHITE, Canvas, text_width, write_ppm
from .editing import Pieces, parse_when
from .ffmpeg import FILM_FPS, film_encoder, hwaccel_args, media_duration, run_ffmpeg
from .gps import GpsPoint


def render_still(cv: Canvas, seconds: float, out: Path) -> bool:
    with tempfile.TemporaryDirectory() as td:
        ppm = Path(td) / "card.ppm"
        write_ppm(cv, ppm)
        fade = min(0.5, seconds / 4)
        ok, err = run_ffmpeg(
            [
                "-loop",
                "1",
                "-framerate",
                str(FILM_FPS),
                "-t",
                f"{seconds:.2f}",
                "-i",
                str(ppm),
                "-vf",
                f"fade=t=in:d={fade}:st=0,fade=t=out:d={fade}:st={seconds - fade:.2f},format=yuv420p",
                "-r",
                str(FILM_FPS),
            ]
            + film_encoder(False)
            + [str(out)]
        )
    if not ok:
        warn(err)
    return ok


def keyframe_interval(clip: Clip) -> float:
    r = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-skip_frame",
            "nokey",
            "-show_entries",
            "frame=pts_time",
            "-read_intervals",
            "%+12",
            "-of",
            "csv=p=0",
            str(clip.path),
        ],
        capture_output=True,
        text=True,
    )
    times = [float(x) for x in re.findall(r"[\d.]+", r.stdout)]
    if len(times) < 3:
        return 99.0
    return (times[-1] - times[0]) / (len(times) - 1)


@dataclass
class Piece:
    clip: Clip
    t0: float
    t1: float
    factor: float
    out: Path

    def checkpoint(self):
        return f"{self.out.name}-{self.t0}-{self.t1}-{self.factor}", [self.clip.path]


def footage_pieces(
    cover: Pieces, ws: dt.datetime, we: dt.datetime, factor: float, out_dir: Path, tag: str
) -> List[Piece]:
    """The parts of the footage (from coverage()) between ws and we, to be sped up `factor` times."""
    pieces = []
    for k, (c, p0, p1) in enumerate(cover):
        t0 = max(p0, (ws - c.start).total_seconds())
        t1 = min(p1, (we - c.start).total_seconds())
        if t1 - t0 >= max(0.2, factor / FILM_FPS):
            pieces.append(Piece(c, t0, t1, factor, out_dir / f"{tag}_{k:04d}.mp4"))
    return pieces


def render_piece(piece: Piece, vf: str, gop: float) -> bool:
    keyframes = piece.factor >= FILM_FPS * gop * 1.05  # keyframes alone give a frame for every film frame
    hw = hwaccel_args()
    # -discard makes ffmpeg read only the keyframes from the file (5x less to read from an SD card)
    tail = (
        (["-discard:v", "nokey", "-skip_frame", "nokey"] if keyframes else [])
        + [
            "-ss",
            f"{piece.t0:.3f}",
            "-t",
            f"{piece.t1 - piece.t0:.3f}",
            "-i",
            str(piece.clip.path),
            "-an",
            "-map",
            "0:v:0",
            "-vf",
            f"setpts=(PTS-STARTPTS)/{piece.factor:.4f},fps={FILM_FPS},{vf},format=yuv420p",
        ]
        + film_encoder(False)
        + [str(piece.out)]
    )
    ok, err = run_ffmpeg(hw + tail)
    if not ok and hw:  # hardware decoding can fail on odd files: try without it
        ok, err = run_ffmpeg(tail)
    if ok and piece.out.exists() and media_duration(piece.out) > 0:
        return True
    warn(f"skipped part of {piece.clip.path.name}: {err.strip()[:200]}")
    return False


def fit_text(cv: Canvas, s: str, y: int, color, scale: int, margin: int = 80) -> None:
    while scale > 1 and text_width(s, scale) > cv.w - 2 * margin:
        scale -= 1
    cv.text((cv.w - text_width(s, scale)) // 2, y, s, color, scale)


def title_card(w: int, h: int, title: str, lines: Sequence[str]) -> Canvas:
    cv = Canvas(w, h, (20, 22, 25))
    big = max(4, h // 90)
    y = h // 2 - 7 * big
    fit_text(cv, title, y, WHITE, big)
    cv.rect((w - 6 * big * 4) // 2, y + 7 * big + 3 * big, 6 * big * 4, max(3, big // 2), AMBER)
    small = max(2, big // 2)
    for k, line in enumerate(lines):
        fit_text(cv, line, y + 7 * big + 6 * big + k * 10 * small, GREY if k else AMBER, small)
    return cv


def speed_color(v: float, vmax: float):
    """Teal when slow, amber in the middle, red at the top speed of the trip."""
    f = max(0.0, min(1.0, v / max(vmax, 1)))
    stops = [(0.0, (64, 196, 190)), (0.55, (255, 179, 0)), (1.0, (255, 90, 79))]
    for (f0, c0), (f1, c1) in zip(stops, stops[1:]):
        if f <= f1:
            k = (f - f0) / (f1 - f0)
            return tuple(int(a + (b - a) * k) for a, b in zip(c0, c1))
    return stops[-1][1]


def render_route(points: Sequence[GpsPoint], w: int, h: int, header: str, out: Path) -> bool:
    """An animated drawing of the route, coloured by speed, ending with a short hold."""
    pts = [p for p in points if p.lat or p.lon]
    if len(pts) < 2:
        return False
    step = max(1, len(pts) // 1500)
    pts = pts[::step] + ([pts[-1]] if (len(pts) - 1) % step else [])
    la0, la1 = min(p.lat for p in pts), max(p.lat for p in pts)
    lo0, lo1 = min(p.lon for p in pts), max(p.lon for p in pts)
    k = math.cos(math.radians((la0 + la1) / 2))
    top, margin = h // 6, h // 12
    sc = min((w - 2 * margin) / max((lo1 - lo0) * k, 1e-9), (h - top - 2 * margin) / max(la1 - la0, 1e-9))
    ox = (w - (lo1 - lo0) * k * sc) / 2
    oy = top + (h - top - (la1 - la0) * sc) / 2

    def xy(p: GpsPoint) -> Tuple[int, int]:
        return int(ox + (p.lon - lo0) * k * sc), int(oy + (la1 - p.lat) * sc)

    vmax = max(p.speed_kmh for p in pts)
    cv = Canvas(w, h, (20, 22, 25))
    scale = max(2, h // 180)
    fit_text(cv, header, h // 14, WHITE, scale)
    lw = max(3, h // 220)
    frames = FILM_FPS * 3  # the line takes 3 s to draw, however many points there are
    log = tempfile.TemporaryFile()  # not a pipe: one nobody reads until the end fills up and stalls ffmpeg
    proc = subprocess.Popen(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{w}x{h}",
            "-framerate",
            str(FILM_FPS),
            "-i",
            "-",
            "-vf",
            f"tpad=stop_mode=clone:stop_duration=2,fade=t=out:st={frames / FILM_FPS + 1.5:.2f}:d=0.5,"
            "format=yuv420p",
        ]
        + film_encoder(False)
        + [str(out)],
        stdin=subprocess.PIPE,
        stderr=log,
    )
    x0, y0 = xy(pts[0])
    cv.disc(x0, y0, lw * 3, (64, 196, 190))
    small = max(2, scale - 1)

    def label(p: GpsPoint, color) -> None:
        px, py = xy(p)
        s = f"{p.time:%H:%M}"
        tx = min(max(8, px + lw * 4), w - text_width(s, small) - 8)
        ty = min(max(top, py - 7 * small - lw * 4), h - 7 * small - 8)
        cv.text(tx, ty, s, color, small)

    label(pts[0], (64, 196, 190))
    i, n = 0, len(pts) - 1
    try:
        for f in range(frames):
            upto = round((f + 1) * n / frames)
            while i < upto:
                a, b = pts[i], pts[i + 1]
                if (b.time - a.time).total_seconds() <= 30:  # don't draw across gaps in the GPS track
                    cv.line(*xy(a), *xy(b), speed_color((a.speed_kmh + b.speed_kmh) / 2, vmax), lw)
                i += 1
            if f == frames - 1:
                cv.disc(*xy(pts[-1]), lw * 3, (255, 90, 79))
                label(pts[-1], (255, 90, 79))
            proc.stdin.write(bytes(cv.px))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    proc.wait()
    log.seek(0)
    err = log.read().decode(errors="replace")
    log.close()
    if proc.returncode != 0:
        warn(err.strip()[:300])
    return proc.returncode == 0


def parse_keep(text: str, clips: Sequence[Clip]) -> Tuple[dt.datetime, dt.datetime]:
    """'2026-11-19 16:59:10+30' -> 30 seconds from then. Without '+SECONDS', 15 seconds."""
    when, plus, secs = text.rpartition("+")
    if not plus or not secs.strip().replace(".", "", 1).isdigit():
        when, secs = text, "15"
    start = parse_when(when, clips)
    return start, start + dt.timedelta(seconds=float(secs))


def long_stops(points: Sequence[GpsPoint], min_seconds: float) -> List[Tuple[dt.datetime, dt.datetime]]:
    """Stretches where the car stood still (under 3 km/h) for at least min_seconds, minus 3 s at each end."""
    stops, start, last = [], None, None
    for p in points:
        still = p.speed_kmh < 3
        if still and start is None:
            start = p.time
        if start is not None and (not still or (last and (p.time - last.time).total_seconds() > 5)):
            if (last.time - start).total_seconds() >= min_seconds:
                stops.append((start + dt.timedelta(seconds=3), last.time - dt.timedelta(seconds=3)))
            start = p.time if still else None
        last = p
    if start is not None and last and (last.time - start).total_seconds() >= min_seconds:
        stops.append((start + dt.timedelta(seconds=3), last.time - dt.timedelta(seconds=3)))
    return stops
