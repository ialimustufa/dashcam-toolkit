"""Persistent media catalog. One transaction per clip, including all sampled frames."""

import datetime as dt
import hashlib
import json
import math
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

from . import cameras, common, gps, jobs, trips, vision
from .fingerprints import samples, signature, snapshot

SCHEMA = """
CREATE TABLE IF NOT EXISTS libraries(path TEXT PRIMARY KEY, options TEXT);
CREATE TABLE IF NOT EXISTS clips(
 id TEXT PRIMARY KEY, start TEXT, duration REAL, camera TEXT, kind TEXT, profile TEXT,
 source TEXT, metadata TEXT, cadence REAL, analysis TEXT);
CREATE TABLE IF NOT EXISTS locations(
 path TEXT PRIMARY KEY, signature TEXT, clip TEXT REFERENCES clips(id));
CREATE INDEX IF NOT EXISTS by_clip ON locations(clip);
CREATE TABLE IF NOT EXISTS gps(
 clip TEXT REFERENCES clips(id), time TEXT, lat REAL, lon REAL, speed REAL, heading REAL, altitude REAL,
 PRIMARY KEY(clip,time)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_gps_time ON gps(time);
CREATE TABLE IF NOT EXISTS verified_logs(path TEXT PRIMARY KEY, signature TEXT);
CREATE TABLE IF NOT EXISTS card_gps(
 time TEXT, seq INTEGER, lat REAL, lon REAL, speed REAL,
 PRIMARY KEY(time,seq)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS frames(
 id TEXT PRIMARY KEY, clip TEXT REFERENCES clips(id), offset REAL, features TEXT,
 jpeg BLOB, ocr TEXT);
CREATE TABLE IF NOT EXISTS embeddings(
 model TEXT, frame TEXT REFERENCES frames(id), vector BLOB NOT NULL,
 PRIMARY KEY(model,frame)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS embedding_inputs(
 model TEXT, frame TEXT, digest BLOB NOT NULL, PRIMARY KEY(model,frame),
 FOREIGN KEY(model,frame) REFERENCES embeddings(model,frame) ON DELETE CASCADE) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_frame ON frames(clip,offset);
CREATE TABLE IF NOT EXISTS observations(frame TEXT PRIMARY KEY, body TEXT);

CREATE TABLE IF NOT EXISTS capsules(frame TEXT PRIMARY KEY, jpeg BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS collections(name TEXT, frame TEXT, PRIMARY KEY(name,frame));
CREATE TABLE IF NOT EXISTS searches(name TEXT PRIMARY KEY, query TEXT);
CREATE TABLE IF NOT EXISTS jobs(path TEXT PRIMARY KEY, status TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS exports(path TEXT PRIMARY KEY, created TEXT, command TEXT);
PRAGMA user_version=1;
"""


def open_db(root):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(root / "road.sqlite3"), timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA user_version").fetchone()[0] > 1:
        db.close()
        raise ValueError("this archive needs a newer dashcam-toolkit")
    db.executescript(SCHEMA)
    return db


def identity(c):
    # A catalog key, never a substitute for evidence hashes or verified_copy.
    size = c.size
    digest = hashlib.sha256(f"{c.start}:{c.camera}:{c.kind}:{size}".encode())
    for block in samples(c.path, size):
        digest.update(block)
    return digest.hexdigest()[:24]


def stored_clip(row, path):
    c = cameras.Clip(Path(path), None, row["camera"], row["kind"], row["profile"])
    c._probe = json.loads(row["metadata"])
    c._start = dt.datetime.fromisoformat(row["start"])
    c.time_source = row["source"]
    return c


def store_embedding(db, model, frame, vector, image):
    db.execute("INSERT OR REPLACE INTO embeddings VALUES(?,?,?)", (model, frame, vector))
    db.execute(
        "INSERT OR REPLACE INTO embedding_inputs VALUES(?,?,?)",
        (model, frame, hashlib.sha256(image).digest()),
    )


