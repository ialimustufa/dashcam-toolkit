"""Archive command workflows and export selection."""

import copy
import datetime as dt
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from . import (
    archive,
    cameras,
    card_logs,
    common,
    editing,
    exports,
    ffmpeg,
    gallery,
    jobs,
    memory,
    solar,
    trip_memory,
)
from .deep import Deep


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


def index(db, a):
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
                common.warn(f"offline: {root}")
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
        ffmpeg.require_ffmpeg()
        ids, summary = archive.update(
            db,
            paths,
            0 if a.lite else seconds,
            Deep(a.model, a.ocr, device=a.device, batch_size=a.batch_size) if deep else None,
            a.rebuild,
        )
        indexed.update(ids)
        for k, v in summary.items():
            processed[k] += v
    roots = [path for paths, _, _ in actions for path in paths]
    if roots:
        roots.extend(path for path, cid in db.execute("SELECT path,clip FROM locations") if cid in indexed)
    card_logs.remember(db, a.gps_log + card_logs.discover(roots, cameras.VIDEO_EXTS))
    if a.cache_mb is not None:
        processed["evicted"] = archive.prune(db, a.cache_mb)
    if a.verify:
        processed["integrity"] = db.execute("PRAGMA integrity_check").fetchone()[0]
        processed["missing_or_changed"] = [
            path
            for path, sig, cid in db.execute("SELECT path,signature,clip FROM locations")
            if not archive.available(path, sig, db, cid)
        ]
    result = dict(archive.stats(db), **processed)
    if result["saved_searches"]:
        drives = archive.load(db, gap=a.gap)
        memory.enrich(drives, a)
        result["matches"] = memory.standing(db, [f for d in drives for f in d["frames"]])
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        for k, v in result.items():
            common.info(f"{k.replace('_', ' '):20} {v}")
        common.info(f"Archive: {a.memory / 'road.sqlite3'}")
    return int(bool(result["failed"]) or result.get("integrity", "ok") != "ok")


def destination(name, a):
    base = a.out.expanduser() if a.out else a.memory / "dashcam-output" / name
    target = base
    n = 1
    while target.exists() and (not target.is_dir() or any(target.iterdir())):
        n += 1
        target = base.with_name(f"{base.name}-{n}")
    return jobs.destination(target)


def ask(db, a, drives, frames):
    if a.share and a.clip:
        raise ValueError(
            "a direct excerpt contains the camera stamp. Export privately and use privacy --blur-stamp"
        )
    results = memory.search(
        db, frames, a, Deep(a.model, device=a.device, batch_size=a.batch_size) if a.model else None
    )
    if not results and not a.save:
        if a.json:
            print("[]")
        else:
            common.info("No matching memories. Index footage or try fewer words.")
        return 1
    out = None
    if results and (a.gallery or a.clip or a.out):
        if a.clip and len(results) != 1:
            raise ValueError("select one memory with --id for --clip")
        out = common.ensure_output_dir(destination("memory", a))
        if a.clip:
            f = results[0]
            if not f["path"]:
                raise ValueError("source offline. Reconnect it to cut a clip")
            d = drives[f["drive"] - 1]
            clips = [c for c in d["trip"].camera_clips(f["camera"]) if d["keys"][id(c)] in d["active"]]
            delta = dt.timedelta(seconds=6)
            if not editing.extract_window(
                clips, f["time"] - delta, f["time"] + delta, out / "moment.mp4", True
            )[0]:
                raise ValueError("could not extract clip")
        gallery.page(db, out / "index.html", a.title or "Road memory", "Memory gallery", results, a.share)
        if a.json:
            print(out / "index.html", file=sys.stderr)
        else:
            common.info(str(out / "index.html"))
    if a.json:
        print(json.dumps([gallery.record(f, a.share) for f in results], default=str, indent=2))
    else:
        if a.save:
            common.info("Saved search: " + a.save)
        for f in results:
            if a.share:
                common.info(f"{f['camera']} · {', '.join(f['phases'])}")
            else:
                common.info(
                    f"{f['time']}  {f['camera']}  [{f['availability']}]  {f['id']}  "
                    + " · ".join(
                        filter(None, [f["note"], f["ocr"], *f["tags"], *f["phases"], *f["collections"]])
                    )
                )
        common.info(f"{len(results)} memories")
    return 0


