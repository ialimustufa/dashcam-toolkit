"""Public archive commands. Media operations come from the existing dashcam entry point."""

import argparse
import copy
import csv
import datetime as dt
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from . import (
    archive,
    card_logs,
    gallery,
    memory,
    solar,
    studio,
    trip_memory,
    vision,
    wrapped,
)
from .deep import Deep

DEFAULT = Path.home() / "dashcam-memory"


def location(text):
    try:
        lat, lon = map(float, text.split(","))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected LAT,LON")


def zone(text):
    coords, _, radius = text.rpartition(",")
    try:
        if 0 < float(radius) <= 20000:
            return (*location(coords), float(radius))
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected LAT,LON,RADIUS_KM")


def register(sub, dc):
    def command(name, help_text):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=lambda args: run(dc, name, args))
        p.add_argument(
            "--memory",
            type=Path,
            default=DEFAULT,
            help="local archive directory (default ~/dashcam-memory)",
        )
        p.add_argument("--json", action="store_true", help="return machine-readable results on stdout")
        p.add_argument(
            "--tz",
            default="local",
            help="camera time zone, e.g. Asia/Kolkata or +05:30 (default system local)",
        )
        p.add_argument(
            "--location", type=location, help="fallback LAT,LON for solar calculations without GPS"
        )
        p.add_argument("--gap", type=dc.above_zero, default=5, help="gap between drives, in minutes")
        if name in ("index", "wrapped"):
            p.add_argument(
                "--gps-log",
                type=Path,
                action="append",
                default=[],
                help="additional 70mai GPSData file (repeatable, card logs found automatically)",
            )
        if name != "ask":
            p.add_argument("paths", nargs="*", help="files or folders (omit to use the archive)")
            p.add_argument("--every", type=dc.above_zero, help="sample interval in seconds, minimum 1")
        if name != "index":
            p.add_argument("--out", type=Path, help="export directory")
            p.add_argument("--title")
            if name == "trip-memory":
                p.set_defaults(
                    share=False,
                    hide_zone=[],
                    hide_ends=0,
                    camera=None,
                    firsts=False,
                    on_this_day=False,
                    frame_id=None,
                    near=None,
                    month=None,
                    year=None,
                )
                p.add_argument("--from", dest="start", help="inclusive camera date or timestamp")
                p.add_argument("--to", dest="end", help="inclusive date or exclusive timestamp")
                p.add_argument("--drive", nargs="+", type=dc.count_above_zero)
                p.add_argument("--collection", help="restrict scenic choices to a saved collection")
                p.add_argument("--gps-log", type=Path, help="70mai GPSData log for an explicit time range")
                p.add_argument("--picks", type=Path, help="reviewed scenic frame IDs and captions in JSON")
                p.add_argument(
                    "--best", type=dc.count_above_zero, default=24, help="photo limit (default 24)"
                )
                p.add_argument("--album-only", action="store_true", help="skip both films")
                return p
            p.add_argument(
                "--share",
                action="store_true",
                help="omit GPS routes, exact coordinates, notes and source links",
            )
            p.add_argument(
                "--hide-zone",
                type=zone,
                action="append",
                default=[],
                help="exclude photos near LAT,LON,RADIUS_KM",
            )
            p.add_argument(
                "--hide-ends",
                type=dc.above_zero,
                default=0,
                metavar="MIN",
                help="omit photos near either end of each drive",
            )
            p.add_argument("--year", type=int)
            p.add_argument("--month", help="YYYY-MM")
            p.add_argument("--from", dest="start", help="inclusive camera date or timestamp")
            p.add_argument("--to", dest="end", help="inclusive date or exclusive timestamp")
            p.add_argument("--drive", nargs="+", type=dc.count_above_zero)
            p.add_argument(
                "--camera",
                choices=("front", "rear", "unknown", "interior"),
                help="restrict photos and highlights to one camera",
            )
            if name != "wrapped":
                p.add_argument("--near", type=location, help="centre LAT,LON")
                p.add_argument("--radius", type=dc.above_zero, default=1, help="radius in kilometres")
                p.add_argument("--id", dest="frame_id", help="frame ID printed by ask")
                p.add_argument("--collection")
                p.add_argument("--on-this-day", action="store_true")
                p.add_argument("--firsts", action="store_true")
            else:
                p.set_defaults(near=None, collection=None, frame_id=None, on_this_day=False, firsts=False)
        return p

    command("trip-memory", "private scenic album, widescreen film and vertical dashboard highlights")
    p = command("index", "build or inspect the local drive archive")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--lite", action="store_true", help="metadata and GPS only")
    mode.add_argument("--deep", action="store_true", help="denser sampling with larger previews")
    p.add_argument("--ocr", action="store_true", help="index visible text with local Tesseract")
    p.add_argument("--model", help="local CLIP safetensors directory for semantic search")
    p.add_argument("--status", "--stats", action="store_true")
    p.add_argument("--resume", action="store_true", help="rescan registered roots, reusing completed work")
    p.add_argument(
        "--rebuild", action="store_true", help="refresh derived data without dropping annotations"
    )
    p.add_argument("--verify", action="store_true", help="check SQLite integrity and source availability")
    p.add_argument("--cache-mb", type=int, help="trim uncollected online previews to this size")
    p = command("ask", "search and curate the memories you indexed")
    p.add_argument("words", nargs="*")
    p.add_argument("--like", type=Path, help="reference photo")
    p.add_argument("--model", help="same local CLIP model directory used for indexing")
    p.add_argument("--limit", type=dc.count_above_zero, default=100)
    p.add_argument("--gallery", action="store_true", help="build an offline gallery")
    p.add_argument("--save", help="name a standing text search")
    p.add_argument("--saved", help="run a saved text search")
    p.add_argument("--capsule", action="store_true", help="retain a full-size cropped still for this --id")
    p.add_argument("--note", help="set or replace a frame annotation (requires --id)")
    p.add_argument("--add-to", help="add a frame to an album (requires --id)")
    p.add_argument("--favorite", "--favourite", action="store_const", const="Favourites", dest="add_to")
    p.add_argument("--remove-from")
    p.add_argument("--clip", action="store_true", help="extract a muted 12-second excerpt around one match")
    p = command("postcard", "print or animate your best photographs")
    p.add_argument("--style", choices=studio.STYLES, default="classic")
    p.add_argument("--format", choices=studio.SIZES, default="print")
    p.add_argument("--caption")
    p.add_argument("--at", help="camera timestamp for an exact still")
    grouping = p.add_mutually_exclusive_group()
    grouping.add_argument("--one-per-drive", action="store_true")
    grouping.add_argument("--daily", action="store_true")
    grouping.add_argument("--monthly", action="store_true")
    grouping.add_argument("--best", type=dc.count_above_zero, default=1)
    p.add_argument("--living", action="store_true")
    p.add_argument(
        "--original", action="store_true", help="also export the ungraded original-resolution still"
    )
    p.add_argument(
        "--preview", action="store_true", help="show the selection as an HTML contact sheet only"
    )
    p = command("sunset", "rank sunlight and twilight scenes and create an offline atlas")
    phases = p.add_mutually_exclusive_group()
    for name in ("sunrise", "sunset", "golden-hour", "blue-hour", "twilight"):
        phases.add_argument("--" + name, dest="phase", action="store_const", const=name)
    p.set_defaults(phase="sunset")
    p.add_argument("--best", type=dc.count_above_zero, default=5)
    p.add_argument(
        "--look", choices=["silhouette", "dramatic", "reflection"], help="filter the visual estimates"
    )
    p.add_argument(
        "--calendar", action="store_true", help="include a daily gallery and export of solar candidates"
    )
    p.add_argument("--atlas", action="store_true", help="include all candidates in the gallery")
    p.add_argument("--film", action="store_true")
    p.add_argument("--timelapse", action="store_true")
    p.add_argument("--vertical", action="store_true")
    p = command("wrapped", "make an offline recap, poster and driving statistics")
    p.add_argument("--film", action="store_true", help="render a landscape highlight film")
    p.add_argument("--reel", action="store_true", help="render a vertical highlight film")
    p.add_argument("--stories", action="store_true", help="save individual story cards")
    p.add_argument("--photos", action="store_true", help="save the selected photographs")
    p.add_argument("--best", type=dc.count_above_zero, default=12)


