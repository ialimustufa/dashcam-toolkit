"""Group camera coverage by time and fill recording gaps."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import List, Optional, Sequence

from .cameras import CAMERA_ORDER, Clip
from .common import subtract
from .gps import GpsPoint, gps_for_window


@dataclass
class Trip:
    index: int
    clips: List[Clip]

    @property
    def start(self) -> dt.datetime:
        return min(c.start for c in self.clips)

    @property
    def end(self) -> dt.datetime:
        return max(c.end for c in self.clips)

    @property
    def duration(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def cameras(self) -> List[str]:
        return sorted({c.camera for c in self.clips}, key=lambda k: CAMERA_ORDER.get(k, 9))

    def camera_clips(self, camera: str) -> List[Clip]:
        return sorted((c for c in self.clips if c.camera == camera), key=lambda c: c.start)

    @property
    def size(self) -> int:
        return sum(c.size for c in self.clips)

    def label(self) -> str:
        return f"{self.start:%Y-%m-%d %H:%M}-{self.end:%H:%M}"


def group_trips(clips: Sequence[Clip], gap_min: float, kinds: Sequence[str] = ("normal",)) -> List[Trip]:
    """Drives: runs of `kinds` clips with less than gap_min minutes between them.

    Emergency and parking clips that fill a hole in a drive's recording are added to it. Many cameras
    (70mai among them) stop the normal recording while they save an emergency clip, so without them a
    drive would skip the very moments the G-sensor caught."""
    pool = sorted((c for c in clips if c.kind in kinds), key=lambda c: c.start)
    trips: List[List[Clip]] = []
    current_end: Optional[dt.datetime] = None
    for c in pool:
        if current_end is None or (c.start - current_end).total_seconds() > gap_min * 60:
            trips.append([])
            current_end = c.end
        trips[-1].append(c)
        current_end = max(current_end, c.end)
    extra = [c for c in clips if c.kind not in kinds]
    for t in trips:
        t += fillers(t, extra)
    return [Trip(i + 1, t) for i, t in enumerate(trips)]


def fillers(drive: Sequence[Clip], extra: Sequence[Clip], reach: float = 2.0) -> List[Clip]:
    """The clips in `extra` that add at least a second of footage a drive's own clips don't have, for a
    camera of the drive, inside it or carrying straight on from its start or end (within `reach` s)."""
    found: List[Clip] = []
    for cam in {c.camera for c in drive}:
        mine = [c for c in drive if c.camera == cam]
        lo = min(c.start for c in mine) - dt.timedelta(seconds=reach)
        hi = max(c.end for c in mine) + dt.timedelta(seconds=reach)
        spans = [(c.start, c.end) for c in mine]
        for e in sorted(
            (c for c in extra if c.camera == cam and c.end > lo and c.start < hi), key=lambda c: c.start
        ):
            free = [(e.start, e.end)]
            for sp in spans:
                free = subtract(free, sp)
            if sum((b - a).total_seconds() for a, b in free) >= 1.0:
                found.append(e)
                spans.append((e.start, e.end))
    return found


def trip_gps(trip: Trip) -> List[GpsPoint]:
    for cam in trip.cameras:
        pts = gps_for_window(trip.camera_clips(cam), trip.start, trip.end)
        if pts:
            return pts
    return []
