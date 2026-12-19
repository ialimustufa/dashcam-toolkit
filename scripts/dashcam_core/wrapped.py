"""Coverage-aware statistics. All times are in the camera's local clock."""

import datetime as dt
from collections import Counter

from . import card_logs, motion, solar, trip_route


def recap(db, drives, frames, args):
    tz = solar.zone(args.tz)
    days, hours, places, months = Counter(), Counter(), Counter(), Counter()
    light, speed, solar_days = Counter(), Counter(), {"sunrise": set(), "sunset": set()}
    rows = []
    total = stopped = clip_km = covered = weekend = 0
    top = None
    harsh = Counter()
    scoped = trip_route.scope(drives, args)
    route = card_logs.reconcile(db, scoped, args)
    for d, spans, pts in scoped:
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
        km = 0
        start_coverage = covered
        cells = set()
        for i, p in enumerate(pts):
            cell = (round(p.lat, 2), round(p.lon, 2))
            cells.add(cell)
            top = p.speed_kmh if top is None else max(top, p.speed_kmh)
            if i:
                a = pts[i - 1]
                elapsed = (p.time - a.time).total_seconds()
                step = trip_route.clip_step(a, p)
                if step is not None:
                    km += step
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
        places.update(cells)
        for event in motion.find_manoeuvres(pts)[0]:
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
    distance = route.km
    source = route.source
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
        "card_log_km": round(route.card_km, 3) if route.has_card else None,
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
        "routes": route.lines,
        "most_visited_cell": busiest,
        "scene_tags": {} if args.share else dict(highlights.most_common(6)),
    }
