"""Turn a single scoped trip into an offline gallery and two coordinated cuts."""

import datetime as dt
import json
from pathlib import Path

from . import (
    archive,
    card_logs,
    common,
    gallery,
    jobs,
    scenic_ai,
    social,
    trip_films,
    trip_route,
    vision,
)


def scenic(frames, limit):
    """Balance the model-free album across time, keeping distinct rear views too."""
    static = scenic_ai.stops(frames)
    candidates = []
    for f in frames:
        if (
            f["camera"] == "interior"
            or "dark" in f["tags"]
            or f["id"] in static
            or (f["speed_kmh"] is not None and f["speed_kmh"] < 4)
        ):
            continue
        score = f["score"] + 10 * bool(f.get("capsule")) - 5 * (f["camera"] == "rear")
        if "Favourites" in f["collections"]:
            score += 100
        candidates.append(dict(f, scene="road", scenic_score=score, original=f))
    return [choice["original"] for choice in scenic_ai.select(candidates, limit)]


def reviewed(frames, path):
    choices = json.loads(path.expanduser().read_text(encoding="utf-8"))
    if not isinstance(choices, list) or not choices:
        raise ValueError("--picks must contain a nonempty JSON list")
    by_id = {f["id"]: f for f in frames}
    result = []
    for row in choices:
        if isinstance(row, str):
            row = {"id": row}
        if not (isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]):
            raise ValueError("each pick needs an indexed frame ID")
        f = by_id.pop(row["id"], None)
        if not f:
            raise ValueError(f"unknown, repeated or out-of-scope frame {row['id']}")
        caption = row.get("caption", "")
        chapter = row.get("chapter", "")
        if not isinstance(chapter, str):
            raise ValueError("use a text chapter name")
        factor = row.get("factor")
        film = row.get("film", True)
        if (
            not isinstance(caption, str)
            or type(film) is not bool
            or (factor is not None and (type(factor) is not int or not 1 <= factor <= 5))
        ):
            raise ValueError("use a text caption, boolean film and optional integer factor from 1 to 5")
        result.append(dict(f, caption=caption, chapter=chapter.strip(), factor=factor, film=film))
    return result


def plan(drives, selected, lo, hi, td):
    """Keep each shot inside its source and requested time bounds. Match rear by wall clock."""
    clips, rear = {}, {}
    for d in drives:
        for c in d["trip"].clips:
            cid = d["keys"][id(c)]
            if cid not in d["active"] or c.kind not in ("normal", "event"):
                continue
            clips[cid] = c
            if c.camera == "rear":
                rear.setdefault(d["trip"].index, []).append(c)
    choices = sorted(
        (f for f in selected if f.get("film", True) and f["clip"] in clips),
        key=lambda f: f["time"],
    )
    # Keep the front camera as the main view when both cameras are available.
    choices = vision.front_per_drive(choices)
    long_enough = [f for f in choices if clips[f["clip"]].duration >= 5]
    if len(long_enough) >= 12:
        choices = long_enough
    if len(choices) > 12:
        choices = [choices[round(i * (len(choices) - 1) / 11)] for i in range(12)]
    shots = []
    for i, f in enumerate(choices):
        c = clips[f["clip"]]
        left, right = max(lo, c.start), min(hi, c.end)
        available = (right - left).total_seconds()
        if available < 0.5:
            continue
        seconds = min(5, round(45 * (i + 1) / len(choices)) - round(45 * i / len(choices)))
        factor = f.get("factor") or (1 if i in (0, len(choices) - 1) or i % 4 == 0 else 2 + i % 3)
        factor = max(1, min(factor, int(available / seconds)))
        duration = min(seconds * factor, available)
        span = dt.timedelta(seconds=duration)
        start = max(left, min(right - span, f["time"] - span / 2))
        match = next(
            (
                r
                for r in rear.get(f["drive"], [])
                if c.camera == "front" and r.start <= start and r.end >= start + span
            ),
            None,
        )
        piece = social.SocialPiece(
            c,
            (start - c.start).total_seconds(),
            match,
            (start - match.start).total_seconds() if match else 0,
            duration,
            factor,
            start,
            td / f"pair{i}.mp4",
        )
        shots.append((piece, f.get("caption") or f"Drive {f['drive']:02}"))
    return shots