def bounds(a):
    lo, hi = dt.datetime.min, dt.datetime.max
    if a.year is not None:
        lo, hi = dt.datetime(a.year, 1, 1), dt.datetime(a.year + 1, 1, 1)
    if a.month:
        start = dt.datetime.strptime(a.month, "%Y-%m")
        lo, hi = max(lo, start), min(hi, (start + dt.timedelta(days=32)).replace(day=1))
    if a.start:
        start = dt.datetime.fromisoformat(a.start)
        if start.tzinfo:
            raise ValueError("use camera-local dates without a UTC offset")
        lo = max(lo, start)
    if a.end:
        end = dt.datetime.fromisoformat(a.end)
        if end.tzinfo:
            raise ValueError("use camera-local dates without a UTC offset")
        hi = min(hi, end + dt.timedelta(days=1) if len(a.end) == 10 else end)
    if hi <= lo:
        raise ValueError("empty date range")
    a.lo, a.hi = lo, hi


def index(dc, db, a):
    if a.lite and (a.ocr or a.model):
        raise ValueError("OCR and CLIP require images, omit --lite")
    if a.cache_mb is not None and a.cache_mb < 0:
        raise ValueError("cache size cannot be negative")
    actions = []
    if a.paths:
        actions = [(a.paths, a.every or (5 if a.deep else 30), a.deep or a.ocr or a.model)]
    elif a.resume or a.rebuild:
        for root, opts in db.execute("SELECT path,options FROM libraries"):
            opts = json.loads(opts)
            if not Path(root).exists():
                dc.warn(f"offline: {root}")
                continue
            if opts["deep"] and "+" in opts["deep"] and not (a.model or a.ocr):
                raise ValueError("supply the original --model or --ocr options to resume deep analysis")
            actions.append(
                (
                    [root],
                    a.every or (5 if a.deep else opts["every"]),
                    a.deep or a.ocr or a.model or opts["deep"],
                )
            )
        if not actions:
            raise ValueError("no registered source folders online")
    processed = {"processed": 0, "reused": 0, "failed": 0}
    indexed = set()
    for paths, seconds, deep in actions:
        dc.require_ffmpeg()
        ids, summary = archive.update(
            dc, db, paths, 0 if a.lite else seconds, Deep(a.model, a.ocr) if deep else None, a.rebuild
        )
        indexed.update(ids)
        for k, v in summary.items():
            processed[k] += v
    roots = [path for paths, _, _ in actions for path in paths]
    if roots:
        roots.extend(path for path, cid in db.execute("SELECT path,clip FROM locations") if cid in indexed)
    card_logs.remember(dc, db, a.gps_log + card_logs.discover(roots, dc.VIDEO_EXTS))
    if a.cache_mb is not None:
        processed["evicted"] = archive.prune(db, a.cache_mb)
    if a.verify:
        processed["integrity"] = db.execute("PRAGMA integrity_check").fetchone()[0]
        processed["missing_or_changed"] = [
            r[0] for r in db.execute("SELECT path,signature FROM locations") if not archive.available(*r)
        ]
    result = dict(archive.stats(db), **processed)
    if result["saved_searches"]:
        drives = archive.load(dc, db, gap=a.gap)
        memory.enrich(drives, a)
        result["matches"] = memory.standing(db, [f for d in drives for f in d["frames"]])
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        for k, v in result.items():
            dc.info(f"{k.replace('_', ' '):20} {v}")
        dc.info(f"Archive: {a.memory / 'road.sqlite3'}")
    return int(bool(result["failed"]) or result.get("integrity", "ok") != "ok")


