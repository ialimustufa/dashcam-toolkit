"""Regression tests for optional AI. No network, model weights or PyTorch required."""

import datetime as dt
import io
import sqlite3
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dashcam_core import addon, app, scenic_ai
from dashcam_core.deep import Deep


def frame(n, drive=1):
    return dict(
        id=str(n),
        camera="front",
        drive=drive,
        speed_kmh=None,
        visual=[n * 45] * 36,
        time=dt.datetime(2026, 1, 1) + dt.timedelta(seconds=n * 60),
        tags=[],
        collections=[],
        score=70,
        scene="bridge",
        scenic_score=10 + n,
    )


class TestOCR(unittest.TestCase):
    def setUp(self):
        with patch("dashcam_core.deep.shutil.which", return_value="tesseract"):
            self.engine = Deep(ocr=True)

    @patch("dashcam_core.deep.subprocess.run")
    def test_sparse_text_on_every_frame(self, run):
        run.side_effect = [Mock(returncode=0, stdout=text) for text in (b"Lake\n Road\n", b"TOLL")]
        images = [b"first", b"second"]
        self.assertEqual(self.engine.frames(images), [("Lake Road", None), ("TOLL", None)])
        command = ["tesseract", "stdin", "stdout", "--psm", "11"]
        self.assertEqual(
            run.call_args_list,
            [call(command, input=image, check=False, capture_output=True) for image in images],
        )

    @patch("dashcam_core.deep.subprocess.run")
    def test_tesseract_failure_preserves_last_300_characters(self, run):
        run.return_value = Mock(returncode=1, stderr=b"x" * 310 + b"\xffMissing language data\n")
        with self.assertRaises(ValueError) as error:
            self.engine.frame(b"image")
        self.assertEqual(str(error.exception), ("x" * 310 + "\ufffdMissing language data\n")[-300:])

    @patch("dashcam_core.deep.subprocess.run")
    def test_tesseract_failure_without_diagnostics(self, run):
        run.return_value = Mock(returncode=1, stderr=b"")
        with self.assertRaisesRegex(ValueError, "Tesseract failed"):
            self.engine.frame(b"image")


