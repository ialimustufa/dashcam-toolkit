"""Exercise the installer without touching real agent folders or downloading anything."""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from dashcam_core import addon, app


class TestClipOffer(unittest.TestCase):
    def test_only_explicit_yes_installs_and_enables(self):
        with tempfile.TemporaryDirectory() as folder:
            enabled = Path(folder) / "enabled"
            for answer in ("", "n", "maybe", "Y", " yes "):
                with self.subTest(answer=answer):
                    enabled.unlink(missing_ok=True)
                    accepted = answer.strip().lower() in ("y", "yes")
                    output = io.StringIO()
                    with patch.object(addon, "ENABLED", enabled), patch.object(
                        addon, "ready", side_effect=[False, True, True]
                    ), patch.object(addon, "install") as install, patch.object(
                        sys.stdin, "isatty", return_value=True
                    ), patch("builtins.input", return_value=answer), redirect_stdout(output):
                        self.assertEqual(app.main(["setup-ai", "--prompt"]), 0)
                    self.assertEqual(install.call_count, int(accepted))
                    self.assertEqual(enabled.exists(), accepted)
                    for amount in ("1.1 GB", "603 MB", "3 GB"):
                        self.assertIn(amount, output.getvalue())

    def test_update_leaves_disabled_model_disabled(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(
            addon, "ENABLED", Path(folder) / "enabled"
        ), patch.object(addon, "ready", return_value=True), patch.object(addon, "install") as install, patch(
            "builtins.input"
        ) as answer, redirect_stdout(io.StringIO()):
            self.assertEqual(app.main(["setup-ai", "--prompt"]), 0)
            answer.assert_not_called()
            install.assert_not_called()
            self.assertFalse(addon.ENABLED.exists())


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "needs Bash and a POSIX terminal")
class TestInstaller(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "test home"
        self.home.mkdir()
        self.env = dict(
            os.environ, HOME=str(self.home), PATH=str(self.home) + os.pathsep + os.environ["PATH"]
        )
        self.env.pop("CI", None)
        self.entry = self.home / ".agents/skills/dashcam-toolkit/scripts/dashcam.py"
        self.args = ["bash", "-s", "--", "--from", str(ROOT), "--agent", "codex", "--agent", "cursor"]
        self.script = (ROOT / "install.sh").read_bytes()
        # Stop an accepted offer at the first external dependency, before any network access.
        uv = self.home / "uv"
        uv.write_text('#!/bin/sh\necho uv >> "$HOME/calls"\nexit 1\n')
        uv.chmod(0o700)

    def run_installer(self, *args):
        return subprocess.run(
            [*self.args, *args], input=self.script, env=self.env, cwd=ROOT, capture_output=True, timeout=15
        )

    def test_with_ai_uses_local_source_when_agent_folder_is_skipped(self):
        # Record exactly which script would run, without installing a model.
        python = self.home / "python3"
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$HOME/calls"\n')
        python.chmod(0o700)
        calls = self.home / "calls"
        link = self.entry.parents[1]
        link.parent.mkdir(parents=True)
        managed = self.home / "managed"
        managed.mkdir()
        link.symlink_to(managed)
        clone = self.home / ".cursor/skills/dashcam-toolkit/.git"
        clone.mkdir(parents=True)
        for agent in ("codex", "cursor"):
            with self.subTest(agent=agent):
                self.args = ["bash", "-s", "--", "--from", str(ROOT), "--agent", agent]
                result = self.run_installer("--with-ai")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(calls.exists(), result.stdout)
                self.assertEqual(
                    calls.read_text().splitlines(),
                    [str(ROOT / "scripts/dashcam.py"), "setup-ai", "--install"],
                )
                calls.unlink()
        self.assertTrue(link.is_symlink())
        self.assertTrue(clone.is_dir())

    def test_with_ai_rejects_temporary_download_when_no_copy_installed(self):
        # Simulate curl | bash from a local archive, with no network access.
        (self.entry.parents[1] / ".git").mkdir(parents=True)
        curl = self.home / "curl"
        curl.write_text('#!/bin/sh\nexec tar -czf - -C "$HOME" source\n')
        curl.chmod(0o700)
        source = self.home / "source"
        (source / "scripts").mkdir(parents=True)
        (source / "SKILL.md").touch()
        (source / "scripts/dashcam.py").write_text("raise SystemExit('unexpected execution')")
        self.args = ["bash", "-s", "--", "--agent", "codex"]
        # Even inside a checkout, a piped installer has no local source without --from.
        skipped = self.run_installer("--no-ai")
        self.assertEqual(skipped.returncode, 0)
        self.assertIn(b"Downloading", skipped.stdout)
        result = self.run_installer("--with-ai")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn(b"CLIP", result.stderr)
        self.assertIn(b"--from", result.stderr)
        self.assertNotIn(b"unexpected execution", result.stderr)

    def test_noninteractive_flags_and_failure_preserve_core(self):
        for flags in [(), ("--no-ai",), ("--dry-run", "--with-ai"), ("--list",)]:
            self.assertEqual(self.run_installer(*flags).returncode, 0)
        self.assertEqual(self.run_installer("--with-ai", "--no-ai").returncode, 2)
        self.assertFalse((self.home / "calls").exists())
        result = self.run_installer("--with-ai")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.entry.is_file())
        self.assertTrue((self.entry.parent / "dashcam_core/ai-requirements.txt").is_file())
        self.assertIn(b"standard toolkit is still installed", result.stderr)
        self.assertEqual((self.home / "calls").read_text(), "uv\n")
        self.assertEqual(self.run_installer("--uninstall").returncode, 0)
        self.assertFalse(self.entry.exists())

    def test_piped_answer_cannot_enable_clip(self):
        self.assertEqual(self.run_installer("--no-ai").returncode, 0)
        result = subprocess.run(
            [sys.executable, self.entry, "setup-ai", "--prompt"],
            env=self.env,
            input=b"yes\n",
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"Skipped CLIP", result.stdout)
        self.assertFalse((self.home / "calls").exists())
