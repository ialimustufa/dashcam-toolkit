"""
End-to-end tests for scripts/dashcam.py.

They build small fake dashcam SD cards with ffmpeg (70mai-style names, front and rear cameras,
emergency clips and a fake 70mai GPS track), run the real commands on them and check the results.
No real footage is needed.

    python3 -m unittest discover -s tests -v
"""
import csv
import datetime as dt
import hashlib
import importlib.util
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "dashcam.py"

spec = importlib.util.spec_from_file_location("dashcam", SCRIPT)
dashcam = importlib.util.module_from_spec(spec)
sys.modules["dashcam"] = dashcam      # dataclasses need the module registered
spec.loader.exec_module(dashcam)

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FPS = 10
CLIP_SECONDS = 4


def run(*args, check=True):
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise AssertionError(f"dashcam {' '.join(map(str, args))} failed ({r.returncode}):\n{r.stdout}\n{r.stderr}")
    return r


def ffprobe_json(path):
    import json
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def stream_types(path):
    return [s["codec_type"] for s in ffprobe_json(path)["streams"]]


def duration(path):
    return float(ffprobe_json(path)["format"]["duration"])


def video_packet_hashes(*paths):
    out = []
    for p in paths:
        r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(p), "-map", "0:v", "-c", "copy",
                            "-f", "framemd5", "-"], capture_output=True, text=True, check=True)
        out += [line.rsplit(",", 1)[-1].strip() for line in r.stdout.splitlines() if line and not line.startswith("#")]
    return out


