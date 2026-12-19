"""Produce offline galleries, postcard sets, solar albums and Wrapped exports."""

import copy
import csv
import json
import sys

from . import (
    cameras,
    card_logs,
    common,
    drawing,
    editing,
    ffmpeg,
    gallery,
    jobs,
    memory,
    solar,
    studio,
    vision,
    wrapped,
)


def exact(drives, a):
    clips = [c for d in drives for c in d["trip"].clips]
    t = editing.parse_when(a.at, clips)
    for d in drives:
        for c in sorted(d["trip"].clips, key=lambda x: cameras.CAMERA_ORDER.get(x.camera, 9)):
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


def postcards(db, a, drives, frames, out):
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
            [f for d in drives for f in d["frames"] if f["availability"] != "notes"], options
        )
    if a.at:
        frame = exact(drives, a)
        frame.update(solar.classify(frame, solar.zone(a.tz), a.location))
        frames = memory.select([frame], a)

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
    common.ensure_output_dir(out)
    selected = [g[0] for g in groups]
    photos = []
    title = a.title or "The roads we took"
    if not a.preview:
        for i, group in enumerate(groups, 1):
            file = out / f"postcard-{i:02}.jpg"
            outputs = [file]
            if a.living:
                outputs.append(file.with_suffix(".mp4"))
            if a.original:
                outputs.append(out / f"original-{i:02}.jpg")
            photos.append(file)
            jobs.progress(30 + 60 * (i - 1) / len(groups), f"Postcard {i}/{len(groups)}")
            with jobs.stage(f"postcard-{i}-{group[0]['id']}", *outputs) as render:
                if not render:
                    continue
                f = group[0]
                if (a.living or a.original) and not f["path"]:
                    raise ValueError("reconnect the original video for --living or --original")
                d = drives[f["drive"] - 1]
                route = [(p.lat, p.lon) for p in d["points"]]
                print(f"Rendering postcard {i}/{len(groups)}", file=sys.stderr)
                cv, box = studio.card(
                    db, group, a.style, studio.SIZES[a.format], title, a.caption, a.share, route
                )
                studio.save(cv, file)
                if a.living:
                    studio.living(f, file, box, a.style, file.with_suffix(".mp4"))
                if a.original:
                    ffmpeg.encode(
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


def sunsets(db, a, frames, out):
    candidates = [
        f
        for f in frames
        if a.phase in f["phases"] and (not a.look or any(a.look in tag for tag in f["tags"]))
    ]
    if not candidates:
        raise ValueError(
            "no matching solar windows. Check the camera time zone or provide --location LAT,LON"
        )
    common.ensure_output_dir(out)
    selected = vision.diverse(candidates, a.best, "solar_score")
    for i, f in enumerate(selected, 1):
        jobs.progress(30 + 45 * (i - 1) / len(selected), f"{a.phase} {i}/{len(selected)}")
        path = out / f"{a.phase}-{i:02}.jpg"
        with jobs.stage(f"{a.phase}-{i}-{f['id']}", path) as render:
            if render:
                print(f"Rendering {a.phase} {i}/{len(selected)}", file=sys.stderr, flush=True)
                cv = drawing.Canvas(1920, 1080)
                cv.paste(0, 0, 1920, 1080, studio.photograph(db, f, 1920, 1080))
                studio.save(cv, path)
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
        jobs.progress(78, "Rendering the solar film")
        with jobs.stage("light", out / "light.mp4") as render:
            if render:
                studio.reel(
                    db,
                    sorted(timeline, key=lambda f: f["time"]),
                    out / "light.mp4",
                    a.vertical,
                    timelapse=a.timelapse,
                )
    return shown


def recap(db, a, drives, frames, out):
    jobs.progress(28, "Checking GPS logs")
    # Older archives may have been indexed before GPSData files were supported.
    roots = list(a.paths) or [row[0] for row in db.execute("SELECT path FROM libraries")]
    roots.extend(c.path.parent for d in drives for c in d["trip"].clips if d["points"])
    card_logs.remember(db, a.gps_log + card_logs.discover(roots, cameras.VIDEO_EXTS))
    stats = wrapped.recap(db, drives, frames, a)
    if not frames and (a.photos or a.stories or a.film or a.reel):
        raise ValueError("no photographs in range. Index frames or adjust your privacy filters")
    common.ensure_output_dir(out)
    title = a.title or (str(a.year) if a.year else a.month or "The roads we took")
    selected = vision.diverse(frames, a.best)
    jobs.progress(36, "Writing Wrapped statistics and gallery")
    gallery.page(db, out / "index.html", title, "Dashcam Wrapped", selected, a.share, stats)
    summary = out / "wrapped.json"
    payload = json.dumps(stats, indent=2)
    if not summary.is_file() or summary.read_text(encoding="utf-8") != payload:
        summary.write_text(payload, encoding="utf-8")
    with (out / "drives.csv").open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=list(stats["journeys"][0]))
        writer.writeheader()
        writer.writerows(stats["journeys"])
    # The poster and numbers are cheap to refresh. Reuse completed media on resume.
    studio.poster(db, selected, stats, title, out / "poster.png")
    if a.photos or a.stories:
        for i, f in enumerate(selected, 1):
            jobs.progress(45 + 25 * (i - 1) / len(selected), f"Wrapped highlight {i}/{len(selected)}")
            if a.photos:
                path = out / f"photo-{i:02}.jpg"
                with jobs.stage(f"photo-{i}-{f['id']}", path) as render:
                    if render:
                        cv = drawing.Canvas(1920, 1080)
                        cv.paste(0, 0, 1920, 1080, studio.photograph(db, f, 1920, 1080))
                        studio.save(cv, path)
            if a.stories:
                path = out / f"story-{i:02}.png"
                with jobs.stage(f"story-{i}-{f['id']}", path, out / "wrapped.json") as render:
                    if render:
                        studio.story_card(db, f, stats, i - 1, path)
    for enabled, portrait, file in ((a.film, False, "wrapped.mp4"), (a.reel, True, "reel.mp4")):
        if enabled:
            jobs.progress(84 if portrait else 70, f"Rendering {file}")
            cover = out / ("portrait.png" if portrait else "landscape.png")
            with jobs.stage(file, cover, out / file, out / "wrapped.json") as render:
                if render:
                    studio.poster(
                        db, selected, stats, title, cover, (1080, 1920) if portrait else (1920, 1080)
                    )
                    studio.reel(db, selected, out / file, portrait, cover)
    return stats
