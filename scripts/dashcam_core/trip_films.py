"""Shared edit, moving title and offline GPS graphics for the two Road Memory films."""

import bisect
import datetime as dt
import math
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from . import drawing, ffmpeg, gauges, gps, jobs, motion

FPS = 30
INK = (9, 30, 29, 255)
PANEL = (17, 46, 43, 255)
GRID = (43, 72, 67, 255)
MUTED = (171, 201, 188, 255)
IVORY = (253, 247, 223, 255)
GOLD = (255, 194, 92, 255)
MINT = (92, 219, 180, 255)


def heading(cv, x, y, label, size, width, anchor="l"):
    original = drawing.get_font(False)
    try:
        for font in (
            "/System/Library/Fonts/Supplemental/Georgia.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "C:/Windows/Fonts/georgia.ttf",
        ):
            try:
                if Path(font).is_file():
                    drawing.fonts[False] = drawing.TrueType(Path(font))
                    break
            except (ValueError, OSError, struct.error):
                continue
        size = gauges.fit_size(label, size, width, False)
        drawing.draw_text(cv, x, y, label, size, IVORY, anchor=anchor)
    finally:
        drawing.fonts[False] = original


def camera(piece, wide):
    """Decode the original once per shot. Both cuts use exactly the same frame clock."""

    def source(c, offset):
        return ["-ss", str(offset), "-t", str(piece.secs), "-i", str(c.path)]

    def crop(c, w, h):
        v = c.video
        return ffmpeg.frame_filter(v["width"], v["height"], w, h, False) + ":flags=lanczos,setsar=1"

    inputs = source(piece.front, piece.f0)
    timing = f"setpts=(PTS-STARTPTS)/{piece.factor},fps={FPS}"
    graph = (
        f"[0:v:0]{timing},eq=contrast=1.055:saturation=1.11:brightness=0.004,split[a][b];"
        f"[a]{crop(piece.front, 1920, 1080)}[wide];[b]{crop(piece.front, 1080, 728)}"
    )
    if piece.rear:
        inputs += source(piece.rear, piece.r0)
        graph += (
            f"[front];[1:v:0]{timing},{crop(piece.rear, 294, 166)},pad=300:172:3:3:color=0xf2e6cc[r];"
            "[front][r]overlay=752:24:eof_action=pass"
        )
    args = inputs + ["-filter_complex", graph + "[dash]"]
    for label, path in (("[wide]", wide), ("[dash]", piece.out)):
        args.extend(
            ["-map", label, "-an", "-map_metadata", "-1"] + ffmpeg.film_encoder(False) + [str(path)]
        )
    ffmpeg.encode(args)
    n = round(ffmpeg.media_duration(wide) * FPS)
    if not n or n != round(ffmpeg.media_duration(piece.out) * FPS):
        raise ValueError("camera cuts have different frame counts")
    return n


def projection(points, x, y, w, h):
    west, east = min(p.lon for p in points), max(p.lon for p in points)
    south, north = min(p.lat for p in points), max(p.lat for p in points)
    lat, lon = (south + north) / 2, (west + east) / 2
    k = math.cos(math.radians(lat))
    scale = min(w / max(1e-8, (east - west) * k), h / max(1e-8, north - south))
    return lambda a, b: (x + w / 2 + (b - lon) * scale * k, y + h / 2 + (lat - a) * scale)


def paths(points, project):
    # Thin the line only after splitting it at reception gaps.
    fixes = {p.time: p for p in points}
    for run in motion.gps_runs(list(fixes.values()), motion.NO_GPS_SECONDS):
        line = []
        for p in run:
            q = project(p.lat, p.lon)
            if not line or math.dist(line[-1], q) >= 1:
                line.append(q)
        if len(line) > 1:
            yield line


