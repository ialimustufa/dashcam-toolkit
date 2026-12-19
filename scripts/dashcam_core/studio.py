"""Photo, print and silent H.264 exports using the toolkit canvas and FFmpeg."""

import datetime as dt
import math
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

from .archive import preview

STYLES = (
    "classic",
    "polaroid",
    "cinematic",
    "minimal",
    "retro",
    "editorial",
    "explorer",
    "coordinates",
    "monochrome",
    "triptych",
    "palette",
    "then-now",
    "diptych",
)
SIZES = {
    "print": (1800, 1200),
    "portrait": (1080, 1350),
    "square": (1200, 1200),
    "phone": (1080, 1920),
    "desktop": (1920, 1080),
}
INK, PAPER, ORANGE = (21, 33, 36), (248, 244, 232), (239, 88, 50)


def color(hexcode):
    return tuple(bytes.fromhex(hexcode[1:]))


def label(dc, cv, x, y, text, size, ink, width, bold=False, anchor="l"):
    text = str(text)
    size = min(size, size * width / max(dc.measure(text, size, bold), 1))
    dc.draw_text(cv, x, y, text, size, ink, bold, anchor)


def palette_strip(cv, colors, x, y, w, h):
    for i, hexcode in enumerate(colors):
        a, b = int(i * w / len(colors)), int((i + 1) * w / len(colors))
        cv.rect(x + a, y, b - a, h, color(hexcode))


def path_plot(cv, tracks, box, ink):
    x, y, w, h = box
    points = [p for line in tracks for p in line]
    if not points:
        return
    lat = [p[0] for p in points]
    lon = [p[1] for p in points]
    mid = (max(lat) + min(lat)) / 2
    scale_x = max(0.01, math.cos(math.radians(mid)))
    scale = min(w / max((max(lon) - min(lon)) * scale_x, 0.00001), h / max(max(lat) - min(lat), 0.00001))
    center = (max(lon) + min(lon)) / 2
    for line in tracks:
        last = None
        for a, b in line:
            pos = round(x + w / 2 + (b - center) * scale_x * scale), round(y + h / 2 - (a - mid) * scale)
            if last:
                cv.line(*last, *pos, ink, 3)
            last = pos
        if last:
            cv.disc(*last, 5, ORANGE)


def fit(w, h, style):
    # Chroma subsampling otherwise rounds odd-sized photo panels down to even pixels.
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:exact=1,setsar=1"
    if style == "monochrome":
        vf += ",hue=s=0,eq=contrast=1.12"
    if style == "retro":
        vf += ",eq=contrast=0.92:saturation=0.82:brightness=0.03,colorbalance=rs=.08:bs=-.06"
    if style == "cinematic":
        vf += ",eq=contrast=1.09:saturation=.92"
    return vf


def photograph(db, f, w, h, style="classic"):
    if f["path"]:
        source = ["-ss", str(f["offset"]), "-i", str(f["path"])]
        data = None
        crop = "crop=iw:trunc(ih*0.88/2)*2:0:0,"
    else:
        data = preview(db, f)
        if not data:
            raise ValueError("no video or preview available for this memory")
        source, crop = ["-i", "pipe:0"], ""
    cmd = (
        ["ffmpeg", "-nostdin", "-v", "error"]
        + source
        + [
            "-vf",
            crop + fit(w, h, style),
            "-an",
            "-frames:v",
            "1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    p = subprocess.run(cmd, input=data, check=False, capture_output=True)
    if p.returncode or len(p.stdout) != w * h * 3:
        raise ValueError("frame unavailable: " + p.stderr.decode(errors="replace")[-300:])
    return p.stdout


def save(cv, path):
    if path.suffix == ".jpg":
        if not cv.save_jpeg(path):
            raise ValueError(f"could not write {path.name}")
    else:
        p = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{cv.w}x{cv.h}",
                "-i",
                "-",
                "-frames:v",
                "1",
                str(path),
            ],
            input=cv.px,
            check=False,
            capture_output=True,
        )
        if p.returncode:
            raise ValueError(p.stderr.decode(errors="replace")[-300:])