def destination(dc, name, a):
    base = a.out.expanduser() if a.out else a.memory / "dashcam-output" / name
    target = base
    n = 1
    while target.exists() and (not target.is_dir() or any(target.iterdir())):
        n += 1
        target = base.with_name(f"{base.name}-{n}")
    return target


def exact(dc, drives, a):
    clips = [c for d in drives for c in d["trip"].clips]
    t = dc.parse_when(a.at, clips)
    for d in drives:
        for c in sorted(d["trip"].clips, key=lambda x: dc.CAMERA_ORDER.get(x.camera, 9)):
            if not c.start <= t < c.end or (a.camera and a.camera != c.camera):
                continue
            cid = d["keys"][id(c)]
            path = d["active"].get(cid)
            if not path:
                continue
            offset = (t - c.start).total_seconds()
            desc, _ = vision.sample(path, offset)
            p = min(d["points"], key=lambda p: abs((p.time - t).total_seconds()), default=None)
            if p and abs((p.time - t).total_seconds()) > 2:
                p = None
            return dict(
                desc,
                id=f"{cid}-{round(offset * 1000)}",
                clip=cid,
                path=path,
                offset=offset,
                time=t,
                camera=c.camera,
                drive=d["trip"].index,
                margin=min((t - d["trip"].start).total_seconds(), (d["trip"].end - t).total_seconds()),
                note="",
                collections=[],
                ocr="",
                lat=p.lat if p else None,
                lon=p.lon if p else None,
                kind=c.kind,
                phases=[],
                availability="video",
                speed_kmh=p.speed_kmh if p else None,
                heading=p.heading if p else None,
            )
    raise ValueError("no available video covers that time")


