"""Search and curate archive frames without needing the original videos mounted."""

import datetime as dt
import math
import re
import struct
from pathlib import Path

from . import gps, solar, vision

IGNORE = {
    "a",
    "an",
    "the",
    "me",
    "show",
    "my",
    "find",
    "i",
    "drove",
    "drive",
    "drives",
    "where",
    "when",
    "was",
    "were",
    "did",
    "with",
    "on",
    "from",
    "in",
    "of",
    "during",
    "at",
    "past",
    "through",
    "see",
    "saw",
    "pass",
    "passed",
    "that",
    "we",
    "every",
    "all",
    "this",
    "last",
    "is",
    "and",
    "it",
    "for",
    "to",
    "footage",
    "photos",
    "photo",
    "video",
    "moments",
}
SYNONYMS = {
    "lorry": "truck",
    "motorbike": "motorcycle",
    "bike": "motorcycle",
    "rainy": "rain",
    "raining": "rain",
    "sunsets": "sunset",
    "sunrises": "sunrise",
    "nights": "night",
    "bridges": "bridge",
    "sunny": "sun",
    "tunnels": "tunnel",
    "beaches": "beach",
    "mountains": "mountain",
    "buses": "bus",
}


def tokens(text):
    return [SYNONYMS.get(w, w) for w in re.findall(r"[\w]+", text.casefold()) if w not in IGNORE]


def text_for(f):
    t = f["time"]
    daypart = (
        "night"
        if t.hour < 5 or t.hour >= 20
        else ("morning" if t.hour < 12 else "afternoon" if t.hour < 17 else "evening")
    )
    return " ".join(
        [
            f["note"],
            f["ocr"],
            f["camera"],
            f["kind"],
            daypart,
            t.strftime("%B %b %A %Y %m %d"),
            *f["tags"],
            *f["phases"],
            *f["collections"],
        ]
    )


def matches(f, query):
    query = query.casefold()
    speed = f["speed_kmh"]
    for op, value in re.findall(r"\b(over|above|under|below)\s+(\d+)", query):
        if speed is None or not (speed > int(value) if op in ("over", "above") else speed < int(value)):
            return False
    query = re.sub(r"\b(over|above|under|below)\s+\d+\s*(?:km/h|kmh|kph)?", "", query)
    parts = re.split(r"\b(?:without|except|not)\b", query)
    words = set(tokens(text_for(f)))
    return set(tokens(parts[0])) <= words and not any(set(tokens(q)) & words for q in parts[1:])


def enrich(drives, args):
    tz = solar.zone(args.tz)
    seen, seen_day = set(), set()
    for d in drives:
        start, end = d["trip"].start, d["trip"].end
        for f in d["frames"]:
            f["margin"] = min((f["time"] - start).total_seconds(), (end - f["time"]).total_seconds())
            f.update(solar.classify(f, tz, args.location))
            if f["lat"] is not None:
                cell = (round(f["lat"], 2), round(f["lon"], 2))
                if cell not in seen:
                    f["tags"].append("first visit")
                seen.add(cell)
            labels = set(tokens(f["note"] + " " + f["ocr"]))
            for name in ("bridge", "rain", "tunnel", "beach", "mountain", "waterfall", "toll", "traffic"):
                if name in labels:
                    f["tags"].append(name)
            if f["time"].date() not in seen_day:
                f["tags"].append("first of day")
                seen_day.add(f["time"].date())


def select(frames, args):
    results = []
    for f in frames:
        if not args.lo <= f["time"] < args.hi or (args.drive and f["drive"] not in args.drive):
            continue
        if args.camera and args.camera != f["camera"]:
            continue
        if args.near:
            if f["lat"] is None:
                continue
            p = gps.GpsPoint(f["time"], f["lat"], f["lon"], 0, 0, 0)
            q = gps.GpsPoint(f["time"], *args.near, 0, 0, 0)
            if gps.haversine_km(p, q) > args.radius:
                continue
        if args.collection and args.collection not in f["collections"]:
            continue
        if args.frame_id and f["id"] != args.frame_id:
            continue
        if args.on_this_day and f["time"].strftime("%m-%d") != dt.date.today().strftime("%m-%d"):
            continue
        if args.firsts and "first visit" not in f["tags"]:
            continue
        if args.hide_ends and f.get("margin", 0) < args.hide_ends * 60:
            continue
        if args.share and any(in_zone(f, z) for z in args.hide_zone):
            continue
        results.append(f)
    return results


def in_zone(f, zone):
    if f["lat"] is None:
        return True
    lat, lon, radius = zone
    return (
        gps.haversine_km(
            gps.GpsPoint(f["time"], f["lat"], f["lon"], 0, 0, 0), gps.GpsPoint(f["time"], lat, lon, 0, 0, 0)
        )
        <= radius
    )


def search(db, frames, args, deep):
    query = " ".join(args.words)
    if args.saved:
        saved = db.execute("SELECT query FROM searches WHERE name=?", (args.saved,)).fetchone()
        if not saved:
            raise ValueError("unknown saved search")
        query = saved[0]
    if args.save:
        if args.like or args.model:
            raise ValueError("standing searches use text, notes and tags only")
        if not query.strip():
            raise ValueError("supply search words to save")
        with db:
            db.execute("INSERT OR REPLACE INTO searches VALUES(?,?)", (args.save, query))
    if deep and deep.model:
        if not args.like and not query:
            raise ValueError("supply text or --like for semantic search")
        ref = (
            deep.vector(jpeg=Path(args.like).expanduser().read_bytes())
            if args.like
            else deep.vector(text=query)
        )
        # Stream compact vectors rather than materialising a second copy of the entire index.
        wanted = {f["id"]: f for f in frames}
        frames = []
        unpack = struct.Struct(f"<{len(ref)}f").unpack
        for fid, vector in db.execute(
            "SELECT frame,vector FROM embeddings WHERE model=?", (deep.model_id,)
        ):
            if fid in wanted:
                f = wanted[fid]
                f["similarity"] = round(sum(a * b for a, b in zip(ref, unpack(vector))), 4)
                frames.append(f)
        frames.sort(key=lambda f: -f["similarity"])
    else:
        frames = [f for f in frames if matches(f, query)]
        if args.like:
            ref = vision.similar_image(Path(args.like).expanduser())
            for f in frames:
                f["similarity"] = round(1 - math.dist(ref, f["visual"]) / (255 * math.sqrt(len(ref))), 4)
            frames.sort(key=lambda f: -f["similarity"])
    if args.note is not None or args.add_to or args.remove_from or args.capsule:
        if not args.frame_id or len(frames) != 1:
            raise ValueError("use --id with one result to edit a memory")
        f = frames[0]
        with db:
            if args.capsule:
                db.execute("INSERT OR REPLACE INTO capsules VALUES(?,?)", (f["id"], vision.capsule(f)))
                f["capsule"] = True
            if args.note is not None:
                db.execute("INSERT OR REPLACE INTO observations VALUES(?,?)", (f["id"], args.note))
                f["note"] = args.note
            if args.add_to and args.add_to not in f["collections"]:
                db.execute("INSERT INTO collections VALUES(?,?)", (args.add_to, f["id"]))
                f["collections"].append(args.add_to)
            if args.remove_from and args.remove_from in f["collections"]:
                db.execute("DELETE FROM collections WHERE name=? AND frame=?", (args.remove_from, f["id"]))
                f["collections"].remove(args.remove_from)
    return frames[: args.limit]


def standing(db, frames):
    return {
        name: sum(matches(f, query) for f in frames)
        for name, query in db.execute("SELECT name,query FROM searches")
    }
