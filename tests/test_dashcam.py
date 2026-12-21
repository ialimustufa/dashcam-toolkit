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
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "dashcam.py"

sys.path.insert(0, str(SCRIPT.parent))
from dashcam_core import (
    app,
    cameras,
    common,
    copying,
    drawing,
    ffmpeg,
    film,
    gps,
    health,
    importer,
    joining,
    motion,
    privacy,
    telemetry,
    trails,
)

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


def subtitles(path):
    r = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(path), "-map", "0:s:0", "-f", "srt", "-"],
                       capture_output=True, text=True, check=True)
    return r.stdout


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


def add_fake_70mai_gps(path, start_lat, start_lon, speed_kmh=36, heading=90, speeds=None):
    """Insert a 70mai-style GPS track: one 'freeGPS' block per frame (changing once per second),
    stored in a 'free' box before moov and indexed by a 'gps ' box inside moov.
    `speeds`: optional speed for each second (otherwise speed_kmh throughout)."""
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
    per_sec = list(speeds) if speeds else [speed_kmh] * (frames // FPS + 1)
    per_sec += [per_sec[-1]] * (frames // FPS + 1 - len(per_sec))
    for i in range(frames):
        sec = i // FPS
        speed_kmh = per_sec[sec]
        lon = start_lon + sum(per_sec[:sec]) / 3.6 / (111320 * 0.62)   # heading east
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


# Drive 1 brakes hard in its second clip (36 to 4 km/h in 2 s, about 0.45 g) and stops in the third.
DRIVE1_SPEEDS = [[36, 36, 36, 36], [36, 36, 20, 4], [0, 0, 0, 0]]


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
                add_fake_70mai_gps(p, 51.5007 + k * 0.001, -0.1246 + k * 0.001,
                                   speeds=DRIVE1_SPEEDS[k] if k < 3 else None)
    for cam, folder in (("F", "Front"), ("B", "Back")):
        p = root / "Events" / folder / f"EV20261110-101349-000278{cam}.MP4"
        make_clip(p, seconds=6)
        if with_gps and cam == "F":
            add_fake_70mai_gps(p, 48.8584, 2.2945, speed_kmh=30)
    return root


class TestParsing(unittest.TestCase):
    def parse(self, rel):
        p = Path("/card") / rel
        return cameras.parse_clip(p)

    def test_cut_short_mp4_has_no_gps(self):
        tmp = Path(tempfile.mkdtemp(prefix="dashcam-damaged-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        f = tmp / "NO20261119-165401-000825F.MP4"
        f.write_bytes(b"\0\0\0\x01moov\0\0\0")       # size 1 = a 64-bit size follows, but only 3 bytes do
        self.assertIsNone(gps.read_gps(cameras.parse_clip(f)))

    def test_same_names_are_kept_apart(self):
        from types import SimpleNamespace
        group = [SimpleNamespace(path=Path(f"/card/{folder}/{name}"), camera=cam)
                 for folder, name, cam in (("Front", "0001.MP4", "front"), ("Rear", "0001.MP4", "rear"),
                                           ("Rear", "0002.MP4", "rear"), ("CH1", "0003.MP4", "unknown"),
                                           ("CH2", "0003.MP4", "unknown"))]
        self.assertEqual([copying.copy_name(c, group) for c in group],
                         ["front_0001.MP4", "rear_0001.MP4", "0002.MP4", "unknown_0003.MP4", "unknown_0003-2.MP4"])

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
        self.assertAlmostEqual(gps._nmea_to_deg(513004200), 51.5007, places=5)
        self.assertAlmostEqual(gps._nmea_to_deg(-747600), -0.1246, places=5)


def track(speeds, headings=None, start=dt.datetime(2026, 11, 19, 16, 0, 0), gap_after=None):
    """GPS points once a second (London), for testing the near-miss finder without video."""
    pts, t = [], start
    headings = headings or [90] * len(speeds)
    for k, (v, h) in enumerate(zip(speeds, headings)):
        pts.append(gps.GpsPoint(t, 51.5007, -0.1246 + k * 0.0001, float(v), float(h), 10.0))
        t += dt.timedelta(seconds=11 if gap_after == k else 1)
    return pts


class TestDrawing(unittest.TestCase):
    def test_text_and_shapes(self):
        cv = drawing.Canvas(200, 60, (0, 0, 0, 0))
        self.assertGreater(drawing.draw_text(cv, 10, 45, "Drive 42", 36, (255, 255, 255, 255), bold=True), 60)
        alphas = cv.px[3::4]
        self.assertGreater(sum(1 for a in alphas if a == 255), 150)
        if drawing.get_font(True):                  # a TrueType font gives smooth edges
            self.assertTrue(any(0 < a < 255 for a in alphas))
        cv = drawing.Canvas(40, 40, (0, 0, 0))
        drawing.fill_path(cv, drawing.ring(20, 20, 12, 4), (255, 255, 255))
        self.assertEqual(cv.px[(20 * 40 + 20) * 3], 0)          # the hole in the middle
        self.assertEqual(cv.px[(20 * 40 + 32) * 3], 255)        # on the ring

    def test_track_with_a_gap(self):
        pts = track([50] * 6, gap_after=2)                       # 3 points, 11 s without GPS, 3 more
        tr = motion.Track(pts, pts[0].time)
        self.assertTrue(tr.at(1.5)[6])
        self.assertAlmostEqual(tr.at(1.5)[2], 50)
        self.assertFalse(tr.at(7)[6])                            # in the gap: a position, but no GPS
        self.assertFalse(tr.at(-5)[6])
        self.assertGreater(tr.at(20)[5], tr.at(1)[5])           # distance so far


class TestNearMiss(unittest.TestCase):
    def find(self, *args, **kw):
        return motion.find_manoeuvres(track(*args, **kw))[0]

    def test_hard_braking(self):
        found = self.find([50] * 5 + [50, 35, 20, 5, 0] + [0] * 3)
        self.assertEqual([m.kind for m in found], ["hard braking"])
        m = found[0]
        self.assertAlmostEqual(m.g, 15 / 3.6 / 9.81, places=2)
        self.assertEqual((m.speed_from, m.speed_to), (50, 0))
        self.assertIn("50 to 0 km/h", m.label)

    def test_sharp_acceleration(self):
        found = self.find([0] * 4 + [0, 12, 24, 36] + [36] * 3)
        self.assertEqual([m.kind for m in found], ["sharp acceleration"])

    def test_gentle_driving_finds_nothing(self):
        self.assertEqual(self.find([30, 32, 35, 37, 36, 33, 30, 27, 25, 25]), [])

    def test_one_point_glitch_is_ignored(self):
        self.assertEqual(self.find([40] * 5 + [5] + [40] * 5), [])

    def test_gap_in_gps_is_not_braking(self):
        self.assertEqual(self.find([40, 40, 40, 0, 0, 0], gap_after=2), [])

    def test_sharp_turn(self):
        found = self.find([30] * 8, [0, 0, 0, 30, 60, 90, 90, 90])
        self.assertEqual([(m.kind, m.direction) for m in found], [("sharp turn", "right")])

    def test_swerve(self):
        found = self.find([60] * 8, [0, 0, 0, 15, 30, 15, 0, 0])
        self.assertEqual([(m.kind, m.direction) for m in found], [("swerve", "right")])

    def test_slow_turns_are_ignored(self):
        self.assertEqual(self.find([10] * 8, [0, 0, 0, 30, 60, 90, 90, 90]), [])

    def test_turn_across_north(self):
        found = self.find([30] * 8, [300, 300, 300, 330, 0, 30, 30, 30])
        self.assertEqual([(m.kind, m.direction) for m in found], [("sharp turn", "right")])


class TestTelemetry(unittest.TestCase):
    def test_srt_follows_the_timeline(self):
        t0 = dt.datetime(2026, 11, 19, 16, 0, 0)
        pts = track([10, 20, 30, 40, 50, 60], start=t0)
        # 2 s from 16:00:00, then 2 s from 16:00:03 (a later clip joined straight after it)
        timeline = [(0.0, t0, 2.0), (2.0, t0 + dt.timedelta(seconds=3), 2.0)]
        note = [(t0 + dt.timedelta(seconds=3), t0 + dt.timedelta(seconds=3), "Hard braking")]
        srt = telemetry.telemetry_srt(timeline, pts, note)
        cues = srt.strip().split("\n\n")
        self.assertEqual(len(cues), 4)
        self.assertEqual(cues[0].splitlines()[1:3], ["00:00:00,000 --> 00:00:01,000", "16:00:00   10 km/h   90° E"])
        self.assertEqual(cues[2].splitlines()[1:4], ["00:00:02,000 --> 00:00:03,000", "Hard braking",
                                                    "16:00:03   40 km/h   90° E"])
        self.assertEqual(telemetry.srt_time(3725.5), "01:02:05,500")

    def test_compass_and_font(self):
        self.assertEqual([telemetry.compass(h) for h in (0, 44, 90, 200, 350)], ["N", "NE", "E", "S", "N"])
        for ch, rows in drawing.FONT_5X7.items():
            self.assertEqual(len(rows), 7, ch)
            self.assertTrue(all(0 <= r < 32 for r in rows), ch)


class TestFilmAndHealthHelpers(unittest.TestCase):
    def test_frame_crop_leaves_out_the_stamp(self):
        # 4:3 front camera into 16:9: full width, the bottom tenth (stamp) and some sky left out
        self.assertEqual(ffmpeg.frame_filter(2592, 1944, 1920, 1080, False), "crop=2592:1458:0:291,scale=1920:1080")
        # 16:9 rear camera: a slight zoom so the stamp is still left out
        self.assertEqual(ffmpeg.frame_filter(1920, 1080, 1920, 1080, False), "crop=1728:972:96:0,scale=1920:1080")
        self.assertEqual(ffmpeg.frame_filter(1920, 1080, 1920, 1080, True), "scale=1920:1080")

    def test_long_stops_are_found(self):
        pts = track([30] * 5 + [0] * 70 + [30] * 5)
        stops = film.long_stops(pts, 60)
        t0 = pts[0].time
        self.assertEqual(stops, [(t0 + dt.timedelta(seconds=8), t0 + dt.timedelta(seconds=71))])
        self.assertEqual(film.long_stops(track([30] * 5 + [0] * 30 + [30] * 5), 60), [])

    def test_subtract_and_title_text(self):
        t = dt.datetime(2026, 1, 1, 12, 0, 0)
        m = lambda s: t + dt.timedelta(seconds=s)
        self.assertEqual(common.subtract([(m(0), m(100))], (m(40), m(60))), [(m(0), m(40)), (m(60), m(100))])
        self.assertEqual(common.subtract([(m(0), m(100))], (m(-5), m(10))), [(m(10), m(100))])
        self.assertEqual(drawing.drawable("Ali's trip \u2014 Goa! \u2600"), "Ali's trip Goa!")


class TestBackupSummary(unittest.TestCase):
    today = dt.date(2026, 12, 29)

    def clip(self, day, hour, minutes, camera="front", kind="normal"):
        start = dt.datetime(2026, 12, day, hour)
        return cameras.Clip(Path("unused"), start, camera, kind, "generic", _start=start,
                            _probe={"format": {"duration": minutes * 60}})

    def test_multiple_cameras_and_calendar_days(self):
        front = self.clip(1, 8, 120)
        rear = self.clip(1, 8, 120, "rear")
        later = self.clip(3, 11, 60)
        clips = [front, rear, later, self.clip(4, 8, 120, kind="parking"),
                 self.clip(6, 10, 1, kind="event")]
        rates = health.recording_rates([(front, 24e9), (rear, 8e9), (later, 12e9)])
        self.assertEqual(rates, {"front": 12e9, "rear": 4e9})
        summary = importer.backup_summary(clips, 256e9, sum(rates.values()), self.today)
        self.assertIn("256 GB at 16.0 GB/h", summary)
        self.assertIn("15.5 hours", summary)
        self.assertIn("1 h 00 min over 3 calendar days", summary)
        self.assertIn("every 7 days or after 7 h 45 min", summary)
        self.assertIn("Next backup: 2027-01-05", summary)

    def test_busy_days_and_weekly_limit(self):
        for minutes, interval, date in [(5, "every 7 days", "2027-01-05"),
                                        (120, "every 3 days", "2027-01-01"),
                                        (240, "every day", "2026-12-30"),
                                        (540, "every 7 h 45 min", "2026-12-29")]:
            with self.subTest(minutes=minutes):
                summary = importer.backup_summary([self.clip(3, 8, minutes)], 256e9, 16e9, self.today)
                self.assertIn(interval, summary)
                self.assertIn("Next backup: " + date, summary)

    def test_clock_and_missing_inputs(self):
        unknown = importer.backup_summary([self.clip(1, 9, 30)], None, 16e9, self.today)
        self.assertIn("--card-size", unknown)
        self.assertIn("normal recordings", importer.backup_summary([], 256e9, 0, self.today))
        future = importer.backup_summary([self.clip(31, 8, 30)], 256e9, 16e9, self.today)
        self.assertIn("clock", future)
        self.assertNotIn("2027-", future)

    def test_only_detect_card_at_volume_root(self):
        root = Path.cwd().resolve()
        with patch.object(health, "card_volume", return_value=root), \
                patch.object(shutil, "disk_usage") as usage:
            usage.return_value.total = 128e9
            self.assertEqual(health.card_space(root, None, root_only=True)[1], 128e9)
            self.assertIsNone(health.card_space(root / "copy", None, root_only=True)[1])
            self.assertEqual(health.card_space(root, 256, root_only=True)[1], 256e9)
            usage.side_effect = OSError("card disconnected")
            self.assertIsNone(health.card_space(root, None, root_only=True)[1])


class TestTrailsHelpers(unittest.TestCase):
    def test_trail_candidates(self):
        pts = track([40] * 70 + [0] * 20 + [40] * 70)           # driving, a 20 s stop, driving
        t0 = pts[0].time
        clip = cameras.Clip(path=Path("NO.MP4"), name_time=t0, camera="front", kind="normal", profile="70mai",
                            _probe={"format": {"duration": "160"}, "streams": [{"codec_type": "video"}]}, _start=t0)
        shots = trails.trail_candidates(pts, [clip], None)
        # the stop (from 3 s in, 8 s long); one moving moment a minute (5 s), each with 1.5 s of footage before it
        self.assertEqual(sorted((s.t0, s.secs, s.stopped) for s in shots),
                         [(2, 5, False), (62, 5, False), (73, 8, True), (122, 5, False)])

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
        clips, _ = cameras.scan([self.card / "Normal" / "Front"], quiet=True)
        pts = gps.read_gps(clips[0])
        self.assertEqual(len(pts), CLIP_SECONDS)
        self.assertAlmostEqual(pts[0].lat, 51.5007, places=4)
        self.assertAlmostEqual(pts[0].lon, -0.1246, places=4)
        self.assertEqual((pts[0].speed_kmh, pts[0].heading, pts[0].alt_m), (36, 90, 12))
        self.assertEqual(pts[1].time - pts[0].time, dt.timedelta(seconds=1))
        rear, _ = cameras.scan([self.card / "Normal" / "Back"], quiet=True)
        self.assertIsNone(gps.read_gps(rear[0]))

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
        self.assertEqual(stream_types(front), ["video", "audio", "subtitle"])
        srt = subtitles(front)
        self.assertIn("00:00:00,000 --> 00:00:01,000\n16:54:01   36 km/h   90° E\n51.50070, -0.12460", srt)
        self.assertIn("16:54:12", srt)
        gpx = (out / "2026-11-19_16-54_to_16-54.gpx").read_text()
        self.assertEqual(gpx.count("<trkpt"), 3 * CLIP_SECONDS)
        again = run("trips", self.card, "--out", out)
        self.assertIn("skip", again.stdout)

    def test_trips_mute(self):
        out = self.out("trips-mute")
        run("trips", self.card, "--out", out, "--mute", "--camera", "rear")
        files = sorted(out.glob("*.mp4"))
        self.assertEqual(len(files), 2)
        for f in files:
            # No audio; the rear video still gets the front camera's GPS as a subtitle track.
            self.assertEqual(stream_types(f), ["video", "subtitle"])
        run("trips", self.card, "--out", self.out("trips-plain"), "--camera", "rear", "--no-telemetry")
        for f in (self.tmp / "out" / "trips-plain").glob("*.mp4"):
            self.assertEqual(stream_types(f), ["video", "audio"])

    def test_join_survives_remount_and_metadata_changes(self):
        root = self.tmp / "remounted"
        root.mkdir()
        src = root / "NO20261119-165401-000109F.MP4"
        make_clip(src)
        out = self.out("remounted")
        args = ["trips", src, "--no-gpx", "--out", out]
        run(*args)
        original, = out.glob("*.mp4")
        receipt = out / f".{original.name}.join.json"
        self.assertNotIn(str(src), receipt.read_text())
        # Recreate both directory entries with the original timestamps but fresh inodes.
        for path in [src, original]:
            replacement = root / "replacement"
            shutil.copy2(path, replacement)
            os.replace(replacement, path)
        self.assertIn("skip", run(*args).stdout)
        self.assertEqual(list(out.glob("*.mp4")), [original])
        with patch.object(joining, "sha256_file", side_effect=AssertionError("rehashing unchanged join")):
            self.assertEqual(app.main(list(map(str, args))), 0)
        # A different MP4 with the same size, mtime and stream types cannot reuse the receipt.
        def edit(path):
            stat = path.stat()
            with path.open("r+b") as file:
                file.seek(stat.st_size // 2)
                byte = file.read(1)[0]
                file.seek(-1, 1)
                file.write(bytes([byte ^ 1]))
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

        edit(original)
        altered = original.read_bytes()
        run(*args)
        self.assertEqual(original.read_bytes(), altered)
        self.assertEqual(len(list(out.glob("*.mp4"))), 2)
        edit(src)
        run(*args)
        self.assertEqual(len(list(out.glob("*.mp4"))), 3)
        self.assertIn("skip", run(*args).stdout)

    def test_legacy_join_upgrades_only_on_exact_match(self):
        src = self.tmp / "NO20261119-165401-000110F.MP4"
        make_clip(src)
        out = self.out("old-receipt")
        args = ["trips", src, "--no-gpx", "--no-telemetry", "--out", out]
        run(*args)
        video, = out.glob("*.mp4")
        receipt = out / f".{video.name}.join.json"
        clip = cameras.parse_clip(src)
        legacy = joining._recipe([(clip, 0.0, clip.duration)], False, None, False, legacy=True)
        receipt.write_text(json.dumps([legacy, joining.snapshot(video)]))
        self.assertIn("skip", run(*args).stdout)
        self.assertEqual(json.loads(receipt.read_text())["version"], 2)
        receipt.write_text(json.dumps(["unverifiable", joining.snapshot(video)]))
        run(*args)
        self.assertEqual(len(list(out.glob("*.mp4"))), 2)
        self.assertEqual(json.loads(receipt.read_text())[0], "unverifiable")

    def test_join_reuse_respects_privacy_settings_and_modified_outputs(self):
        src = sorted((self.card / "Normal" / "Front").glob("*.MP4"))[0]
        out = self.out("trips-settings")
        args = ["trips", src, "--no-gpx", "--out", out]
        run(*args)
        original = next(out.glob("*.mp4"))
        self.assertEqual(stream_types(original), ["video", "audio", "subtitle"])
        for flags, expected in [
            (["--mute"], ["video", "subtitle"]),
            (["--no-telemetry"], ["video", "audio"]),
            (["--mute", "--no-telemetry"], ["video"]),
        ]:
            existing = set(out.glob("*.mp4"))
            run(*args, *flags)
            new, = set(out.glob("*.mp4")) - existing
            self.assertEqual(stream_types(new), expected)
            self.assertIn("skip", run(*args, *flags).stdout)
        # A replaced file must never be advertised as a safe copy or overwritten.
        shutil.copyfile(original, new)
        existing = set(out.glob("*.mp4"))
        run(*args, "--mute", "--no-telemetry")
        safe, = set(out.glob("*.mp4")) - existing
        self.assertEqual(stream_types(safe), ["video"])
        self.assertEqual(stream_types(new), ["video", "audio", "subtitle"])

    def test_moment_across_clips(self):
        out = self.out("moments")
        r = run("moment", self.card, "--at", "2026-11-19 16:54:06", "--before", "3", "--after", "3", "--out", out)
        f = out / "2026-11-19_16-54-06_front.mp4"
        self.assertTrue(f.exists(), r.stdout)
        self.assertAlmostEqual(duration(f), 6, delta=1.5)
        self.assertTrue((out / "2026-11-19_16-54-06_front.jpg").exists())
        self.assertIn("km/h", r.stdout)
        self.assertTrue((out / "2026-11-19_16-54-06_rear.mp4").exists())
        self.assertIn("subtitle", stream_types(f))
        first = subtitles(f).splitlines()[2]
        self.assertRegex(first, r"^16:54:0[23]   36 km/h")    # starts at the keyframe at or before 16:54:03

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
        clip = cameras.parse_clip(f)
        self.assertIsNone(gps.read_gps(clip))
        # --replace on a throwaway copy
        work = self.tmp / "replace"
        shutil.rmtree(work, ignore_errors=True)
        shutil.copytree(self.card / "Events", work)
        run("privacy", work, "--replace")
        self.assertEqual(stream_types(work / "Front" / f.name), ["video"])
        self.assertEqual(sorted(p.name for p in (work / "Front").iterdir()), [f.name])

    def test_privacy_blur(self):
        out = self.out("blur")
        args = ("privacy", self.card / "Events" / "Front" / "EV20261110-101349-000278F.MP4", "--blur-stamp",
                "--keep-audio", "--out", out)
        r = run(*args)
        f = out / "EV20261110-101349-000278F.MP4"
        self.assertLess(r.stdout.index(f"blurring {f.name}"), r.stdout.index("DONE"))
        self.assertNotIn("blurring ", run(*args).stdout)
        self.assertEqual(sorted(stream_types(f)), ["audio", "video"])
        self.assertAlmostEqual(duration(f), 6, delta=0.5)

    def test_privacy_announces_each_blur_before_encoding(self):
        args = ["privacy", str(self.card / "Events"), "--blur-stamp", "--out", str(self.out("blur-progress"))]
        started = []

        def encode(command, *, progress_duration):
            self.assertGreater(progress_duration, 0)
            name = Path(command[-1]).name
            self.assertIn("blurring ", log.call_args.args[0])
            self.assertIn(name, log.call_args.args[0])
            started.append(name)
            return False, "encoder stopped"

        with patch.object(privacy, "info") as log, patch.object(privacy, "warn"), \
                patch.object(privacy, "has_encoder", return_value=False), \
                patch.object(privacy, "run_ffmpeg", side_effect=encode):
            self.assertEqual(app.main(args), 1)
        self.assertCountEqual(started, [p.name for p in (self.card / "Events").rglob("*.MP4")])

    def test_blur_progress_is_reported_during_encoding(self):
        def progress():
            yield "out_time_us=N/A\n"
            yield "out_time_us=1200000\n"
            log.assert_called_once_with("    12% encoded")
            yield "out_time_us=1300000\n"
            yield "out_time_us=6000000\n"
            yield "out_time_us=10000000\n"

        with patch.object(ffmpeg, "info") as log, patch.object(subprocess, "Popen") as popen:
            proc = popen.return_value.__enter__.return_value
            proc.stdout = progress()
            proc.returncode = 0
            self.assertEqual(ffmpeg.run_ffmpeg([], progress_duration=10), (True, ""))
            self.assertIn("-progress", popen.call_args.args[0])
            self.assertEqual([c.args[0].strip() for c in log.call_args_list], ["12% encoded", "60% encoded"])

    def test_privacy_rerun_checks_settings_and_output(self):
        src = self.card / "Events" / "Front" / "EV20261110-101349-000278F.MP4"
        out = self.out("privacy-rerun")
        result = out / src.name
        args = ("privacy", src, "--out", out)
        run(*args, "--keep-audio")
        self.assertIn("audio", stream_types(result))
        run(*args)
        self.assertEqual(stream_types(result), ["video"])
        self.assertIn("1 skipped", run(*args).stdout)
        run(*args, "--blur-stamp")
        self.assertNotEqual(video_packet_hashes(result), video_packet_hashes(src))
        self.assertIn("1 done", run(*args, "--blur-stamp", "--stamp-height", "0.2").stdout)
        self.assertNotEqual(run(*args, "--blur-stamp", "--stamp-height", "0", check=False).returncode, 0)
        # An externally replaced file must never be reported as safe or overwritten.
        shutil.copyfile(src, result)
        self.assertNotEqual(run(*args, check=False).returncode, 0)
        self.assertEqual(result.read_bytes(), src.read_bytes())

    def test_privacy_removes_abandoned_export(self):
        src = self.card / "Events" / "Front" / "EV20261110-101349-000278F.MP4"
        out = self.out("privacy-abandoned")
        abandoned, busy, unrelated = out / ".privacy-abcd1234", out / ".privacy-busy5678", out / ".privacy-notes"
        for d in (abandoned, busy, unrelated):
            d.mkdir(parents=True)
            (d / ".lock").touch()
        (abandoned / src.name).write_bytes(b"half an export")
        # A running export holds its lock, so another run must leave its folder alone.
        with open(busy / ".lock", "rb") as held:
            copying.lock_copy(held)
            self.assertIn("removed interrupted export", run("privacy", src, "--out", out).stdout)
        self.assertFalse(abandoned.exists())
        self.assertTrue(busy.exists())
        self.assertTrue(unrelated.exists())
        self.assertEqual(stream_types(out / src.name), ["video"])

    def test_privacy_refuses_untracked_output(self):
        src = self.card / "Events" / "Front" / "EV20261110-101349-000278F.MP4"
        out = self.out("private-existing")
        out.mkdir(parents=True)
        existing = out / src.name
        existing.write_bytes(b"unrelated")
        r = run("privacy", src, "--out", out, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(existing.read_bytes(), b"unrelated")

    def test_privacy_failed_refresh_keeps_previous_copy(self):
        src = self.card / "Events" / "Front" / "EV20261110-101349-000278F.MP4"
        out = self.out("private-failure")
        run("privacy", src, "--keep-audio", "--out", out)
        previous = (out / src.name).read_bytes()
        with patch.object(privacy, "run_ffmpeg", return_value=(False, "encoder stopped")):
            with self.assertRaisesRegex(ValueError, "encoder stopped"):
                privacy.make_private(cameras.parse_clip(src), out / src.name, out, False, None)
        self.assertEqual((out / src.name).read_bytes(), previous)
        self.assertIn("1 skipped", run("privacy", src, "--keep-audio", "--out", out).stdout)

    def test_bad_numbers_are_refused(self):
        for args in (("sheet", "--every", "-1"), ("sheet", "--cols", "0"), ("index", "--every", "0"),
                     ("film", "--length", "0"), ("trails", "--count", "2.5")):
            r = run(args[0], self.card, *args[1:], check=False)
            self.assertEqual(r.returncode, 2, args)
            self.assertIn("above 0", r.stderr)

    def test_no_matching_drive(self):
        for cmd in ("film", "trails"):
            r = run(cmd, self.card, "--drive", "99", "--from", "16:54", check=False)
            self.assertIn("no drives match", r.stderr)

    def test_privacy_on_two_folders_with_the_same_files(self):
        a, b = self.tmp / "copy-a", self.tmp / "copy-b"
        for d in (a, b):
            shutil.rmtree(d, ignore_errors=True)
            shutil.copytree(self.card / "Events", d / "Events")
        out = self.out("private-two")
        run("privacy", a, b, "--out", out)
        self.assertEqual(sorted(p.name for p in (out / "Events" / "Front").iterdir()),
                         ["EV20261110-101349-000278F-2.MP4", "EV20261110-101349-000278F.MP4"])

    def test_import(self):
        lib = self.out("library")
        preview = run("import", self.card, lib, "--dry-run", "--card-size", "256")
        self.assertNotIn("Next backup", preview.stdout)
        self.assertFalse(lib.exists())                              # a dry run doesn't even make the folder
        r = run("import", self.card, lib)
        self.assertIn("10 copied", r.stdout)
        self.assertIn("--card-size", r.stdout)
        self.assertTrue((lib / "2026-11-10" / "events" / "EV20261110-101349-000278F.MP4").exists())
        self.assertTrue((lib / "2026-11-19" / "NO20261119-165401-000825F.MP4").exists())
        for day in ("2026-11-10", "2026-11-19"):
            self.assert_checksums(lib / day)
        r = run("import", self.card, lib, "--card-size", "256")
        self.assertIn("0 copied, 10 already there", r.stdout)
        self.assertIn("Card capacity: 256 GB", r.stdout)
        self.assertIn("Next backup:", r.stdout)
        # --move from a throwaway card
        card2 = self.tmp / "card2"
        shutil.rmtree(card2, ignore_errors=True)
        shutil.copytree(self.card / "Events", card2 / "Events")
        events = run("import", card2, self.out("library2"), "--move")
        self.assertIn("need readable normal recordings", events.stdout)
        self.assertEqual(list(card2.rglob("*.MP4")), [])

    def test_import_summary_after_move(self):
        src = self.out("move-summary") / "NO20240101-120000-000001F.MP4"
        make_clip(src)
        lib = self.out("move-summary-library")
        for size in ("0", "-1", "nan", "inf"):
            self.assertEqual(run("import", src.parent, lib, "--card-size", size, check=False).returncode, 2)
        self.assertFalse(lib.exists())
        result = run("import", src.parent, lib, "--move", "--card-size", "128")
        self.assertFalse(src.exists())
        self.assertIn("Card capacity: 128 GB", result.stdout)
        self.assertIn("Average daily driving: 4 s over 1 calendar day", result.stdout)
        self.assertIn("Next backup:", result.stdout)

    @unittest.skipIf(os.name == "nt", "Windows terminate does not deliver a catchable SIGTERM")
    def test_import_sigterm_cleans_up_immediately(self):
        lib = self.out("terminated-library")
        src = self.out("terminated-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        # Deliver SIGTERM during the real CLI's copy, before the rename or --move deletion.
        worker = """
import os, runpy, signal, sys
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(sys.argv[0]))  # Match a real script launch under runpy.
os.fsync = lambda fd: os.kill(os.getpid(), signal.SIGTERM)
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        result = subprocess.run([sys.executable, "-c", worker, SCRIPT, "import", src.parent, lib, "--move"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 143, result.stderr)
        self.assertTrue(src.exists())
        self.assertEqual(list((lib / "2026-11-19").iterdir()), [])

    def test_import_recovers_killed_copy(self):
        lib = self.out("interrupted-library")
        src = self.out("interrupted-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        dst = lib / "2026-11-19" / src.name
        # Pause the child after writing, while it still owns the temporary file.
        worker = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from dashcam_core import copying
def pause(path):
    print(path, flush=True)
    sys.stdin.read()
copying.sha256_file = pause
copying.verified_copy(Path(sys.argv[2]), Path(sys.argv[3]), exclusive=True)
"""
        with subprocess.Popen([sys.executable, "-c", worker, str(SCRIPT.parent), str(src), str(dst)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                partial = Path(proc.stdout.readline().strip())
                self.assertTrue(partial.name.startswith(".dashcam-copy-"))
                copying.cleanup_copies(dst.parent)
                self.assertTrue(partial.is_file())
            finally:
                proc.kill()
                proc.wait(timeout=10)
        unrelated = dst.parent / "tmp12345678"
        unrelated.write_bytes(b"unrelated")
        run("import", src.parent, lib, "--dry-run")
        self.assertTrue(partial.exists())
        run("import", src.parent, lib)
        self.assertFalse(partial.exists())
        self.assertEqual(unrelated.read_bytes(), b"unrelated")
        self.assertEqual(dst.read_bytes(), src.read_bytes())
        self.assert_checksums(dst.parent)

    def test_import_keeps_a_source_that_changes_while_copying(self):
        lib = self.out("growing-library")
        src = self.out("growing-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        real = copying.verified_copy

        def copy_then_grow(a, b, **kw):
            result = real(a, b, **kw)
            with open(a, "ab") as f:    # the recording is still being written
                f.write(b"more footage")
            return result

        with patch.object(importer, "verified_copy", side_effect=copy_then_grow), \
                patch.object(importer, "warn") as warning, patch.object(importer, "info") as log:
            self.assertEqual(app.main(["import", str(src.parent), str(lib), "--move"]), 1)
        self.assertNotIn("Next backup", str(log.call_args_list))
        self.assertIn("changed while it was being copied", warning.call_args.args[0])
        self.assertTrue(src.read_bytes().endswith(b"more footage"))
        self.assertEqual(list(lib.rglob("*.MP4")), [])
        self.assertEqual(list(lib.rglob("SHA256SUMS")), [])

    def test_import_lists_a_copy_left_unlisted(self):
        lib = self.out("unlisted-library")
        src = self.out("unlisted-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        run("import", src.parent, lib)
        sums = lib / "2026-11-19" / "SHA256SUMS"
        sums.write_text("")     # as if the run stopped between saving the copy and listing it
        self.assertIn("adding missing checksum", run("import", src.parent, lib).stdout)
        self.assert_checksums(sums.parent)
        # Once it's listed, a repeat import reads neither file.
        with patch.object(importer, "sha256_file", side_effect=AssertionError("unexpected full read")), \
                patch.object(importer, "info"):
            self.assertEqual(app.main(["import", str(src.parent), str(lib)]), 0)

    def test_import_move_refuses_same_file(self):
        lib = self.out("import-self")
        src = lib / "2026-11-19" / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        original = src.read_bytes()
        r = run("import", src.parent, lib, "--move", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(src.read_bytes(), original)
        self.assertFalse((src.parent / "SHA256SUMS").exists())

    def test_import_fast_skip_and_move_verification(self):
        lib = self.out("fast-library")
        src = self.out("fast-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        run("import", src.parent, lib)
        dst = lib / "2026-11-19" / src.name
        args = ["import", str(src.parent), str(lib)]
        with patch.object(importer, "sha256_file", side_effect=AssertionError("unexpected full read")), \
                patch.object(importer, "append_checksums", side_effect=AssertionError("unexpected write")), \
                patch.object(importer, "info") as log:
            self.assertEqual(app.main(args + ["--dry-run"]), 0)
            self.assertTrue(log.call_args_list[0].args[0].startswith("Scanning"))
            self.assertEqual(app.main(args), 0)
        # A changed timestamp alone should not create a duplicate.
        st = src.stat()
        os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        result = run(*args)
        self.assertIn("checking SHA-256", result.stdout)
        self.assertIn("0 copied, 1 already there", result.stdout)
        shutil.copystat(dst, src)
        with patch.object(importer, "sha256_file", wraps=copying.sha256_file) as hashed, \
                patch.object(importer, "info"):
            self.assertEqual(app.main(args + ["--move"]), 0)
            self.assertCountEqual([call.args[0] for call in hashed.call_args_list], [src, dst])
        self.assertFalse(src.exists())
        self.assert_checksums(dst.parent)

    def test_import_move_same_metadata_different_content(self):
        lib = self.out("move-clashes")
        src = self.out("move-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        first = src.read_bytes() + struct.pack(">I4s4s", 12, b"free", b"abcd")
        src.write_bytes(first)
        run("import", src.parent, lib)
        dst = lib / "2026-11-19" / src.name
        second = first[:-4] + b"efgh"
        src.write_bytes(second)
        shutil.copystat(dst, src)
        self.assertEqual(src.stat().st_mtime_ns, dst.stat().st_mtime_ns)
        run("import", src.parent, lib, "--move")
        self.assertFalse(src.exists())
        self.assertEqual(dst.read_bytes(), first)
        self.assertCountEqual([p.read_bytes() for p in dst.parent.glob("*.MP4")], [first, second])
        self.assert_checksums(dst.parent)

    def test_import_move_rechecks_files_after_planning(self):
        lib = self.out("changed-library")
        src = self.out("changed-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        run("import", src.parent, lib)
        dst = lib / "2026-11-19" / src.name

        def change_library_after_comparison(message):
            if message.startswith("Importing "):
                dst.write_bytes(b"changed after verification")

        with patch.object(importer, "info", side_effect=change_library_after_comparison), \
                patch.object(importer, "warn") as warning:
            self.assertEqual(app.main(["import", str(src.parent), str(lib), "--move"]), 1)
            self.assertIn("changed during import", warning.call_args.args[0])
        self.assertTrue(src.exists())

    def test_move_rechecks_both_files_after_logging_checksums(self):
        for existing in (False, True):
            for change_source in (True, False):
                with self.subTest(existing=existing, change_source=change_source):
                    case = self.out(f"move-final-{existing}-{change_source}")
                    src = case / "card" / "NO20261119-165401-000825F.MP4"
                    lib = case / "library"
                    dst = lib / "2026-11-19" / src.name
                    make_clip(src)
                    if existing:
                        run("import", src.parent, lib)

                    def log_then_change(*args):
                        copying.append_checksums(*args)
                        with (src if change_source else dst).open("ab") as f:
                            f.write(b"new footage")

                    with patch.object(importer, "append_checksums", side_effect=log_then_change), \
                            patch.object(importer, "info") as log, patch.object(importer, "warn"):
                        self.assertEqual(app.main(["import", str(src.parent), str(lib), "--move"]), 1)
                    self.assertTrue(src.is_file())
                    self.assertEqual(src.read_bytes().endswith(b"new footage"), change_source)
                    self.assertNotIn("Next backup", str(log.call_args_list))

    def test_import_preserves_name_collisions(self):
        lib = self.out("import-clashes")
        day = lib / "2026-11-19"
        src = self.out("another-card") / "NO20261119-165401-000825F.MP4"
        make_clip(src)
        first = src.read_bytes()
        run("import", src.parent, lib)
        # The second file is larger. The third changes only the payload of its MP4 free box.
        second = first + struct.pack(">I4s4s", 12, b"free", b"abcd")
        third = second[:-4] + b"efgh"
        for data in (second, third):
            src.write_bytes(data)
            preview = run("import", src.parent, lib, "--dry-run")
            self.assertIn("copy ", preview.stdout)
            self.assertIn("1 copied", run("import", src.parent, lib).stdout)
            self.assertIn("0 copied, 1 already there", run("import", src.parent, lib).stdout)
        run("import", src.parent, lib, "--move")
        self.assertFalse(src.exists())
        self.assertEqual((day / src.name).read_bytes(), first)
        self.assertCountEqual([p.read_bytes() for p in day.glob("*.MP4")], [first, second, third])
        self.assert_checksums(day)

    def test_log(self):
        csv_path = self.out("log") / "log.csv"
        r = run("log", self.card, "--csv", csv_path)
        self.assertIn("Total: 2 drive(s)", r.stdout)
        with open(csv_path) as f:
            rows = list(csv.DictReader(f))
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

    def test_nearmiss(self):
        r = run("nearmiss", self.card, "--json")
        found = json.loads(r.stdout)["moments"]
        self.assertEqual([m["kind"] for m in found], ["hard braking"])
        self.assertEqual(found[0]["time"][:15], "2026-11-19 16:5")
        self.assertEqual((found[0]["speed_from_kmh"], found[0]["speed_to_kmh"]), (36, 0))
        self.assertIsNone(found[0]["saved_by_camera"])
        out = self.out("near-misses")
        r = run("nearmiss", self.card, "--reel", "--before", "2", "--after", "2", "--out", out)
        self.assertIn("NOT saved by the camera", r.stdout)
        clips = sorted(p.name for p in out.glob("2026-*.mp4"))
        self.assertEqual(len(clips), 2, r.stdout)        # front and rear
        self.assertTrue(all("hard-braking" in n for n in clips))
        reel = out / "near-misses_2026-11-19_front.mp4"
        self.assertTrue(reel.exists(), r.stdout)
        self.assertIn("Hard braking 0.4", subtitles(reel))
        quiet = run("nearmiss", self.card, "--brake-g", "0.9")
        self.assertIn("Nothing that strong", quiet.stdout)

    def test_sheet(self):
        out = self.out("sheets")
        r = run("sheet", self.card, "--every", "1", "--tile-width", "160", "--json", "--out", out)
        sheets = json.loads(r.stdout)
        drive1 = [s for s in sheets if s["from"].startswith("2026-11-19 16:54")]
        self.assertEqual(len(drive1), 1)
        frames = drive1[0]["frames"]
        self.assertEqual(len(frames), 3 * CLIP_SECONDS)
        self.assertEqual((frames[0]["time"], frames[0]["speed_kmh"]), ("2026-11-19 16:54:01", 36))
        img = ffprobe_json(drive1[0]["sheet"])["streams"][0]
        self.assertEqual(img["width"], 2 * 10 + 4 * 160 + 3 * 6)
        self.assertTrue(any(s["frames"][0]["clip"].startswith("EV") for s in sheets))  # emergency-only day too
        r = run("sheet", self.card, "--from", "2026-11-19 16:54:05", "--to", "2026-11-19 16:54:07", "--every", "1",
                "--out", out)
        self.assertIn("3 frames", r.stdout)

    def test_replay(self):
        out = self.out("replay")
        r = run("replay", self.card, "--drive", "1", "--out", out)
        page = out / "2026-11-19_16-54_to_16-54_replay.html"
        self.assertTrue(page.exists(), r.stdout)
        html = page.read_text()
        self.assertIn("leaflet.js", html)
        data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S).group(1))
        self.assertEqual(len(data["points"]), 3 * CLIP_SECONDS)
        self.assertEqual(sorted(v["camera"] for v in data["videos"]), ["front", "rear"])
        for v in data["videos"]:
            self.assertTrue((out / v["name"]).exists())
            self.assertEqual(len(v["timeline"]), 3)
        self.assertEqual([e["kind"] for e in data["events"]], ["hard braking"])
        self.assertTrue(all(len(p) == 7 for p in data["points"]))     # ... km/h, heading, forward g, sideways g
        self.assertLess(min(p[5] for p in data["points"] if p[5] is not None), -0.3)    # the hard braking
        r = run("replay", self.card, "--drive", "1", "--no-map", "--out", out)
        self.assertIn("skip", r.stdout)                     # reuses the joined videos
        self.assertNotIn("leaflet.js", page.read_text())

    def test_replay_part_of_a_drive_to_share(self):
        out = self.out("replay-share")
        r = run("replay", self.card, "--from", "2026-11-19 16:54:03", "--to", "2026-11-19 16:54:10", "--share",
                "--title", "Coast run", "--out", out)
        page = out / "2026-11-19_16-54-03_to_16-54-10_replay_share.html"
        self.assertTrue(page.exists(), r.stdout + r.stderr)
        self.assertIn("1 near-miss", r.stdout)
        data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>',
                                    page.read_text(), re.S).group(1))
        self.assertEqual(data["t0"], "2026-11-19 16:54:03")
        self.assertEqual((data["title"], data["when"]), ("Coast run", "19 Nov 2026, 16:54-16:54"))
        self.assertIn("<title>Coast run</title>", page.read_text())
        self.assertEqual((data["points"][0][0], data["points"][-1][0]), (0, 7))
        for v in data["videos"]:
            self.assertTrue(v["name"].endswith("_share.mp4"), v["name"])
            self.assertEqual(v["timeline"][0][:2], [0, 0])    # a frame-accurate start, at --from
            streams = ffprobe_json(out / v["name"])["streams"]
            self.assertEqual([s["codec_type"] for s in streams], ["video"])     # no audio, no GPS subtitles
            self.assertEqual(streams[0]["codec_name"], "h264")
            self.assertAlmostEqual(ffmpeg.media_duration(out / v["name"]), 7, delta=0.3)

    def test_replay_hides_the_ends_of_a_drive(self):
        out = self.out("replay-hide")
        r = run("replay", self.card, "--hide-ends", "0.05", "--camera", "front", "--out", out)   # 3 s each end
        self.assertTrue((out / "2026-11-19_16-54-04_to_16-54-10_replay.html").exists(), r.stdout)
        self.assertIn("Drive 2: 2026-11-19 17:30-17:30 is too short", r.stdout)
        data = json.loads(re.search(r'<script type="application/json" id="data">(.*?)</script>',
                                    (out / "2026-11-19_16-54-04_to_16-54-10_replay.html").read_text(), re.S).group(1))
        self.assertEqual([p[0] for p in data["points"]][:1], [0])
        self.assertEqual(data["points"][-1][0], 6)

    def test_film(self):
        out = self.out("film")
        r = run("film", self.card, "--length", "40", "--title", "Test drive!", "--out", out)
        film = out / "2026-11-19_test-drive.mp4"
        self.assertTrue(film.exists(), r.stdout + r.stderr)
        self.assertIn("2 drive(s)", r.stdout)
        v = ffprobe_json(film)["streams"]
        self.assertEqual([s["codec_type"] for s in v], ["video"])
        self.assertEqual((v[0]["codec_name"], v[0]["height"]), ("h264", 240))
        self.assertAlmostEqual(v[0]["width"] / v[0]["height"], 16 / 9, places=1)
        # title 4 s + drive 1 (12 s) + a card for the later drive 2 s + drive 2 (4 s) + route 5 s, all at 1x
        self.assertAlmostEqual(duration(film), 27, delta=1.0)

        music = self.tmp / "music.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                        str(music)], check=True)
        r = run("film", self.card, "--drive", "1", "--length", "15", "--keep", "16:54:06+2", "--music", music,
                "--out", out)
        self.assertIn("real time", r.stdout)
        self.assertIn("will be longer", r.stderr)
        film2 = out / "2026-11-19_drive.mp4"
        self.assertEqual(stream_types(film2), ["video", "audio"])
        # title 4 + 10 s of drive at 1x (the shortest allowed) + 2 s kept + route 5
        self.assertAlmostEqual(duration(film2), 21, delta=1.0)

    def test_social(self):
        out = self.out("social")
        r = run("social", self.card, "--length", "4", "--no-map", "--out", out, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("2 drives match", r.stderr)
        r = run("social", self.card, "--drive", "1", "--length", "8", "--keep", "16:54:06+1", "--title", "Test drive",
                "--no-map", "--out", out)
        video = out / "2026-11-19_16-54_test-drive_vertical.mp4"
        self.assertTrue(video.exists(), r.stdout + r.stderr)
        self.assertIn("real time", r.stdout)
        v = ffprobe_json(video)["streams"]
        self.assertEqual([s["codec_type"] for s in v], ["video"])
        self.assertEqual((v[0]["codec_name"], v[0]["width"], v[0]["height"]), ("h264", 1080, 1920))
        self.assertAlmostEqual(duration(video), 8, delta=0.6)
        frame = subprocess.run(["ffmpeg", "-v", "error", "-ss", "2", "-i", str(video), "-frames:v", "1",
                                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        amber = sum(1 for i in range(0, len(frame), 3)
                    if frame[i] > 200 and 140 < frame[i + 1] < 215 and frame[i + 2] < 70)
        self.assertGreater(amber, 2000)            # the speedometer, the chart and the route are drawn

    def test_trails(self):
        out = self.out("light-trails")
        r = run("trails", self.card, "--out", out, check=False)     # 4 s clips: nothing long enough to try
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--at", r.stderr)
        r = run("trails", self.card, "--at", "2026-11-19 16:54:06", "--seconds", "1.5", "--title", "Test",
                "--out", out)
        self.assertIn("daylight", r.stderr)                        # the test picture is bright
        stem = out / "2026-11-19_16-54-06_light-trails"
        still = ffprobe_json(stem.with_suffix(".jpg"))["streams"][0]
        self.assertEqual((still["width"], still["height"]), (1920, 1296))   # 320x240 less the stamp, 1920 wide
        for suffix, size in (("_vertical.mp4", (1080, 1920)), ("_horizontal.mp4", (1920, 1080))):
            video = Path(f"{stem}{suffix}")
            v = ffprobe_json(video)["streams"]
            self.assertEqual([(s["codec_type"], s["codec_name"], s["width"], s["height"]) for s in v],
                             [("video", "h264") + size])
            self.assertAlmostEqual(duration(video), 1 + 1.5 + 3, delta=0.2)  # 1 s before (the clip starts there)

    def test_health(self):
        card = self.tmp / "health-card"
        shutil.rmtree(card, ignore_errors=True)
        shutil.copytree(self.card, card)
        ok = json.loads(run("health", card, "--json").stdout)
        self.assertEqual(ok["verdict"], "ok", ok)
        self.assertEqual(ok["stats"]["clips"], 10)

        def clock_details():
            found = json.loads(run("health", card, "--json").stdout)["findings"]
            return " ".join(d for f in found if "clock" in f["title"] for d in f["details"])

        later = card / "Normal" / "Front" / "NO20261125-080000-000826F.MP4"    # numbering started over after a format
        shutil.copy(card / "Normal" / "Front" / "NO20261119-165409-000827F.MP4", later)
        self.assertNotIn("went back", clock_details())
        later.rename(card / "Normal" / "Front" / "NO20261118-080000-000829F.MP4")  # next number, a day earlier
        self.assertIn("went back", clock_details())
        (card / "Normal" / "Front" / "NO20261118-080000-000829F.MP4").unlink()

        front, rear = card / "Normal" / "Front", card / "Normal" / "Back"
        (front / "NO20261119-165405-000826F.MP4").unlink()                    # a gap while driving
        (rear / "NO20261119-165405-000826B.MP4").write_bytes(b"\0" * 5000)     # unreadable, mid-drive
        shutil.copy(card / "Events" / "Front" / "EV20261110-101349-000278F.MP4",
                    card / "Events" / "Front" / "EV20150101-000012-000279F.MP4")  # clock reset
        bad = json.loads(run("health", card, "--json", "--card-size", "32").stdout)
        self.assertEqual(bad["verdict"], "problem")
        titles = {f["title"]: f for f in bad["findings"]}
        unreadable = next(f for t, f in titles.items() if "can't be read" in t)
        self.assertEqual(unreadable["status"], "problem")
        self.assertIn("middle of a drive", unreadable["details"][0])
        gaps = next(f for t, f in titles.items() if "gap" in t)
        self.assertEqual((gaps["status"], len(gaps["details"])), ("check", 1))     # the rear gap is the bad clip
        self.assertIn("front camera, 4 s missing, at 36 km/h", gaps["details"][0])
        clock = next(f for t, f in titles.items() if "clock" in t)
        self.assertIn("2015-01-01", clock["details"][0])
        self.assertEqual(bad["stats"]["oldest"][:10], "2026-11-10")
        self.assertGreater(bad["card"]["hours_of_driving"], 0)
        text = run("health", card).stdout
        self.assertIn("Verdict: 2 problem(s), 1 thing(s) to check", text)

    def test_emergency_clip_fills_a_paused_recording(self):
        """70mai cameras stop the normal recording while they save an emergency clip: drives must use it."""
        card = self.tmp / "split-card"
        shutil.rmtree(card, ignore_errors=True)
        t0 = dt.datetime(2026, 11, 19, 16, 54, 1)
        for folder, cam in (("Front", "F"), ("Back", "B")):
            for k, (offset, secs) in enumerate(((0, 4), (4, 2), (9, 4))):    # 2nd clip cut short at 16:54:07
                p = card / "Normal" / folder / f"NO{t0 + dt.timedelta(seconds=offset):%Y%m%d-%H%M%S}-{900 + k * 2:06d}{cam}.MP4"
                make_clip(p, seconds=secs)
                if cam == "F":
                    add_fake_70mai_gps(p, 51.5007, -0.1246 + offset * 0.0001, speed_kmh=40)
            # triggered at 16:54:12, recorded from 16:54:06.5 (5.5 s before) to 16:54:10.5
            ev = card / "Event" / folder / f"EV20261119-165412-000903{cam}.MP4"
            make_clip(ev, seconds=4)
            if cam == "F":
                add_fake_70mai_gps(ev, 51.5007, -0.1240, speed_kmh=40)
        out = self.out("split-trips")
        r = run("trips", card, "--out", out)
        self.assertIn("1 of them emergency footage filling a gap", r.stdout)
        front = out / "2026-11-19_16-54_to_16-54_front.mp4"
        # 4 s + 2 s + the emergency clip from its keyframe at 16:54:06.5 to 16:54:10 (3.5 s) + 4 s
        self.assertAlmostEqual(duration(front), 13.5, delta=0.6)
        cues = re.findall(r"^16:54:(\d\d)", subtitles(front), re.M)
        secs = sorted({int(x) for x in cues})
        self.assertEqual(secs, list(range(secs[0], secs[-1] + 1)), cues)     # no second missing
        health = json.loads(run("health", card, "--json").stdout)
        titles = " | ".join(f["title"] for f in health["findings"])
        self.assertIn("No gaps in the recording while driving", titles)
        self.assertNotIn("cut short", titles)
        self.assertIn("pauses normal recording", json.dumps(health))
        film = run("film", card, "--length", "20", "--out", self.out("split-film"))
        self.assertIn("(13 s of footage)", film.stdout)

    def assert_checksums(self, folder):
        lines = (folder / "SHA256SUMS").read_text().splitlines()
        self.assertTrue(lines)
        for line in lines:
            digest, rel = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((folder / rel).read_bytes()).hexdigest(), digest, rel)


if __name__ == "__main__":
    unittest.main()