def index_clip(db, path, seconds, deep, rebuild):
    before = snapshot(path)
    sig = signature(path)
    row = db.execute(
        "SELECT c.*,l.signature FROM clips c JOIN locations l ON c.id=l.clip WHERE l.path=?",
        (str(path),),
    ).fetchone()
    if row and row["signature"] != sig:
        if not rebuild and legacy_match(path, row["signature"], row):
            db.execute("UPDATE locations SET signature=? WHERE path=?", (sig, str(path)))
        else:
            row = None
    mode = deep.key if deep else "standard"
    if (
        row
        and not rebuild
        and (not seconds or (0 < row["cadence"] <= seconds and (not deep or row["analysis"] == mode)))
    ):
        return row["id"], False
    c = stored_clip(row, path) if row and not rebuild else cameras.parse_clip(path)
    if not c.ok:
        raise ValueError("not a readable video")
    cid = row["id"] if row and not rebuild else identity(c)
    old = db.execute("SELECT * FROM clips WHERE id=?", (cid,)).fetchone()
    if not old or rebuild:
        gps.clear_cache(path)
        points = gps.read_gps(c) or []
        gps.clear_cache(path)
        db.execute(
            """INSERT INTO clips VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET metadata=excluded.metadata, source=excluded.source,
                    duration=excluded.duration""",
            (
                cid,
                str(c.start),
                c.duration,
                c.camera,
                c.kind,
                c.profile,
                c.time_source,
                json.dumps(c.meta),
                0,
                "lite",
            ),
        )
        # Newly indexed clips may verify additional days in a previously seen log.
        db.execute("DELETE FROM verified_logs")
        db.execute("DELETE FROM gps WHERE clip=?", (cid,))
        db.executemany(
            "INSERT OR REPLACE INTO gps VALUES(?,?,?,?,?,?,?)",
            ((cid, str(p.time), p.lat, p.lon, p.speed_kmh, p.heading, p.alt_m) for p in points),
        )
    db.execute("INSERT OR REPLACE INTO locations VALUES(?,?,?)", (str(path), sig, cid))
    if seconds and (
        rebuild
        or not old
        or not old["cadence"]
        or old["cadence"] > seconds
        or (deep and old["analysis"] != mode)
    ):
        cadence = min(seconds, old["cadence"]) if old and old["cadence"] else seconds
        # Keep earlier sample IDs so annotations and favourites survive a denser pass.
        offsets = {
            float(i * cadence)
            for i in range(math.ceil(c.duration / cadence))
            if i == 0 or i * cadence < c.duration - 0.12
        }
        existing = {x[0] for x in db.execute("SELECT offset FROM frames WHERE clip=?", (cid,))}
        if rebuild or deep:
            offsets |= existing
        else:
            offsets -= existing
        ordered = sorted(offsets)
        size = deep.batch_size if deep else 1
        for start in range(0, len(ordered), size):
            batch = ordered[start : start + size]
            samples = [vision.sample(path, offset, bool(deep)) for offset in batch]
            rows = deep.frames([jpeg for _, jpeg in samples]) if deep else [("", None)] * len(samples)
            for offset, (features, jpeg), (ocr, vector) in zip(batch, samples, rows):
                fid = f"{cid}-{round(offset * 1000)}"
                db.execute(
                    """INSERT INTO frames(id,clip,offset,features,jpeg,ocr) VALUES(?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET features=excluded.features, jpeg=excluded.jpeg,
                       ocr=CASE WHEN ? THEN excluded.ocr ELSE frames.ocr END""",
                    (fid, cid, offset, json.dumps(features), jpeg, ocr, bool(deep and deep.ocr)),
                )
                if vector is not None:
                    store_embedding(db, deep.model_id, fid, vector, jpeg)
        db.execute("UPDATE clips SET cadence=?, analysis=? WHERE id=?", (cadence, mode, cid))
    if snapshot(path) != before:
        raise ValueError("source changed during indexing, retry when recording stops")
    return cid, True


