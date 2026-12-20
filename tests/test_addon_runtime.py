"""Check AI installer and process supervision without installing packages or a model."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dashcam_core import addon


class TestAddonRuntime(unittest.TestCase):
    def test_lock_pins_and_hashes_every_requirement(self):
        packages = set()
        for line in addon.LOCKFILE.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            requirement, *hashes = line.split("--hash=")
            pin = requirement.partition(";")[0].strip()
            self.assertRegex(pin, r"^[\w.-]+==[\w.+-]+$")
            self.assertTrue(hashes, pin)
            for digest in hashes:
                self.assertRegex(digest.strip(), r"^sha256:[a-f0-9]{64}$")
            packages.add(pin)
        source = addon.LOCKFILE.with_suffix(".in").read_text(encoding="utf-8").splitlines()
        self.assertTrue(set(source).issubset(packages))
        self.assertIn("torch==2.9.1", packages)
        self.assertIn("transformers==4.57.6", packages)

    def test_package_failure_stops_setup_before_model_download(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            python = root / "python"
            python.touch()
            with patch.multiple(addon, ROOT=root, MODEL=root / "model", PYTHON=python), patch.object(
                addon.shutil, "which", return_value="found"
            ), patch.object(
                addon.shutil, "disk_usage", return_value=SimpleNamespace(free=10**10)
            ), patch.object(
                addon.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "uv")
            ) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    addon.install()
                run.assert_called_once_with(
                    [
                        "uv",
                        "pip",
                        "install",
                        "--only-binary=:all:",
                        "--require-hashes",
                        "--python",
                        str(python),
                        "-r",
                        str(addon.LOCKFILE),
                    ],
                    check=True,
                )

    def test_windows_waits_for_child_and_propagates_exit_status(self):
        # Exercise the Windows branch on every host with a real child, including a partial trip export.
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "child script.py"
            result = script.with_suffix(".json")
            script.write_text(
                "import json, pathlib, sys\n"
                "pathlib.Path(__file__).with_suffix('.json').write_text(json.dumps(sys.argv[1:]))\n"
                "sys.exit(int(sys.argv[-1]))\n"
            )
            args = SimpleNamespace(command="index", batch_size=16, ai=True)
            for code in (0, 3, 7):
                argv = ["index", "footage path with spaces", str(code)]
                with self.subTest(code=code), patch.multiple(
                    addon, os=SimpleNamespace(name="nt"), ROOT=script.parent, PYTHON=Path(sys.executable)
                ), patch.object(addon, "ready", return_value=True), patch.object(
                    sys, "argv", ["dashcam.py", *argv]
                ), self.assertRaises(SystemExit) as exit_info:
                    addon.configure(args, script)
                self.assertEqual(exit_info.exception.code, code)
                self.assertEqual(json.loads(result.read_text()), argv)
