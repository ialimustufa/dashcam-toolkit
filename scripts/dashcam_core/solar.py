"""Approximate solar position, using fractional year and the equation of time."""

import datetime as dt
import math
import re


def zone(name):
    if not name or name == "local":
        return None
    if re.fullmatch(r"[+-]\d\d:\d\d", name):
        hours, minutes = map(int, name[1:].split(":"))
        if minutes >= 60 or hours > 14:
            raise ValueError("invalid UTC offset")
        return dt.timezone(dt.timedelta(minutes=(hours * 60 + minutes) * (1 if name[0] == "+" else -1)))
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except (ImportError, KeyError) as e:
        raise ValueError("unknown time zone. Use an IANA name or an offset such as +05:30") from e


def position(time, lat, lon, tz):
    utc = time.replace(tzinfo=tz).astimezone(dt.timezone.utc)
    hour = utc.hour + utc.minute / 60 + utc.second / 3600
    g = 2 * math.pi / 365 * (utc.timetuple().tm_yday - 1 + (hour - 12) / 24)
    c, s = math.cos, math.sin
    eq = 229.18 * (0.000075 + 0.001868 * c(g) - 0.032077 * s(g) - 0.014615 * c(2 * g) - 0.040849 * s(2 * g))
    dec = (
        0.006918
        - 0.399912 * c(g)
        + 0.070257 * s(g)
        - 0.006758 * c(2 * g)
        + 0.000907 * s(2 * g)
        - 0.002697 * c(3 * g)
        + 0.00148 * s(3 * g)
    )
    ha = math.radians(((hour * 60 + eq + 4 * lon) / 4) % 360 - 180)
    phi = math.radians(lat)
    alt = math.degrees(math.asin(max(-1, min(1, s(phi) * s(dec) + c(phi) * c(dec) * c(ha)))))
    az = (math.degrees(math.atan2(s(ha), c(ha) * s(phi) - math.tan(dec) * c(phi))) + 180) % 360
    return alt, az, ha < 0


def classify(frame, tz, location=None):
    lat, lon = frame["lat"], frame["lon"]
    if lat is None and location:
        lat, lon = location
    warm, cool = frame["warm"], frame["cool"]
    if lat is None:
        morning = frame["time"].hour < 12
        possible = 4 <= frame["time"].hour <= 9 or 15 <= frame["time"].hour <= 21
        phases = []
        if possible and warm > 0.07:
            phases = ["sunrise" if morning else "sunset", "golden-hour"]
        if possible and cool > 0.2:
            phases += ["blue-hour", "twilight"]
        return {
            "phases": phases,
            "elevation": None,
            "facing": None,
            "basis": "visual estimate",
            "solar_score": round(frame["score"] * 0.55 + 40 * max(warm, cool), 2),
        }
    alt, az, morning = position(frame["time"], lat, lon, tz)
    phases = []
    if -4 <= alt <= 6:
        phases.append("golden-hour")
    if -6 <= alt <= -4:
        phases.append("blue-hour")
    if -12 <= alt < 0:
        phases.append("twilight")
    if -6 <= alt <= 8:
        phases.append("sunrise" if morning else "sunset")
    heading = frame.get("heading")
    facing = None
    if heading is not None and (frame.get("speed_kmh") or 0) >= 5 and frame["camera"] in ("front", "rear"):
        direction = (heading + (180 if frame["camera"] == "rear" else 0)) % 360
        facing = round(abs((direction - az + 180) % 360 - 180))
    alignment = 0.5 if facing is None else (1 + math.cos(math.radians(facing))) / 2
    score = (
        frame["score"] * 0.40
        + 20 * alignment
        + 24 * min(1, warm * 4 + cool * 0.5)
        + 16 * max(0, 1 - abs(alt) / 10)
    )
    return {
        "phases": phases,
        "elevation": round(alt, 2),
        "facing": facing,
        "basis": "GPS" if frame["lat"] is not None else "manual location",
        "solar_score": round(score, 2),
    }