def wide_frames(title, date, track, count):
    card = drawing.Canvas(1920, 1080, (0, 0, 0, 0))
    for y in range(1080):
        card.rect(0, y, 1920, 1, (5, 29, 28, round(36 + 112 * (1 - y / 1080) ** 0.7)))
    drawing.draw_text(card, 960, 254, "R O A D   M E M O R Y", 30, GOLD, True, "m")
    heading(card, 960, 466, title, 160, 1670, "m")
    drawing.draw_text(card, 960, 578, date, 31, IVORY, True, "m")
    end = 150 if track and count >= 360 else 0
    intro = min(130, count // 2)
    blank = bytes(len(card.px))
    for i in range(count - end):
        yield card.px if i < intro else blank
    if not end:
        return
    bg = drawing.Canvas(1920, 1080, (6, 31, 29, 229))
    drawing.draw_text(bg, 139, 338, "RECORDED ROUTE", 32, GOLD, True)
    heading(bg, 130, 512, f"{track.km[-1]:.1f} km", 135, 682)
    drawing.draw_text(bg, 139, 588, "GPS estimate", 39, MUTED)
    bg.rect(139, 656, 540, 2, GRID)
    heading(bg, 139, 748, title, 46, 665)
    project = projection(track.p, 896, 140, 866, 800)
    segments = []
    for line in paths(track.p, project):
        drawing.fill_path(bg, drawing.polyline_stroke(line, 4), MUTED)
        segments.extend(zip(line, line[1:]))
    done = 0
    for i in range(end):
        while done < min(len(segments), round(len(segments) * i / 112)):
            drawing.fill_path(bg, drawing.polyline_stroke(segments[done], 6), GOLD)
            done += 1
        frame = bg.copy()
        if done:
            drawing.fill_path(frame, [drawing.circle(*segments[done - 1][1], 10)], IVORY)
        yield frame.px


def chart(cv, track, shots, counts, vmax):
    total = sum(counts)

    def xy(n, v):
        return 78 + 958 * n / total, 1211 - 126 * min(v / vmax, 1)

    for v in range(0, vmax + 1, 20 if vmax <= 100 else 40):
        y = round(xy(0, v)[1])
        cv.rect(78, y, 960, 1, GRID)
        drawing.draw_text(cv, 61, y + 7, str(v), 19, MUTED, False, "r")
    for tick in range(6):
        drawing.draw_text(
            cv, 78 + 958 * tick / 5, 1245, f"{tick * total / (5 * FPS):g}"[:4] + " s", 19, MUTED, False, "m"
        )
    offset = 0
    for (p, _), count in zip(shots, counts):
        s = (p.start - track.p[0].time).total_seconds()
        line = []
        for j in range(0, count + 1, 3):
            sample = track.at(s + j * p.factor / FPS)
            if sample[6]:
                line.append(xy(offset + j, sample[2]))
            if not sample[6] or j + 3 > count:
                if len(line) > 1:
                    drawing.fill_path(
                        cv,
                        [drawing.clockwise(line + [(line[-1][0], 1211), (line[0][0], 1211)])],
                        GOLD[:3] + (48,),
                    )
                    drawing.fill_path(cv, drawing.polyline_stroke(line, 3.7), GOLD)
                line = []
        offset += count
    return xy


def detail(track, p):
    """A closer view of the road at this cut, scaled to the length of the shot."""
    mid = p.start + dt.timedelta(seconds=p.secs / 2)
    points = [q for q in track.p if abs((q.time - mid).total_seconds()) < 180]
    local = [q for q in points if abs((q.time - mid).total_seconds()) <= p.secs / 2 + 3]
    if not local:
        return None
    lat, lon = local[len(local) // 2].lat, local[len(local) // 2].lon
    k = math.cos(math.radians(lat))
    span = max(gps.haversine_km(local[len(local) // 2], q) for q in local)
    scale = 111.195 * min(720, 182 / max(0.001, span))

    def project(a, b):
        return 346 + (b - lon) * scale * k, 1589 + (lat - a) * scale

    cv = drawing.Canvas(612, 432, PANEL)
    for x in range(0, 612, 54):
        cv.rect(x, 0, 1, 432, GRID)
    for y in range(0, 432, 54):
        cv.rect(0, y, 612, 1, GRID)
    for line in paths(points, project):
        line = [(x - 40, y - 1373) for x, y in line]
        drawing.fill_path(cv, drawing.polyline_stroke(line, 12), INK)
        drawing.fill_path(cv, drawing.polyline_stroke(line, 6), GOLD)
    return cv, project


def dashboard_frames(title, date, track, route, shots, counts):
    base = drawing.Canvas(1080, 1920, INK)
    text = drawing.draw_text
    text(base, 39, 51, "R O A D   M E M O R Y", 22, GOLD, True)
    text(base, 1040, 51, date, 22, MUTED, True, "r")
    heading(base, 35, 146, title, 81, 1000)
    base.rect(0, 196, 1080, 728, (0, 0, 0, 0))
    base.rect(0, 924, 1080, 92, PANEL)
    base.rect(40, 1840, 1000, 1, GRID)
    text(base, 40, 1885, "D R I V E   H I G H L I G H T S", 19, MUTED, True)
    text(base, 1040, 1885, "GPS-derived gauges" if track else "GPS unavailable", 21, MUTED, False, "r")
    clock = gauges.Field(180, 52, 34, IVORY, PANEL, True, "r")
    dist = gauges.Field(190, 50, 30, MUTED, PANEL, False, "r")

    def icon(r, color):
        cv = gauges.dot(r, color, IVORY, 2)
        return gauges.sprite_pixels(cv, cv.w // 2, cv.h // 2)

    pin, small = icon(10, GOLD), icon(6, GOLD)
    if track:
        speedo = gauges.Speedo(272, max(q.speed_kmh for q in track.p))
        gm = gauges.GMeter(225, 0.45)
        base.paste(24, 219, gm.w, gm.h, gm.face.px)
        text(base, 40, 1063, "SPEED    km/h", 21, MUTED, True)
        text(base, 1040, 1063, "HIGHLIGHTS", 19, MUTED, True, "r")
        xy = chart(base, track, shots, counts, speedo.max)
        base.rect(0, 1266, 1080, 2, GRID)
        text(base, 40, 1330, "ROUTE", 18, GOLD, True)
        text(base, 1040, 1331, "N  ↑", 24, MUTED, True, "r")
        base.rect(679, 1373, 364, 432, PANEL)
        text(base, 704, 1416, "RECORDED GPS", 19, MUTED, True)
        overview = projection(route.p, 710, 1450, 300, 250)
        for line in paths(route.p, overview):
            drawing.fill_path(base, drawing.polyline_stroke(line, 3.5), MINT)
        heading(base, 704, 1772, f"{route.km[-1]:.1f} km", 32, 300)
    else:
        text(base, 44, 1160, "S C E N E S", 24, GOLD, True)
    n = 0
    for i, ((p, label), count) in enumerate(zip(shots, counts)):
        scene = base.copy()
        text(scene, 336, 982, f"{i + 1:02}  /  {len(shots):02}", 24, MUTED, True)
        rate = gauges.badge(
            f"{p.factor}× timelapse" if p.factor > 1 else "Real time",
            (GOLD if p.factor > 1 else MINT)[:3],
            INK[:3],
        )
        gauges.blit(scene.px, rate, 38, 947)
        if track:
            heading(scene, 161, 1330, label, 39, 790)
            layer = detail(track, p)
            if layer:
                gauges.blit(scene.px, layer[0], 40, 1373)
            start = (p.start - track.p[0].time).total_seconds()
        else:
            heading(scene, 40, 1310, label, 70, 995)
            for j, (other, _) in enumerate(shots):
                text(
                    scene,
                    45 + j % 4 * 252,
                    1470 + j // 4 * 97,
                    other.start.strftime("%H:%M:%S"),
                    32,
                    GOLD if i == j else MUTED,
                    True,
                )
        for j in range(count):
            t = j * p.factor / FPS
            fr = bytearray(scene.px)
            gauges.blit(fr, clock((p.start + dt.timedelta(seconds=t + 0.5)).strftime("%H:%M:%S")), 862, 943)
            if track:
                s = start + t
                lat, lon, v, gl, gt, km, ok = track.at(s)
                gauges.blit(fr, speedo.at(v if ok else None), 404, 219)
                rb = gm.read_box
                gauges.blit(fr, gm.reading(gm.words(gl, gt, ok)), 24 + rb[0], 219 + rb[1])
                if route is not track:
                    elapsed = (p.start - route.p[0].time).total_seconds() + t
                    km = route.km[max(0, bisect.bisect_right(route.s, elapsed) - 1)]
                gauges.blit(fr, dist(f"{km:.1f} km" if ok else "No GPS"), 641, 944)
                if ok:
                    if gl is not None:
                        for k in range(12, -1, -1):
                            q = track.at(s - k * 0.35)
                            if q[6] and q[3] is not None:
                                x, y = gm.xy(q[3], q[4])
                                gauges.stamp(
                                    fr,
                                    small,
                                    24 + round(x),
                                    219 + round(y),
                                    1 if not k else 0.45 * (1 - k / 13),
                                )
                    x, y = xy(n, v)
                    for row in range(1085, 1218):
                        off = (1080 * row + round(x)) * 4
                        fr[off : off + 8] = bytes(IVORY) * 2
                    gauges.stamp(fr, small, round(x), round(y))
                    x, y = overview(lat, lon)
                    gauges.stamp(fr, small, round(x), round(y))
                    if layer:
                        x, y = layer[1](lat, lon)
                        if 40 <= x < 652 and 1373 <= y < 1805:
                            gauges.stamp(fr, pin, round(x), round(y))
            else:
                fr_start = 1080 * 1750 * 4
                width = round(1000 * (n + 1) / sum(counts))
                for row in range(5):
                    off = fr_start + 4 * (row * 1080 + 40)
                    fr[off : off + width * 4] = bytes(GOLD) * width
            n += 1
            yield fr


def compose(files, output, frames, count, portrait):
    listing = files[0].parent / "composition.txt"
    listing.write_text(
        "ffconcat version 1.0\n" + "".join(f"file {ffmpeg.concat_escape(p)}\n" for p in files),
        encoding="utf-8",
    )
    size = "1080x1920" if portrait else "1920x1080"
    video = f"[0:v]setsar=1,setpts=N/{FPS}/TB"
    overlay = "[1:v]format=rgba"
    if portrait:
        video += ",pad=1080:1920:0:196"
    else:
        intro = min(130, count // 2) / FPS
        overlay += f",fade=in:d=0.42:alpha=1,fade=out:st={max(0, intro - 0.6)}:d=0.55:alpha=1"
        # The closing route appears independently of the title fade.
        if count >= 360:
            overlay = f"[1:v]format=rgba,fade=in:d=0.42:alpha=1,fade=out:st={intro - 0.6}:d=0.55:alpha=1:enable='lt(t,5)'"
    fade = min(0.5, count / FPS / 4)
    graph = (
        video + "[v];" + overlay + "[art];[v][art]overlay=shortest=1,"
        f"fade=in:d={fade},fade=out:st={count / FPS - fade}:d={fade},format=yuv420p[out]"
    )
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        size,
        "-framerate",
        str(FPS),
        "-i",
        "-",
        "-filter_complex",
        graph,
        "-map",
        "[out]",
        "-an",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
    ]
    enc = ffmpeg.film_encoder(True)
    if "-crf" in enc:
        enc[enc.index("-crf") + 1] = "18"
        enc[enc.index("-maxrate") + 1] = "12M" if portrait else "20M"
        enc[enc.index("-bufsize") + 1] = "24M" if portrait else "40M"
    with tempfile.TemporaryFile() as log, subprocess.Popen(
        cmd + enc + ["-frames:v", str(count), "-movflags", "+faststart", str(output)],
        stdin=subprocess.PIPE,
        stderr=log,
    ) as process:
        try:
            with process.stdin:
                for frame in frames:
                    process.stdin.write(frame)
        except BrokenPipeError:
            pass
        if process.wait():
            log.seek(0)
            raise ValueError(log.read().decode(errors="replace")[-500:])
    if abs(ffmpeg.media_duration(output) - count / FPS) > 0.1:
        raise ValueError(f"Incomplete {output.name}")


def render(shots, track, route, title, date, td, out):
    wide, counts = [], []
    for i, (piece, _) in enumerate(shots):
        label = f"Rendering highlight {i + 1}/{len(shots)}"
        print(label, file=sys.stderr, flush=True)
        jobs.progress(45 + 20 * i / len(shots), label)
        wide.append(td / f"wide{i}.mp4")
        key, sources = piece.checkpoint()
        with jobs.stage(key, wide[-1], piece.out, *sources) as needed:
            counts.append(
                camera(piece, wide[-1]) if needed else round(ffmpeg.media_duration(wide[-1]) * FPS)
            )
    count = sum(counts)
    for portrait in (False, True):
        name = "dashboard" if portrait else "widescreen"
        jobs.progress(80 if portrait else 65, f"Rendering {name} film")
        target = out / (name + ".mp4")
        parts = [p.out for p, _ in shots] if portrait else wide
        with jobs.stage(name, target, *parts) as needed:
            if needed:
                frames = (
                    dashboard_frames(title, date, track, route, shots, counts)
                    if portrait
                    else wide_frames(title, date, route, count)
                )
                partial = out / ("." + name + ".partial.mp4")
                compose(parts, partial, frames, count, portrait)
                partial.replace(target)
        yield target