def make_clip(path, seconds=CLIP_SECONDS, size="320x240", audio=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    args = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "lavfi",
            "-i", f"testsrc=size={size}:rate={FPS}:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=16000:duration={seconds}"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-g", str(FPS), "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-shortest"]
    subprocess.run(args + [str(path)], check=True)


def nmea(deg):
    d = int(deg)
    return int(round((d * 100 + (deg - d) * 60) * 1e5))


def add_fake_70mai_gps(path, start_lat, start_lon, speed_kmh=36, heading=90):
    """Insert a 70mai-style GPS track: one 'freeGPS' block per frame (changing once per second),
    stored in a 'free' box before moov and indexed by a 'gps ' box inside moov."""
    data = bytearray(path.read_bytes())
    pos = 0
    moov = None
    while pos + 8 <= len(data):
        size, typ = struct.unpack(">I4s", data[pos:pos + 8])
        if typ == b"moov":
            moov = pos
            break
        pos += size
    assert moov is not None and moov + struct.unpack(">I", data[moov:moov + 4])[0] == len(data), "moov must be last"
    frames = int(round(duration(path) * FPS))
    block_size = 0x40
    blocks = bytearray()
    metres_per_s = speed_kmh / 3.6
    for i in range(frames):
        sec = i // FPS
        lon = start_lon + (metres_per_s * sec) / (111320 * 0.94)   # heading east
        b = bytearray(block_size)
        struct.pack_into(">I", b, 0, block_size)
        b[4:12] = b"freeGPS "
        b[0x1e:0x1f] = b"A"
        struct.pack_into("<ii", b, 0x1f, nmea(start_lat), nmea(lon))
        struct.pack_into("<iii", b, 0x27, heading, speed_kmh, 12)
        blocks += b
    free_box = struct.pack(">I4s", 8 + len(blocks), b"free") + blocks
    first_block = moov + 8
    gps_body = struct.pack(">II", 0x0101, 0) + b"".join(
        struct.pack(">II", first_block + i * block_size, block_size) for i in range(frames))
    gps_box = struct.pack(">I4s", 8 + len(gps_body), b"gps ") + gps_body
    moov_box = bytearray(data[moov:]) + gps_box
    struct.pack_into(">I", moov_box, 0, len(moov_box))
    path.write_bytes(bytes(data[:moov]) + free_box + bytes(moov_box))


def make_card(root, with_gps=True):
    """A fake 70mai card: drive 1 = 3 clips per camera (16:54:01, :05, :09), drive 2 = 1 clip at 17:30:00,
    plus one emergency clip per camera at 2026-11-10 10:13:49."""
    starts = [dt.datetime(2026, 11, 19, 16, 54, 1) + dt.timedelta(seconds=CLIP_SECONDS * k) for k in range(3)]
    starts.append(dt.datetime(2026, 11, 19, 17, 30, 0))
    for k, t in enumerate(starts):
        for cam, folder in (("F", "Front"), ("B", "Back")):
            p = root / "Normal" / folder / f"NO{t:%Y%m%d-%H%M%S}-{825 + k:06d}{cam}.MP4"
            make_clip(p)
            if with_gps and cam == "F":
                add_fake_70mai_gps(p, 51.5007 + k * 0.001, -0.1246 + k * 0.001)
    for cam, folder in (("F", "Front"), ("B", "Back")):
        p = root / "Events" / folder / f"EV20261110-101349-000278{cam}.MP4"
        make_clip(p, seconds=6)
        if with_gps and cam == "F":
            add_fake_70mai_gps(p, 48.8584, 2.2945, speed_kmh=30)
    return root


class TestParsing(unittest.TestCase):
    def parse(self, rel):
        p = Path("/card") / rel
        return dashcam.parse_clip(p, Path("/card"))

    def test_70mai(self):
        c = self.parse("Normal/Front/NO20261119-165401-000825F.MP4")
        self.assertEqual((c.profile, c.kind, c.camera), ("70mai", "normal", "front"))
        self.assertEqual(c.name_time, dt.datetime(2026, 11, 19, 16, 54, 1))
        c = self.parse("Events/Back/EV20261110-101349-000278B.MP4")
        self.assertEqual((c.kind, c.camera), ("event", "rear"))

    def test_unknown_70mai_prefix_is_not_normal(self):
        self.assertEqual(self.parse("XX20261119-165401-000825F.MP4").kind, "other")

    def test_other_brands(self):
        c = self.parse("Record/20261119_165401_EF.mp4")
        self.assertEqual((c.profile, c.kind, c.camera), ("blackvue", "event", "front"))
        c = self.parse("Movie/2026_1119_165401_0001R.MP4")
        self.assertEqual((c.profile, c.camera, c.name_time.hour), ("viofo", "rear", 16))
        c = self.parse("261119_165401_001_FH.MP4")
        self.assertEqual((c.profile, c.camera, c.name_time.year), ("nextbase", "front", 2026))

    def test_generic_name_and_folders(self):
        c = self.parse("Protected/Rear/VID_2026-11-19_16-54-01.mp4")
        self.assertEqual((c.profile, c.kind, c.camera), ("generic", "event", "rear"))
        self.assertEqual(c.name_time, dt.datetime(2026, 11, 19, 16, 54, 1))

    def test_nmea_conversion(self):
        self.assertAlmostEqual(dashcam._nmea_to_deg(513004200), 51.5007, places=5)
        self.assertAlmostEqual(dashcam._nmea_to_deg(-747600), -0.1246, places=5)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg not installed")
class TestCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="dashcam-test-"))
        cls.card = make_card(cls.tmp / "card")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def out(self, name):
        p = self.tmp / "out" / name
        shutil.rmtree(p, ignore_errors=True)
        return p

    def test_gps_decoder(self):
        clips, _ = dashcam.scan([self.card / "Normal" / "Front"], quiet=True)
        pts = dashcam.read_gps(clips[0])
        self.assertEqual(len(pts), CLIP_SECONDS)
        self.assertAlmostEqual(pts[0].lat, 51.5007, places=4)
        self.assertAlmostEqual(pts[0].lon, -0.1246, places=4)
        self.assertEqual((pts[0].speed_kmh, pts[0].heading, pts[0].alt_m), (36, 90, 12))
        self.assertEqual(pts[1].time - pts[0].time, dt.timedelta(seconds=1))
        rear, _ = dashcam.scan([self.card / "Normal" / "Back"], quiet=True)
        self.assertIsNone(dashcam.read_gps(rear[0]))

    def test_scan(self):
        r = run("scan", self.card)
        self.assertIn("Found 10 clips", r.stdout)
        self.assertIn("Drives (2", r.stdout)
        self.assertIn("GPS data:   yes, front camera", r.stdout)

    def test_trips_join_is_lossless(self):
        out = self.out("trips")
        r = run("trips", self.card, "--out", out)
        self.assertIn("2 drive(s)", r.stdout)
        front = out / "2026-11-19_16-54_to_16-54_front.mp4"
        self.assertTrue(front.exists(), r.stdout)
        originals = sorted((self.card / "Normal" / "Front").glob("NO20261119-1654*F.MP4"))
        self.assertEqual(video_packet_hashes(front), video_packet_hashes(*originals))
        self.assertAlmostEqual(duration(front), 3 * CLIP_SECONDS, delta=0.5)
        self.assertIn("audio", stream_types(front))
        gpx = (out / "2026-11-19_16-54_to_16-54.gpx").read_text()
        self.assertEqual(gpx.count("<trkpt"), 3 * CLIP_SECONDS)
        again = run("trips", self.card, "--out", out)
        self.assertIn("skip", again.stdout)

    def test_trips_mute(self):
        out = self.out("trips-mute")
        run("trips", self.card, "--out", out, "--mute", "--camera", "rear")
        files = list(out.glob("*.mp4"))
        self.assertEqual(len(files), 2)
        for f in files:
            self.assertEqual(stream_types(f), ["video"])

    def test_moment_across_clips(self):
        out = self.out("moments")
        r = run("moment", self.card, "--at", "2026-11-19 16:54:06", "--before", "3", "--after", "3", "--out", out)
        f = out / "2026-11-19_16-54-06_front.mp4"
        self.assertTrue(f.exists(), r.stdout)
        self.assertAlmostEqual(duration(f), 6, delta=1.5)
        self.assertTrue((out / "2026-11-19_16-54-06_front.jpg").exists())
        self.assertIn("km/h", r.stdout)
        self.assertTrue((out / "2026-11-19_16-54-06_rear.mp4").exists())

    def test_moment_needs_date_when_ambiguous(self):
        r = run("moment", self.card, "--at", "16:54", "--out", self.out("m2"), check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("has no date", r.stderr)

    def test_events_collect(self):
        out = self.out("events")
        r = run("events", self.card, "--collect", "--out", out)
        self.assertIn("1 emergency clip", r.stdout)
        folder = out / "2026-11-10_10-13-49"
        self.assertEqual(len(list(folder.glob("*.MP4"))), 2)
        self.assert_checksums(folder)

    def test_pack(self):
        out = self.out("incidents")
        r = run("pack", self.card, "--at", "2026-11-10 10:13:47", "--before", "2", "--after", "2",
                "--note", "test incident", "--zip", "--out", out)
        folder = out / "incident_2026-11-10_10-13-47"
        for name in ("clip_front.mp4", "clip_rear.mp4", "snapshot.jpg", "report.md", "route.gpx", "SHA256SUMS"):
            self.assertTrue((folder / name).exists(), f"{name} missing\n{r.stdout}")
        self.assertEqual(len(list((folder / "originals").iterdir())), 2)
        report = (folder / "report.md").read_text()
        self.assertIn("test incident", report)
        self.assertIn("30 km/h", report)
        self.assertIn("maps.google.com", report)
        self.assert_checksums(folder)
        self.assertTrue((out / "incident_2026-11-10_10-13-47.zip").exists())

    def test_privacy_lossless_and_replace(self):
        out = self.out("private")
        run("privacy", self.card / "Events", "--out", out)
        f = out / "Front" / "EV20261110-101349-000278F.MP4"
        src = self.card / "Events" / "Front" / f.name
        self.assertEqual(stream_types(f), ["video"])
        self.assertEqual(video_packet_hashes(f), video_packet_hashes(src))
        clip = dashcam.parse_clip(f, out)
        self.assertIsNone(dashcam.read_gps(clip))
        # --replace on a throwaway copy
        work = self.tmp / "replace"
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(self.card / "Events", work)
        run("privacy", work, "--replace")
        self.assertEqual(stream_types(work / "Front" / f.name), ["video"])
        self.assertEqual(sorted(p.name for p in (work / "Front").iterdir()), [f.name])

    def test_privacy_blur(self):
        out = self.out("blur")
        run("privacy", self.card / "Events" / "Front" / "EV20261110-101349-000278F.MP4", "--blur-stamp",
            "--keep-audio", "--out", out)
        f = out / "EV20261110-101349-000278F.MP4"
        self.assertEqual(sorted(stream_types(f)), ["audio", "video"])
        self.assertAlmostEqual(duration(f), 6, delta=0.5)

    def test_import(self):
        lib = self.out("library")
        r = run("import", self.card, lib)
        self.assertIn("10 copied", r.stdout)
        self.assertTrue((lib / "2026-11-10" / "events" / "EV20261110-101349-000278F.MP4").exists())
        self.assertTrue((lib / "2026-11-19" / "NO20261119-165401-000825F.MP4").exists())
        for day in ("2026-11-10", "2026-11-19"):
            self.assert_checksums(lib / day)
        r = run("import", self.card, lib)
        self.assertIn("0 copied, 10 already there", r.stdout)
        # --move from a throwaway card
        card2 = self.tmp / "card2"
        shutil.rmtree(card2, ignore_errors=True)
        shutil.copytree(self.card / "Events", card2 / "Events")
        run("import", card2, self.out("library2"), "--move")
        self.assertEqual(list(card2.rglob("*.MP4")), [])

    def test_log(self):
        csv_path = self.out("log") / "log.csv"
        r = run("log", self.card, "--csv", csv_path)
        self.assertIn("Total: 2 drive(s)", r.stdout)
        rows = list(csv.DictReader(open(csv_path)))
        self.assertEqual(len(rows), 2)
        self.assertGreater(float(rows[0]["distance_km"]), 0)
        self.assertEqual(rows[0]["max_speed_kmh"], "36")

    def test_outputs_are_not_rescanned(self):
        work = self.tmp / "rescan"
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(self.card / "Normal", work / "Normal")
        run("trips", work)
        run("moment", work, "--at", "2026-11-19 16:54:03", "--before", "1", "--after", "1")
        self.assertTrue((work / "dashcam-output" / "trips").exists())
        self.assertIn("Found 8 clips", run("scan", work).stdout)

    def assert_checksums(self, folder):
        lines = (folder / "SHA256SUMS").read_text().splitlines()
        self.assertTrue(lines)
        for line in lines:
            digest, rel = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((folder / rel).read_bytes()).hexdigest(), digest, rel)


if __name__ == "__main__":
    unittest.main()
