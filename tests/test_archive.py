"""Road Memory 2.0 integration tests use a disposable archive and generated footage."""

import datetime as dt
import hashlib
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_dashcam import (
    HAVE_FFMPEG,
    SCRIPT,
    add_fake_70mai_gps,
    ffprobe_json,
    make_card,
    make_clip,
    run,
    stream_types,
)

sys.path.insert(0, str(SCRIPT.parent))
from dashcam_core import (
    archive,
    ffmpeg,
    gps,
    jobs,
    memory,
    motion,
    solar,
    studio,
    trip_memory,
    trip_route,
    vision,
)


class TestSolar(unittest.TestCase):
    def test_equinox_and_zone(self):
        noon = dt.datetime(2026, 3, 20, 12, 8)
        alt, _, _ = solar.position(noon, 0, 0, solar.zone("+00:00"))
        self.assertGreater(alt, 88)
        self.assertAlmostEqual(
            solar.position(noon + dt.timedelta(hours=5.5), 0, 0, solar.zone("+05:30"))[0], alt
        )
        with self.assertRaises(ValueError):
            solar.zone("+06:93")

    def test_camera_direction(self):
        frame = {
            "time": dt.datetime(2026, 3, 20, 18, 8),
            "lat": 0,
            "lon": 0,
            "warm": 0.2,
            "cool": 0,
            "heading": 270,
            "speed_kmh": 30,
            "camera": "front",
            "score": 50,
        }
        front = solar.classify(frame, solar.zone("+00:00"))
        frame["camera"] = "rear"
        rear = solar.classify(frame, solar.zone("+00:00"))
        self.assertIn("sunset", front["phases"])
        self.assertGreater(front["solar_score"], rear["solar_score"])
        frame.update(lat=None, lon=None)
        self.assertEqual(solar.classify(frame, None)["basis"], "visual estimate")
        frame["time"] = frame["time"].replace(hour=0)
        self.assertFalse(solar.classify(frame, None)["phases"])

    def test_vision(self):
        features = vision.describe(bytes((240, 125, 60)) * 96 * 54)
        self.assertIn("warm sky", features["tags"])
        self.assertEqual(features["palette"], ["#f07d3c"])


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg not installed")
class TestArchive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.card = make_card(cls.base / "card")
        cls.master = cls.base / "master"
        run("index", cls.card, "--every", "2", "--memory", cls.master)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.folder = self.base / self._testMethodName
        self.mem = self.folder / "memory"
        self.out = self.folder / "output"
        shutil.copytree(self.master, self.mem)

    def cli(self, *args, check=True):
        if args[0] == "trip-memory" and "--ai" not in args:
            args = (*args, "--no-ai")  # Independent of the user’s optional model installation.
        return run(*args, "--memory", self.mem, check=check)

    def data(self, *args):
        return json.loads(self.cli(*args, "--json").stdout)

    def test_trip_memory_both_cuts_and_scoped_archive(self):
        results = self.data("ask", "--camera", "front", "--from", "2026-11-19", "--to", "2026-11-19")
        picks = self.folder / "picks.json"
        picks.write_text(
            json.dumps(
                [
                    {
                        "id": results[0]["id"],
                        "caption": "Hill </script>",
                        "chapter": "Ghat </script>",
                        "factor": 1,
                    }
                ]
            )
        )
        args = (
            "trip-memory",
            "--from",
            "2026-11-19",
            "--to",
            "2026-11-19",
            "--picks",
            picks,
            "--title",
            "The ridge",
            "--out",
            self.out,
        )
        result = self.data(*args)["result"]
        self.assertTrue(result["complete"])
        self.assertEqual(result["films"], ["widescreen.mp4", "dashboard.mp4"])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["route_source"], "clips")
        self.assertEqual(result["photos"], 1)
        self.assertTrue((self.out / "Scenic/01.jpg").is_file())
        self.assertNotIn("Hill </script>", (self.out / "index.html").read_text())
        self.assertEqual(result["scenes"][0]["chapter"], "Ghat </script>")
        self.assertNotIn("Ghat </script>", (self.out / "index.html").read_text())
        self.assertNotIn("2026-11-10", (self.out / "archive.html").read_text())
        for name, dims in zip(result["films"], [(1920, 1080), (1080, 1920)]):
            streams = ffprobe_json(self.out / name)["streams"]
            self.assertEqual([s["codec_type"] for s in streams], ["video"])
            self.assertEqual((streams[0]["width"], streams[0]["height"]), dims)
        self.assertFalse(self.data(*args, "--album-only")["result"]["films"])
        self.assertTrue((self.folder / "output-2/index.html").exists())
        self.assertNotEqual(self.cli(*args, "--share", check=False).returncode, 0)
        self.assertNotEqual(self.cli(*args, "--to", "2026-11-10", check=False).returncode, 0)

    def test_ai_refines_within_bounds_and_reuses_frames(self):
        src = self.folder / "NO20261115-123000-000109F.MP4"
        make_clip(src, seconds=12)
        from dashcam_core import app, scenic_ai

        class LocalModel:
            device = "cpu"
            batch_size = 2
            model_id = "sample"

            def vectors(self, items, text=False):
                if text:
                    return [[1.0, 0.0] if item == scenic_ai.VIEWS["cables"] else [0.0, 1.0] for item in items]
                return [[1.0, 0.0] for _ in items]

        args = [
            "trip-memory",
            "--from",
            "2026-11-15",
            "--memory",
            str(self.mem),
            "--model",
            "local",
            "--album-only",
            "--to",
            "2026-11-15T12:30:04",
            "--out",
            str(self.out),
        ]
        self.cli("index", src)
        replacement = src.with_suffix(".new")
        shutil.copy2(src, replacement)
        replacement.replace(src)
        with patch.object(scenic_ai, "Deep", return_value=LocalModel()):
            self.assertEqual(app.main(args), 0)
            self.assertEqual(app.main(args), 0)
        first = json.loads((self.out / "memory.json").read_text())
        again = json.loads((self.folder / "output-2/memory.json").read_text())
        self.assertEqual(first["scenes"], again["scenes"])
        self.assertEqual(first["ai"]["refined"], 1)
        self.assertEqual(first["ai"]["encoded"], 2)
        self.assertEqual(again["ai"]["reused"], 2)
        self.assertEqual(again["ai"]["encoded"], 0)
        self.assertEqual(again["ai"]["refined"], 0)
        self.assertEqual(first["scenes"][0]["scene"], "bridge")

    def test_trip_no_gps_and_offline(self):
        path = self.folder / "NO20261115-123000-000109F.MP4"
        make_clip(path, seconds=2)
        args = ("trip-memory", "--from", "2026-11-15", "--to", "2026-11-15", "--out", self.out)
        result = self.data("trip-memory", path, "--out", self.out)["result"]
        self.assertEqual(len(result["films"]), 2)
        self.assertIsNone(result["recorded_km"])
        self.assertIn("GPS unavailable", result["warnings"][0])
        path.rename(path.with_suffix(".offline"))
        partial = self.cli(*args, "--json", check=False)
        self.assertEqual(partial.returncode, jobs.PARTIAL)
        export = json.loads(partial.stdout)
        self.assertTrue((Path(export["directory"]) / "index.html").is_file())
        result = export["result"]
        self.assertFalse(result["complete"])
        self.assertEqual(result["films"], [])
        self.assertTrue(result["photos"])
        self.assertIn("Reconnect", result["warnings"][-1])
        self.assertTrue(self.data(*args, "--album-only")["result"]["complete"])

    def test_foreground_trip_partial_after_second_film_fails(self):
        from dashcam_core import app, trip_films

        def render(shots, track, route, title, date, td, out):
            wide = out / "widescreen.mp4"
            wide.write_bytes(b"completed first film")
            yield wide
            raise ValueError("dashboard encoder failed")

        args = ["trip-memory", "--no-ai", "--memory", str(self.mem), "--out", str(self.out)]
        with patch.object(trip_films, "render", render):
            self.assertEqual(app.main(args), jobs.PARTIAL)
        result = json.loads((self.out / "memory.json").read_text())
        self.assertFalse(result["complete"])
        self.assertEqual(result["films"], ["widescreen.mp4"])
        self.assertIn("dashboard encoder failed", result["warnings"][-1])

    def test_repeat_and_resume_skip_decode(self):
        with patch.object(ffmpeg, "probe", side_effect=AssertionError("cache miss")), patch.object(
            vision, "sample", side_effect=AssertionError("decoded again")
        ), patch.object(gps, "read_gps", side_effect=AssertionError("GPS read again")):
            db = archive.open_db(self.mem)
            try:
                _, result = archive.update(db, [self.card], 2)
                self.assertEqual(result, {"processed": 0, "reused": 10, "failed": 0})
            finally:
                db.close()
        self.assertEqual(self.data("index", "--resume")["reused"], 10)
        self.assertEqual(self.data("index", "--verify")["integrity"], "ok")

    def test_archive_remount_and_legacy_signatures(self):
        src = self.folder / "NO20261115-123000-000109F.MP4"
        make_clip(src)
        self.cli("index", src)
        before = src.stat()
        old_sig = (
            f"{before.st_size}:{before.st_mtime_ns}:{before.st_ctime_ns}:{before.st_dev}:{before.st_ino}"
        )
        sig = archive.signature(src)
        replacement = src.with_suffix(".new")
        shutil.copy2(src, replacement)
        replacement.replace(src)
        self.assertEqual(archive.signature(src), sig)
        self.assertTrue(archive.available(src, sig))
        db = archive.open_db(self.mem)
        self.addCleanup(db.close)
        name = str(src.resolve())
        cid = db.execute("SELECT clip FROM locations WHERE path=?", (name,)).fetchone()[0]
        with db:
            db.execute("UPDATE locations SET signature=? WHERE path=?", (old_sig, name))
        self.assertEqual(self.data("index", "--verify")["missing_or_changed"], [])
        self.assertEqual(archive.load(db, {cid})[0]["active"][cid], name)
        with patch.object(ffmpeg, "probe", side_effect=AssertionError("unnecessary probe")):
            self.assertEqual(archive.update(db, [src])[1]["reused"], 1)
        self.assertEqual(
            db.execute("SELECT signature FROM locations WHERE path=?", (name,)).fetchone()[0], sig
        )
        with src.open("r+b") as f:
            f.write(b"xxxx")
        os.utime(src, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertFalse(archive.available(src, sig))
        self.assertFalse(archive.available(src, old_sig, db, cid))
        self.assertEqual(self.data("index", "--verify")["missing_or_changed"], [name])

    def test_rollback_interrupted_clip(self):
        db = archive.open_db(self.folder / "interrupted")
        clips = sorted(self.card.rglob("*.MP4"))[:2]
        try:
            original = vision.sample

            def fail(path, t, deep):
                if path == clips[1].resolve():
                    raise KeyboardInterrupt
                return original(path, t, deep)

            with patch.object(vision, "sample", side_effect=fail), self.assertRaises(KeyboardInterrupt):
                archive.update(db, clips)
            self.assertEqual(archive.stats(db)["clips"], 1)
            _, summary = archive.update(db, clips)
            self.assertEqual((summary["reused"], summary["processed"]), (1, 1))
        finally:
            db.close()

    def test_annotate_search_and_save(self):
        result = self.data("ask", "--near", "51.5007,-0.1246", "--camera", "rear", "--radius", "0.1")
        self.assertGreater(len(result), 0)
        self.assertEqual(result[0]["speed_kmh"], 36)
        fid = result[0]["id"]
        self.cli("ask", "--id", fid, "--note", "Red bus in the rain", "--favorite")
        hits = self.data("ask", "show me rainy drives with a red bus", "--save", "Rain")
        self.assertEqual([f["id"] for f in hits], [fid])
        self.assertEqual(self.data("ask", "--saved", "Rain")[0]["collections"], ["Favourites"])
        self.assertEqual(self.data("index", "--status")["matches"], {"Rain": 1})
        self.assertEqual(self.cli("ask", "bus without rain", check=False).returncode, 1)
        self.assertTrue(all(x["speed_kmh"] > 30 for x in self.data("ask", "over 30 km/h")))
        self.assertEqual(len(self.data("ask", "--collection", "Favourites")), 1)
        self.cli("ask", "--id", fid, "--remove-from", "Favourites", "--clip", "--out", self.out)
        self.assertEqual(stream_types(self.out / "moment.mp4"), ["video"])

    def test_existing_note_survives_rebuild_and_move(self):
        src = self.folder / "NO20261115-123000-000109F.MP4"
        make_clip(src)
        self.cli("index", src)
        fid = self.data("ask", "--from", "2026-11-15", "--to", "2026-11-15")[0]["id"]
        self.cli("ask", "--id", fid, "--note", "Bridge crossing", "--add-to", "Journey")
        moved = self.folder / "moved" / src.name
        moved.parent.mkdir()
        src.rename(moved)
        self.assertEqual(self.data("ask", "bridge")[0]["availability"], "preview")
        self.cli("index", moved, "--rebuild")
        result = self.data("ask", "bridge")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["path"], str(moved.resolve()))
        self.assertEqual(result[0]["collections"], ["Journey"])

    def test_privacy_and_html_escaping(self):
        f = self.data("ask", "--limit", 1)[0]
        note = "SECRET </script><script>alert('unsafe')</script>"
        self.cli("ask", "--id", f["id"], "--note", note, "--gallery", "--out", self.out)
        html = (self.out / "index.html").read_text()
        self.assertNotIn(note, html)
        self.assertIn("SECRET", html)
        shared = self.folder / "shared"
        self.cli("ask", "--share", "--gallery", "--out", shared)
        page = (shared / "index.html").read_text()
        for secret in ("SECRET", "file://", str(self.card), "51.5007", "48.8584", f["id"]):
            self.assertNotIn(secret, page)
        self.assertIn("data:image/jpeg;base64,", page)
        self.assertEqual(
            self.cli(
                "ask", "--share", "--hide-zone", "51.5,-0.1,20", "--from", "2026-11-19", check=False
            ).returncode,
            1,
        )

    def test_wrapped_overlap_and_date_filters(self):
        result = self.data(
            "wrapped",
            "--month",
            "2026-11",
            "--from",
            "2026-11-19",
            "--out",
            self.out,
            "--best",
            1,
            "--tz",
            "+00:00",
            "--share",
            "--reel",
            "--stories",
        )
        stats = result["result"]
        self.assertEqual((stats["drives"], stats["seconds"], stats["days"]), (2, 16, 1))
        self.assertEqual(stats["routes"], [])
        self.assertGreater(stats["km"], 0)
        self.assertLessEqual(stats["coverage"], 1)
        self.assertNotIn("51.5007", (self.out / "index.html").read_text())
        for name in ["poster.png", "drives.csv", "wrapped.json", "story-01.png", "index.html", "reel.mp4"]:
            self.assertTrue((self.out / name).stat().st_size)
        self.assertEqual(stream_types(self.out / "reel.mp4"), ["video"])
        video = ffprobe_json(self.out / "reel.mp4")["streams"][0]
        self.assertEqual((video["width"], video["height"]), (1080, 1920))

    def logged_card(self, lat=51.5, duration=15, seconds=range(-20, 20)):
        card = self.folder / "logged"
        clip = card / "Normal" / "Front" / "NO20261119-100000-000123F.MP4"
        make_clip(clip, seconds=duration)
        add_fake_70mai_gps(clip, 51.5, 0.5)
        log = card / "GPSData000001.txt"
        lines = ["$V02"]
        for second in seconds:
            utc = dt.datetime(2026, 11, 19, 4, 30, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=second)
            lon = 0.5 + second * 10 / (111320 * 0.62)
            lines.append(f"{int(utc.timestamp())},A,{lat},{lon},0,1000,0,0,0,{clip.name}")
        log.write_text("\n".join(lines))
        self.mem = self.folder / "logged-memory"
        return card, log

    def test_wrapped_recovers_missing_footage_and_keeps_log_offline(self):
        card, log = self.logged_card()
        self.data("index", card / "Normal" / "Front", "--lite")
        log.rename(card / "removed.txt")
        result = self.data("wrapped", "--share", "--out", self.out)["result"]
        self.assertEqual(result["distance_source"], "card log")
        self.assertEqual(result["km"], result["card_log_km"])
        self.assertAlmostEqual(result["km"], 0.39, delta=0.005)
        self.assertAlmostEqual(result["clip_km"], 0.14, delta=0.005)
        self.assertAlmostEqual(result["seconds"], 15, delta=0.1)
        self.assertEqual(result["routes"], [])
        self.assertNotIn("51.5", (self.out / "index.html").read_text())
        bounded = self.data("wrapped", "--drive", "1")["result"]
        self.assertAlmostEqual(bounded["km"], 0.14, delta=0.005)
        self.assertTrue(bounded["routes"])
        bounded = self.data("wrapped", "--from", "2026-11-19 09:59:55", "--to", "2026-11-19 10:00:05")[
            "result"
        ]
        self.assertAlmostEqual(bounded["km"], 0.09, delta=0.005)

    def test_card_gap_falls_back_to_clips_in_both_exports(self):
        card, log = self.logged_card(duration=90, seconds=[*range(15), *range(75, 90)])
        self.data("index", card)
        log.rename(self.folder / "removed.txt")
        stats = self.data("wrapped")["result"]
        self.assertAlmostEqual(stats["card_log_km"], 0.28, delta=0.005)
        self.assertAlmostEqual(stats["km"], stats["clip_km"], delta=0.001)
        self.assertAlmostEqual(stats["km"], 0.89, delta=0.005)
        self.assertEqual(stats["distance_source"], "card log + clips")
        trip = self.data("trip-memory", "--album-only")["result"]
        self.assertEqual(trip["route_source"], stats["distance_source"])
        self.assertEqual(trip["recorded_km"], stats["km"])
        self.assertTrue(stats["routes"])
        self.assertEqual(self.data("wrapped", "--share")["result"]["routes"], [])

    def test_trip_uses_verified_cache_and_honours_bounds(self):
        card, log = self.logged_card()
        first = self.data("trip-memory", card, "--album-only")["result"]
        self.assertEqual(first["route_source"], "card log")
        self.assertAlmostEqual(first["recorded_km"], 0.39, delta=0.005)
        log.rename(self.folder / "removed.txt")
        for bounds in [
            (),
            ("--drive", "1"),
            ("--from", "2026-11-19 09:59:55", "--to", "2026-11-19 10:00:05"),
        ]:
            trip = self.data("trip-memory", "--album-only", *bounds)["result"]
            stats = self.data("wrapped", *bounds)["result"]
            self.assertEqual(trip["recorded_km"], stats["km"])
            self.assertEqual(trip["route_source"], "card log")

    def test_wrapped_rejects_wrong_card_then_discovers_new_log(self):
        card, log = self.logged_card(lat=52)
        self.data("index", card, "--lite")
        wrong = self.data("wrapped")["result"]
        self.assertEqual(wrong["distance_source"], "clips")
        self.assertEqual(wrong["km"], wrong["clip_km"])
        log.write_text(log.read_text().replace(",A,52,", ",A,51.5,"))
        duplicate = self.folder / "backup.txt"
        shutil.copyfile(log, duplicate)
        result = self.data("wrapped", "--gps-log", duplicate)["result"]
        self.assertEqual(result["distance_source"], "card log")
        self.assertAlmostEqual(result["km"], 0.39, delta=0.005)
        self.assertEqual(self.data("index", "--status")["card_gps"], 40)

    def test_remember_import_includes_card_log_and_mixed_dates(self):
        card, log = self.logged_card()
        self.cli("import", card, self.folder / "library", "--remember")
        log.rename(card / "removed.txt")
        self.data("index", self.card / "Events", "--lite")
        mixed = self.data("wrapped")["result"]
        self.assertEqual(mixed["distance_source"], "card log + clips")
        self.assertGreater(mixed["km"], mixed["card_log_km"])
        earlier = self.data("wrapped", "--to", "2026-11-10")["result"]
        self.assertEqual(earlier["distance_source"], "clips")
        self.assertAlmostEqual(mixed["km"], mixed["card_log_km"] + earlier["km"], delta=0.001)

    def test_lite_no_gps_and_midnight(self):
        src = self.folder / "NO20261118-235958-000110F.MP4"
        make_clip(src)
        self.mem = self.folder / "fresh"
        self.assertEqual(self.data("index", src, "--lite")["frames"], 0)
        stats = self.data("wrapped", "--out", self.out)["result"]
        self.assertIsNone(stats["km"])
        self.assertIsNone(stats["stopped_seconds"])
        self.assertEqual(stats["calendar"], {"2026-11-18": 2, "2026-11-19": 2})
        self.assertEqual(self.data("index", src, "--deep")["frames"], 1)
        self.assertEqual(self.data("index", "--cache-mb", 0)["preview_bytes"], 0)

    def test_postcards_and_originals(self):
        f = self.data("ask", "--camera", "front")[0]
        src = Path(f["path"])
        before = hashlib.sha256(src.read_bytes()).hexdigest()
        self.cli(
            "postcard",
            "--at",
            "2026-11-19 16:54:03",
            "--title",
            "In motion",
            "--original",
            "--living",
            "--style",
            "palette",
            "--out",
            self.out,
        )
        self.assertEqual(stream_types(self.out / "postcard-01.mp4"), ["video"])
        self.assertTrue((self.out / "original-01.jpg").exists())
        self.assertEqual(hashlib.sha256(src.read_bytes()).hexdigest(), before)
        self.assertTrue(self.data("ask", "--like", self.out / "postcard-01.jpg")[0]["similarity"] > 0)
        self.assertNotEqual(
            self.cli(
                "postcard", "--share", "--original", "--out", self.folder / "bad", check=False
            ).returncode,
            0,
        )
        self.cli("postcard", "--one-per-drive", "--style", "diptych", "--out", self.folder / "pairs")
        self.assertEqual(len(list((self.folder / "pairs").glob("*.jpg"))), 3)

    def test_sunset_with_correct_camera_zone(self):
        result = self.data("sunset", "--tz", "+01:00", "--best", 2, "--atlas", "--out", self.out)
        self.assertIn("sunset", result["result"][0]["phases"])
        self.assertEqual(len(list(self.out.glob("*.jpg"))), 2)
        self.assertEqual(
            self.cli(
                "sunset", "--tz", "+01:00", "--sunrise", "--out", self.folder / "none", check=False
            ).returncode,
            1,
        )

    def test_import_index_only_after_copy(self):
        src = self.folder / "NO20261201-100000-000111F.MP4"
        make_clip(src)
        self.mem = self.folder / "imported"
        library = self.folder / "library"
        self.cli("import", src, library, "--remember", "--dry-run")
        self.assertFalse(self.mem.exists())
        self.cli("import", src, library, "--remember")
        hit = self.data("ask")[0]
        self.assertEqual(Path(hit["path"]), library.resolve() / "2026-12-01" / src.name)
        self.assertEqual(self.data("index", "--resume")["reused"], 1)

    def test_capsule_survives_eviction_and_offline_export(self):
        self.mem = self.folder / "new"
        src = self.folder / "NO20261201-140000-000112F.MP4"
        make_clip(src)
        self.cli("index", src)
        fid = self.data("ask")[0]["id"]
        self.cli("ask", "--id", fid, "--capsule", "--note", "tunnel")
        self.assertEqual(self.data("index", "--cache-mb", 0)["evicted"], 1)
        src.rename(self.folder / "disconnected")
        self.assertEqual(self.data("ask", "tunnel")[0]["availability"], "capsule")
        self.cli("postcard", "--id", fid, "--out", self.out)
        self.assertTrue((self.out / "postcard-01.jpg").is_file())
        self.assertNotIn("file://", (self.out / "index.html").read_text())

    def test_calendar_and_pinned_pair(self):
        self.cli("sunset", "--calendar", "--tz", "+01:00", "--out", self.out)
        self.assertGreater(len((self.out / "calendar.csv").read_text().splitlines()), 1)
        fid = self.data("ask", "--camera", "front")[0]["id"]
        self.cli("postcard", "--style", "diptych", "--id", fid, "--out", self.folder / "both")
        self.assertTrue((self.folder / "both" / "postcard-01.jpg").is_file())
        result = self.cli("sunset", "--share", "--hide-zone", "51.5,-0.1,20", "--film", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("stills only", result.stderr)

    def test_recognition_survives_standard_rebuild(self):
        # Exercise storage, ranking and mode changes without downloading external weights.
        src = self.folder / "NO20261201-110000-000120F.MP4"
        make_clip(src)
        db = archive.open_db(self.folder / "recognition")
        deep = SimpleNamespace(
            key="deep+ocr+mock",
            ocr=True,
            model_id="mock",
            model=True,
            batch_size=16,
            frames=lambda images: [("TOLL", struct.pack("<2f", 0.6, 0.8)) for _ in images],
            vector=lambda text: [1.0, 0.0],
        )
        try:
            archive.update(db, [src], 30, deep)
            archive.update(db, [src], 30, rebuild=True)
            frames = archive.load(db)[0]["frames"]
            self.assertEqual(frames[0]["ocr"], "TOLL")
            options = SimpleNamespace(
                words=["sign"],
                like=None,
                saved=None,
                save=None,
                note=None,
                add_to=None,
                remove_from=None,
                capsule=False,
                limit=1,
            )
            result = memory.search(db, frames, options, deep)
            self.assertEqual(result[0]["similarity"], 0.6)
        finally:
            db.close()

    def test_then_now_across_neighbouring_cells(self):
        frame = {"camera": "front", "time": dt.datetime(2026, 12, 1), "lat": 19.0109, "lon": 72.8109}
        near = dict(frame, time=dt.datetime(2026, 12, 2), lat=19.0111, lon=72.8111)
        far = dict(frame, time=dt.datetime(2026, 12, 3), lat=20)
        other = studio.photo_pairs([frame, near, far], "then-now")
        self.assertEqual(other(frame), near)
        self.assertIsNone(other(far))

    def test_odd_sized_phone_panels(self):
        for style in ("cinematic", "retro", "monochrome", "triptych"):
            with self.subTest(style=style):
                target = self.folder / style
                self.cli("postcard", "--style", style, "--format", "phone", "--out", target)
                photo = ffprobe_json(target / "postcard-01.jpg")["streams"][0]
                self.assertEqual((photo["width"], photo["height"]), (1080, 1920))


class TestTripSelection(unittest.TestCase):
    def test_chapter_must_be_text(self):
        with tempfile.TemporaryDirectory() as folder:
            picks = Path(folder) / "picks.json"
            picks.write_text('[{"id":"a","chapter":3}]')
            with self.assertRaisesRegex(ValueError, "chapter"):
                trip_memory.reviewed([{"id": "a"}], picks)

    def test_no_stopped_or_repeated_frames(self):
        def scene(t, speed, value):
            return {
                "id": str(t),
                "time": dt.datetime(2026, 1, 1) + dt.timedelta(seconds=t),
                "drive": 1,
                "score": 60,
                "tags": [],
                "collections": [],
                "speed_kmh": speed,
                "camera": "front",
                "visual": [value] * 36,
            }

        frames = [scene(0, 0, 200), scene(60, 45, 90), scene(120, 42, 91), scene(190, 50, 150)]
        self.assertEqual(trip_memory.scenic(frames, 24), [frames[1], frames[3]])

    def test_card_log_checked_against_clip_gps(self):
        base = dt.datetime(2026, 1, 1, 10)
        pts = [
            gps.GpsPoint(base + dt.timedelta(seconds=i), 18, 73 + i * 0.0001, 40, 90, 0) for i in range(15)
        ]
        bad = pts.copy()
        bad[4] = gps.GpsPoint(pts[4].time, 18, 0, 0, 90, 0)
        self.assertEqual(trip_route.usable(bad), pts[:4] + pts[5:])
        track = motion.Track(pts, base)
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "gps.txt"

            def write(lat):
                lines = ["$V02"]
                for q in pts:
                    epoch = int(q.time.replace(tzinfo=dt.timezone.utc).timestamp()) - 19800
                    lines.append(f"{epoch},A,{lat},{q.lon},0,1100,0,0,0,NO20260101-100000-000123F.MP4")
                log.write_text("\n".join(lines))

            write(18)
            end = base + dt.timedelta(seconds=12)
            route = trip_route.card_log(log, base, end, track)
            self.assertEqual(len(route.p), 12)
            self.assertAlmostEqual(route.km[-1], track.km[11])
            write(19)
            with self.assertRaises(ValueError):
                trip_route.card_log(log, base, end, track)


class TestCameraSelection(unittest.TestCase):
    def test_mixed_highlights_prioritise_front_even_when_rear_scores_higher(self):
        def shots(cam, score):
            return [
                {
                    "camera": cam,
                    "drive": i,
                    "time": dt.datetime(2026, 1, 1),
                    "visual": [i * 200],
                    "score": score,
                    "solar_score": score,
                    "collections": [],
                }
                for i in range(15)
            ]

        front, rear = shots("front", 20), shots("rear", 90)
        for n, limit in [(1, 0), (3, 0), (4, 1), (6, 1), (8, 2), (12, 2)]:
            for key in ("score", "solar_score"):
                selected = vision.diverse(rear + front, n, key)
                self.assertEqual(len(selected), n)
                self.assertEqual(selected[0]["camera"], "front")
                self.assertEqual(selected[-1]["camera"], "front")
                self.assertEqual(sum(x["camera"] == "rear" for x in selected), limit)
        self.assertEqual(len(vision.diverse(rear, 8)), 8)
        self.assertEqual(vision.diverse(front[:1] + rear, 12), front[:1])
        self.assertEqual(vision.front_per_drive(rear + front), front)
        self.assertEqual(vision.front_per_drive(rear), rear)