def build(db, a, drives, frames, out):
    frames = [f for f in frames if f["camera"] != "interior"]
    index_frames = frames
    analysis = None
    fallback = None
    if a.collection:
        frames = [f for f in frames if a.collection in f["collections"]]
    if a.picks:
        selected = reviewed(frames, a.picks)[: a.best]
    elif a.collection:
        selected = sorted(frames, key=lambda f: f["time"])[: a.best]
    elif a.model:
        try:
            selected, analysis = scenic_ai.rank(db, frames, a, drives)
        except (OSError, RuntimeError, ValueError) as exc:
            if not getattr(a, "automatic_ai", False):
                raise ValueError(f"AI selection failed. {exc}") from exc
            fallback = f"Local AI unavailable. Using standard selection. {exc}"
            selected = scenic(frames, a.best)
    else:
        selected = scenic(frames, a.best)
    if not selected:
        raise ValueError(
            "no suitable photos. Check the trip range, index more frames or supply reviewed --picks"
        )
    drives = [d for d in drives if not a.drive or d["trip"].index in a.drive]
    scoped = trip_route.scope(drives, a)
    track = trip_route.embedded(scoped)
    explicit = None
    log_error = None
    if a.gps_log:
        try:
            explicit = trip_route.card_log(a.gps_log, a.lo, a.hi, track)
            card_logs.save(db, explicit.p)
        except (OSError, ValueError) as exc:
            log_error = str(exc)
    distance = card_logs.reconcile(db, scoped, a, timeline=not a.album_only, explicit=explicit)
    title = a.title or "The road we took"
    dates = sorted({f["time"].strftime("%Y-%m-%d") for f in index_frames})
    date = " – ".join(dict.fromkeys([dates[0], dates[-1]]))
    common.ensure_output_dir(out)
    photos = out / "Scenic"
    photos.mkdir(exist_ok=True)
    data = {
        "title": title,
        "date": date,
        "photos": 0,
        "films": [],
        "warnings": [],
        "scenes": [],
        "route_source": distance.source,
        "recorded_km": round(distance.km, 3) if distance.source else None,
    }

    if analysis:
        data["ai"] = analysis

    def warn(message):
        data["warnings"].append(message)
        common.warn(message)

    if fallback:
        warn(fallback)
    if log_error:
        warn(f"Skipping card log. {log_error}")
    for i, f in enumerate(selected, 1):
        jobs.progress(25 + 20 * i / len(selected), f"Scenic photo {i}/{len(selected)}")
        name = f"Scenic/{i:02}.jpg"
        # A cached thumbnail must be upgraded when the camera is reconnected on resume.
        source = [Path(f["path"])] if f["path"] else []
        with jobs.stage(f"scene-{i}-{f['id']}", out / name, *source) as render:
            if render:
                try:
                    jpg = vision.capsule(f) if f["path"] else archive.preview(db, f)
                except ValueError:
                    jpg = archive.preview(db, f)
                    warn(f"Used a preview for {f['id']}")
                if not jpg:
                    raise ValueError(f"No image available for {f['id']}")
                (out / name).write_bytes(jpg)
        data["scenes"].append(
            {
                "id": f["id"],
                **({"scene": f["scene"], "rank": f["scenic_score"]} if analysis else {}),
                "image": name,
                "caption": f.get("caption") or f["note"],
                **({"chapter": f["chapter"]} if f.get("chapter") else {}),
                "time": str(f["time"])[:19],
                "camera": f["camera"],
            }
        )
    data["photos"] = len(data["scenes"])
    gallery.page(db, out / "archive.html", title, "Recording index", index_frames)
    if any(not f["path"] for f in selected):
        warn("Some originals are offline. Saved photos or previews are used for those scenes.")
    if not a.album_only:
        with jobs.workspace(out, prefix=".trip-") as temp:
            td = Path(temp)
            shots = plan(drives, selected, a.lo, a.hi, td)
            if not shots:
                warn("No usable original clips for the selected shots. Reconnect footage to make both films.")
            else:
                route = distance.track() or track
                if not track:
                    warn("GPS unavailable. The dashboard shows the camera clock and scene progress only.")
                if any(not p.rear for p, _ in shots):
                    warn("Some shots have no matching rear view. Those play with one camera.")
                try:
                    for file in trip_films.render(shots, track, route, title, date, td, out):
                        data["films"].append(file.name)
                except (OSError, ValueError) as exc:
                    warn(f"Film render incomplete. {exc}")
    data["complete"] = a.album_only or all(
        name in data["films"] and (out / name).is_file() and (out / name).stat().st_size > 0
        for name in ("widescreen.mp4", "dashboard.mp4")
    )
    payload = json.dumps(data, ensure_ascii=True, indent=2)
    (out / "memory.json").write_text(payload, encoding="utf-8")
    template = Path(__file__).with_name("trip.html").read_text(encoding="utf-8")
    (out / "index.html").write_text(
        template.replace("__TRIP__", payload.replace("<", "\\u003c")), encoding="utf-8"
    )
    return data