def card(dc, db, selected, style, size, title, caption, share, route):
    w, h = size
    f = selected[0]
    dark = style in ("cinematic", "editorial", "monochrome", "coordinates")
    paper, ink = (INK, PAPER) if dark else (PAPER, INK)
    if style == "retro":
        paper, ink = (245, 225, 185), (85, 53, 36)
    cv = dc.Canvas(w, h, paper)
    m = round(min(w, h) * 0.044)
    footer = int(min(w, h) * (0.245 if style == "polaroid" else 0.19))
    border = 0 if style in ("minimal", "editorial", "cinematic", "coordinates") else m
    top = border if style != "cinematic" else m
    if style == "editorial":
        top = int(0.145 * min(w, h))
    if style == "minimal":
        footer = 0
    area = w - 2 * border, h - footer - top
    n = len(selected)
    vertical = h > w
    gap = m // 3
    cw, ch = area
    if vertical:
        ch = (ch - (n - 1) * gap) // n
    else:
        cw = (cw - (n - 1) * gap) // n
    for i, frame in enumerate(selected):
        x, y = border + (0 if vertical else i * (cw + gap)), top + (i * (ch + gap) if vertical else 0)
        cv.paste(x, y, cw, ch, photograph(db, frame, cw, ch, style))
    date = f["time"].strftime("%d %b %Y").upper()
    line = caption or ("ROAD MEMORY" if share else date + "   /   " + f["camera"].upper())
    if style == "coordinates" and f["lat"] is not None and not share:
        line = f"{f['lat']:.5f}   {f['lon']:.5f}    /    {date}"
    if style == "then-now" and not share:
        line = "   /   ".join(item["time"].strftime("%d %b %Y").upper() for item in selected)
    if style == "minimal":
        cv.rect(m, h - 3 * m, w - 2 * m, 2 * m, paper)
        label(dc, cv, w // 2, h - 1.7 * m, title, 0.84 * m, ink, w - 3 * m, True, "m")
    elif style == "polaroid":
        label(dc, cv, w // 2, h - footer * 0.51, title, 1.6 * m, ink, w - 2 * m, False, "m")
        label(dc, cv, w // 2, h - footer * 0.24, line, 0.56 * m, ink, w - 2 * m, True, "m")
    else:
        side = w * 0.30
        if style == "editorial":
            label(dc, cv, m, top * 0.77, title, top * 0.82, ink, w - 2 * m, True)
            label(dc, cv, m, h - footer * 0.43, line, m * 0.85, ink, w - side - m * 2, True)
        else:
            label(dc, cv, m, h - footer * 0.48, title, 1.45 * m, ink, w - side - m * 2, True)
            label(dc, cv, m, h - footer * 0.21, line, m * 0.55, ink, w - side - m * 2, True)
        if style == "explorer" and route and not share:
            path_plot(cv, [route], (w - side, h - footer * 0.82, side - m, footer * 0.64), ink)
        elif style == "palette":
            palette_strip(
                cv,
                f["palette"],
                round(w - side),
                round(h - footer * 0.76),
                round(side - m),
                round(footer * 0.56),
            )
        else:
            cv.disc(w - m * 2, h - footer // 2, int(m * 0.68), ORANGE)
            cv.rect(w - m * 4, h - footer // 2, m * 3, max(2, m // 10), paper)
            cv.rect(w - m * 4, h - footer // 2 + m // 4, m * 3, max(2, m // 10), paper)
            cv.rect(w - m * 4, h - footer // 2 + m // 2, m * 3, max(2, m // 10), paper)
    return cv, (border, top, cw, ch)


def ff(args):
    p = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y"] + args, check=False, capture_output=True)
    if p.returncode:
        raise ValueError(p.stderr.decode(errors="replace")[-500:])


ENC = [
    "-an",
    "-map_metadata",
    "-1",
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-crf",
    "18",
    "-pix_fmt",
    "yuv420p",
    "-movflags",
    "+faststart",
]


def living(f, still, box, style, out):
    x, y, w, h = box
    # Play actual footage forward and back for a seamless silent loop.
    graph = (
        f"[1:v]crop=iw:trunc(ih*0.88/2)*2:0:0,{fit(w, h, style)},fps=24,split[a][b];"
        f"[b]reverse[r];[a][r]concat=n=2:v=1:a=0[v];[0:v][v]overlay={x}:{y}:shortest=1"
    )
    ff(
        [
            "-loop",
            "1",
            "-framerate",
            "24",
            "-i",
            str(still),
            "-ss",
            str(max(0, f["offset"] - 1.5)),
            "-t",
            "3",
            "-i",
            f["path"],
            "-filter_complex",
            graph,
            "-t",
            "6",
        ]
        + ENC
        + [str(out)]
    )


def photo_pairs(frames, style):
    """Build one reusable lookup per export instead of rescanning the library for every candidate."""
    by_time = defaultdict(list)
    by_cell = defaultdict(list)

    def cell(f):
        return math.floor(f["lat"] * 1000), math.floor(f["lon"] * 1000)

    for f in frames:
        if style == "diptych":
            by_time[f["camera"], f["time"].replace(microsecond=0)].append(f)
        elif f["lat"] is not None:
            by_cell[(f["camera"], *cell(f))].append(f)

    def partner(f):
        if style == "diptych":
            opposite = {"front": "rear", "rear": "front"}.get(f["camera"])
            second = f["time"].replace(microsecond=0)
            candidates = (
                p
                for i in range(-2, 3)
                for p in by_time.get((opposite, second + dt.timedelta(seconds=i)), ())
                if abs((p["time"] - f["time"]).total_seconds()) <= 2
            )
            return min(candidates, key=lambda p: abs(p["time"] - f["time"]), default=None)
        if f["lat"] is None:
            return None
        x, y = cell(f)
        candidates = (
            p
            for i in range(x - 1, x + 2)
            for j in range(y - 1, y + 2)
            for p in by_cell.get((f["camera"], i, j), ())
            if p["time"].date() != f["time"].date()
            and math.hypot(p["lat"] - f["lat"], p["lon"] - f["lon"]) < 0.001
        )
        return max(candidates, key=lambda p: abs(f["time"] - p["time"]), default=None)

    return partner


def poster(dc, db, frames, stats, title, path, size=(1800, 2400)):
    w, h = size
    m = int(w * 0.065)
    cv = dc.Canvas(w, h, INK)
    label(dc, cv, m, m * 1.32, "DASHCAM    /    WRAPPED", m * 0.34, PAPER, w - 2 * m, True)
    cv.disc(w - m - m // 4, int(m * 1.14), m // 4, ORANGE)
    label(dc, cv, m, h * 0.225, title, h * 0.108, PAPER, w - 2 * m, True)
    top, sh = int(h * 0.27), int(h * 0.39)
    if frames:
        cv.paste(m, top, w - 2 * m, sh, photograph(db, frames[0], w - 2 * m, sh))
    elif stats["routes"]:
        path_plot(cv, stats["routes"], (m, top, w - 2 * m, sh), PAPER)
    else:
        cv.disc(w // 2, top + sh // 2, sh // 3, ORANGE)
    palette_strip(cv, stats["palette"], m, top + sh, w - 2 * m, max(8, m // 4))
    numbers = [
        (f"{stats['km']:,.1f}" if stats["km"] is not None else "N/A", "GPS EST. KM"),
        (str(stats["drives"]), "DRIVES"),
        (dc.human_dur(stats["seconds"]), "RECORDED"),
    ]
    col = (w - 2 * m) // 3
    for i, (v, k) in enumerate(numbers):
        label(dc, cv, m + i * col, h * 0.792, v, h * 0.055, PAPER, col * 0.9, True)
        label(dc, cv, m + i * col, h * 0.825, k, h * 0.015, (182, 194, 188), col * 0.9, True)
    cv.rect(m, int(h * 0.864), w - 2 * m, 2, (78, 91, 90))
    label(dc, cv, m, h * 0.936, stats["personality"], h * 0.041, (255, 135, 90), w - 2 * m, True)
    save(cv, path)


def reel(dc, db, frames, out, portrait=True, cover=None, timelapse=False):
    w, h = (1080, 1920) if portrait else (1920, 1080)
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        folder = Path(td)
        parts = []
        timeline = ([None] if cover else []) + frames
        for i, f in enumerate(timeline):
            if not timelapse or i % 25 == 0:
                print(f"Rendering {out.name} · {i + 1}/{len(timeline)}", file=sys.stderr, flush=True)
            part = folder / f"{i:04}.mp4"
            vf = fit(w, h, "classic") + ",fps=24"
            duration = 3 if f is None else (0.25 if timelapse else 2.5)
            if f and f["path"] and not timelapse:
                source = ["-ss", str(max(0, f["offset"] - 1)), "-i", f["path"]]
                vf = "crop=iw:trunc(ih*0.88/2)*2:0:0," + vf + ",tpad=stop_mode=clone:stop_duration=3"
            else:
                still = cover
                if f:
                    still = folder / "still.jpg"
                    still.write_bytes(preview(db, f))
                source = ["-loop", "1", "-i", str(still)]
            ff(source + ["-vf", vf, "-t", str(duration)] + ENC + [str(part)])
            parts.append("file '" + part.name + "'")
        manifest = folder / "parts.txt"
        manifest.write_text("\n".join(parts) + "\n")
        ff(
            [
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                str(manifest),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(out),
            ]
        )


def story_card(dc, db, f, stats, index, path):
    """A distinct chapter per phone slide, with copy grounded in the selected period."""
    light = stats["sunsets"]
    stories = [
        ("TIME ON THE ROAD", dc.human_dur(stats["seconds"]), "of recorded journeys"),
        ("THE LONG WAY", dc.human_dur(stats["longest_seconds"]), "on the longest recorded drive"),
        ("CALENDAR", str(stats["days"]), "days with footage"),
        ("IN A ROW", str(stats["streak"]), "consecutive days recorded"),
        ("RHYTHM", f"{stats['busiest_hour']:02d}:00", "the busiest recorded hour"),
        ("YOUR COLOURS", stats["busiest_month"], "the month with the most footage"),
    ]
    if stats["km"] is not None:
        stories.insert(
            0, ("DISTANCE", f"{stats['km']:,.1f} km", f"GPS estimate · {stats['distance_source']}")
        )
    if light is not None:
        stories.insert(
            2,
            (
                "CHASING LIGHT",
                str(light),
                "day with footage near sunset" if light == 1 else "days with footage near sunset",
            ),
        )
        stories.insert(4, ("AT REST", dc.human_dur(stats["stopped_seconds"]), "stationary on GPS"))
    category, number, subtitle = stories[index % len(stories)]
    w, h = 1080, 1920
    paper, ink = (PAPER, INK) if index % 2 == 0 else (INK, PAPER)
    cv = dc.Canvas(w, h, paper)
    label(dc, cv, 74, 118, "DASHCAM   /   WRAPPED", 32, ink, 740, True)
    label(dc, cv, w - 74, 118, f"{index + 1:02}", 42, ink, 180, True, "r")
    cv.paste(0, 191, w, 972, photograph(db, f, w, 972))
    palette_strip(cv, f["palette"], 0, 1163, w, 24)
    label(dc, cv, 74, 1322, category, 39, ink, 920, True)
    label(dc, cv, 64, 1550, number, 202, ink, 940, True)
    label(dc, cv, 74, 1640, subtitle, 53, ink, 940)
    cv.rect(74, 1750, 932, 2, ink)
    cv.disc(94, 1825, 20, ORANGE)
    label(dc, cv, 140, 1840, stats["personality"], 40, ink, 860, True)
    save(cv, path)
