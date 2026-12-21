"""Run the real job supervisor against a tiny controlled CLI and the installed command layout."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dashcam.py"

# A deterministic export lets the tests interrupt the second step without any timing
# assumptions about the machine's video encoder.
FAKE_EXPORT = """
import argparse
import subprocess
import sys
from pathlib import Path
from dashcam_core import jobs

if sys.argv[1] == "jobs":
    p = argparse.ArgumentParser()
    jobs.register(p.add_subparsers(dest="command"))
    args = p.parse_args()
    sys.exit(args.func(args))

root = Path(sys.argv[sys.argv.index("--memory")+1])
out = jobs.destination(root / "export")
out.mkdir(exist_ok=True)
with jobs.workspace(out, prefix=".film-") as directory:
    part = Path(directory) / "part.txt"
    with jobs.stage("part", part) as render:
        if render:
            part.write_text("segment")
            with (root / "segments").open("a") as f:
                f.write("1")
photo = out / "photo.txt"
with jobs.stage("photo", photo) as render:
    if render:
        photo.write_text("finished")
        with (root / "renders").open("a") as f:
            f.write("1")
jobs.progress(60, "Rendering film")
if (root / "slow").exists():
    subprocess.run([sys.executable, "-c",
        "import time,sys,pathlib; root=pathlib.Path(sys.argv[1]); (root/'ready').touch(); "
        "time.sleep(2); (root/'escaped').touch()", str(root)], check=True)
if (root / "fail").exists():
    sys.exit("simulated render error")
