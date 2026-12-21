"""Local landscape ranking and cross-camera duplicate suppression for Trip Memory."""

import datetime as dt
import hashlib
import json
import math
import struct
import sys
from collections import defaultdict
from pathlib import Path

from . import archive, jobs, memory, vision
from .deep import Deep
from .fingerprints import snapshot

# Each scene gets the same number of chances to match. Variants share one diversity slot.
SCENES = {
    "coast": {
        "coast": "a coastal road overlooking the ocean",
        "beach": "driving beside a beach with waves breaking on the shore",
        "headland": "a sea cliff with a sweeping view of the coastline",
    },
    "desert": {
        "desert": "a highway crossing an open desert landscape",
        "dunes": "a road through sand dunes and sparse desert vegetation",
        "mesa": "a desert road with distant mesas and rock formations",
    },
    "snow": {
        "snow": "a road through a snow covered winter landscape",
        "alpine": "a road with a clear view of snow capped mountains",
        "frost": "driving between snow banks and frosted trees",
    },
    "lake": {
        "lake": "a lake seen from the road",
        "shore": "driving along the shoreline of a reservoir",
        "reflection": "hills reflected in still water beside a road",
    },
    "valley": {
        "valley": "a panoramic mountain ridge and a valley seen from the road",
        "peaks": "a road through a range of mountain peaks",
        "hills": "layers of hills in the distance beyond the road",
    },
    "ghat": {
        "ghat": "a mountain pass road curving along a steep rocky cliff",
        "cutting": "a road between steep exposed rock faces in a mountain pass",
        "climb": "a highway climbing through rocky hills",
    },
    "bends": {
        "bends": "a winding mountain road with a scenic hairpin bend",
        "switchbacks": "a view of switchbacks on a hillside",
        "curve": "a winding road through open countryside",
    },
    "forest": {
        "forest": "a beautiful road under a canopy of forest trees",
        "autumn": "a road lined with trees in autumn colours",
        "tropical": "driving through a lush tropical forest",
    },
    "plains": {
        "plains": "a wide open grassland with a road stretching to the horizon",
        "farmland": "a country lane between farm fields and pastures",
        "meadow": "a rural road through meadows and wildflowers",
    },
    "river": {
        "river": "a winding river seen from the road",
        "gorge": "a river running through a canyon beside a highway",
        "falls": "a waterfall visible from a mountain road",
    },
    "sunset": {
        "sunset": "a sunset on a scenic open road",
        "twilight": "a landscape silhouetted against the sky at dusk",
        "dawn": "the sun rising over the horizon ahead of the road",
    },
    "bridge": {
        "bridge": "a sweeping arch bridge carrying a road across water",
        "cables": "driving across a cable stayed or suspension bridge with tall pylons",
        "lit": "a spectacular illuminated bridge against a dark evening sky",
    },
    "tunnel": {
        "tunnel": "an illuminated highway tunnel through mountains",
        "portal": "a road leading into a tunnel in a rock face",
        "exit": "a tunnel opening onto a sunny landscape",
    },
}
VIEW_TYPES = {key: scene for scene, variants in SCENES.items() for key in variants}
VIEWS = {key: prompt for variants in SCENES.values() for key, prompt in variants.items()}
AVOID = {
    "fuel": "a petrol station forecourt with fuel pumps",
    "service": "a roadside repair garage with service signs and parked vehicles",
    "parking": "a parking lot full of parked vehicles",
    "traffic": "a traffic jam on a crowded city street",
    "blocked": "the back of a truck close up blocking the windscreen",
    "glare": "glare and dashboard reflections obscuring the windshield",
    "shops": "a busy street lined with storefronts and advertising signs",
    "underpass": "traffic under the dark concrete underside of an urban flyover",
    "wires": "electrical transmission pylons and wires beside a roadside fence",
    "gate": "stopped behind a striped boom barrier at a toll booth",
    "bus": "a bus directly in front of the camera blocking the road ahead",
    "haze": "a blurry view through a dirty rear windscreen with reflected headlights",
    "ordinary": "a busy highway surrounded by concrete barriers and traffic",
    "industrial": "a roadside industrial estate with warehouses and parked trucks",
    "obscured": "a windscreen obscured by dirt, ice or heavy spray with no view ahead",
    "droplets": "water drops in focus on the glass with a blurred view outside",
    "whiteout": "near zero visibility on a road in a whiteout or dust storm",
}