class TestAddon(unittest.TestCase):
    def test_setup_is_informational_by_default(self):
        out = io.StringIO()
        with patch.object(addon, "install") as install, patch.object(
            addon, "ready", return_value=False
        ), redirect_stdout(out):
            self.assertEqual(app.main(["setup-ai"]), 0)
            install.assert_not_called()
        for term in ["603 MB", "3 GB", "ViT-B/16", "--install", "local"]:
            self.assertIn(term, out.getvalue())

    def test_managed_model_is_opt_in_and_picks_win(self):
        parser = app.build_parser()
        with tempfile.TemporaryDirectory() as folder, patch.object(
            addon, "ready", return_value=True
        ), patch.object(addon, "ENABLED", Path(folder) / "enabled"):

            def model(*args):
                options = parser.parse_args(args)
                addon.configure(options)
                return options.model

            self.assertIsNone(model("trip-memory"))
            self.assertEqual(model("trip-memory", "--ai"), str(addon.MODEL))
            addon.ENABLED.touch()
            self.assertEqual(model("trip-memory"), str(addon.MODEL))
            self.assertIsNone(model("trip-memory", "--no-ai"))
            self.assertIsNone(model("trip-memory", "--picks", "list.json"))
            self.assertIsNone(model("trip-memory", "--collection", "Lake"))
            self.assertIsNone(model("index"))
            self.assertIsNone(model("ask", "bridge"))
            self.assertEqual(model("index", "--ai"), str(addon.MODEL))
            self.assertEqual(model("trip-memory", "--model", "custom"), "custom")

    def test_bad_checksum_and_batch_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "pytorch_model.bin"
            p.write_bytes(b"incomplete")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                addon.check(p)
        with self.assertRaisesRegex(ValueError, "batch-size"):
            Deep(batch_size=65)

    def test_batched_retry_keeps_order_and_remainder(self):
        engine = Deep(batch_size=2)
        engine.model = Mock()
        engine.device = "mps"
        engine.processor = lambda **options: options["text"]
        engine._encode = Mock(side_effect=[RuntimeError("GPU full"), [1, 2], [3, 4], [5]])
        self.assertEqual(engine.vectors(["a", "b", "c", "d", "e"], text=True), [1, 2, 3, 4, 5])
        engine.model.to.assert_called_once_with("cpu")
        self.assertEqual(engine.device, "cpu")
        self.assertEqual([len(c.args[0]) for c in engine._encode.call_args_list], [2, 2, 2, 1])
        engine.automatic = False
        with self.assertRaisesRegex(ValueError, "smaller batch"):
            engine._fallback(RuntimeError("out of memory"))

    def test_cache_only_encodes_missing_and_invalid_rows(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE embeddings(model,frame,vector,PRIMARY KEY(model,frame))")
        db.execute("CREATE TABLE embedding_inputs(model,frame,digest,PRIMARY KEY(model,frame))")
        db.execute("INSERT INTO embeddings VALUES('one','0',X'00')")
        frames = [frame(i) for i in range(5)]
        engine = Mock(model_id="one", batch_size=2)
        engine.vectors.side_effect = lambda batch: [[1.0, 0.0] for _ in batch]
        stats = {"reused": 0, "encoded": 0}
        with patch.object(scenic_ai.archive, "preview", return_value=b"image"):

            def encode():
                return list(scenic_ai.features(db, frames, engine, struct.Struct("<2f"), stats))

            self.assertEqual(encode(), encode())
            self.assertEqual(stats, {"reused": 5, "encoded": 5})
            self.assertEqual(engine.vectors.call_count, 3)
            with patch.object(
                scenic_ai.archive, "preview", side_effect=lambda db, f: b"new" if f["id"] == "1" else b"image"
            ):
                encode()
                self.assertEqual(stats["encoded"], 6)
            engine.model_id = "two"
            encode()
            self.assertEqual(stats["encoded"], 11)


class TestScenery(unittest.TestCase):
    def test_landscapes_compete_equally_and_group_variants(self):
        self.assertTrue({"coast", "snow", "desert", "ghat", "plains", "river"} <= scenic_ai.SCENES.keys())
        self.assertEqual({len(group) for group in scenic_ai.SCENES.values()}, {3})
        self.assertEqual(len(scenic_ai.VIEWS), sum(map(len, scenic_ai.SCENES.values())))
        self.assertTrue(scenic_ai.VIEWS.keys().isdisjoint(scenic_ai.AVOID))
        scores = dict.fromkeys([*scenic_ai.VIEWS, *scenic_ai.AVOID], 0.1)
        ranks = set()
        for scene, variants in scenic_ai.SCENES.items():
            for key in variants:
                pick = scenic_ai.score(frame(0), dict(scores, **{key: 0.31}))
                self.assertEqual(pick["scene"], scene)
                ranks.add(pick["scenic_score"])
        self.assertEqual(len(ranks), 1)

    def test_mixed_route_keeps_distinct_landscapes_before_repeat_views(self):
        scores = dict.fromkeys([*scenic_ai.VIEWS, *scenic_ai.AVOID], 0.1)
        candidates = [
            scenic_ai.score(frame(i), dict(scores, **{key: 0.35 - i * 0.01}))
            for i, key in enumerate(["desert", "dunes", "mesa", "beach", "frost"])
        ]
        self.assertEqual([p["scene"] for p in scenic_ai.select(candidates, 3)], ["desert", "coast", "snow"])

    def test_clear_winter_and_desert_roads_vs_obscured_or_parked_views(self):
        scores = dict.fromkeys([*scenic_ai.VIEWS, *scenic_ai.AVOID], 0.1)
        for view in ("snow", "desert"):
            clear = dict(scores, **{view: 0.28})
            self.assertIsNotNone(scenic_ai.score(frame(1), clear))
            for negative in ("whiteout", "obscured", "droplets", "industrial"):
                self.assertIsNone(scenic_ai.score(frame(1), dict(clear, **{negative: 0.29})))
            self.assertIsNone(scenic_ai.score(frame(1), dict(clear, droplets=0.278)))
            self.assertIsNone(scenic_ai.score(frame(1), dict(clear, traffic=0.29, fuel=0.28)))

    def test_room_for_a_cliff_behind_a_bus(self):
        scores = dict.fromkeys([*scenic_ai.VIEWS, *scenic_ai.AVOID], 0.1)
        scores.update(cutting=0.28, bus=0.285)
        cliff = scenic_ai.score(frame(0), scores)
        self.assertEqual(cliff["scene"], "ghat")
        self.assertEqual(scenic_ai.select([cliff], 1), [cliff])
        self.assertIsNone(scenic_ai.score(frame(0), dict(scores, service=0.29)))
        self.assertIsNone(scenic_ai.score(frame(0), dict(scores, bus=0.34)))

    def test_cover_and_coverage_before_nearby_extras(self):
        self.assertEqual(app.build_parser().parse_args(["trip-memory"]).best, 72)
        early, late, other = frame(0), frame(22), frame(3, drive=2)
        cluster = [dict(frame(n), scenic_score=50 + n) for n in (10, 11, 12)]
        extra = dict(frame(40, drive=3), extra=True, scenic_score=29)
        candidates = [*cluster, early, late, other, extra]
        self.assertEqual(scenic_ai.select(candidates, 4), [cluster[-1], early, other, late])
        self.assertIn(extra, scenic_ai.select(candidates, 72))

    def test_distinct_views_on_opposite_sides_of_the_car(self):
        front = frame(0)
        rear = dict(frame(1), camera="rear", time=front["time"])
        self.assertFalse(scenic_ai.repeated(front, rear))
        self.assertTrue(scenic_ai.repeated(front, dict(rear, visual=front["visual"])))

    def test_bridges_at_night_and_obstructions(self):
        scores = dict.fromkeys([*scenic_ai.VIEWS, *scenic_ai.AVOID], 0.1)
        for topic in scenic_ai.SCENES["bridge"]:
            self.assertEqual(
                scenic_ai.score(dict(frame(1), tags=["dark"]), dict(scores, **{topic: 0.35}))["scene"],
                "bridge",
            )
        for topic in ["service", "underpass", "blocked", "fuel", "wires", "gate"]:
            self.assertIsNone(scenic_ai.score(frame(1), dict(scores, bridge=0.21, **{topic: 0.33})))

    def test_static_without_gps(self):
        photos = [dict(frame(i), visual=[90] * 36) for i in range(6)]
        self.assertEqual(scenic_ai.stops(photos), {p["id"] for p in photos})
        self.assertFalse(scenic_ai.stops([dict(f, speed_kmh=40) for f in photos]))

    def test_distinct_rear_view_and_cover(self):
        first = dict(frame(0), _clip=[1.0, 0.0, 0.0])
        duplicate = dict(frame(1), _clip=[1.0, 0.0, 0.0], camera="rear")
        lake = dict(frame(2), _clip=[0.0, 1.0, 0.0], camera="rear", scene="lake")
        arch = dict(frame(3), _clip=[0.0, 0.0, 1.0])
        result = scenic_ai.select([first, duplicate, lake, arch], 24)
        self.assertEqual(result, [arch, duplicate, lake])
        self.assertEqual(scenic_ai.select([lake, arch], 1), [arch])
