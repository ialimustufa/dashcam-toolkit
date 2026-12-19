"""Coverage-aware statistics. All times are in the camera's local clock."""

import datetime as dt
from collections import Counter, defaultdict

from . import card_logs, solar, trip_route


def intervals(clips, lo, hi):
    merged = []
    for c in sorted(clips, key=lambda x: x.start):
        start, end = max(c.start, lo), min(c.end, hi)
        if start >= end:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def log_distance(dc, db, scoped, args, routes):
    """Read whole recorded dates, or just the selected drive windows. Never bridge lost fixes."""
    windows = []
    dates = set()
    for _, spans in scoped:
        if args.drive:
            windows.append((spans[0][0], spans[-1][1]))
        for start, end in spans:
            day = start.date()
            while day <= (end - dt.timedelta(microseconds=1)).date():
                dates.add(day)
                day += dt.timedelta(days=1)
    logged = defaultdict(list)
    distance = 0
    for lo, hi in windows or [(args.lo, args.hi)]:
        days = sorted(day for day in dates if lo.date() <= day <= hi.date())
        for track in card_logs.tracks(dc, db, days, lo, hi):
            pts = track.p
            start, end = pts[0].time, pts[-1].time
            if start == end:
                continue
            logged[start.date()].append((start, end))
            distance += track.km[-1]
            if args.share:
                continue
            route = []
            stride = max(1, len(pts) // 700)
            for i, point in enumerate(pts):
                if i and not trip_route.connected(dc, pts[i - 1], point):
                    routes.append(route)
                    route = []
                if not route or i % stride == 0 or i == len(pts) - 1:
                    route.append([round(point.lat, 5), round(point.lon, 5)])
            if route:
                routes.append(route)
    return logged, distance


def recap(dc, db, drives, frames, args):
    tz = solar.zone(args.tz)
    days, hours, places, months = Counter(), Counter(), Counter(), Counter()
    light, speed, solar_days = Counter(), Counter(), {"sunrise": set(), "sunset": set()}
    routes, rows = [], []
    total = stopped = clip_km = fallback_km = covered = weekend = 0
    fallback = False
    scoped = []
    top = None
    harsh = Counter()
    for d in drives:
        trip = d["trip"]
        if args.drive and trip.index not in args.drive:
            continue
        spans = intervals([c for c in trip.clips if c.kind in ("normal", "event")], args.lo, args.hi)
        if spans:
            scoped.append((d, spans))
    if not scoped:
        raise ValueError("no recorded drives in this range")
    logged, card_km = log_distance(dc, db, scoped, args, routes)
    for d, spans in scoped:
        trip = d["trip"]
        seconds = sum((b - a).total_seconds() for a, b in spans)
        total += seconds
        for a, b in spans:
            while a < b:
                end = min(a.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=1), b)
                length = (end - a).total_seconds()
                days[str(a.date())] += length
                hours[a.hour] += length
                months[a.strftime("%Y-%m")] += length
                if a.weekday() >= 5:
                    weekend += length
                a = end
        # Walk the sorted coverage intervals once, even on drives with many gaps.
        pts = []
        span = 0
        for point in d["points"]:
            while span < len(spans) and point.time >= spans[span][1]:
                span += 1
            if span == len(spans):
                break
            if point.time >= spans[span][0]:
                pts.append(point)
        km = 0
        start_coverage = covered
        cells = set()
        route = []
        previous_in_log = False
        for i, p in enumerate(pts):
            cell = (round(p.lat, 2), round(p.lon, 2))
            cells.add(cell)
            top = p.speed_kmh if top is None else max(top, p.speed_kmh)
            in_log = any(start <= p.time <= end for start, end in logged.get(p.time.date(), ()))
            if i:
                a = pts[i - 1]
                elapsed = (p.time - a.time).total_seconds()
                step = dc.haversine_km(a, p)
                if 0 < elapsed <= 2 and step * 3600 / elapsed <= 300:
                    km += step
                    if not (previous_in_log and in_log):
                        fallback_km += step
                        fallback = True
                    covered += elapsed
                    if a.speed_kmh < 1 and p.speed_kmh < 1:
                        stopped += elapsed
                    label = (
                        "stopped"
                        if a.speed_kmh < 1
                        else ("1-39" if a.speed_kmh < 40 else "40-79" if a.speed_kmh < 80 else "80+")
                    )
                    speed[label] += elapsed
                    alt, _, morning = solar.position(a.time, a.lat, a.lon, tz)
                    light["day" if alt > 6 else "night" if alt < -6 else "twilight"] += elapsed
                    if -6 <= alt <= 6:
                        solar_days["sunrise" if morning else "sunset"].add(str(a.time.date()))
                else:
                    if route:
                        routes.append(route)
                    route = []
            previous_in_log = in_log
            if in_log and route:
                routes.append(route)
                route = []
            if (
                not args.share
                and not in_log
                and (not route or i % max(1, len(pts) // 350) == 0 or i == len(pts) - 1)
            ):
                route.append([round(p.lat, 5), round(p.lon, 5)])
        if route:
            routes.append(route)
        places.update(cells)
        for event in dc.find_manoeuvres(pts)[0]:
            harsh[event.kind] += 1
        clip_km += km
        rows.append(
            {
                "drive": trip.index,
                "start": str(spans[0][0]),
                "end": str(spans[-1][1]),
                "seconds": round(seconds, 2),
                "clip_km": round(km, 3) if covered > start_coverage else None,
                "gps_samples": len(pts),
            }
        )
    distance = card_km + fallback_km
    source = "clips" if covered else None
    if logged:
        source = "card log + clips" if fallback else "card log"
    dates = sorted(dt.date.fromisoformat(day) for day in days)
    streak = run = 1
    for a, b in zip(dates, dates[1:]):
        run = run + 1 if (b - a).days == 1 else 1
        streak = max(run, streak)
    if frames and sum(bool(f["collections"]) for f in frames) >= max(3, len(frames) * 0.2):
        persona, reason = (
            "The Scenic Collector",
            "At least one in five sampled moments was saved to a collection.",
        )
    elif light["night"] > total * 0.5:
        persona, reason = "The Night Owl", "More than half your recorded time was after twilight."
    elif weekend > total * 0.6:
        persona, reason = "The Weekend Wanderer", "Over 60% of your recorded time fell on weekends."
    elif speed["80+"] > total * 0.35:
        persona, reason = "The Highway Nomad", "Over a third of the timeline was at highway speeds."
    elif len(solar_days["sunset"]) >= max(2, len(days) * 0.4):
        persona, reason = (
            "The Sunset Chaser",
            "Your drives overlapped sunset on at least 40% of recorded days.",
        )
    elif len(places) > 15 and sum(v == 1 for v in places.values()) > len(places) * 0.65:
        persona, reason = "The Explorer", "Most measured map cells appeared on just one drive."
    elif covered and speed["1-39"] > total * 0.5:
        persona, reason = "The Urban Navigator", "Over half the recorded time was moving below 40 km/h."
    else:
        persona, reason = (
            "The Road Keeper",
            f"You saved {len(rows)} journeys across {len(days)} recorded days.",
        )
    if args.share:
        rows = [{k: v for k, v in r.items() if k not in ("start", "end")} for r in rows]
    colors = Counter(c for f in frames for c in f["palette"])
    highlights = Counter(
        tag for f in frames for tag in f["tags"] if tag not in ("first visit", "first of day")
    )
    busiest = max(places, key=places.get) if places and not args.share else None
    return {
        "drives": len(rows),
        "days": len(days),
        "first_day": str(dates[0]),
        "last_day": str(dates[-1]),
        "seconds": round(total, 2),
        "gps_seconds": covered,
        "coverage": round(min(1, covered / total), 4),
        "distance_source": source,
        "clip_km": round(clip_km, 3) if covered else None,
        "card_log_km": round(card_km, 3) if logged else None,
        "km": round(distance, 3) if source else None,
        "earth_percent": round(distance / 40075 * 100, 4) if source else None,
        "longest_seconds": max(r["seconds"] for r in rows),
        "streak": streak,
        "stopped_seconds": stopped if covered else None,
        "top_speed": top,
        "busiest_hour": hours.most_common(1)[0][0],
        "busiest_month": months.most_common(1)[0][0],
        "sunrises": len(solar_days["sunrise"]) if covered else None,
        "sunsets": len(solar_days["sunset"]) if covered else None,
        "daylight": dict(light),
        "speed_bands": dict(speed),
        "manoeuvres": dict(harsh),
        "calendar": dict(days),
        "area_cells": len(places) if places else None,
        "repeated_cells": sum(v > 1 for v in places.values()),
        "most_visits": max(places.values(), default=None),
        "palette": [c for c, n in colors.most_common(6)],
        "personality": persona,
        "reason": reason,
        "journeys": rows,
        "routes": routes,
        "most_visited_cell": busiest,
        "scene_tags": {} if args.share else dict(highlights.most_common(6)),
    }
