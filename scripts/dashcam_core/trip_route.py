"""Check fixes before drawing the route. Keep clip telemetry separate from card-log distance."""

import csv
import datetime as dt
import statistics


def connected(dc, a, b):
    elapsed = abs((b.time - a.time).total_seconds())
    return elapsed <= 30 and dc.haversine_km(a, b) <= 0.08 * max(1, elapsed)


def usable(dc, points):
    """Drop isolated jumps without treating a legitimate zero longitude as missing."""
    ordered = sorted(points, key=lambda p: p.time)
    return [
        p
        for i, p in enumerate(ordered)
        if (i and connected(dc, p, ordered[i - 1])) or (i + 1 < len(ordered) and connected(dc, p, ordered[i + 1]))
    ]


def embedded(dc, drives, lo, hi):
    points = {p.time: p for d in drives for p in d["points"] if lo <= p.time < hi}
    clean = usable(dc, points.values())
    return dc.Track(clean, clean[0].time) if len(clean) > 1 else None


def card_log(dc, path, lo, hi, track):
    """Align 70mai V02 timestamps to the camera clock, then verify against the clips."""
    if not track:
        raise ValueError("need embedded GPS to verify the card log")
    samples = read_log(dc, path, lo, hi)
    points = usable(dc, samples)
    verify(dc, points, track.p)
    return card_track(dc, points)


def read_log(dc, path, lo, hi):
    """Convert V02 fixes to camera time, retaining multiple fixes in a second."""
    rows = []
    with path.expanduser().open(encoding="utf-8-sig", errors="replace", newline="") as file:
        if file.readline().strip() != "$V02":
            raise ValueError("expected a 70mai $V02 GPS log")
        for row in csv.reader(file):
            if len(row) < 10 or row[1] != "A" or row[9][:2] not in ("NO", "EV"):
                continue
            try:
                start = dt.datetime.strptime(row[9][2:17], "%Y%m%d-%H%M%S")
                if start.date() > hi.date() or (lo.date() - start.date()).days > 1:
                    continue
                utc = dt.datetime.fromtimestamp(int(row[0]), dt.timezone.utc).replace(tzinfo=None)
                lat, lon, speed = float(row[2]), float(row[3]), float(row[5]) * 0.036
                if abs(lat) <= 90 and abs(lon) <= 180 and 0 <= speed <= 300 and (lat or lon):
                    rows.append((utc, lat, lon, speed, (start - utc).total_seconds()))
            except (ValueError, OverflowError, OSError):
                continue
    if not rows:
        raise ValueError("no valid GPS log records for these dates")
    shift = dt.timedelta(seconds=round(statistics.median(r[-1] for r in rows) / 900) * 900)
    samples = []
    for t, y, x, v, _ in rows:
        try:
            local = t + shift
        except OverflowError:
            continue
        if lo <= local < hi:
            samples.append(dc.GpsPoint(local, y, x, v, 0, 0))
    return samples


def verify(dc, points, reference):
    """Require ten distinct moving seconds, even if the card repeats a fix."""
    moving = {p.time: p for p in reference if p.speed_kmh >= 5}
    errors = {p.time: dc.haversine_km(p, moving[p.time]) for p in points if p.time in moving}
    if len(errors) < 10 or statistics.median(errors.values()) > 0.06:
        raise ValueError("GPS log does not align with the moving camera track")


def card_track(dc, points):
    route = dc.Track(points, points[0].time)
    # Log fixes can share timestamps. Include motion within a second, excluding stationary drift.
    for i, (a, b) in enumerate(zip(points, points[1:]), 1):
        moving = a.speed_kmh + b.speed_kmh >= 2 and connected(dc, a, b)
        route.km[i] = route.km[i - 1] + (dc.haversine_km(a, b) if moving else 0)
    return route