(out / "film.txt").write_text("finished")
"""


class TestJobs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        package = self.root / "dashcam_core"
        package.mkdir()
        shutil.copyfile(SCRIPT.parent / "dashcam_core" / "jobs.py", package / "jobs.py")
        self.script = self.root / "dashcam.py"
        self.script.write_text(FAKE_EXPORT)

    def cli(self, *args, reject=False):
        cmd = [sys.executable, str(self.script), "jobs", "--memory", str(self.root), "--json"]
        result = subprocess.run(
            [*cmd, *map(str, args)], capture_output=True, text=True, timeout=15, check=False
        )
        if reject:
            self.assertNotEqual(result.returncode, 0)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def wait(self, job, status, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = self.cli("status", job)
            if row["status"] == status:
                return row
            if row["status"] in ("succeeded", "failed", "cancelled", "partial"):
                self.fail(f"{row!r} {Path(row['log']).read_text()}")
            time.sleep(0.05)
        self.fail(f"Timed out waiting for job {job} to become {status}")

    def test_resume_reuses_intact_stages_and_retry_starts_fresh(self):
        (self.root / "fail").touch()
        job = self.cli("submit", "wrapped", "--stories")["id"]
        first = self.wait(job, "failed")
        self.assertEqual(first["percent"], 60)
        self.assertIn("simulated render error", first["message"])
        self.assertIn("simulated render error", Path(first["log"]).read_text())
        self.cli("resume", job)
        self.wait(job, "failed")
        self.assertEqual((self.root / "renders").read_text(), "1")
        (Path(first["output"]) / "photo.txt").write_text("changed outside the worker")
        self.cli("resume", job)
        self.wait(job, "failed")
        self.assertEqual((self.root / "renders").read_text(), "11")
        self.assertEqual((self.root / "segments").read_text(), "1")
        (self.root / "fail").unlink()
        self.cli("retry", job)
        final = self.wait(job, "succeeded")
        self.assertEqual((final["percent"], final["attempt"]), (100, 4))
        self.assertNotEqual(first["output"], final["output"])
        self.assertTrue((Path(final["output"]) / "film.txt").exists())
        self.assertEqual((self.root / "segments").read_text(), "11")
        self.assertEqual(list((self.root / "jobs" / "work").iterdir()), [])
        self.assertEqual(self.cli("list")[0]["id"], job)
        self.cli("retry", job, reject=True)

    @unittest.skipIf(os.name == "nt", "POSIX process group cancellation")
    def test_cancel_stops_descendants_and_resume_keeps_first_stage(self):
        (self.root / "slow").touch()
        job = self.cli("submit", "postcard")["id"]
        deadline = time.monotonic() + 10
        while not (self.root / "ready").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue((self.root / "ready").exists())
        self.cli("cancel", job)
        self.wait(job, "cancelled")
        (self.root / "slow").unlink()
        self.cli("resume", job)
        self.wait(job, "succeeded")
        self.assertEqual((self.root / "renders").read_text(), "1")
        time.sleep(2)
        self.assertFalse((self.root / "escaped").exists())

    def test_recover_stale_supervisor(self):
        (self.root / "fail").touch()
        job = self.cli("submit", "sunset")["id"]
        self.wait(job, "failed")
        with sqlite3.connect(self.root / "jobs" / "jobs.sqlite3") as db:
            db.execute("UPDATE tasks SET status='running', updated=0 WHERE id=?", (job,))
        db.close()
        self.assertEqual(self.cli("status", job)["status"], "interrupted")
        (self.root / "fail").unlink()
        self.cli("resume", job)
        self.wait(job, "succeeded")
        self.assertEqual((self.root / "segments").read_text(), "1")

    def test_refuse_destructive_commands(self):
        self.cli("submit", "import", "--move", reject=True)
        self.cli("submit", "privacy", "--replace", reject=True)
        self.assertEqual(self.cli("list"), [])

    def test_background_index_uses_selected_archive(self):
        self.script = SCRIPT
        job = self.cli("submit", "index", "--status", "--json")["id"]
        final = self.wait(job, "succeeded")
        self.assertTrue((self.root / "road.sqlite3").is_file())
        self.assertEqual(json.loads(Path(final["log"]).read_text())["clips"], 0)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_offline_trip_is_partial_and_resumes_in_place(self):
        from test_dashcam import ffprobe_json, make_clip, stream_types

        self.script = SCRIPT
        card = self.root / "card"
        make_clip(card / "NO20261219-113000-000001F.MP4", seconds=2, size="640x480")
        self.wait(self.cli("submit", "index", card)["id"], "succeeded")
        offline = card.rename(self.root / "unmounted")
        job = self.cli("submit", "trip-memory", "--no-ai")["id"]
        partial = self.wait(job, "partial")
        self.assertLess(partial["percent"], 100)
        out = Path(partial["output"])
        self.assertTrue((out / "index.html").exists())
        self.assertFalse(json.loads((out / "memory.json").read_text())["complete"])
        photo = out / "Scenic/01.jpg"
        self.assertEqual(ffprobe_json(photo)["streams"][0]["width"], 480)
        self.wait(self.cli("submit", "trip-memory", "--album-only", "--no-ai")["id"], "succeeded")
        offline.rename(card)
        self.cli("resume", job)
        final = self.wait(job, "succeeded", timeout=90)
        self.assertEqual((final["output"], final["percent"]), (str(out), 100))
        self.assertTrue(json.loads((out / "memory.json").read_text())["complete"])
        self.assertEqual(ffprobe_json(photo)["streams"][0]["width"], 640)
        for name in ("widescreen.mp4", "dashboard.mp4"):
            self.assertEqual(stream_types(out / name), ["video"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
    def test_background_film_publishes_media_and_releases_workspace(self):
        from test_dashcam import make_clip, stream_types

        self.script = SCRIPT
        src = self.root / "card" / "NO20261219-113000-000001F.MP4"
        make_clip(src, seconds=6)
        target = self.root / "film"
        job = self.cli("submit", "film", src, "--length", "20", "--out", target)["id"]
        final = self.wait(job, "succeeded")
        self.assertEqual(Path(final["output"]), target)
        self.assertEqual(stream_types(next(target.glob("*.mp4"))), ["video"])
        self.assertFalse(list((self.root / "jobs" / "work").rglob("*.mp4")))