def features(db, frames, engine, pack, report):
    """Commit each batch separately so a stopped job can reuse completed vectors."""
    for start in range(0, len(frames), engine.batch_size):
        batch = frames[start : start + engine.batch_size]
        jobs.progress(24 + start / len(frames), f"Ranking views {start + 1}/{len(frames)}")
        missing, images, cached = [], [], {}
        for f in batch:
            image = archive.preview(db, f)
            if not image:
                continue
            row = db.execute(
                """SELECT vector FROM embeddings JOIN embedding_inputs USING(model,frame)
                   WHERE model=? AND frame=? AND digest=?""",
                (engine.model_id, f["id"], hashlib.sha256(image).digest()),
            ).fetchone()
            if row and len(row[0]) == pack.size:
                cached[f["id"]] = row[0]
                report["reused"] += 1
            else:
                missing.append(f["id"])
                images.append(image)
        if images:
            computed = {fid: pack.pack(*vector) for fid, vector in zip(missing, engine.vectors(images))}
            with db:
                for fid, image in zip(missing, images):
                    archive.store_embedding(db, engine.model_id, fid, computed[fid], image)
            report["encoded"] += len(computed)
            cached.update(computed)
        for f in batch:
            if f["id"] in cached:
                yield f, cached[f["id"]]


def stops(frames):
    """A sustained nearly static composition catches stops when GPS is absent."""
    groups = defaultdict(list)
    for f in frames:
        groups[f["drive"], f["camera"]].append(f)
    stopped = set()
    for group in groups.values():
        run = []
        stationary = False
        for f in sorted(group, key=lambda x: x["time"]):
            if run and (
                (f["time"] - run[-1]["time"]).total_seconds() > 90
                or math.dist(f["visual"], run[0]["visual"]) > 95
            ):
                run = []
                stationary = False
            run.append(f)
            if len(run) >= 3 and (f["time"] - run[0]["time"]).total_seconds() >= 15:
                stopped.update(k["id"] for k in (run[-1:] if stationary else run) if k["speed_kmh"] is None)
                stationary = True
    return stopped


def score(f, matches):
    view = max(VIEWS, key=matches.get)
    avoid = max(AVOID, key=matches.get)
    # A passing vehicle can briefly outrank the landscape. Check service stops
    # independently so a competing negative prompt cannot weaken the exclusion.
    margin = matches[view] - matches[avoid]
    saved = f.get("capsule") or "Favourites" in f["collections"]
    stop = max(matches[k] for k in ("fuel", "service", "parking"))
    if "toll" in f["tags"] or matches[view] - stop < 0.012:
        return None
    visibility = max(matches[k] for k in ("whiteout", "obscured", "droplets"))
    if not saved and (matches[view] - visibility < 0.008 or matches[view] < matches["industrial"]):
        return None
    if not saved and (
        margin < -0.025 or (avoid in ("blocked", "bus", "underpass", "haze") and margin < -0.01)
    ):
        return None
    view_type = VIEW_TYPES[view]
    if "dark" in f["tags"] and not saved:
        if view_type not in ("sunset", "bridge", "tunnel") or margin < 0.008:
            return None
    quality = f["score"] - 12 * ("possible reflection" in f["tags"])
    # All landscapes compete on the same evidence. Diversity is handled in select().
    rank = 85 * margin + 30 * matches[view] + 0.055 * quality
    if saved:
        rank += 7
    if f["camera"] == "rear":
        rank -= 1.5
    # Don't force a marginal shot into the album just to represent a drive.
    extra = not saved and (margin < 0 or (f["camera"] == "rear" and margin < 0.018))
    return dict(f, scenic_score=round(rank, 4), scene=view_type, extra=extra)


def repeated(a, b):
    seconds = abs((a["time"] - b["time"]).total_seconds())
    if seconds < 12 and a["camera"] == b["camera"]:
        return True
    difference = math.dist(a["visual"], b["visual"])
    if difference < 45 or (seconds < 120 and difference < 92):
        return True
    if "_clip" not in a:
        return False
    # Two mountain roads can have the same label and very different compositions.
    similarity = sum(x * y for x, y in zip(a["_clip"], b["_clip"]))
    return similarity > 0.986 or (seconds < 120 and similarity > 0.953)