def update(db, paths, seconds=30, deep=None, rebuild=False, *, automatic=False):
    files = {}
    for root in paths:
        root = Path(root).expanduser().resolve()
        if not root.exists():
            raise ValueError(f"not found: {root}")
        with db:
            # A one-off creative command must not override the user's indexing settings.
            action = "IGNORE" if automatic else "REPLACE"
            db.execute(
                f"INSERT OR {action} INTO libraries VALUES(?,?)",
                (str(root), json.dumps({"every": seconds, "deep": deep.key if deep else ""})),
            )
        for path in cameras.iter_videos(root):
            files[path.resolve()] = None
    if not files:
        raise ValueError("no videos to index")
    ids = set()
    changed = failed = 0
    started = time.monotonic()
    for i, path in enumerate(files, 1):
        if i == 1 or i % 10 == 0 or i == len(files):
            jobs.progress((20 if automatic else 94) * (i - 1) / len(files), f"Indexing {i}/{len(files)}")
            eta = (time.monotonic() - started) * (len(files) - i + 1) / max(i - 1, 1)
            progress = f" · about {common.human_dur(eta)} left" if i > 1 else ""
            print(f"Indexing {i}/{len(files)}  {path.name}{progress}", file=sys.stderr, flush=True)
        try:
            with db:
                cid, fresh = index_clip(db, path, seconds, deep, rebuild)
                db.execute("DELETE FROM jobs WHERE path=?", (str(path),))
            ids.add(cid)
            changed += fresh
        except (ValueError, OSError) as e:
            with db:
                db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?)", (str(path), "failed", str(e)))
            failed += 1
            common.warn(f"{path.name}: {e}")
    return ids, {"processed": changed, "reused": len(files) - changed - failed, "failed": failed}


def stats(db):
    result = {
        table: db.execute("SELECT count(*) FROM " + table).fetchone()[0]
        for table in (
            "libraries",
            "clips",
            "gps",
            "card_gps",
            "frames",
            "embeddings",
            "observations",
            "capsules",
            "searches",
            "exports",
            "jobs",
        )
    }
    result["preview_bytes"] = db.execute("SELECT coalesce(sum(length(jpeg)),0) FROM frames").fetchone()[0]
    result["collections"] = dict(db.execute("SELECT name,count(*) FROM collections GROUP BY name"))
    result["saved_searches"] = dict(db.execute("SELECT name,query FROM searches"))
    result["database_bytes"] = (
        db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    )
    return result


def prune(db, mb):
    """Drop only reproducible preview blobs of online files. Keep descriptors and personal selections."""
    limit = int(mb * 1024**2)
    used = stats(db)["preview_bytes"]
    rows = db.execute("""SELECT f.id,length(f.jpeg),l.path,l.signature,l.clip FROM frames f JOIN locations l ON l.clip=f.clip
                         WHERE f.jpeg IS NOT NULL AND f.id NOT IN (SELECT frame FROM collections)
                         ORDER BY f.rowid""")
    seen = set()
    with db:
        for fid, size, path, sig, cid in rows:
            if used <= limit:
                break
            if fid in seen or not available(path, sig, db, cid):
                continue
            db.execute("UPDATE frames SET jpeg=NULL WHERE id=?", (fid,))
            used -= size
            seen.add(fid)
    if seen:
        db.execute("VACUUM")
    return len(seen)


def legacy_match(path, sig, row):
    """Old signatures lack samples. Verify the original clip ID before accepting a remount."""
    if not sig or sig.count(":") != 4 or row is None:
        return False
    st = path.stat()
    return sig.startswith(f"{st.st_size}:{st.st_mtime_ns}:") and identity(stored_clip(row, path)) == row["id"]


