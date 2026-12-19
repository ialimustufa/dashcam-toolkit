"""Offline video replay and synchronized route data."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Sequence, Tuple

from .cameras import Clip
from .gps import GpsPoint, track_distance_km
from .motion import Manoeuvre, point_forces
from .telemetry import Timeline

LEAFLET_TAGS = (
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" '
    'integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" '
    'integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>'
)


def write_replay(
    path: Path,
    title: str,
    start: dt.datetime,
    duration: float,
    points: Sequence[GpsPoint],
    videos: Sequence[Tuple[str, Path, Timeline]],
    manoeuvres: Sequence[Manoeuvre],
    emergencies: Sequence[Clip],
    tiles: bool,
) -> None:
    from html import escape
    from urllib.parse import quote

    t0 = min([start] + [p.time for p in points[:1]])

    def rel(t: dt.datetime) -> float:
        return round((t - t0).total_seconds(), 2)

    def place(t: dt.datetime) -> Tuple[float, float]:
        p = min(points, key=lambda p: abs((p.time - t).total_seconds()))
        return p.lat, p.lon

    events = []
    for m in manoeuvres:
        events.append(
            {
                "s": rel(m.time),
                "kind": m.kind,
                "label": m.label,
                "lat": m.lat,
                "lon": m.lon,
                "note": f"saved by the camera ({m.saved_by})" if m.saved_by else "not saved by the camera",
            }
        )
    for c in emergencies:
        lat, lon = place(c.trigger)
        events.append(
            {
                "s": rel(c.trigger),
                "kind": "emergency clip",
                "label": "Emergency clip (the camera's G-sensor or button)",
                "lat": lat,
                "lon": lon,
                "note": c.path.name,
            }
        )
    events.sort(key=lambda e: e["s"])
    forces = point_forces(points)
    end = start + dt.timedelta(seconds=duration)
    data = {
        "title": title,
        "when": f"{start:%d %b %Y, %H:%M}-{end:%H:%M}",
        "t0": t0.isoformat(sep=" ", timespec="seconds"),
        "duration": round(duration, 1),
        "distance_km": round(track_distance_km(points), 2),
        "max_speed": max((p.speed_kmh for p in points), default=0),
        "tiles": tiles,
        "points": [
            [rel(p.time), round(p.lat, 6), round(p.lon, 6), p.speed_kmh, p.heading]
            + list(g or (None, None))
            for p, g in zip(points, forces)
        ],
        "videos": [
            {
                "camera": cam,
                "name": f.name,
                "src": quote(f.name),
                "timeline": [[round(off, 3), rel(start), round(d, 3)] for off, start, d in tl],
            }
            for cam, f, tl in videos
        ],
        "events": events,
    }
    blob = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    html = (
        Path(__file__)
        .with_name("replay.html")
        .read_text(encoding="utf-8")
        .replace("__TITLE__", escape(title))
        .replace("__LEAFLET__", LEAFLET_TAGS if tiles else "")
        .replace("__DATA__", blob)
    )
    path.write_text(html, encoding="utf-8")
