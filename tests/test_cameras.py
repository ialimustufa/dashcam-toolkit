"""Adapter and recording discovery tests. No video files or external tools required."""

import datetime as dt
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dashcam_core import cameras, ffmpeg, gps
from dashcam_core.common import OUTPUT_MARKER


class TestAdapters(unittest.TestCase):
    def test_new_adapter_uses_its_own_camera_codes_and_trigger_offset(self):
        catalog = cameras.CameraRegistry()
        catalog.register(
            cameras.CameraAdapter(
                name="example",
                pattern=re.compile(r"(?P<kind>[LH])-(?P<stamp>\d{14})-(?P<cam>[XY])"),
                time_format="%Y%m%d%H%M%S",
                kinds={"L": "normal", "H": "event"},
                cameras={"X": "front", "Y": "rear"},
                event_preroll=3.5,
            )
        )
        event = catalog.parse(Path("H-20261030000001-Y.mp4"))
        self.assertEqual((event.profile, event.camera, event.kind), ("example", "rear", "event"))
        self.assertEqual(event.trigger, dt.datetime(2026, 10, 30, 0, 0, 1))
        self.assertEqual(event.start, dt.datetime(2026, 10, 29, 23, 59, 57, 500000))
        normal = catalog.parse(Path("L-20261030000001-X.mp4"))
        self.assertEqual(normal.start, normal.name_time)
        self.assertEqual(cameras.parse_clip(event.path).profile, "generic")
        with self.assertRaisesRegex(ValueError, "already registered"):
            catalog.register(catalog.adapters["example"])

    def test_adapter_supplies_a_cached_gps_reader(self):
        def sidecar(clip):
            speed = float(clip.path.with_suffix(".speed").read_text())
            return [gps.GpsPoint(clip.start, 50, 1, speed, 120, 10)]

        adapter = cameras.CameraAdapter(
            name="sidecar",
            pattern=re.compile(r"CAM(?P<stamp>\d{14})"),
            time_format="%Y%m%d%H%M%S",
            gps_decoder=sidecar,
        )
        with tempfile.TemporaryDirectory() as tmp:
            clip = cameras.CameraRegistry([adapter]).parse(Path(tmp) / "CAM20260527123700.mp4")
            cache = clip.path.with_suffix(".speed")
            self.assertIsNone(gps.read_gps(cameras.parse_clip(clip.path)))
            cache.write_text("42")
            self.assertEqual(gps.read_gps(clip)[0].speed_kmh, 42)
            cache.write_text("11")
            self.assertEqual(gps.read_gps(clip)[0].speed_kmh, 42)
            gps.clear_cache(clip.path)
            self.assertEqual(gps.read_gps(clip)[0].speed_kmh, 11)
            gps.clear_cache(clip.path)

    def test_folder_hints_fill_missing_fields_only(self):
        cases = [
            ("RO/2026_1119_165401_0001R.MP4", "viofo", "event", "rear"),
            ("Protected/261119_165401_001_FH.mp4", "nextbase", "event", "front"),
            ("Parking/20261119_165401_MIL.mp4", "blackvue", "event", "interior"),
            ("Normal/Front/EV20261119-165401-000825B.MP4", "70mai", "event", "rear"),
            ("Normal/Front/XX20261119-165401-000825.MP4", "70mai", "other", "front"),
            ("Movie/Parking/Cabin/2026-11-19T16:54:01.mp4", "generic", "parking", "interior"),
        ]
        for path, brand, kind, view in cases:
            with self.subTest(path=path):
                clip = cameras.parse_clip(Path(path))
                self.assertEqual((clip.profile, clip.kind, clip.camera), (brand, kind, view))
                self.assertEqual(clip.name_time, dt.datetime(2026, 11, 19, 16, 54, 1))

    def test_clip_metadata_lazy_and_invalid_date_falls_back(self):
        meta = {"format": {"duration": "12", "tags": {"creation_time": "2026-02-28T14:15:16"}}}
        with patch.object(ffmpeg, "probe", return_value=meta) as probe:
            clip = cameras.parse_clip(Path("NO20260231-123456-000123F.mp4"))
            probe.assert_not_called()
            self.assertEqual(clip.profile, "generic")
            self.assertEqual(clip.start, dt.datetime(2026, 2, 28, 14, 15, 16))
            self.assertEqual(clip.end, dt.datetime(2026, 2, 28, 14, 15, 28))
            self.assertEqual(clip.time_source, "video metadata")
            probe.assert_called_once_with(clip.path)

    def test_scan_uses_registered_adapters_and_excludes_exports(self):
        meta = {"format": {"duration": "2"}, "streams": [{"codec_type": "video"}]}
        with tempfile.TemporaryDirectory() as root, patch.object(ffmpeg, "probe", return_value=meta):
            card = Path(root)
            (card / "NO20260101-091531-000002B.mp4").touch()
            (card / "20260101_091531_NF.mp4").touch()
            output = card / "examples"
            output.mkdir()
            (output / OUTPUT_MARKER).touch()
            (output / "20260101_091531_NR.mp4").touch()
            clips, failed = cameras.scan([card])
            self.assertFalse(failed)
            self.assertEqual([c.profile for c in clips], ["blackvue", "70mai"])
