"""Discover, probe and encode media with FFmpeg and FFprobe."""

from __future__ import annotations

import json
import platform
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from .common import die, info


def install_hint() -> str:
    system = platform.system()
    if system == "Darwin":
        return "brew install ffmpeg" + (
            "" if shutil.which("brew") else "   (install Homebrew first: https://brew.sh)"
        )
    if system == "Linux":
        for tool, cmd in (
            ("apt-get", "sudo apt install ffmpeg"),
            ("dnf", "sudo dnf install ffmpeg   (from RPM Fusion)"),
            ("pacman", "sudo pacman -S ffmpeg"),
        ):
            if shutil.which(tool):
                return cmd
        return "install the 'ffmpeg' package with your package manager"
    if system == "Windows" or "MINGW" in system or "MSYS" in system or "CYGWIN" in system:
        return "winget install Gyan.FFmpeg   (then open a new terminal)"
    return "see https://ffmpeg.org/download.html"


def require_ffmpeg() -> None:
    missing = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if missing:
        die(
            f"this needs ffmpeg and ffprobe, but {' and '.join(missing)} wasn't found.\n"
            f"Install with:  {install_hint()}\nThen check with:  ffmpeg -version"
        )


def run_ffmpeg(args: List[str], *, progress_duration: float = 0) -> Tuple[bool, str]:
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + args
    if not progress_duration:
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r.returncode == 0, r.stderr.strip()

    # Read progress as it arrives. Keep errors separate so a full stderr pipe can't stall encoding.
    cmd[1:1] = ["-nostats", "-progress", "pipe:1"]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=errors, text=True
    ) as proc:
        last = 0
        try:
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key != "out_time_us" or not value.isdigit():
                    continue
                percent = int(int(value) / (progress_duration * 10_000))
                if last + 10 <= percent < 100:
                    info(f"    {percent}% encoded")
                    last = percent
            proc.wait()
        except BaseException:
            proc.kill()
            raise
        errors.seek(0)
        return proc.returncode == 0, errors.read().decode(errors="replace").strip()


def probe(path: Path) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return {}
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def media_duration(path: Path) -> float:
    try:
        return float(probe(path).get("format", {}).get("duration", 0) or 0)
    except ValueError:
        return 0.0


def audio_count(path: Path) -> int:
    return sum(1 for s in probe(path).get("streams", []) if s.get("codec_type") == "audio")


_ENCODERS: Optional[str] = None


def has_encoder(name: str) -> bool:
    global _ENCODERS
    if _ENCODERS is None:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
        _ENCODERS = r.stdout
    return re.search(rf"\s{re.escape(name)}\s", _ENCODERS) is not None


def concat_escape(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "'\\''") + "'"


_HWACCEL: Optional[List[str]] = None


def hwaccel_args() -> List[str]:
    """Hardware video decoding where it's available (macOS VideoToolbox), else nothing."""
    global _HWACCEL
    if _HWACCEL is None:
        found: List[str] = []
        if platform.system() == "Darwin":
            r = subprocess.run(["ffmpeg", "-hide_banner", "-hwaccels"], capture_output=True, text=True)
            if "videotoolbox" in r.stdout:
                found = ["-hwaccel", "videotoolbox"]
        _HWACCEL = found  # set once it's known: worker threads asking meanwhile probe too, never get []
    return _HWACCEL


def film_encoder(final: bool) -> List[str]:
    """Intermediate pieces are near-lossless and fast; the final film is a normal, widely playable H.264."""
    if has_encoder("libx264"):
        if final:
            return [
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "22",
                "-maxrate",
                "8M",
                "-bufsize",
                "16M",
                "-profile:v",
                "high",
                "-pix_fmt",
                "yuv420p",
            ]
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p"]
    if final and has_encoder("h264_videotoolbox"):
        return ["-c:v", "h264_videotoolbox", "-b:v", "8M", "-pix_fmt", "yuv420p"]
    return ["-c:v", "mpeg4", "-q:v", "2" if final else "1", "-pix_fmt", "yuv420p"]


FILM_FPS = 30


def frame_filter(src_w: int, src_h: int, out_w: int, out_h: int, keep_stamp: bool) -> str:
    """Crop the camera picture to the film's frame and scale it.

    Unless keep_stamp, the bottom tenth is left out: that's where dashcams print the time, speed and GPS position
    (and the bonnet). From a 4:3 camera the 16:9 frame then loses sky, not road.
    """
    usable = src_h if keep_stamp else int(src_h * 0.9)
    target = out_w / out_h
    if src_w / usable >= target:  # usable area is wider than the frame: trim the sides
        ch, cw = usable, int(usable * target)
    else:  # taller: keep the full width, sit the frame on the road
        cw, ch = src_w, int(src_w / target)
    cw, ch = cw // 2 * 2, ch // 2 * 2
    x, y = (src_w - cw) // 2, usable - ch
    if (cw, ch) == (src_w, src_h):
        return f"scale={out_w}:{out_h}"
    return f"crop={cw}:{ch}:{x}:{y},scale={out_w}:{out_h}"


def encode(args):
    """Run a file-producing command, propagating encoder failures to the export workflow."""
    ok, message = run_ffmpeg(args)
    if not ok:
        raise ValueError(message[-500:])
