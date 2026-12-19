"""Discover 70mai logs and retain only days matched to the local video archive."""

import csv
import datetime as dt
from collections import defaultdict
from itertools import groupby
from pathlib import Path

from . import archive, common, gps, trip_route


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
            samples = trip_route.read_log(path, lo, hi)
            if archive.signature(path) != sig:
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