def ask(dc, db, a, drives, frames):
    if a.share and a.clip:
        raise ValueError(
            "a direct excerpt contains the camera stamp. Export privately and use privacy --blur-stamp"
        )
    results = memory.search(db, frames, a, Deep(a.model) if a.model else None)
    if not results and not a.save:
        if a.json:
            print("[]")
        else:
            dc.info("No matching memories. Index footage or try fewer words.")
        return 1
    out = None
    if results and (a.gallery or a.clip or a.out):
        if a.clip and len(results) != 1:
            raise ValueError("select one memory with --id for --clip")
        out = dc.ensure_output_dir(destination(dc, "memory", a))
        if a.clip:
            f = results[0]
            if not f["path"]:
                raise ValueError("source offline. Reconnect it to cut a clip")
            d = drives[f["drive"] - 1]
            clips = [c for c in d["trip"].camera_clips(f["camera"]) if d["keys"][id(c)] in d["active"]]
            delta = dt.timedelta(seconds=6)
            if not dc.extract_window(clips, f["time"] - delta, f["time"] + delta, out / "moment.mp4", True)[
                0
            ]:
                raise ValueError("could not extract clip")
        gallery.page(db, out / "index.html", a.title or "Road memory", "Memory gallery", results, a.share)
        if a.json:
            print(out / "index.html", file=sys.stderr)
        else:
            dc.info(str(out / "index.html"))
    if a.json:
        print(json.dumps([gallery.record(f, a.share) for f in results], default=str, indent=2))
    else:
        if a.save:
            dc.info("Saved search: " + a.save)
        for f in results:
            if a.share:
                dc.info(f"{f['camera']} · {', '.join(f['phases'])}")
            else:
                dc.info(
                    f"{f['time']}  {f['camera']}  [{f['availability']}]  {f['id']}  "
                    + " · ".join(
                        filter(None, [f["note"], f["ocr"], *f["tags"], *f["phases"], *f["collections"]])
                    )
                )
        dc.info(f"{len(results)} memories")
    return 0


def postcards(dc, db, a, drives, frames, out):
    if a.at and a.frame_id:
        raise ValueError("choose either --id or --at")
    if a.living and a.style == "minimal":
        raise ValueError("use a bordered style for a living postcard")
    if a.share and a.original:
        raise ValueError("--original retains the camera stamp and cannot be combined with --share")
    if a.living and a.style in ("triptych", "then-now", "diptych"):
        raise ValueError("living postcards require a single photograph")
    companions = frames
    if a.frame_id and a.style in ("triptych", "diptych", "then-now"):
        # The ID pins the lead photo. Other panels still obey all privacy and date filters.
        options = copy.copy(a)
        options.frame_id = None
        companions = memory.select(
            dc, [f for d in drives for f in d["frames"] if f["availability"] != "notes"], options
        )
    if a.at:
        frame = exact(dc, drives, a)
        frame.update(solar.classify(frame, solar.zone(a.tz), a.location))
        frames = memory.select(dc, [frame], a)

    pairs = {}
    if a.style in ("diptych", "then-now"):
        partner = studio.photo_pairs(companions, a.style)
        eligible = []
        seen = set()
        for f in frames:
            other = partner(f)
            if other is None:
                continue
            key = frozenset((f["id"], other["id"]))
            if key in seen:
                continue
            seen.add(key)
            eligible.append(f)
            pairs[f["id"]] = other
        frames = eligible

    if a.one_per_drive or a.daily or a.monthly:
        buckets = {}
        for f in vision.front_per_drive(frames):
            key = f["drive"] if a.one_per_drive else f["time"].strftime("%Y-%m-%d" if a.daily else "%Y-%m")
            if key not in buckets or f["score"] > buckets[key]["score"]:
                buckets[key] = f
        picks = list(buckets.values())
    else:
        picks = vision.diverse(frames, a.best)
    groups = []
    for f in picks:
        if a.style == "triptych":
            rest = vision.diverse([p for p in companions if p["id"] != f["id"]], 2)
            if len(rest) == 2:
                groups.append([f, *rest])
        elif pairs:
            pair = [f, pairs[f["id"]]]
            if a.style == "then-now":
                pair.sort(key=lambda item: item["time"])
            groups.append(pair)
        else:
            groups.append([f])
    if not groups:
        raise ValueError("no matching photographs for this layout. Try another camera, time or style")
    dc.ensure_output_dir(out)
    selected = [g[0] for g in groups]
    photos = []
    title = a.title or "The roads we took"
    if not a.preview:
        for i, group in enumerate(groups, 1):
            f = group[0]
            if (a.living or a.original) and not f["path"]:
                raise ValueError("reconnect the original video for --living or --original")
            d = drives[f["drive"] - 1]
            route = [(p.lat, p.lon) for p in d["points"]]
            print(f"Rendering postcard {i}/{len(groups)}", file=sys.stderr)
            cv, box = studio.card(
                dc, db, group, a.style, studio.SIZES[a.format], title, a.caption, a.share, route
            )
            file = out / f"postcard-{i:02}.jpg"
            studio.save(cv, file)
            photos.append(file)
            if a.living:
                studio.living(f, file, box, a.style, file.with_suffix(".mp4"))
            if a.original:
                studio.ff(
                    [
                        "-ss",
                        str(f["offset"]),
                        "-i",
                        f["path"],
                        "-map_metadata",
                        "-1",
                        "-frames:v",
                        "1",
                        "-q:v",
                        "1",
                        str(out / f"original-{i:02}.jpg"),
                    ]
                )
    gallery.page(db, out / "index.html", title, "Postcards", selected, a.share, files=photos)
    return selected


