"""Sample and render labelled contact sheets."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from . import jobs
from .cameras import Clip
from .common import die, fmt_time, info
from .drawing import AMBER, GREY, WHITE, Canvas, text_width
from .gps import GpsPoint


def grab_rgb(clip: Clip, offset: float, w: int, h: int) -> Optional[bytes]:
    """One frame, scaled to fit w x h (letterboxed), as raw RGB."""
    vf = (
        f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x181a1d"
    )
    for t in (offset, offset - 0.5, offset - 1.5):
        if t < 0:
            continue
        r = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{t:.3f}",
                "-i",
                str(clip.path),
                "-an",
                "-frames:v",
                "1",
                "-vf",
                vf,
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ],
            capture_output=True,
        )
        if r.returncode == 0 and len(r.stdout) >= w * h * 3:
            return r.stdout[: w * h * 3]
    return None


def nice_interval(total_seconds: float, per_sheet: int, max_sheets: int = 8) -> int:
    """Seconds between frames so a stretch of footage fits on a handful of sheets."""
    need = total_seconds / (per_sheet * max_sheets)
    for step in (2, 5, 10, 15, 20, 30, 60, 90, 120, 180, 300, 600):
        if step >= need:
            return step
    return 900


@dataclass
class Tile:
    time: dt.datetime
    clip: Clip
    offset: float
    speed: Optional[float] = None
    rgb: Optional[bytes] = None


def sample_tiles(
    clips: Sequence[Clip], cam: str, start: dt.datetime, end: dt.datetime, every: float
) -> List[Tile]:
    """One frame every `every` seconds of one camera's footage between start and end."""
    tiles: List[Tile] = []
    order = {"normal": 0, "event": 1, "parking": 2}
    mine = sorted(
        (c for c in clips if c.camera == cam and c.end > start and c.start < end),
        key=lambda c: (order.get(c.kind, 3), c.start),
    )
    t = start
    while t <= end:
        c = next(
            (c for c in mine if c.start <= t and (t - c.start).total_seconds() < c.duration - 0.3), None
        )
        if c:
            tiles.append(Tile(t, c, (t - c.start).total_seconds()))
            t += dt.timedelta(seconds=every)
        else:
            # Skip ahead to the next footage rather than stepping through a gap.
            nxt = min((c.start for c in mine if c.start > t), default=None)
            if nxt is None:
                break
            t = max(t + dt.timedelta(seconds=every), nxt) if (nxt - t).total_seconds() < every else nxt
    return tiles


def render_sheet(tiles: Sequence[Tile], cols: int, tw: int, th: int, header: str, path: Path) -> bool:
    m, gap, head_h = 10, 6, 34
    scale = 2 if tw >= 220 else 1
    label_h = 7 * scale + 8
    rows = (len(tiles) + cols - 1) // cols
    W = 2 * m + cols * tw + (cols - 1) * gap
    H = head_h + m + rows * (th + label_h) + (rows - 1) * gap + m
    cv = Canvas(W, H)
    cv.text(m, 10, header, WHITE, 2 if text_width(header, 2) <= W - 2 * m else 1)
    for k, tile in enumerate(tiles):
        x = m + (k % cols) * (tw + gap)
        y = head_h + m + (k // cols) * (th + label_h + gap)
        if tile.rgb:
            cv.paste(x, y, tw, th, tile.rgb)
        else:
            cv.rect(x, y, tw, th, (40, 43, 48))
            cv.text(x + 8, y + 8, "NO PICTURE", GREY, scale)
        cv.rect(x, y + th, tw, label_h, (0, 0, 0))
        after = cv.text(x + 4, y + th + 4, f"{tile.time:%H:%M:%S}", WHITE, scale)
        if tile.speed is not None:
            cv.text(after + 6 * scale, y + th + 4, f"{tile.speed:.0f} KM/H", AMBER, scale)
        if tile.clip.kind == "event":
            tag = "EMERGENCY"
            cv.text(x + tw - text_width(tag, scale) - 4, y + th + 4, tag, (255, 90, 79), scale)
    return cv.save_jpeg(path)


def write_sheets(
    mine: Sequence[Clip],
    cam: str,
    ws: dt.datetime,
    we: dt.datetime,
    every: float,
    cols: int,
    rows: int,
    tile_width: int,
    by_sec: Dict[dt.datetime, GpsPoint],
    out_dir: Path,
    quiet: bool,
) -> List[dict]:
    """Contact sheets of one camera between ws and we (one drive), with each frame's time and speed."""
    tiles = sample_tiles(mine, cam, ws, we, every)
    if not tiles:
        return []
    ref = mine[0].video or {}
    vw, vh = int(ref.get("width") or 4), int(ref.get("height") or 3)
    tw = max(120, tile_width // 2 * 2)
    th = max(68, int(round(tw * vh / vw / 2)) * 2)
    for tile in tiles:
        p = by_sec.get(tile.time.replace(microsecond=0)) or by_sec.get(
            (tile.time - dt.timedelta(seconds=1)).replace(microsecond=0)
        )
        tile.speed = p.speed_kmh if p else None
    if not quiet:
        info(
            f"{cam} camera, {fmt_time(ws)} to {we:%H:%M:%S}: {len(tiles)} frames, one every {every:g} s ..."
        )
    per_sheet = cols * rows
    chunks = [tiles[i : i + per_sheet] for i in range(0, len(tiles), per_sheet)]
    sheets = []
    for k, chunk in enumerate(chunks, 1):
        name = f"{chunk[0].time:%Y-%m-%d_%H-%M-%S}_to_{chunk[-1].time:%H-%M-%S}_{cam}_every{every:g}s.jpg"
        header = (
            f"{chunk[0].time:%Y-%m-%d}  {cam}  {chunk[0].time:%H:%M:%S}-{chunk[-1].time:%H:%M:%S}  "
            f"every {every:g} s  sheet {k}/{len(chunks)}"
        )
        path = out_dir / name
        with jobs.stage(name, path) as render:
            if render:
                with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 4)) as pool:
                    images = pool.map(lambda tl: grab_rgb(tl.clip, tl.offset, tw, th), chunk)
                    for tile, rgb in zip(chunk, images):
                        tile.rgb = rgb
                if not render_sheet(chunk, cols, tw, th, header, path):
                    die(f"couldn't write {path}")
                for tile in chunk:
                    tile.rgb = None
        sheets.append(
            {
                "sheet": str(path),
                "camera": cam,
                "from": chunk[0].time.isoformat(sep=" "),
                "to": chunk[-1].time.isoformat(sep=" "),
                "every_seconds": every,
                "frames": [
                    {
                        "time": tl.time.isoformat(sep=" "),
                        "speed_kmh": tl.speed,
                        "clip": tl.clip.path.name,
                        "offset_s": round(tl.offset, 1),
                    }
                    for tl in chunk
                ],
            }
        )
        if not quiet:
            info(f"  {path}")
    return sheets
