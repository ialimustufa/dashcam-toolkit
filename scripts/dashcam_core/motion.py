"""Analyse movement, detect manoeuvres and interpolate dashboard values."""

from __future__ import annotations

import bisect
import datetime as dt
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .cameras import Clip
from .gps import GpsPoint, gps_for_window, haversine_km

GRAVITY = 9.81
MIN_TURN_KMH = 15  # below this the GPS heading is too unsteady to measure turning
TURN_WINDOW_S = 4  # a turn one way and back again within this many seconds is a swerve


@dataclass
class Manoeuvre:
    kind: str  # "hard braking", "sharp acceleration", "sharp turn" or "swerve"
    time: dt.datetime  # the sharpest moment
    g: float  # strongest force, averaged over 2 seconds, in g
    start: dt.datetime
    end: dt.datetime
    speed_from: float
    speed_to: float
    lat: float
    lon: float
    direction: str = ""  # "left" or "right" for turns
    saved_by: str = ""  # emergency clip that already covers this moment, if any

    @property
    def slug(self) -> str:
        return self.kind.replace(" ", "-")

    @property
    def label(self) -> str:
        secs = max(1, round((self.end - self.start).total_seconds()))
        if self.kind in ("hard braking", "sharp acceleration"):
            return (
                f"{self.kind.capitalize()} {self.g:.2f} g: {self.speed_from:.0f} to {self.speed_to:.0f} km/h "
                f"in {secs} s"
            )
        if self.kind == "sharp turn":
            return f"Sharp {self.direction} turn {self.g:.2f} g at {self.speed_from:.0f} km/h"
        return f"Swerve {self.g:.2f} g at {self.speed_from:.0f} km/h ({self.direction} first)"

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "time": self.time.isoformat(sep=" ", timespec="seconds"),
            "g": round(self.g, 3),
            "start": self.start.isoformat(sep=" ", timespec="seconds"),
            "end": self.end.isoformat(sep=" ", timespec="seconds"),
            "speed_from_kmh": self.speed_from,
            "speed_to_kmh": self.speed_to,
            "direction": self.direction,
            "lat": round(self.lat, 6),
            "lon": round(self.lon, 6),
            "saved_by_camera": self.saved_by or None,
            "description": self.label,
        }


def gps_runs(points: Sequence[GpsPoint], max_gap: float = 1.6) -> List[List[GpsPoint]]:
    """Split a track where points are missing, so a gap never looks like sudden braking."""
    runs: List[List[GpsPoint]] = []
    for p in points:
        if runs and 0 < (p.time - runs[-1][-1].time).total_seconds() <= max_gap:
            runs[-1].append(p)
        else:
            runs.append([p])
    return [r for r in runs if len(r) >= 3]


def _despike(vals: Sequence[float], limit: float) -> List[float]:
    """Remove one-point GPS glitches (a value far from both neighbours). A real change, such as a steady
    fall in speed or the peak of a swerve, stays as it is."""
    out = list(vals)
    for i in range(1, len(vals) - 1):
        mid = sorted(vals[i - 1 : i + 2])[1]
        if abs(vals[i] - mid) > limit:
            out[i] = mid
    return out


def _unwrap(headings: Sequence[float]) -> List[float]:
    out = [headings[0]]
    for h in headings[1:]:
        out.append(out[-1] + (h - out[-1] + 180) % 360 - 180)
    return out


def _clusters(hits: Sequence[Tuple[int, int, float]]) -> List[List[Tuple[int, int, float]]]:
    """Group overlapping (i, j, value) windows."""
    groups: List[List[Tuple[int, int, float]]] = []
    for h in sorted(hits):
        if groups and h[0] <= groups[-1][-1][1]:
            groups[-1].append(h)
        else:
            groups.append([h])
    return groups