def sunsets(dc, db, a, frames, out):
    candidates = [
        f
        for f in frames
        if a.phase in f["phases"] and (not a.look or any(a.look in tag for tag in f["tags"]))
    ]
    if not candidates:
        raise ValueError(
            "no matching solar windows. Check the camera time zone or provide --location LAT,LON"
        )
    dc.ensure_output_dir(out)
    selected = vision.diverse(candidates, a.best, "solar_score")
    for i, f in enumerate(selected, 1):
        print(f"Rendering {a.phase} {i}/{len(selected)}", file=sys.stderr, flush=True)
        cv = dc.Canvas(1920, 1080)
        cv.paste(0, 0, 1920, 1080, studio.photograph(db, f, 1920, 1080))
        studio.save(cv, out / f"{a.phase}-{i:02}.jpg")
    shown = candidates if a.atlas else selected
    if a.calendar:
        daily = {}
        for f in sorted(vision.front_per_drive(candidates), key=lambda f: f["solar_score"]):
            daily[str(f["time"].date())] = f
        shown = [daily[k] for k in sorted(daily)]
        if not a.share:
            with (out / "calendar.csv").open("w", newline="", encoding="utf-8") as fp:
                writer = csv.writer(fp)
                writer.writerow(["time", "camera", "solar_elevation", "basis", "score"])
                writer.writerows(
                    (f["time"], f["camera"], f["elevation"], f["basis"], f["solar_score"]) for f in shown
                )
    gallery.page(
        db, out / "index.html", a.title or a.phase.replace("-", " ").title(), "Sunset atlas", shown, a.share
    )
    if a.film or a.timelapse or a.vertical:
        timeline = vision.front_per_drive(candidates) if a.timelapse else selected
        studio.reel(
            dc,
            db,
            sorted(timeline, key=lambda f: f["time"]),
            out / "light.mp4",
            a.vertical,
            timelapse=a.timelapse,
        )
    return shown


