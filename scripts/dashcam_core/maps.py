"""Project tracks and assemble optional map imagery."""

from __future__ import annotations

import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

from .drawing import AMBER, Canvas, fill_path, polyline_stroke
from .gauges import C_BG
from .gps import GpsPoint
from .motion import NO_GPS_SECONDS


def world_px(lat: float, lon: float, z: int) -> Tuple[float, float]:
    """Web Mercator pixel position at zoom z (the tile servers' coordinates)."""
    n = 256 * 2**z
    s = math.sin(math.radians(max(-85.0, min(85.0, lat))))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def esri_tiles(layer: str, z: int, xs: range, ys: range, td: Path) -> Dict[Tuple[int, int], Path]:
    import urllib.request

    def get(xy):
        x, y = xy
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/{layer}/MapServer/tile/{z}/{y}/{x}"
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent": "dashcam-toolkit"}), timeout=20
            ) as r:
                data = r.read()
        except Exception:
            return xy, None
        if len(data) < 100:
            return xy, None
        dest = td / f"{layer}-{z}-{x}-{y}"
        dest.write_bytes(data)
        return xy, dest

    with ThreadPoolExecutor(max_workers=8) as pool:
        return {xy: p for xy, p in pool.map(get, [(x, y) for x in xs for y in ys]) if p}


def decode_tile(base: Path, labels: Optional[Path]) -> Optional[bytes]:
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(base)]
    if labels:
        args += [
            "-i",
            str(labels),
            "-filter_complex",
            "[0]format=rgba[a];[1]format=rgba[b];[a][b]overlay=format=rgb,format=rgba",
        ]
    args += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
    r = subprocess.run(args, capture_output=True)
    return r.stdout if r.returncode == 0 and len(r.stdout) == 256 * 256 * 4 else None


def follow_map(points: Sequence[GpsPoint], view_w: int, view_h: int, tiles: bool, td: Path):
    """A map of the route big enough for a view_w x view_h window centred on any point of it.
    Returns (canvas, zoom, world x and y of its top-left corner, whether map tiles loaded)."""
    lats, lons = [p.lat for p in points], [p.lon for p in points]
    for z in range(16, 2, -1):
        (x0, y0), (x1, y1) = world_px(max(lats), min(lons), z), world_px(min(lats), max(lons), z)
        if x1 - x0 <= 2.5 * view_w and y1 - y0 <= 2.5 * view_h:
            break
    w, h = int(x1 - x0) + view_w + 4, int(y1 - y0) + view_h + 4
    ox, oy = x0 - view_w / 2 - 2, y0 - view_h / 2 - 2
    cv = Canvas(w, h, C_BG + (255,))
    loaded = False
    if tiles:
        xs, ys = (
            range(int(ox // 256), int((ox + w) // 256) + 1),
            range(int(oy // 256), int((oy + h) // 256) + 1),
        )
        base = esri_tiles("World_Dark_Gray_Base", z, xs, ys, td)
        labels = esri_tiles("World_Dark_Gray_Reference", z, xs, ys, td) if base else {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            done = pool.map(lambda xy: (xy, decode_tile(base[xy], labels.get(xy))), list(base))
            for (x, y), rgba in done:
                if rgba:
                    cv.paste(int(round(x * 256 - ox)), int(round(y * 256 - oy)), 256, 256, rgba)
                    loaded = True
    xy = [(wx - ox, wy - oy) for wx, wy in (world_px(p.lat, p.lon, z) for p in points)]
    runs, gaps = [[xy[0]]], []
    for k in range(1, len(points)):
        if (points[k].time - points[k - 1].time).total_seconds() > NO_GPS_SECONDS:
            gaps.append((xy[k - 1], xy[k]))
            runs.append([])
        runs[-1].append(xy[k])
    for (ax, ay), (bx, by) in gaps:  # a dashed line across a tunnel
        n = max(1, int(math.hypot(bx - ax, by - ay) / 14))
        dashes = [
            [
                (ax + (bx - ax) * i / n, ay + (by - ay) * i / n),
                (ax + (bx - ax) * (i + 0.5) / n, ay + (by - ay) * (i + 0.5) / n),
            ]
            for i in range(n)
        ]
        fill_path(cv, [c for d in dashes for c in polyline_stroke(d, 4)], AMBER + (170,))
    shapes = [c for r in runs if len(r) > 1 for c in polyline_stroke(r, 11)]
    fill_path(cv, shapes, (0, 0, 0, 120))
    fill_path(cv, [c for r in runs if len(r) > 1 for c in polyline_stroke(r, 6)], AMBER + (255,))
    return cv, z, ox, oy, loaded
