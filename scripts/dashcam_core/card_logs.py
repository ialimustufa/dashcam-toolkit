"""Discover 70mai logs and retain only days matched to the local video archive."""

import csv
import datetime as dt
from bisect import bisect_right
from collections import defaultdict
from itertools import groupby
from pathlib import Path

from . import archive, common, gps, motion, trip_route
from .fingerprints import snapshot


def discover(paths, video_exts):
    """Check the supplied folders and the card root above Normal/Front, Event/Back, etc."""
    folders = set()
    for path in paths:
        folder = Path(path).expanduser()
        if folder.suffix.lower() in video_exts:
            folder = folder.parent
        folders.add(folder)
        while folder.name.lower() in {"front", "back", "rear", "normal", "event", "events", "parking"}:
            folder = folder.parent
            folders.add(folder)
    logs = set()
    for folder in folders:
        try:
            for path in folder.iterdir():
                name = path.name.lower()
                if name.startswith("gpsdata") and name.endswith(".txt") and path.is_file():
                    logs.add(path)
        except OSError:
            continue  # Archived footage may be offline.
    return sorted(logs)


def save(db, points):
    # Rotating logs and repeated backups may overlap. Keep one ordered set of fixes per second.
    with db:
        db.executemany(
            "INSERT OR IGNORE INTO card_gps VALUES(?,?,?,?,?)",
            (
                (str(time), seq, p.lat, p.lon, p.speed_kmh)
                for time, fixes in groupby(points, key=lambda p: p.time)
                for seq, p in enumerate(fixes)
            ),
        )