def select(candidates, limit):
    """Choose a cover, then give each leg, kind of view and stretch of road a chance."""
    ordered = sorted(candidates, key=lambda f: (-f["scenic_score"], f["time"], f["id"]))
    kept = []

    def segment(f):
        return f["drive"], f["time"].replace(minute=f["time"].minute // 10 * 10, second=0, microsecond=0)

    strong = [f for f in ordered if not f.get("extra")]
    for pool, key in (
        (strong, lambda f: f["drive"]),
        (strong, lambda f: f["scene"]),
        (strong, segment),
        (ordered, lambda f: f["id"]),
    ):
        represented = {key(k) for k in kept}
        for f in pool:
            if len(kept) >= limit:
                break
            if key(f) in represented:
                continue
            if (
                sum(
                    k["scene"] == f["scene"] and abs((k["time"] - f["time"]).total_seconds()) < 300
                    for k in kept
                )
                >= 3
            ):
                continue
            if any(repeated(k, f) for k in kept):
                continue
            kept.append(f)
            represented.add(key(f))
    return kept[:1] + sorted(kept[1:], key=lambda f: f["time"])


def refine(db, candidates, frames, drives, args):
    """Search a bounded neighbourhood once. Reuse existing frame IDs and never rewrite annotations."""
    anchors = select([f for f in candidates if not f.get("detail") and f["path"]], min(12, args.best))
    if not anchors:
        return []
    stamps = {f["id"] for f in frames}
    added = {}
    for f in anchors:
        path = Path(f["path"])
        source = db.execute(
            "SELECT duration,signature FROM clips JOIN locations ON clips.id=locations.clip WHERE clips.id=? AND path=?",
            (f["clip"], str(path)),
        ).fetchone()
        if source is None:
            continue
        length, signature = source
        for delta in (-4, -2, 2, 4):
            offset = f["offset"] + delta
            time = f["time"] + dt.timedelta(seconds=delta)
            if not (0 <= offset < length - 0.12 and args.lo <= time < args.hi):
                continue
            fid = f"{f['clip']}-{round(offset * 1000)}"
            if fid in stamps:
                continue
            try:
                before = snapshot(path)
                features, jpeg = vision.sample(path, offset)
            except (ValueError, OSError):
                continue
            if not archive.available(path, signature, db, f["clip"]) or snapshot(path) != before:
                raise ValueError("Original footage changed during scenic sampling.")
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO frames VALUES(?,?,?,?,?,?)",
                    (fid, f["clip"], offset, json.dumps(dict(features, detail=True)), jpeg, ""),
                )
            added[fid] = f["drive"]
            stamps.add(fid)
    if not added:
        return []
    # Reload through the normal archive reader to get current GPS and retained annotations.
    ids = {f["clip"] for f in anchors}
    windows = [(f["time"] - dt.timedelta(seconds=4), f["time"] + dt.timedelta(seconds=4)) for f in anchors]
    ids.update(
        d["keys"][id(c)]
        for d in drives
        for c in d["trip"].clips
        if c.camera == "front" and any(lo < c.end and hi >= c.start for lo, hi in windows)
    )
    groups = archive.load(db, ids, args.gap)
    memory.enrich(groups, args)
    return [dict(f, drive=added[f["id"]]) for d in groups for f in d["frames"] if f["id"] in added]


def rank(db, frames, args, drives):
    engine = Deep(args.model, device=args.device, batch_size=args.batch_size)
    prompts = {**VIEWS, **AVOID}
    vectors = engine.vectors(list(prompts.values()), text=True)
    pack = struct.Struct(f"<{len(vectors[0])}f")
    report = dict(model=engine.model_id, batch_size=engine.batch_size, encoded=0, reused=0)
    static = stops([f for f in frames if not f.get("detail")])
    candidates = []

    def consider(samples):
        for f, data in features(db, samples, engine, pack, report):
            if f["id"] in static or (f["speed_kmh"] is not None and f["speed_kmh"] < 4):
                continue
            vector = pack.unpack(data)
            matches = {name: sum(a * b for a, b in zip(vector, ref)) for name, ref in zip(prompts, vectors)}
            choice = score(f, matches)
            if choice:
                candidates.append(dict(choice, _clip=memoryview(data).cast("f")))

    consider(frames)
    extra = refine(db, candidates, frames, drives, args)
    consider(extra)
    if extra:
        frames.extend(extra)
        frames.sort(key=lambda f: f["time"])
    selected = select(candidates, args.best)
    report.update(
        device=engine.device, refined=len(extra), candidates=len(candidates), selected=len(selected)
    )
    print(
        f"CLIP on {engine.device}: {report['encoded']} new images, {report['reused']} cached, {len(selected)} selected.",
        file=sys.stderr,
    )
    return selected, report