def run(name, a):
    a.memory = a.memory.expanduser().resolve()
    try:
        if getattr(a, "every", None) is not None and a.every < 1:
            raise ValueError("--every must be at least one second")
        solar.zone(a.tz)
        with closing(archive.open_db(a.memory)) as db:
            if name == "index":
                return index(db, a)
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
                ffmpeg.require_ffmpeg()
                ids, summary = archive.update(db, a.paths, a.every or 30, automatic=True)
                if summary["failed"]:
                    common.warn(f"{summary['failed']} files were not indexed")
            full_track = (
                name in ("wrapped", "trip-memory")
                or getattr(a, "at", None)
                or getattr(a, "style", None) == "explorer"
            )
            period = None if a.firsts else (a.lo, a.hi)
            jobs.progress(22, "Reading the drive archive")
            drives = archive.load(db, ids, a.gap, full_track=full_track, bounds=period)
            if not drives:
                raise ValueError("no indexed drives. Run index FOOTAGE or supply a folder")
            memory.enrich(drives, a)
            filters = copy.copy(a)
            if name == "trip-memory":
                filters.collection = None  # The recording index covers the whole scoped trip.
            frames = memory.select([f for d in drives for f in d["frames"]], filters)
            if name == "ask":
                return ask(db, a, drives, frames)
            ffmpeg.require_ffmpeg()
            frames = [f for f in frames if f["availability"] != "notes"]
            if name in ("wrapped", "trip-memory"):
                frames = [f for f in frames if f["kind"] in ("normal", "event")]
            out = destination(name, a)
            if name in ("wrapped", "trip-memory"):
                jobs.progress(24, "Checking GPS logs")
                roots = list(a.paths) or [row[0] for row in db.execute("SELECT path FROM libraries")]
                roots.extend(c.path.parent for d in drives if d["points"] for c in d["trip"].clips)
                logs = a.gps_log if name == "wrapped" else []
                card_logs.remember(db, logs + card_logs.discover(roots, cameras.VIDEO_EXTS))
            if name == "trip-memory":
                result = trip_memory.build(db, a, drives, frames, out)
            elif name == "wrapped":
                result = exports.recap(db, a, drives, frames, out)
            else:
                selected = (
                    exports.postcards(db, a, drives, frames, out)
                    if name == "postcard"
                    else exports.sunsets(db, a, frames, out)
                )
                result = [gallery.record(f, a.share) for f in selected]
                (out / "selection.json").write_text(
                    json.dumps(result, default=str, indent=2), encoding="utf-8"
                )
            jobs.progress(98, "Saving the export")
            with db:
                db.execute(
                    "INSERT OR REPLACE INTO exports VALUES(?,?,?)", (str(out), str(dt.datetime.now()), name)
                )
            if a.json:
                print(json.dumps({"directory": str(out), "result": result}, default=str, indent=2))
            else:
                common.info(str(out / "index.html"))
                common.info("Review faces, plates, camera stamps and visible locations before sharing.")
                if name == "wrapped" and result["km"] is not None:
                    common.info(
                        f"{result['km']:,.1f} km GPS estimate ({result['distance_source']}). "
                        f"{result['coverage']:.0%} of recorded time has clip GPS."
                    )
                if name == "trip-memory":
                    films = len(result["films"])
                    if result["complete"]:
                        common.info(f"{result['photos']} photos and {films} films. Private GPS album.")
                    else:
                        common.info(
                            f"Partial trip memory. Saved {result['photos']} photos and {films} of 2 films."
                        )
                elif not a.share:
                    common.info("Private edition. Use --share to omit source links, GPS and annotations.")
            if name == "trip-memory" and not result["complete"]:
                return jobs.PARTIAL
            return 0
    except (ValueError, OSError, sqlite3.Error, OverflowError) as exc:
        raise common.DashcamError(str(exc)) from exc