def available(path, sig, db=None, cid=None):
    try:
        path = Path(path)
        if sig and sig.startswith("v2:"):
            return signature(path) == sig
        if db is None:
            return False
        row = db.execute("SELECT * FROM clips WHERE id=?", (cid,)).fetchone()
        return legacy_match(path, sig, row)
    except OSError:
        return False


def preview(db, frame):
    row = db.execute(
        "SELECT coalesce(c.jpeg,f.jpeg) FROM frames f LEFT JOIN capsules c ON f.id=c.frame WHERE f.id=?",
        (frame["id"],),
    ).fetchone()
    if row and row[0]:
        return row[0]
    if frame.get("path"):
        return vision.sample(frame["path"], frame["offset"])[1]
    return None


def instant(stamp):
    return dt.datetime.fromisoformat(stamp)


def load(db, ids=None, gap=5, *, full_track=False, bounds=None):
    """Recompute drive boundaries without probing or decoding video."""
    sources, active = {}, {}
    for path, sig, cid in db.execute("SELECT path,signature,clip FROM locations"):
        if ids is not None and cid not in ids:
            continue
        sources[cid] = path
        if available(path, sig, db, cid):
            active[cid] = path
    clips, keys = [], {}
    for row in db.execute("SELECT * FROM clips ORDER BY start"):
        cid = row["id"]
        if ids is not None and cid not in ids:
            continue
        c = stored_clip(row, active.get(cid, sources.get(cid, cid)))
        clips.append(c)
        keys[id(c)] = cid
    groups = trips.group_trips(clips, gap, ("normal", "event", "parking", "other"))
    albums = defaultdict(list)
    for name, fid in db.execute("SELECT name,frame FROM collections"):
        albums[fid].append(name)
    saved = {r[0] for r in db.execute("SELECT frame FROM capsules")}
    notes = dict(db.execute("SELECT frame,body FROM observations"))
    drives = []
    for trip in groups:
        if bounds and (trip.end <= bounds[0] or trip.start >= bounds[1]):
            # Keep drive IDs stable even for a single-month query.
            drives.append({"trip": trip, "frames": [], "points": [], "keys": keys, "active": active})
            continue
        points = {}
        frames = []
        ordered = sorted(trip.clips, key=lambda c: (cameras.CAMERA_ORDER.get(c.camera, 9), c.start))
        for c in ordered:
            cid = keys[id(c)]
            for t, lat, lon, speed, heading, alt in db.execute(
                "SELECT time,lat,lon,speed,heading,altitude FROM gps WHERE clip=?", (cid,)
            ):
                time = instant(t).replace(microsecond=0)
                points.setdefault(time, gps.GpsPoint(time, lat, lon, speed, heading, alt))
        for c in ordered:
            cid = keys[id(c)]
            for fid, offset, features, ocr, cached in db.execute(
                "SELECT id,offset,features,ocr,jpeg IS NOT NULL FROM frames WHERE clip=? ORDER BY offset",
                (cid,),
            ):
                time = c.start + dt.timedelta(seconds=offset)
                p = points.get(time.replace(microsecond=0))
                frames.append(
                    dict(
                        json.loads(features),
                        id=fid,
                        clip=cid,
                        path=active.get(cid),
                        offset=offset,
                        drive=trip.index,
                        time=time,
                        camera=c.camera,
                        kind=c.kind,
                        ocr=ocr,
                        availability="video"
                        if cid in active
                        else ("capsule" if fid in saved else "preview" if cached else "notes"),
                        lat=p.lat if p else None,
                        lon=p.lon if p else None,
                        speed_kmh=p.speed_kmh if p else None,
                        heading=p.heading if p else None,
                        capsule=fid in saved,
                        note=notes.get(fid, ""),
                        collections=albums[fid],
                    )
                )
        drives.append(
            {
                "trip": trip,
                "frames": sorted(frames, key=lambda f: f["time"]),
                "points": sorted(points.values(), key=lambda p: p.time) if full_track else [],
                "keys": keys,
                "active": active,
            }
        )
    return drives
