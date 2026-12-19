"""The engine is usable from ordinary Python without loading the command entry point."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class TestEngine(unittest.TestCase):
    def test_media_and_archive_do_not_boot_the_cli(self):
        code = """
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
from dashcam_core import archive, cameras, common, editing, exports, ffmpeg, gps, trip_memory

assert not {"dashcam", "dashcam_core.app", "dashcam_core.cli"}.intersection(sys.modules)
clip = cameras.parse_clip(Path("NO20261219-153000-001100F.MP4"))
assert clip.camera == "front" and clip.start.hour == 15
try:
    cameras.scan([Path(sys.argv[2]) / "missing"])
except common.DashcamError as error:
    assert "not found" in str(error)
else:
    raise AssertionError("The library must report a missing input to its caller")
"""
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPTS), tmp], check=True)

    def test_replay_template_ships_with_package(self):
        for name in ("replay.html", "gallery.html", "trip.html"):
            self.assertTrue((SCRIPTS / "dashcam_core" / name).is_file(), name)
