"""Decode embedded GPS, combine camera samples and export GPX."""

from __future__ import annotations

import datetime as dt
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .cameras import Clip, GpsDecoder


@dataclass
class GpsPoint:
    time: dt.datetime
    lat: float
    lon: float
    speed_kmh: float
    heading: float
    alt_m: float


_GPS_CACHE: Dict[Path, tuple[GpsDecoder, Optional[List[GpsPoint]]]] = {}


def _boxes(f, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, typ = struct.unpack(">I4s", head)
        hlen = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            hlen = 16
        elif size == 0:
            size = end - pos
        if size < hlen:
            return
        yield typ, pos, size, hlen
        pos += size


def _nmea_to_deg(raw: int) -> float:
    v = abs(raw) / 1e5  # ddmm.mmmmm
    deg = int(v // 100)
    value = deg + (v - deg * 100) / 60
    return -value if raw < 0 else value


def read_gps(clip: Clip) -> Optional[List[GpsPoint]]:
    """Read a camera-specific track when available, defaulting to the freeGPS decoder."""
    decode = clip.gps_decoder or decode_freegps
    cached = _GPS_CACHE.get(clip.path)
    if cached is not None and cached[0] is decode:
        return cached[1]
    try:
        points = decode(clip)
    except (OSError, ValueError, struct.error):
        points = None
    _GPS_CACHE[clip.path] = (decode, points)
    return points


def decode_freegps(clip: Clip) -> Optional[List[GpsPoint]]:
    """GPS track at about 1 point per second, or None if the file has no readable GPS.

    70mai cameras store one 16 KB 'freeGPS' block per video frame inside the media data, indexed
    by a 'gps ' box in the moov box. The values change once per second. Layout (little-endian,
    offsets within a block): 0x1e status ('A' = fix), 0x1f latitude and 0x23 longitude
    (NMEA ddmm.mmmmm x 100000), 0x27 heading (degrees), 0x2b speed (km/h), 0x2f altitude (m).
    There is no timestamp, so time = clip start + frame number / fps.
    """
    points: Optional[List[GpsPoint]] = None
    with open(clip.path, "rb") as f:
        f.seek(0, 2)
        end = f.tell()
        moov = next(((p, s, h) for t, p, s, h in _boxes(f, 0, end) if t == b"moov"), None)
        gps = None
        if moov:
            gps = next(
                (
                    (p, s, h)
                    for t, p, s, h in _boxes(f, moov[0] + moov[2], moov[0] + moov[1])
                    if t == b"gps "
                ),
                None,
            )
        if gps:
            f.seek(gps[0] + gps[2])
            body = f.read(gps[1] - gps[2])
            entries = [struct.unpack(">II", body[i : i + 8]) for i in range(8, len(body) - 7, 8)]
            entries = [e for e in entries if e[1] >= 0x34]
            if entries:
                step = max(1, int(round(clip.fps)))
                points = []
                for i in range(0, len(entries), step):
                    off, _ = entries[i]
                    f.seek(off)
                    b = f.read(0x34)
                    if len(b) < 0x34 or b[4:12] != b"freeGPS ":
                        continue
                    if b[0x1E:0x1F] != b"A":  # no satellite fix at this moment
                        continue
                    lat_raw, lon_raw = struct.unpack_from("<ii", b, 0x1F)
                    heading, speed, alt = struct.unpack_from("<iii", b, 0x27)
                    lat, lon = _nmea_to_deg(lat_raw), _nmea_to_deg(lon_raw)
                    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= speed < 400):
                        points = None  # not the layout we know; don't guess
                        break
                    points.append(
                        GpsPoint(
                            clip.start + dt.timedelta(seconds=i / clip.fps),
                            lat,
                            lon,
                            float(speed),
                            float(heading % 360),
                            float(alt),
                        )
                    )
    return points


def gps_for_window(clips: Sequence[Clip], start: dt.datetime, end: dt.datetime) -> List[GpsPoint]:
    pts: Dict[dt.datetime, GpsPoint] = {}
    for c in clips:
        if c.end < start or c.start > end:
            continue
        for p in read_gps(c) or []:
            if start <= p.time <= end:
                pts.setdefault(p.time.replace(microsecond=0), p)
    return [pts[k] for k in sorted(pts)]


def speed_range(speeds: Sequence[float], sep: str) -> str:
    lo, hi = round(min(speeds)), round(max(speeds))
    return f"{lo} km/h" if lo == hi else f"{lo}{sep}{hi} km/h"


def haversine_km(a: GpsPoint, b: GpsPoint) -> float:
    r = 6371.0088
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def track_distance_km(points: Sequence[GpsPoint]) -> float:
    total = 0.0
    for a, b in zip(points, points[1:]):
        secs = (b.time - a.time).total_seconds()
        if secs <= 0 or secs > 30:
            continue
        d = haversine_km(a, b)
        if d / (secs / 3600) > 300:  # GPS glitch, not a real jump
            continue
        total += d
    return total


def write_gpx(points: Sequence[GpsPoint], path: Path, name: str) -> None:
    """GPX 1.0 (has <speed> and <course>). Times are converted from this computer's time zone to UTC."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.0" creator="dashcam-toolkit" xmlns="http://www.topografix.com/GPX/1/0">',
        f"  <trk><name>{name}</name><trkseg>",
    ]
    for p in points:
        utc = p.time.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(
            f'    <trkpt lat="{p.lat:.6f}" lon="{p.lon:.6f}"><ele>{p.alt_m:.0f}</ele><time>{utc}</time>'
            f"<course>{p.heading:.0f}</course><speed>{p.speed_kmh / 3.6:.2f}</speed></trkpt>"
        )
    lines += ["  </trkseg></trk>", "</gpx>", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def clear_cache(path: Path) -> None:
    _GPS_CACHE.pop(path, None)