def find_manoeuvres(
    points: Sequence[GpsPoint], brake_g: float = 0.3, accel_g: float = 0.3, turn_g: float = 0.4
) -> Tuple[List[Manoeuvre], Dict[str, Tuple[float, Optional[dt.datetime]]]]:
    """Hard braking, sharp acceleration, sharp turns and swerves, from the 1-per-second GPS speed and heading.

    Forces are averaged over 2 seconds, which smooths out GPS noise (and also means a short jolt reads lower
    than a G-sensor would show). Returns (manoeuvres strongest first, strongest value of each kind found)."""
    found: List[Manoeuvre] = []
    peak: Dict[str, Tuple[float, Optional[dt.datetime]]] = {
        "braking": (0.0, None),
        "acceleration": (0.0, None),
        "turning": (0.0, None),
    }
    for run in gps_runs(points):
        n = len(run)
        times = [p.time for p in run]
        raw = [p.speed_kmh for p in run]
        v = _despike(raw, 8)
        hd = _despike(_unwrap([p.heading for p in run]), 45)
        lon_hits, lat_hits = [], []
        for i in range(n - 2):
            j = i + 2
            secs = (times[j] - times[i]).total_seconds()
            if not 1.5 <= secs <= 3.2:
                continue
            a = (v[j] - v[i]) / 3.6 / secs / GRAVITY
            lon_hits.append((i, j, a))
            mid = times[i] + (times[j] - times[i]) / 2
            if -a > peak["braking"][0]:
                peak["braking"] = (-a, mid)
            if a > peak["acceleration"][0]:
                peak["acceleration"] = (a, mid)
            seg = v[i : j + 1]
            if min(seg) >= MIN_TURN_KMH:
                lat = math.radians(hd[j] - hd[i]) / secs * (sum(seg) / len(seg) / 3.6) / GRAVITY
                lat_hits.append((i, j, lat))
                if abs(lat) > peak["turning"][0]:
                    peak["turning"] = (abs(lat), mid)

        def make(kind: str, group, direction: str = "") -> Manoeuvre:
            i, j, val = max(group, key=lambda h: abs(h[2]))
            s, e = group[0][0], group[-1][1]
            if kind == "hard braking":  # widen to the whole slow-down
                while s > 0 and v[s - 1] > v[s]:
                    s -= 1
                while e < n - 1 and v[e + 1] < v[e]:
                    e += 1
            elif kind == "sharp acceleration":
                while s > 0 and v[s - 1] < v[s]:
                    s -= 1
                while e < n - 1 and v[e + 1] > v[e]:
                    e += 1
            m = run[(i + j) // 2]
            speed_from = (
                raw[s]
                if kind in ("hard braking", "sharp acceleration")
                else round(sum(v[i : j + 1]) / (j - i + 1))
            )
            return Manoeuvre(
                kind,
                times[i] + (times[j] - times[i]) / 2,
                abs(val),
                times[s],
                times[e],
                speed_from,
                raw[e],
                m.lat,
                m.lon,
                direction,
            )

        for g in _clusters([h for h in lon_hits if h[2] <= -brake_g]):
            found.append(make("hard braking", g))
        for g in _clusters([h for h in lon_hits if h[2] >= accel_g]):
            found.append(make("sharp acceleration", g))
        for sign, direction in ((1, "right"), (-1, "left")):
            for g in _clusters([h for h in lat_hits if h[2] * sign >= turn_g]):
                m = make("sharp turn", g, direction)
                # A strong turn the other way just before or after makes it a swerve.
                back = [
                    h
                    for h in lat_hits
                    if h[2] * -sign >= turn_g / 2
                    and abs((times[h[0]] - m.time).total_seconds()) <= TURN_WINDOW_S + 1
                ]
                if back:
                    other = max(back, key=lambda h: abs(h[2]))
                    m.kind = "swerve"
                    m.g = max(m.g, abs(other[2]))
                    m.direction = (
                        direction if times[other[0]] > times[g[0][0]] else ("left" if sign > 0 else "right")
                    )
                    m.start = min(m.start, times[other[0]])
                    m.end = max(m.end, times[other[1]])
                found.append(m)
    # One slow-down can cross the threshold twice, and a swerve is found from both of its halves: keep the
    # strongest of each overlapping group.
    found.sort(key=lambda m: -m.g)
    kept: List[Manoeuvre] = []
    for m in found:
        if not any(k.kind == m.kind and m.start <= k.end and k.start <= m.end for k in kept):
            kept.append(m)
    return kept, peak


def point_forces(points: Sequence[GpsPoint]) -> List[Optional[Tuple[float, float]]]:
    """(forward, sideways) force in g at each point, from the speed and heading 1 s either side: the same
    2-second average find_manoeuvres uses. Forward is negative when braking; sideways is negative turning left.
    None where it can't be worked out (the ends of the track, or next to a gap in the GPS)."""
    found: Dict[int, Tuple[float, float]] = {}
    for run in gps_runs(points):
        v = _despike([p.speed_kmh for p in run], 8)
        hd = _despike(_unwrap([p.heading for p in run]), 45)
        for i in range(1, len(run) - 1):
            secs = (run[i + 1].time - run[i - 1].time).total_seconds()
            if not 1.5 <= secs <= 3.2:
                continue
            fwd = (v[i + 1] - v[i - 1]) / 3.6 / secs / GRAVITY
            side = 0.0
            if min(v[i - 1 : i + 2]) >= MIN_TURN_KMH:
                side = math.radians(hd[i + 1] - hd[i - 1]) / secs * (v[i] / 3.6) / GRAVITY
            clamp = lambda g: round(max(-2.0, min(2.0, g)), 3)
            found[id(run[i])] = (clamp(fwd), clamp(side))
    return [found.get(id(p)) for p in points]


def all_gps(clips: Sequence[Clip]) -> List[GpsPoint]:
    """The whole GPS track in this footage, one point per second, from whichever clips have one."""
    if not clips:
        return []
    return gps_for_window(clips, min(c.start for c in clips), max(c.end for c in clips))


def mark_saved(found: Sequence[Manoeuvre], clips: Sequence[Clip]) -> None:
    events = [c for c in clips if c.kind == "event"]
    for m in found:
        c = next((c for c in events if c.start <= m.time <= c.end), None)
        m.saved_by = c.path.name if c else ""


NO_GPS_SECONDS = 5  # longer than this between GPS points counts as a gap (a tunnel), as on the replay page


class Track:
    """A GPS track to look up by seconds from t0, with the G-forces and the distance so far."""

    def __init__(self, points: Sequence[GpsPoint], t0: dt.datetime):
        self.p = list(points)
        self.s = [(p.time - t0).total_seconds() for p in self.p]
        self.g = point_forces(self.p)
        self.km = [0.0]
        for a, b in zip(self.p, self.p[1:]):
            secs, d = (b.time - a.time).total_seconds(), haversine_km(a, b)
            self.km.append(self.km[-1] + (d if 0 < secs <= 30 and d / (secs / 3600) <= 300 else 0.0))

    def at(self, s: float):
        """(lat, lon, km/h, forward g, sideways g, km, gps). Without GPS the position is a straight-line guess
        (or the nearest end of the track) and gps is False."""
        i = bisect.bisect_right(self.s, s) - 1
        if i < 0 or i >= len(self.s) - 1:
            k = 0 if i < 0 else len(self.s) - 1
            p, ok = self.p[k], abs(s - self.s[k]) <= 1.5
            g = self.g[k] if ok else None
            return p.lat, p.lon, p.speed_kmh if ok else 0.0, g and g[0], g and g[1], self.km[k], ok
        a, b, span = self.p[i], self.p[i + 1], self.s[i + 1] - self.s[i]
        f = (s - self.s[i]) / span if span > 0 else 0.0
        ga, gb = self.g[i], self.g[i + 1]
        gl = gt = None
        if ga and gb:
            gl, gt = ga[0] + (gb[0] - ga[0]) * f, ga[1] + (gb[1] - ga[1]) * f
        elif ga or gb:
            gl, gt = ga or gb
        return (
            a.lat + (b.lat - a.lat) * f,
            a.lon + (b.lon - a.lon) * f,
            a.speed_kmh + (b.speed_kmh - a.speed_kmh) * f,
            gl,
            gt,
            self.km[i] + (self.km[i + 1] - self.km[i]) * f,
            span <= NO_GPS_SECONDS,
        )