def remember(db, paths):
    if not paths:
        return
    first, last = db.execute("SELECT (SELECT min(time) FROM gps),(SELECT max(time) FROM gps)").fetchone()
    if not first:
        common.warn("No embedded GPS to verify the card log. Skipping it.")
        return
    lo = dt.datetime.fromisoformat(first).replace(hour=0, minute=0, second=0, microsecond=0)
    hi = dt.datetime.fromisoformat(last).replace(hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(
        days=1
    )
    for path in sorted({p.expanduser().resolve() for p in paths}):
        try:
            sig = archive.signature(path)
            if db.execute(
                "SELECT 1 FROM verified_logs WHERE path=? AND signature=?", (str(path), sig)
            ).fetchone():
                continue
            before = snapshot(path)
            samples = trip_route.read_log(path, lo, hi)
            if snapshot(path) != before:
                raise ValueError("file changed while reading")
        except (OSError, ValueError, csv.Error) as exc:
            common.warn(f"Skipping GPS log {path.name}. {exc}")
            continue
        by_day = defaultdict(list)
        for p in samples:
            by_day[p.time.date()].append(p)
        matched = False
        for day, fixes in by_day.items():
            rows = db.execute(
                "SELECT time,lat,lon,speed FROM gps WHERE time>=? AND time<? AND speed>=5",
                (str(day), str(day + dt.timedelta(days=1))),
            )
            reference = (
                gps.GpsPoint(dt.datetime.fromisoformat(t).replace(microsecond=0), y, x, v, 0, 0)
                for t, y, x, v in rows
            )
            points = trip_route.usable(fixes)
            try:
                trip_route.verify(points, reference)
            except ValueError:
                continue
            save(db, points)
            matched = True
        if matched:
            with db:
                db.execute("INSERT OR REPLACE INTO verified_logs VALUES(?,?)", (str(path), sig))
        else:
            common.warn(f"Skipping GPS log {path.name}. No day matched the moving camera track.")


def tracks(db, dates, lo, hi):
    """Yield a day at a time so annual recaps need no second copy of the full GPS history."""
    for day in dates:
        start = dt.datetime.combine(day, dt.time())
        rows = db.execute(
            "SELECT time,lat,lon,speed FROM card_gps WHERE time>=? AND time<? ORDER BY time,seq",
            (str(max(lo, start)), str(min(hi, start + dt.timedelta(days=1)))),
        )
        points = [gps.GpsPoint(dt.datetime.fromisoformat(t), y, x, v, 0, 0) for t, y, x, v in rows]
        if len(points) >= 2:
            yield trip_route.card_track(points)


def _windows(scoped, args):
    """Use whole recorded days unless the user narrowed the time or drive window."""
    dates = set()
    for _, spans, _ in scoped:
        for start, end in spans:
            day = start.date()
            while day <= (end - dt.timedelta(microseconds=1)).date():
                dates.add(day)
                day += dt.timedelta(days=1)
    if not args.drive:
        yield sorted(dates), args.lo, args.hi
        return
    for _, spans, _ in scoped:
        lo, hi = spans[0][0], spans[-1][1]
        yield sorted(day for day in dates if lo.date() <= day <= hi.date()), lo, hi


class Route:
    """Shared distance, optional small map lines or a full film timeline."""

    def __init__(self, share, timeline):
        self.km = self.card_km = 0.0
        self.has_card = self.has_clips = False
        self.lines = []
        self._draw = not share and not timeline
        self._steps = [] if timeline else None

    @property
    def source(self):
        if self.has_card:
            return "card log + clips" if self.has_clips else "card log"
        return "clips" if self.has_clips else None

    def add(self, points, steps, card):
        # None separates runs. A measured standstill (0 km) still covers time.
        line = []
        stride = max(1, len(points) // (700 if card else 350))
        for i, km in enumerate(steps, 1):
            if km is None:
                line = []
                continue
            a, b = points[i - 1], points[i]
            self.km += km
            if card:
                self.has_card = True
                self.card_km += km
            else:
                self.has_clips = True
            if self._steps is not None:
                self._steps.append((a, b, km))
            if self._draw:
                if not line:
                    line = [[round(a.lat, 5), round(a.lon, 5)]]
                    self.lines.append(line)
                if i % stride == 0 or i == len(steps) or steps[i] is None:
                    line.append([round(b.lat, 5), round(b.lon, 5)])

    def track(self):
        if not self._steps:
            return None
        # Keep clip gauges independent of the log. Only the overview and odometer use this track.
        points, distances = [], []
        total = 0.0
        for a, b, km in sorted(self._steps, key=lambda step: step[1].time):
            if not points or a.time > points[-1].time:
                points.append(a)
                distances.append(total)
            total += km
            points.append(b)
            distances.append(total)
        track = motion.Track(points, points[0].time)
        track.km = distances
        return track


def reconcile(db, scoped, args, *, timeline=False, explicit=None):
    """Prioritise actual connected card intervals. Clip GPS fills the uncovered time."""
    result = Route(args.share, timeline)
    starts, ends = [], []
    for days, lo, hi in _windows(scoped, args):
        for track in [explicit] if explicit is not None else tracks(db, days, lo, hi):
            steps = []
            for i, (a, b) in enumerate(zip(track.p, track.p[1:]), 1):
                if not trip_route.connected(a, b):
                    steps.append(None)
                    continue
                steps.append(track.km[i] - track.km[i - 1])
                if ends and ends[-1] == a.time:
                    ends[-1] = b.time
                else:
                    starts.append(a.time)
                    ends.append(b.time)
            result.add(track.p, steps, True)

    for _, _, points in scoped:
        steps = []
        for a, b in zip(points, points[1:]):
            km = trip_route.clip_step(a, b)
            if km is not None and starts:
                # A two-second clip step can straddle a log boundary.
                i = bisect_right(ends, a.time)
                overlap = dt.timedelta()
                while i < len(starts) and starts[i] < b.time:
                    overlap += min(ends[i], b.time) - max(starts[i], a.time)
                    i += 1
                elapsed = b.time - a.time
                km = km * (1 - overlap / elapsed) if overlap < elapsed else None
            steps.append(km)
        result.add(points, steps, False)
    return result