def recap(dc, db, a, drives, frames, out):
    # Older archives may have been indexed before GPSData files were supported.
    roots = list(a.paths) or [row[0] for row in db.execute("SELECT path FROM libraries")]
    roots.extend(c.path.parent for d in drives for c in d["trip"].clips if d["points"])
    card_logs.remember(dc, db, a.gps_log + card_logs.discover(roots, dc.VIDEO_EXTS))
    stats = wrapped.recap(dc, db, drives, frames, a)
    if not frames and (a.photos or a.stories or a.film or a.reel):
        raise ValueError("no photographs in range. Index frames or adjust your privacy filters")
    dc.ensure_output_dir(out)
    title = a.title or (str(a.year) if a.year else a.month or "The roads we took")
    selected = vision.diverse(frames, a.best)
    gallery.page(db, out / "index.html", title, "Dashcam Wrapped", selected, a.share, stats)
    (out / "wrapped.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    with (out / "drives.csv").open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(stats["journeys"][0]))
        writer.writeheader()
        writer.writerows(stats["journeys"])
    studio.poster(dc, db, selected, stats, title, out / "poster.png")
    if a.photos or a.stories:
        for i, f in enumerate(selected, 1):
            if a.photos:
                cv = dc.Canvas(1920, 1080)
                cv.paste(0, 0, 1920, 1080, studio.photograph(db, f, 1920, 1080))
                studio.save(cv, out / f"photo-{i:02}.jpg")
            if a.stories:
                studio.story_card(dc, db, f, stats, i - 1, out / f"story-{i:02}.png")
    for enabled, portrait, file in ((a.film, False, "wrapped.mp4"), (a.reel, True, "reel.mp4")):
        if enabled:
            cover = out / ("portrait.png" if portrait else "landscape.png")
            studio.poster(dc, db, selected, stats, title, cover, (1080, 1920) if portrait else (1920, 1080))
            studio.reel(dc, db, selected, out / file, portrait, cover)
    return stats


def run(dc, name, a):
    a.memory = a.memory.expanduser().resolve()
    try:
        if getattr(a, "every", None) is not None and a.every < 1:
            raise ValueError("--every must be at least one second")
        solar.zone(a.tz)
        with closing(archive.open_db(a.memory)) as db:
            if name == "index":
                return index(dc, db, a)
            bounds(a)
            if name == "trip-memory" and a.gps_log and (a.drive or not a.start or not a.end):
                raise ValueError("--gps-log requires --from and --to and cannot be combined with --drive")
            if a.hide_zone and any(getattr(a, k, False) for k in ("film", "reel", "vertical", "living")):
                raise ValueError(
                    "private zones apply to stills only. Omit motion exports or review them privately"
                )
            if a.hide_zone and not a.share:
                raise ValueError("combine --hide-zone with --share")
            ids = None
            if getattr(a, "paths", None):
                dc.require_ffmpeg()
                ids, summary = archive.update(dc, db, a.paths, a.every or 30, automatic=True)
                if summary["failed"]:
                    dc.warn(f"{summary['failed']} files were not indexed")
            full_track = (
                name in ("wrapped", "trip-memory")
                or getattr(a, "at", None)
                or getattr(a, "style", None) == "explorer"
            )
            period = None if a.firsts else (a.lo, a.hi)
            drives = archive.load(dc, db, ids, a.gap, full_track=full_track, bounds=period)
            if not drives:
                raise ValueError("no indexed drives. Run index FOOTAGE or supply a folder")
            memory.enrich(drives, a)
            filters = copy.copy(a)
            if name == "trip-memory":
                filters.collection = None  # The recording index covers the whole scoped trip.
            frames = memory.select(dc, [f for d in drives for f in d["frames"]], filters)
            if name == "ask":
                return ask(dc, db, a, drives, frames)
            dc.require_ffmpeg()
            frames = [f for f in frames if f["availability"] != "notes"]
            if name in ("wrapped", "trip-memory"):
                frames = [f for f in frames if f["kind"] in ("normal", "event")]
            out = destination(dc, name, a)
            if name == "trip-memory":
                result = trip_memory.build(dc, db, a, drives, frames, out)
            elif name == "wrapped":
                result = recap(dc, db, a, drives, frames, out)
            else:
                selected = (
                    postcards(dc, db, a, drives, frames, out)
                    if name == "postcard"
                    else sunsets(dc, db, a, frames, out)
                )
                result = [gallery.record(f, a.share) for f in selected]
                (out / "selection.json").write_text(
                    json.dumps(result, default=str, indent=2), encoding="utf-8"
                )
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO exports VALUES(?,?,?)", (str(out), str(dt.datetime.now()), name)
                )
            if a.json:
                print(json.dumps({"directory": str(out), "result": result}, default=str, indent=2))
            else:
                dc.info(str(out / "index.html"))
                dc.info("Review faces, plates, camera stamps and visible locations before sharing.")
                if name == "wrapped" and result["km"] is not None:
                    dc.info(
                        f"{result['km']:,.1f} km GPS estimate ({result['distance_source']}). "
                        f"{result['coverage']:.0%} of recorded time has clip GPS."
                    )
                if name == "trip-memory":
                    dc.info(
                        f"{result['photos']} photos and {len(result['films'])} films. Private GPS album."
                    )
                elif not a.share:
                    dc.info("Private edition. Use --share to omit source links, GPS and annotations.")
            return 0
    except (ValueError, OSError, sqlite3.Error, OverflowError) as exc:
        dc.die(str(exc))
