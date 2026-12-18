#!/usr/bin/env python3
"""
dashcam: a toolkit for dashcam footage.

    dashcam.py doctor                      check that ffmpeg is installed
    dashcam.py scan    PATH...             what's in a folder or SD card
    dashcam.py import  SOURCE DEST         copy an SD card into a library, verified
    dashcam.py trips   PATH...             one video per drive (lossless)
    dashcam.py moment  PATH... --at TIME   cut the clip around a moment (lossless)
    dashcam.py events  PATH...             list (and collect) emergency clips
    dashcam.py pack    PATH... --at TIME   evidence pack for an incident
    dashcam.py privacy PATH...             remove audio / GPS / location, blur the stamp
    dashcam.py log     PATH...             drive log with distance and speed
    dashcam.py nearmiss PATH...            find hard braking, acceleration and sharp turns
    dashcam.py sheet   PATH...             contact sheets of frames, for finding moments by eye
    dashcam.py replay  PATH...             a page per drive: video, map and speed chart in sync
    dashcam.py film    PATH...             a short road-trip film: timelapse, real-time moments, route
    dashcam.py social  PATH...             a vertical video for Reels, Shorts and TikTok, with gauges and a map
    dashcam.py trails  PATH...             night traffic as light trails: a long-exposure photo and videos
    dashcam.py remember PATH...            road memory: each drive's contact sheets, GPS track and notes
    dashcam.py recall  WORDS...            search road memory for what was seen
    dashcam.py health  PATH...             check the card: gaps, damaged clips, clock, hours it holds

Run `dashcam.py <command> --help` for the options of each command.
Needs Python 3.8+ and ffmpeg/ffprobe. No other dependencies.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import datetime as dt
import hashlib
import json
import math
import os
import platform
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

__version__ = "1.3.2"

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".ts", ".mts", ".m2ts", ".avi"}
OUTPUT_DIR_NAME = "dashcam-output"   # default output folder; never scanned as footage
OUTPUT_MARKER = ".dashcam-output"    # marker file placed in every output folder we create
CAMERA_ORDER = {"front": 0, "rear": 1, "interior": 2, "unknown": 3}
CHUNK = 4 * 1024 * 1024


# --------------------------------------------------------------------------- output helpers

def info(msg: str = "") -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"warning: {msg}", file=sys.stderr, flush=True)


def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr, flush=True)
    sys.exit(code)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_dur(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 10 and seconds % 60:
        return f"{minutes} min {seconds % 60} s"
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def fmt_time(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def file_stamp(t: dt.datetime, seconds: bool = True) -> str:
    return t.strftime("%Y-%m-%d_%H-%M-%S" if seconds else "%Y-%m-%d_%H-%M")


def dms(value: float, pos: str, neg: str) -> str:
    """Degrees and decimal minutes, like the dashcam's own stamp: 0°7.476'W."""
    hemi = pos if value >= 0 else neg
    value = abs(value)
    deg = int(value)
    return f"{deg}°{(value - deg) * 60:.3f}'{hemi}"


def maps_link(lat: float, lon: float) -> str:
    return f"https://maps.google.com/?q={lat:.6f},{lon:.6f}"


def ensure_output_dir(path: Path) -> Path:
    """Create an output folder and mark it, so `scan` never treats our own output as footage."""
    path.mkdir(parents=True, exist_ok=True)
    anchor = next((p for p in [path, *path.parents] if p.name == OUTPUT_DIR_NAME), path)
    marker = anchor / OUTPUT_MARKER
    if not marker.exists():
        try:
            marker.write_text("Created by dashcam-toolkit. Folders with this file are not scanned as footage.\n")
        except OSError:
            pass
    return path


def default_out(paths: Sequence[Path], sub: str) -> Path:
    base = (paths[0] if paths[0].is_dir() else paths[0].parent).resolve()
    # Working on our own output (e.g. making a private copy of a moment): stay in that dashcam-output folder.
    existing = next((p for p in [base, *base.parents] if p.name == OUTPUT_DIR_NAME), None)
    return (existing or base / OUTPUT_DIR_NAME) / sub


# --------------------------------------------------------------------------- ffmpeg helpers

def install_hint() -> str:
    system = platform.system()
    if system == "Darwin":
        return "brew install ffmpeg" + ("" if shutil.which("brew") else "   (install Homebrew first: https://brew.sh)")
    if system == "Linux":
        for tool, cmd in (("apt-get", "sudo apt install ffmpeg"), ("dnf", "sudo dnf install ffmpeg   (from RPM Fusion)"),
                          ("pacman", "sudo pacman -S ffmpeg")):
            if shutil.which(tool):
                return cmd
        return "install the 'ffmpeg' package with your package manager"
    if system == "Windows" or "MINGW" in system or "MSYS" in system or "CYGWIN" in system:
        return "winget install Gyan.FFmpeg   (then open a new terminal)"
    return "see https://ffmpeg.org/download.html"


def require_ffmpeg() -> None:
    missing = [t for t in ("ffmpeg", "ffprobe") if not shutil.which(t)]
    if missing:
        die(f"this needs ffmpeg and ffprobe, but {' and '.join(missing)} wasn't found.\n"
            f"Install with:  {install_hint()}\nThen check with:  ffmpeg -version")


def run_ffmpeg(args: List[str], *, progress_duration: float = 0) -> Tuple[bool, str]:
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + args
    if not progress_duration:
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r.returncode == 0, r.stderr.strip()

    # Read progress as it arrives. Keep errors separate so a full stderr pipe can't stall encoding.
    cmd[1:1] = ["-nostats", "-progress", "pipe:1"]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=errors, text=True) as proc:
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
    r = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True)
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


# --------------------------------------------------------------------------- hashing / copying

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def publish_new(tmp: Path, dst: Path) -> None:
    """Claim a new name even on drives without hard links. Never replace an existing file."""
    dst.touch(exist_ok=False)
    try:
        os.replace(tmp, dst)
    except OSError:
        dst.unlink(missing_ok=True)
        raise


def lock_copy(f) -> bool:
    """Hold a copy until publication. Windows already prevents deleting an open file."""
    if os.name == "nt":
        return True
    import fcntl
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def cleanup_copies(folder: Path) -> None:
    """Remove copies and privacy exports an interrupted run left behind, unless a running one holds them."""
    for path in folder.glob(".dashcam-copy-*.partial"):
        if not re.fullmatch(r"\.dashcam-copy-[a-z0-9_]{8}\.partial", path.name):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            if os.name == "nt":
                path.unlink()   # fails while another process is copying
            else:
                with path.open("rb") as f:
                    if not lock_copy(f):
                        continue
                    path.unlink()
            info(f"  removed interrupted copy  {path}")
        except OSError:
            continue
    for path in folder.glob(".privacy-*"):
        if not re.fullmatch(r"\.privacy-[a-z0-9_]{8}", path.name) or path.is_symlink() or not path.is_dir():
            continue
        lock = path / ".lock"
        try:
            if os.name == "nt":
                lock.unlink()   # fails while the export that made it is running
            else:
                with lock.open("rb") as f:
                    if not lock_copy(f):
                        continue
            shutil.rmtree(path)
            info(f"  removed interrupted export  {path}")
        except OSError:
            continue


def verified_copy(src: Path, dst: Path, *, exclusive: bool = False) -> Tuple[bool, str]:
    """Copy src to dst through a temp file, then re-read the copy and compare SHA-256.
    Returns (ok, sha256-of-source)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    h = hashlib.sha256()
    try:
        with open(src, "rb") as fin, tempfile.NamedTemporaryFile(
                dir=dst.parent, prefix=".dashcam-copy-", suffix=".partial", delete=False) as fout:
            tmp = Path(fout.name)
            lock_copy(fout)  # on filesystems without locks cleanup also leaves the file alone
            while True:
                block = fin.read(CHUNK)
                if not block:
                    break
                h.update(block)
                fout.write(block)
            fout.flush()
            os.fsync(fout.fileno())
            src_hash = h.hexdigest()
            if sha256_file(tmp) != src_hash:
                return False, src_hash
            if os.name == "nt":
                fout.close()  # Windows requires a closed handle for rename
            shutil.copystat(src, tmp)
            if exclusive:
                publish_new(tmp, dst)
            else:
                os.replace(tmp, dst)
            return True, src_hash
    except OSError as e:
        warn(f"copy failed for {src.name}: {e}")
        return False, ""
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def copy_name(c: Clip, group: Sequence[Clip]) -> str:
    """The clip's file name, made unique among the clips copied together: some cameras name front and rear
    files alike and tell them apart only by folder. The camera goes in front, then a number if that's not enough
    (two folders the tool can't tell apart are both the "unknown" camera)."""
    same = [o for o in group if o.path.name == c.path.name]
    if len(same) == 1:
        return c.path.name
    n = [o for o in same if o.camera == c.camera].index(c) + 1
    return f"{c.camera}_{c.path.stem}{f'-{n}' if n > 1 else ''}{c.path.suffix}"


def append_checksums(sums_file: Path, entries: List[Tuple[str, str]]) -> None:
    """Append 'hash  relative/path' lines (shasum -a 256 -c compatible), skipping duplicates."""
    existing = set()
    if sums_file.exists():
        existing = {line.strip() for line in sums_file.read_text(encoding="utf-8").splitlines() if line.strip()}
    with open(sums_file, "a", encoding="utf-8") as f:
        for digest, rel in entries:
            line = f"{digest}  {rel}"
            if line not in existing:
                f.write(line + "\n")
                existing.add(line)


# --------------------------------------------------------------------------- clips & camera profiles

CAMERA_LETTERS = {"F": "front", "B": "rear", "R": "rear", "I": "interior"}

# Filename patterns per brand. 70mai is tested on real footage; the others follow the makers'
# documented naming and are best-effort until tested with sample files.
PROFILES: List[Tuple[str, "re.Pattern[str]"]] = [
    # 70mai: NO20261119-165401-000825F.MP4, EV20261110-101253-000276B.MP4
    ("70mai", re.compile(r"^(?P<kind>[A-Z]{2})(?P<date>\d{8})-(?P<time>\d{6})-(?P<seq>\d+)(?P<cam>[FBRI])?$", re.I)),
    # BlackVue: 20261119_165401_NF.mp4 (N normal, E event, P parking, M manual; F/R/I camera)
    ("blackvue", re.compile(r"^(?P<date>\d{8})_(?P<time>\d{6})_(?P<kind>[A-Z])(?P<cam>[FRI])(?:[LS])?$", re.I)),
    # Viofo: 2026_1119_165401_0001F.MP4
    ("viofo", re.compile(r"^(?P<y>\d{4})_(?P<md>\d{4})_(?P<time>\d{6})_(?P<seq>\d+)(?P<kind>[A-Z]?)(?P<cam>[FRI])$", re.I)),
    # Nextbase: 261119_165401_001_FH.MP4
    ("nextbase", re.compile(r"^(?P<yymmdd>\d{6})_(?P<time>\d{6})_(?P<seq>\d+)_(?P<cam>[FR])(?P<q>[HL]?)$", re.I)),
]
KIND_CODES = {
    "70mai": {"NO": "normal", "EV": "event", "PA": "parking"},       # NO and EV verified on real footage
    "blackvue": {"N": "normal", "E": "event", "M": "event", "P": "parking"},
}
GENERIC_TIME = re.compile(r"(?P<y>20\d{2})[-_]?(?P<mo>\d{2})[-_]?(?P<d>\d{2})[-_ T]?(?P<h>\d{2})[-_:.]?(?P<mi>\d{2})[-_:.]?(?P<s>\d{2})")
FOLDER_KIND = {
    "event": "event", "events": "event", "emr": "event", "emergency": "event", "lock": "event", "locked": "event",
    "ro": "event", "protected": "event", "manual": "event", "sos": "event",
    "parking": "parking", "park": "parking",
    "normal": "normal", "loop": "normal", "no": "normal", "video": "normal", "movie": "normal",
}
FOLDER_CAMERA = {"front": "front", "f": "front", "back": "rear", "rear": "rear", "b": "rear", "r": "rear",
                 "inside": "interior", "interior": "interior", "cabin": "interior", "inner": "interior"}

# 70mai emergency clips are named after the moment the camera was triggered; the recording
# starts 5-6 seconds earlier (measured against the on-screen clock of real 70mai footage).
# 5.5 s puts the start within half a second. File times can't be used instead: SD cards (FAT)
# store them in 2-second steps. Normal clips start 0.2-1.2 s after their name time (also measured),
# so times in this toolkit are good to about a second.
EVENT_PREROLL_70MAI = 5.5


def _mk_time(date8: str, time6: str) -> Optional[dt.datetime]:
    try:
        return dt.datetime.strptime(date8 + time6, "%Y%m%d%H%M%S")
    except ValueError:
        return None


@dataclass
class Clip:
    path: Path
    name_time: Optional[dt.datetime]
    camera: str
    kind: str
    profile: str
    seq: Optional[int] = None
    _probe: Optional[dict] = None
    _start: Optional[dt.datetime] = None
    time_source: str = ""

    # -- media info (lazy, via ffprobe) --
    @property
    def meta(self) -> dict:
        if self._probe is None:
            self._probe = probe(self.path)
        return self._probe

    @property
    def ok(self) -> bool:
        return bool(self.meta) and self.duration > 0 and self.video is not None

    @property
    def video(self) -> Optional[dict]:
        return next((s for s in self.meta.get("streams", []) if s.get("codec_type") == "video"
                     and not s.get("disposition", {}).get("attached_pic")), None)

    @property
    def audio(self) -> Optional[dict]:
        return next((s for s in self.meta.get("streams", []) if s.get("codec_type") == "audio"), None)

    @property
    def duration(self) -> float:
        try:
            return float(self.meta.get("format", {}).get("duration", 0) or 0)
        except ValueError:
            return 0.0

    @property
    def size(self) -> int:
        return self.path.stat().st_size

    @property
    def fps(self) -> float:
        v = self.video or {}
        for key in ("r_frame_rate", "avg_frame_rate"):
            num, _, den = str(v.get(key, "0/1")).partition("/")
            try:
                val = float(num) / float(den or 1)
            except (ValueError, ZeroDivisionError):
                continue
            if 0 < val < 1000:
                return val
        return 30.0

    @property
    def vcodec(self) -> str:
        return (self.video or {}).get("codec_name", "?")

    @property
    def resolution(self) -> str:
        v = self.video or {}
        return f"{v.get('width', '?')}x{v.get('height', '?')}"

    def compat_key(self, with_audio: bool) -> tuple:
        v = self.video or {}
        key = (v.get("codec_name"), v.get("width"), v.get("height"), round(self.fps, 3), v.get("pix_fmt"))
        if with_audio:
            a = self.audio or {}
            key += (a.get("codec_name"), a.get("sample_rate"), a.get("channels"))
        return key

    # -- timing --
    @property
    def start(self) -> dt.datetime:
        if self._start is None:
            self._start, self.time_source = self._resolve_start()
        return self._start

    @property
    def end(self) -> dt.datetime:
        return self.start + dt.timedelta(seconds=self.duration)

    @property
    def trigger(self) -> dt.datetime:
        """For emergency clips: the moment the camera was triggered (if the name says so)."""
        return self.name_time or self.start

    def _resolve_start(self) -> Tuple[dt.datetime, str]:
        mtime = dt.datetime.fromtimestamp(self.path.stat().st_mtime)
        if self.name_time:
            if self.profile == "70mai" and self.kind == "event":
                return self.name_time - dt.timedelta(seconds=EVENT_PREROLL_70MAI), "file name (emergency clip pre-roll)"
            return self.name_time, "file name"
        created = self.meta.get("format", {}).get("tags", {}).get("creation_time")
        if created:
            try:
                t = dt.datetime.fromisoformat(created.replace("Z", "+00:00"))
                if t.tzinfo:
                    t = t.astimezone().replace(tzinfo=None)
                if t.year > 2005:
                    return t.replace(microsecond=0), "video metadata"
            except ValueError:
                pass
        return (mtime - dt.timedelta(seconds=self.duration)).replace(microsecond=0), "file modified time"


def parse_clip(path: Path) -> Clip:
    stem = path.stem
    name_time = None
    camera = "unknown"
    kind = ""
    code = ""
    profile = "generic"
    seq = None
    for name, rx in PROFILES:
        m = rx.match(stem)
        if not m:
            continue
        g = m.groupdict()
        if name == "viofo":
            t = _mk_time(g["y"] + g["md"], g["time"])
        elif name == "nextbase":
            t = _mk_time("20" + g["yymmdd"], g["time"])
        else:
            t = _mk_time(g["date"], g["time"])
        if t is None:
            continue
        name_time, profile = t, name
        if g.get("cam"):
            camera = CAMERA_LETTERS.get(g["cam"].upper(), "unknown")
        if g.get("seq"):
            seq = int(g["seq"])
        code = (g.get("kind") or "").upper()
        kind = KIND_CODES.get(name, {}).get(code, "normal" if code == "" else "")
        break
    if name_time is None:
        m = GENERIC_TIME.search(stem)
        if m:
            try:
                name_time = dt.datetime(*(int(m.group(k)) for k in ("y", "mo", "d", "h", "mi", "s")))
            except ValueError:
                name_time = None
    # Folder names fill in what the file name didn't say (e.g. Normal/Front, Events/Back, RO/).
    for part in reversed(path.parent.parts[-3:]):
        p = part.lower()
        if not kind and p in FOLDER_KIND:
            kind = FOLDER_KIND[p]
        if camera == "unknown" and p in FOLDER_CAMERA:
            camera = FOLDER_CAMERA[p]
    if not kind:
        # A type code we don't know (e.g. a new 70mai prefix) shouldn't be mistaken for normal recording.
        kind = "other" if code else "normal"
    return Clip(path=path, name_time=name_time, camera=camera, kind=kind, profile=profile, seq=seq)


def iter_videos(path: Path) -> List[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() in VIDEO_EXTS else []
    found = []
    for dirpath, dirnames, filenames in os.walk(path):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d != OUTPUT_DIR_NAME
                             and not (Path(dirpath) / d / OUTPUT_MARKER).exists())
        for fn in sorted(filenames):
            if fn.startswith(".") or Path(fn).suffix.lower() not in VIDEO_EXTS:
                continue
            found.append(Path(dirpath) / fn)
    return found


def scan(paths: Sequence[Path], quiet: bool = False) -> Tuple[List[Clip], List[Clip]]:
    """Return (good clips sorted by time, broken clips)."""
    clips: List[Clip] = []
    for p in paths:
        if not p.exists():
            die(f"not found: {p}")
        clips += [parse_clip(f) for f in iter_videos(p)]
    # ffprobe every clip in parallel; dashcam folders can hold hundreds of files.
    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
        list(pool.map(lambda c: c.meta, clips))
    good = [c for c in clips if c.ok]
    broken = [c for c in clips if not c.ok]
    if broken and not quiet:
        warn(f"{len(broken)} file(s) couldn't be read and were skipped (often the last clip before the "
             f"power was cut): " + ", ".join(c.path.name for c in broken[:5]) + (" ..." if len(broken) > 5 else ""))
    good.sort(key=lambda c: (c.start, CAMERA_ORDER.get(c.camera, 9), c.path.name))
    return good, broken


# --------------------------------------------------------------------------- GPS (70mai / Novatek "freeGPS")

@dataclass
class GpsPoint:
    time: dt.datetime
    lat: float
    lon: float
    speed_kmh: float
    heading: float
    alt_m: float


_GPS_CACHE: Dict[Path, Optional[List[GpsPoint]]] = {}


def _boxes(f, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        head = f.read(8)
        if len(head) < 8:
            return
        size, typ = struct.unpack(">I4s", head)
        hlen = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            hlen = 16
        elif size == 0:
            size = end - pos
        if size < hlen:
            return
        yield typ, pos, size, hlen
        pos += size


def _nmea_to_deg(raw: int) -> float:
    v = abs(raw) / 1e5            # ddmm.mmmmm
    deg = int(v // 100)
    value = deg + (v - deg * 100) / 60
    return -value if raw < 0 else value


def read_gps(clip: Clip) -> Optional[List[GpsPoint]]:
    """GPS track at about 1 point per second, or None if the file has no readable GPS.

    70mai cameras store one 16 KB 'freeGPS' block per video frame inside the media data, indexed
    by a 'gps ' box in the moov box. The values change once per second. Layout (little-endian,
    offsets within a block): 0x1e status ('A' = fix), 0x1f latitude and 0x23 longitude
    (NMEA ddmm.mmmmm x 100000), 0x27 heading (degrees), 0x2b speed (km/h), 0x2f altitude (m).
    There is no timestamp, so time = clip start + frame number / fps.
    """
    if clip.path in _GPS_CACHE:
        return _GPS_CACHE[clip.path]
    points: Optional[List[GpsPoint]] = None
    try:
        with open(clip.path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            moov = next(((p, s, h) for t, p, s, h in _boxes(f, 0, end) if t == b"moov"), None)
            gps = None
            if moov:
                gps = next(((p, s, h) for t, p, s, h in _boxes(f, moov[0] + moov[2], moov[0] + moov[1])
                            if t == b"gps "), None)
            if gps:
                f.seek(gps[0] + gps[2])
                body = f.read(gps[1] - gps[2])
                entries = [struct.unpack(">II", body[i:i + 8]) for i in range(8, len(body) - 7, 8)]
                entries = [e for e in entries if e[1] >= 0x34]
                if entries:
                    step = max(1, int(round(clip.fps)))
                    points = []
                    for i in range(0, len(entries), step):
                        off, _ = entries[i]
                        f.seek(off)
                        b = f.read(0x34)
                        if len(b) < 0x34 or b[4:12] != b"freeGPS ":
                            continue
                        if b[0x1e:0x1f] != b"A":        # no satellite fix at this moment
                            continue
                        lat_raw, lon_raw = struct.unpack_from("<ii", b, 0x1f)
                        heading, speed, alt = struct.unpack_from("<iii", b, 0x27)
                        lat, lon = _nmea_to_deg(lat_raw), _nmea_to_deg(lon_raw)
                        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= speed < 400):
                            points = None          # not the layout we know; don't guess
                            break
                        points.append(GpsPoint(clip.start + dt.timedelta(seconds=i / clip.fps),
                                               lat, lon, float(speed), float(heading % 360), float(alt)))
    except (OSError, struct.error):
        points = None
    _GPS_CACHE[clip.path] = points
    return points


def gps_for_window(clips: Sequence[Clip], start: dt.datetime, end: dt.datetime) -> List[GpsPoint]:
    pts: Dict[dt.datetime, GpsPoint] = {}
    for c in clips:
        if c.end < start or c.start > end:
            continue
        for p in read_gps(c) or []:
            if start <= p.time <= end:
                pts.setdefault(p.time.replace(microsecond=0), p)
    return [pts[k] for k in sorted(pts)]


def speed_range(speeds: Sequence[float], sep: str) -> str:
    lo, hi = round(min(speeds)), round(max(speeds))
    return f"{lo} km/h" if lo == hi else f"{lo}{sep}{hi} km/h"


def haversine_km(a: GpsPoint, b: GpsPoint) -> float:
    r = 6371.0088
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def track_distance_km(points: Sequence[GpsPoint]) -> float:
    total = 0.0
    for a, b in zip(points, points[1:]):
        secs = (b.time - a.time).total_seconds()
        if secs <= 0 or secs > 30:
            continue
        d = haversine_km(a, b)
        if d / (secs / 3600) > 300:      # GPS glitch, not a real jump
            continue
        total += d
    return total


def write_gpx(points: Sequence[GpsPoint], path: Path, name: str) -> None:
    """GPX 1.0 (has <speed> and <course>). Times are converted from this computer's time zone to UTC."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<gpx version="1.0" creator="dashcam-toolkit" xmlns="http://www.topografix.com/GPX/1/0">',
             f"  <trk><name>{name}</name><trkseg>"]
    for p in points:
        utc = p.time.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f'    <trkpt lat="{p.lat:.6f}" lon="{p.lon:.6f}"><ele>{p.alt_m:.0f}</ele><time>{utc}</time>'
                     f"<course>{p.heading:.0f}</course><speed>{p.speed_kmh / 3.6:.2f}</speed></trkpt>")
    lines += ["  </trkseg></trk>", "</gpx>", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------- trips

@dataclass
class Trip:
    index: int
    clips: List[Clip]

    @property
    def start(self) -> dt.datetime:
        return min(c.start for c in self.clips)

    @property
    def end(self) -> dt.datetime:
        return max(c.end for c in self.clips)

    @property
    def duration(self) -> float:
        return (self.end - self.start).total_seconds()

    @property
    def cameras(self) -> List[str]:
        return sorted({c.camera for c in self.clips}, key=lambda k: CAMERA_ORDER.get(k, 9))

    def camera_clips(self, camera: str) -> List[Clip]:
        return sorted((c for c in self.clips if c.camera == camera), key=lambda c: c.start)

    @property
    def size(self) -> int:
        return sum(c.size for c in self.clips)

    def label(self) -> str:
        return f"{self.start:%Y-%m-%d %H:%M}-{self.end:%H:%M}"


def group_trips(clips: Sequence[Clip], gap_min: float, kinds: Sequence[str] = ("normal",)) -> List[Trip]:
    """Drives: runs of `kinds` clips with less than gap_min minutes between them.

    Emergency and parking clips that fill a hole in a drive's recording are added to it. Many cameras
    (70mai among them) stop the normal recording while they save an emergency clip, so without them a
    drive would skip the very moments the G-sensor caught."""
    pool = sorted((c for c in clips if c.kind in kinds), key=lambda c: c.start)
    trips: List[List[Clip]] = []
    current_end: Optional[dt.datetime] = None
    for c in pool:
        if current_end is None or (c.start - current_end).total_seconds() > gap_min * 60:
            trips.append([])
            current_end = c.end
        trips[-1].append(c)
        current_end = max(current_end, c.end)
    extra = [c for c in clips if c.kind not in kinds]
    for t in trips:
        t += fillers(t, extra)
    return [Trip(i + 1, t) for i, t in enumerate(trips)]


def fillers(drive: Sequence[Clip], extra: Sequence[Clip], reach: float = 2.0) -> List[Clip]:
    """The clips in `extra` that add at least a second of footage a drive's own clips don't have, for a
    camera of the drive, inside it or carrying straight on from its start or end (within `reach` s)."""
    found: List[Clip] = []
    for cam in {c.camera for c in drive}:
        mine = [c for c in drive if c.camera == cam]
        lo = min(c.start for c in mine) - dt.timedelta(seconds=reach)
        hi = max(c.end for c in mine) + dt.timedelta(seconds=reach)
        spans = [(c.start, c.end) for c in mine]
        for e in sorted((c for c in extra if c.camera == cam and c.end > lo and c.start < hi), key=lambda c: c.start):
            free = [(e.start, e.end)]
            for sp in spans:
                free = subtract(free, sp)
            if sum((b - a).total_seconds() for a, b in free) >= 1.0:
                found.append(e)
                spans.append((e.start, e.end))
    return found


def trip_gps(trip: Trip) -> List[GpsPoint]:
    for cam in trip.cameras:
        pts = gps_for_window(trip.camera_clips(cam), trip.start, trip.end)
        if pts:
            return pts
    return []


# --------------------------------------------------------------------------- telemetry subtitles

# Where each stretch of an output video came from: (offset in the output, real start time, seconds).
Timeline = List[Tuple[float, dt.datetime, float]]


def compass(heading: float) -> str:
    return ("N", "NE", "E", "SE", "S", "SW", "W", "NW")[int(((heading % 360) + 22.5) // 45) % 8]


def srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def telemetry_srt(timeline: Timeline, points: Sequence[GpsPoint],
                  notes: Sequence[Tuple[dt.datetime, dt.datetime, str]] = ()) -> str:
    """Subtitles showing the time, speed, heading and position, once a second, aligned to the video.
    `notes`: (from, to, text) shown as an extra first line during that time."""
    cues = []
    for off, abs0, dur in timeline:
        seg_end = abs0 + dt.timedelta(seconds=dur)
        seg = [p for p in points if abs0 <= p.time < seg_end]
        for i, p in enumerate(seg):
            rel = (p.time - abs0).total_seconds()
            nxt = (seg[i + 1].time - abs0).total_seconds() if i + 1 < len(seg) else dur
            end = min(nxt, rel + 1.5, dur)
            if end - rel < 0.05:
                continue
            text = (f"{p.time:%H:%M:%S}   {p.speed_kmh:.0f} km/h   {p.heading:.0f}° {compass(p.heading)}\n"
                    f"{p.lat:.5f}, {p.lon:.5f}")
            note = next((n for a, b, n in notes if a <= p.time <= b), "")
            if note:
                text = f"{note}\n{text}"
            cues.append((off + rel, off + end, text))
    return "".join(f"{n}\n{srt_time(a)} --> {srt_time(b)}\n{t}\n\n" for n, (a, b, t) in enumerate(cues, 1))


def subtitle_args(out: Path) -> List[str]:
    """Output options for a telemetry subtitle track in this container, or [] if it can't hold one."""
    suffix = out.suffix.lower()
    if suffix in (".mp4", ".mov", ".m4v"):
        codec = "mov_text"
    elif suffix == ".mkv":
        codec = "srt"
    else:
        return []
    return ["-c:s", codec, "-metadata:s:s:0", "language=eng", "-metadata:s:s:0", "title=Telemetry",
            "-metadata:s:s:0", "handler_name=Telemetry", "-disposition:s:0", "default"]


def add_telemetry(video: Path, ref: Clip, srt: str) -> bool:
    """Add a telemetry subtitle track to an existing video, copying everything else unchanged."""
    args = subtitle_args(video)
    if not args or not srt.strip():
        return False
    tmp = video.with_name(f".{video.stem}.telemetry{video.suffix}")
    with tempfile.TemporaryDirectory() as td:
        srt_path = Path(td) / "telemetry.srt"
        srt_path.write_text(srt, encoding="utf-8")
        ok, err = run_ffmpeg(["-i", str(video), "-i", str(srt_path), "-map", "0", "-map", "-0:s?", "-map", "1:0",
                              "-c", "copy"] + args + hevc_tag(ref, video) + [str(tmp)])
    if ok and abs(media_duration(tmp) - media_duration(video)) <= 1.0:
        os.replace(tmp, video)
        return True
    if tmp.exists():
        tmp.unlink()
    if not ok:
        warn(f"couldn't add the telemetry track: {err}")
    return False


def keyframe_before(clip: Clip, t: float) -> float:
    """Time of the keyframe at or before t: where a lossless cut starting at t really begins."""
    if t <= 0.05:
        return 0.0
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals",
                        f"{max(0.0, t - 4):.3f}%{t + 0.5:.3f}", "-show_entries", "packet=pts_time,flags",
                        "-of", "csv=p=0", str(clip.path)], capture_output=True, text=True)
    best = None
    for line in r.stdout.splitlines():
        parts = line.split(",")
        if len(parts) >= 2 and "K" in parts[1]:
            try:
                pt = float(parts[0])
            except ValueError:
                continue
            if pt <= t + 0.001 and (best is None or pt > best):
                best = pt
    return best if best is not None else t


# --------------------------------------------------------------------------- lossless joining / cutting

def hevc_tag(clip: Clip, out: Path) -> List[str]:
    if clip.vcodec == "hevc" and out.suffix.lower() in (".mp4", ".mov", ".m4v"):
        return ["-tag:v", "hvc1"]      # needed for QuickTime / Photos / iOS playback
    return []



def compatible_runs(clips: Sequence[Clip], with_audio: bool) -> List[List[Clip]]:
    runs: List[List[Clip]] = []
    for c in clips:
        if runs and runs[-1][-1].compat_key(with_audio) == c.compat_key(with_audio):
            runs[-1].append(c)
        else:
            runs.append([c])
    return runs


def extradata_hash(path: Path) -> str:
    """Fingerprint of the video's codec setup data (SPS/PPS etc.)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_data_hash", "sha256", "-select_streams", "v:0",
                        "-show_entries", "stream=extradata_hash", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return r.stdout.strip()


def concat_files(parts: Sequence[Path], ref: Optional[Clip], out: Path, mute: bool, expected: float,
                 srt: Optional[str] = None, faststart: bool = False) -> bool:
    """Join files losslessly with ffmpeg's concat demuxer; checks the result's length.
    `ref`: the camera's clip the parts came from (for the HEVC tag), or None for files this tool encoded.
    `srt`: optional telemetry subtitles to add as a subtitle track (the video is still copied as is).
    `faststart`: put the index at the front, so a browser can start playing before it has the whole file."""
    tmp_out = out.with_name(f".{out.name}.partial{out.suffix}")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as lst:
        lst.write("ffconcat version 1.0\n")
        for p in parts:
            lst.write(f"file {concat_escape(p)}\n")
        list_path = lst.name
    srt_path = None
    try:
        maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0?"])
        # By default the concat demuxer rewrites H.264 to repeat its setup data in every keyframe.
        # When every clip has identical setup data that isn't needed, so packets stay bit-identical.
        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
            same_setup = len(set(pool.map(extradata_hash, parts))) == 1
        demux = ["-f", "concat", "-safe", "0"] + (["-auto_convert", "0"] if same_setup else [])
        extra_in, extra_out = [], []
        if srt and subtitle_args(out):
            with tempfile.NamedTemporaryFile("w", suffix=".srt", delete=False, encoding="utf-8") as sf:
                sf.write(srt)
                srt_path = sf.name
            extra_in, extra_out = ["-i", srt_path], ["-map", "1:0"] + subtitle_args(out)
        ok, err = run_ffmpeg(demux + ["-i", list_path] + extra_in + maps + extra_out[:2] +
                             ["-c", "copy"] + extra_out[2:] + (hevc_tag(ref, out) if ref else []) +
                             (["-movflags", "+faststart"] if faststart else []) + [str(tmp_out)])
        if ok:
            got = media_duration(tmp_out)
            if abs(got - expected) > max(2.0, 0.01 * expected):
                ok, err = False, f"joined video is {got:.1f}s long, expected {expected:.1f}s"
        if ok and mute and audio_count(tmp_out):
            ok, err = False, "audio still present"
        if ok:
            os.replace(tmp_out, out)
            return True
        warn(err or "ffmpeg failed")
        return False
    finally:
        os.unlink(list_path)
        if srt_path:
            os.unlink(srt_path)
        if tmp_out.exists():
            tmp_out.unlink()


def cut_piece(clip: Clip, t0: float, t1: float, out: Path, mute: bool, pad: float = 1.0) -> bool:
    """Lossless cut. Starts at the keyframe at or before t0 (dashcams: every ~1 s); `pad` extra seconds at the end."""
    maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0?"])
    length = min(t1 - t0 + pad, clip.duration - t0)
    ok, err = run_ffmpeg(["-ss", f"{t0:.3f}", "-i", str(clip.path), "-t", f"{length:.3f}"] + maps +
                         ["-c", "copy", "-avoid_negative_ts", "make_zero"] + hevc_tag(clip, out) + [str(out)])
    if not ok:
        warn(err)
    return ok


SHARE_HEIGHT = 720


def encode_share(clip: Clip, t0: float, t1: float, out: Path) -> bool:
    """Re-encode part of a clip as H.264 that any browser plays: at most 720 pixels high, no audio, no GPS
    or other data tracks, no metadata. The cut is frame-accurate, so it starts exactly at t0.
    A light denoise first: sensor noise (worst at night) otherwise takes most of the bits. About 0.75 Mb/s
    for 5 MP night footage, a fifth of a plain encode, with the stamp still sharp."""
    vf = f"hqdn3d=2:1.5:6:4.5,scale=-2:'min({SHARE_HEIGHT},ih)':flags=lanczos,format=yuv420p"
    ok, err = run_ffmpeg(hwaccel_args() + ["-ss", f"{t0:.3f}", "-i", str(clip.path), "-t", f"{t1 - t0:.3f}",
                          "-map", "0:v:0", "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-tune", "film",
                          "-crf", "30", "-an", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1", str(out)])
    if not ok:
        warn(err)
    return ok


Pieces = List[Tuple["Clip", float, float]]


def coverage(clips: Sequence[Clip], ws: Optional[dt.datetime] = None, we: Optional[dt.datetime] = None) -> Pieces:
    """One camera's footage between ws and we (default: all of it) as non-overlapping (clip, from, to)
    pieces in time order. Normal recording is used whole; emergency and parking clips only fill what it
    lacks (on 70mai cameras the normal recording stops while an emergency clip is saved)."""
    rank = {"normal": 0, "event": 1, "parking": 2}
    pieces = []
    for c in clips:
        t0 = 0.0 if ws is None else max(0.0, (ws - c.start).total_seconds())
        t1 = c.duration if we is None else min(c.duration, (we - c.start).total_seconds())
        if t1 - t0 >= 0.5:
            pieces.append((c, t0, t1))
    pieces.sort(key=lambda x: (rank.get(x[0].kind, 3), x[0].start + dt.timedelta(seconds=x[1])))
    chosen: Pieces = []
    spans: List[Tuple[dt.datetime, dt.datetime]] = []
    for c, t0, t1 in pieces:
        free = [(c.start + dt.timedelta(seconds=t0), c.start + dt.timedelta(seconds=t1))]
        for sp in spans:
            free = subtract(free, sp)
        least = 0.5 if c.kind == "normal" else 1.0       # not worth cutting a sliver out of an emergency clip
        for a, b in free:
            if (b - a).total_seconds() >= least:
                chosen.append((c, (a - c.start).total_seconds(), (b - c.start).total_seconds()))
                spans.append((a, b))
    chosen.sort(key=lambda x: x[0].start + dt.timedelta(seconds=x[1]))
    return chosen


def extract_window(clips: Sequence[Clip], ws: dt.datetime, we: dt.datetime, out: Path,
                   mute: bool) -> Tuple[bool, float, List[Clip], Timeline]:
    """Cut [ws, we] out of one camera's clips (joining across clip boundaries).
    Returns (ok, seconds covered, source clips used, timeline of the result)."""
    chosen = coverage(clips, ws, we)
    if not chosen:
        return False, 0.0, [], []
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(f".{out.name}.partial{out.suffix}")
    timeline: Timeline = []
    if len(chosen) == 1:
        c, t0, t1 = chosen[0]
        ok = cut_piece(c, t0, t1, tmp_out, mute)
        if ok:
            timeline = [(0.0, c.start + dt.timedelta(seconds=keyframe_before(c, t0)), media_duration(tmp_out))]
    else:
        runs = compatible_runs([c for c, _, _ in chosen], with_audio=not mute)
        if len(runs) > 1:
            warn("the clips around this moment have different formats; using the longest matching part")
            best = max(runs, key=lambda r: sum(c.duration for c in r))
            chosen = [x for x in chosen if x[0] in best]
        with tempfile.TemporaryDirectory() as td:
            parts = []
            ok = True
            for k, (c, t0, t1) in enumerate(chosen):
                part = Path(td) / f"part{k}{out.suffix}"
                ok = ok and cut_piece(c, t0, t1, part, mute, pad=1.0 if k == len(chosen) - 1 else 0.0)
                parts.append(part)
            if ok:
                offset = 0.0
                for (c, t0, _), part in zip(chosen, parts):
                    d = media_duration(part)
                    timeline.append((offset, c.start + dt.timedelta(seconds=keyframe_before(c, t0)), d))
                    offset += d
                ok = concat_files(parts, chosen[0][0], tmp_out, mute, offset)
    if ok and tmp_out.exists():
        os.replace(tmp_out, out)
    elif tmp_out.exists():
        tmp_out.unlink()
    return ok, sum(t1 - t0 for _, t0, t1 in chosen), [c for c, _, _ in chosen], timeline


def snapshot(clip: Clip, offset: float, out: Path) -> bool:
    ok, _ = run_ffmpeg(["-ss", f"{max(0.0, offset):.3f}", "-i", str(clip.path), "-frames:v", "1", "-q:v", "2", str(out)])
    return ok


def parse_when(text: str, clips: Sequence[Clip]) -> dt.datetime:
    text = text.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%d-%m-%Y %H:%M:%S",
                "%d-%m-%Y %H:%M"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            pass
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            t = dt.datetime.strptime(text, fmt).time()
        except ValueError:
            continue
        days = sorted({c.start.date() for c in clips} | {c.end.date() for c in clips})
        if len(days) == 1:
            return dt.datetime.combine(days[0], t)
        die(f"'{text}' has no date and the footage spans several days ({', '.join(map(str, days[:6]))}). "
            "Give the date too, e.g. 2026-11-19 16:56:11")
    die(f"couldn't read the time '{text}'. Use YYYY-MM-DD HH:MM[:SS], e.g. 2026-11-19 16:56:11")
    raise SystemExit  # for type checkers


def clips_at(clips: Sequence[Clip], camera: str, ws: dt.datetime, we: dt.datetime) -> List[Clip]:
    """Clips of one camera that overlap the window: normal recording first, emergency clips to fill gaps."""
    mine = [c for c in clips if c.camera == camera and c.end > ws and c.start < we]
    order = {"normal": 0, "event": 1, "parking": 2}
    return sorted(mine, key=lambda c: (c.start, order.get(c.kind, 3)))


# --------------------------------------------------------------------------- near misses (hard braking, sharp turns)

GRAVITY = 9.81
MIN_TURN_KMH = 15        # below this the GPS heading is too unsteady to measure turning
TURN_WINDOW_S = 4        # a turn one way and back again within this many seconds is a swerve


@dataclass
class Manoeuvre:
    kind: str                # "hard braking", "sharp acceleration", "sharp turn" or "swerve"
    time: dt.datetime        # the sharpest moment
    g: float                 # strongest force, averaged over 2 seconds, in g
    start: dt.datetime
    end: dt.datetime
    speed_from: float
    speed_to: float
    lat: float
    lon: float
    direction: str = ""      # "left" or "right" for turns
    saved_by: str = ""       # emergency clip that already covers this moment, if any

    @property
    def slug(self) -> str:
        return self.kind.replace(" ", "-")

    @property
    def label(self) -> str:
        secs = max(1, round((self.end - self.start).total_seconds()))
        if self.kind in ("hard braking", "sharp acceleration"):
            return (f"{self.kind.capitalize()} {self.g:.2f} g: {self.speed_from:.0f} to {self.speed_to:.0f} km/h "
                    f"in {secs} s")
        if self.kind == "sharp turn":
            return f"Sharp {self.direction} turn {self.g:.2f} g at {self.speed_from:.0f} km/h"
        return f"Swerve {self.g:.2f} g at {self.speed_from:.0f} km/h ({self.direction} first)"

    def to_dict(self) -> dict:
        return {"kind": self.kind, "time": self.time.isoformat(sep=" ", timespec="seconds"), "g": round(self.g, 3),
                "start": self.start.isoformat(sep=" ", timespec="seconds"),
                "end": self.end.isoformat(sep=" ", timespec="seconds"),
                "speed_from_kmh": self.speed_from, "speed_to_kmh": self.speed_to, "direction": self.direction,
                "lat": round(self.lat, 6), "lon": round(self.lon, 6), "saved_by_camera": self.saved_by or None,
                "description": self.label}


def _gps_runs(points: Sequence[GpsPoint], max_gap: float = 1.6) -> List[List[GpsPoint]]:
    """Split a track where points are missing, so a gap never looks like sudden braking."""
    runs: List[List[GpsPoint]] = []
    for p in points:
        if runs and 0 < (p.time - runs[-1][-1].time).total_seconds() <= max_gap:
            runs[-1].append(p)
        else:
            runs.append([p])
    return [r for r in runs if len(r) >= 3]


def _despike(vals: Sequence[float], limit: float) -> List[float]:
    """Remove one-point GPS glitches (a value far from both neighbours). A real change, such as a steady
    fall in speed or the peak of a swerve, stays as it is."""
    out = list(vals)
    for i in range(1, len(vals) - 1):
        mid = sorted(vals[i - 1:i + 2])[1]
        if abs(vals[i] - mid) > limit:
            out[i] = mid
    return out


def _unwrap(headings: Sequence[float]) -> List[float]:
    out = [headings[0]]
    for h in headings[1:]:
        out.append(out[-1] + (h - out[-1] + 180) % 360 - 180)
    return out


def _clusters(hits: Sequence[Tuple[int, int, float]]) -> List[List[Tuple[int, int, float]]]:
    """Group overlapping (i, j, value) windows."""
    groups: List[List[Tuple[int, int, float]]] = []
    for h in sorted(hits):
        if groups and h[0] <= groups[-1][-1][1]:
            groups[-1].append(h)
        else:
            groups.append([h])
    return groups


def find_manoeuvres(points: Sequence[GpsPoint], brake_g: float = 0.3, accel_g: float = 0.3,
                    turn_g: float = 0.4) -> Tuple[List[Manoeuvre], Dict[str, Tuple[float, Optional[dt.datetime]]]]:
    """Hard braking, sharp acceleration, sharp turns and swerves, from the 1-per-second GPS speed and heading.

    Forces are averaged over 2 seconds, which smooths out GPS noise (and also means a short jolt reads lower
    than a G-sensor would show). Returns (manoeuvres strongest first, strongest value of each kind found)."""
    found: List[Manoeuvre] = []
    peak: Dict[str, Tuple[float, Optional[dt.datetime]]] = {"braking": (0.0, None), "acceleration": (0.0, None),
                                                            "turning": (0.0, None)}
    for run in _gps_runs(points):
        n = len(run)
        times = [p.time for p in run]
        raw = [p.speed_kmh for p in run]
        v = _despike(raw, 8)
        hd = _despike(_unwrap([p.heading for p in run]), 45)
        lon_hits, lat_hits = [], []
        for i in range(n - 2):
            j = i + 2
            secs = (times[j] - times[i]).total_seconds()
            if not 1.5 <= secs <= 3.2:
                continue
            a = (v[j] - v[i]) / 3.6 / secs / GRAVITY
            lon_hits.append((i, j, a))
            mid = times[i] + (times[j] - times[i]) / 2
            if -a > peak["braking"][0]:
                peak["braking"] = (-a, mid)
            if a > peak["acceleration"][0]:
                peak["acceleration"] = (a, mid)
            seg = v[i:j + 1]
            if min(seg) >= MIN_TURN_KMH:
                lat = math.radians(hd[j] - hd[i]) / secs * (sum(seg) / len(seg) / 3.6) / GRAVITY
                lat_hits.append((i, j, lat))
                if abs(lat) > peak["turning"][0]:
                    peak["turning"] = (abs(lat), mid)

        def make(kind: str, group, direction: str = "") -> Manoeuvre:
            i, j, val = max(group, key=lambda h: abs(h[2]))
            s, e = group[0][0], group[-1][1]
            if kind == "hard braking":           # widen to the whole slow-down
                while s > 0 and v[s - 1] > v[s]:
                    s -= 1
                while e < n - 1 and v[e + 1] < v[e]:
                    e += 1
            elif kind == "sharp acceleration":
                while s > 0 and v[s - 1] < v[s]:
                    s -= 1
                while e < n - 1 and v[e + 1] > v[e]:
                    e += 1
            m = run[(i + j) // 2]
            speed_from = raw[s] if kind in ("hard braking", "sharp acceleration") else round(sum(v[i:j + 1]) / (j - i + 1))
            return Manoeuvre(kind, times[i] + (times[j] - times[i]) / 2, abs(val), times[s], times[e],
                             speed_from, raw[e], m.lat, m.lon, direction)

        for g in _clusters([h for h in lon_hits if h[2] <= -brake_g]):
            found.append(make("hard braking", g))
        for g in _clusters([h for h in lon_hits if h[2] >= accel_g]):
            found.append(make("sharp acceleration", g))
        for sign, direction in ((1, "right"), (-1, "left")):
            for g in _clusters([h for h in lat_hits if h[2] * sign >= turn_g]):
                m = make("sharp turn", g, direction)
                # A strong turn the other way just before or after makes it a swerve.
                back = [h for h in lat_hits if h[2] * -sign >= turn_g / 2 and
                        abs((times[h[0]] - m.time).total_seconds()) <= TURN_WINDOW_S + 1]
                if back:
                    other = max(back, key=lambda h: abs(h[2]))
                    m.kind = "swerve"
                    m.g = max(m.g, abs(other[2]))
                    m.direction = direction if times[other[0]] > times[g[0][0]] else ("left" if sign > 0 else "right")
                    m.start = min(m.start, times[other[0]])
                    m.end = max(m.end, times[other[1]])
                found.append(m)
    # One slow-down can cross the threshold twice, and a swerve is found from both of its halves: keep the
    # strongest of each overlapping group.
    found.sort(key=lambda m: -m.g)
    kept: List[Manoeuvre] = []
    for m in found:
        if not any(k.kind == m.kind and m.start <= k.end and k.start <= m.end for k in kept):
            kept.append(m)
    return kept, peak


def point_forces(points: Sequence[GpsPoint]) -> List[Optional[Tuple[float, float]]]:
    """(forward, sideways) force in g at each point, from the speed and heading 1 s either side: the same
    2-second average find_manoeuvres uses. Forward is negative when braking; sideways is negative turning left.
    None where it can't be worked out (the ends of the track, or next to a gap in the GPS)."""
    found: Dict[int, Tuple[float, float]] = {}
    for run in _gps_runs(points):
        v = _despike([p.speed_kmh for p in run], 8)
        hd = _despike(_unwrap([p.heading for p in run]), 45)
        for i in range(1, len(run) - 1):
            secs = (run[i + 1].time - run[i - 1].time).total_seconds()
            if not 1.5 <= secs <= 3.2:
                continue
            fwd = (v[i + 1] - v[i - 1]) / 3.6 / secs / GRAVITY
            side = 0.0
            if min(v[i - 1:i + 2]) >= MIN_TURN_KMH:
                side = math.radians(hd[i + 1] - hd[i - 1]) / secs * (v[i] / 3.6) / GRAVITY
            clamp = lambda g: round(max(-2.0, min(2.0, g)), 3)
            found[id(run[i])] = (clamp(fwd), clamp(side))
    return [found.get(id(p)) for p in points]


def all_gps(clips: Sequence[Clip]) -> List[GpsPoint]:
    """The whole GPS track in this footage, one point per second, from whichever clips have one."""
    if not clips:
        return []
    return gps_for_window(clips, min(c.start for c in clips), max(c.end for c in clips))


def mark_saved(found: Sequence[Manoeuvre], clips: Sequence[Clip]) -> None:
    events = [c for c in clips if c.kind == "event"]
    for m in found:
        c = next((c for c in events if c.start <= m.time <= c.end), None)
        m.saved_by = c.path.name if c else ""



# --------------------------------------------------------------------------- contact sheets (for finding a moment by eye)

# A tiny 5x7 pixel font, so tiles can be labelled without ffmpeg's drawtext (often not built in).
FONT_5X7 = {
    " ": "00000000000000", "0": "0e11131519110e", "1": "040c040404040e", "2": "0e11010204081f",
    "3": "1f02040201110e", "4": "02060a121f0202", "5": "1f101e0101110e", "6": "0608101e11110e",
    "7": "1f010204080808", "8": "0e11110e11110e", "9": "0e11110f01020c", "A": "0e1111111f1111",
    "B": "1e11111e11111e", "C": "0e11101010110e", "D": "1c12111111121c", "E": "1f10101e10101f",
    "F": "1f10101e101010", "G": "0e11101711110f", "H": "1111111f111111", "I": "0e04040404040e",
    "J": "0702020202120c", "K": "11121418141211", "L": "1010101010101f", "M": "111b1515111111",
    "N": "11111915131111", "O": "0e11111111110e", "P": "1e11111e101010", "Q": "0e11111115120d",
    "R": "1e11111e141211", "S": "0f10100e01011e", "T": "1f040404040404", "U": "1111111111110e",
    "V": "11111111110a04", "W": "1111111515150a", "X": "11110a040a1111", "Y": "1111110a040404",
    "Z": "1f01020408101f", ":": "000c0c000c0c00", "-": "0000001f000000", "/": "00010204081000",
    ".": "00000000000c0c", ",": "000000000c0408", "(": "02040808080402", ")": "08040202020408",
    "+": "0004041f040400", "#": "0a0a1f0a1f0a0a", ">": "08040201020408", "%": "18190204081303",
    "?": "0e110102040004", "_": "0000000000001f", "°": "0c12120c000000", "!": "04040404040004",
    "'": "0c040800000000", '"': "0a0a0000000000", "&": "0c12140815120d", "=": "00001f001f0000",
}
FONT_5X7 = {k: [int(v[i:i + 2], 16) for i in range(0, 14, 2)] for k, v in FONT_5X7.items()}

WHITE, AMBER, GREY, DARK = (240, 238, 232), (255, 179, 0), (150, 156, 162), (24, 26, 29)


class Canvas:
    """An RGB image in memory, written out as a JPEG by ffmpeg. With a 4-value colour it's RGBA instead."""

    def __init__(self, w: int, h: int, color=DARK):
        self.w, self.h, self.bpp = w, h, len(color)
        self.px = bytearray(bytes(color) * (w * h))

    def copy(self) -> "Canvas":
        cv = Canvas.__new__(Canvas)
        cv.w, cv.h, cv.bpp, cv.px = self.w, self.h, self.bpp, bytearray(self.px)
        return cv

    def rect(self, x: int, y: int, w: int, h: int, color) -> None:
        x0, x1 = max(0, x), min(self.w, x + w)
        if x1 <= x0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(max(0, y), min(self.h, y + h)):
            o = (yy * self.w + x0) * self.bpp
            self.px[o:o + len(row)] = row

    def paste(self, x: int, y: int, w: int, h: int, rgb: bytes) -> None:
        """Copy in raw pixels (as many bytes per pixel as this canvas has), clipped to the canvas."""
        b = self.bpp
        x0, x1 = max(0, x), min(self.w, x + w)
        if x1 <= x0:
            return
        for yy in range(max(0, -y), min(h, self.h - y)):
            o = ((y + yy) * self.w + x0) * b
            i = (yy * w + x0 - x) * b
            self.px[o:o + (x1 - x0) * b] = rgb[i:i + (x1 - x0) * b]

    def text(self, x: int, y: int, s: str, color, scale: int = 2) -> int:
        """Draw text; returns the x after it."""
        for ch in s.upper():
            rows = FONT_5X7.get(ch, FONT_5X7["?"])
            for r, bits in enumerate(rows):
                for c in range(5):
                    if bits & (0x10 >> c):
                        self.rect(x + c * scale, y + r * scale, scale, scale, color)
            x += 6 * scale
        return x

    def disc(self, cx: int, cy: int, r: int, color) -> None:
        for dy in range(-r, r + 1):
            half = int(math.sqrt(max(0, r * r - dy * dy)))
            self.rect(cx - half, cy + dy, 2 * half + 1, 1, color)

    def line(self, x0: int, y0: int, x1: int, y1: int, color, width: int = 3) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        half = width // 2
        for i in range(steps + 1):
            x = x0 + (x1 - x0) * i // steps
            y = y0 + (y1 - y0) * i // steps
            self.rect(x - half, y - half, width, width, color)

    def save_jpeg(self, path: Path) -> bool:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{self.w}x{self.h}", "-i", "-", "-frames:v", "1", "-q:v", "3", str(path)],
                           input=bytes(self.px), capture_output=True)
        return r.returncode == 0


def text_width(s: str, scale: int) -> int:
    return len(s) * 6 * scale - scale


def grab_rgb(clip: Clip, offset: float, w: int, h: int) -> Optional[bytes]:
    """One frame, scaled to fit w x h (letterboxed), as raw RGB."""
    vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x181a1d"
    for t in (offset, offset - 0.5, offset - 1.5):
        if t < 0:
            continue
        r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}",
                            "-i", str(clip.path), "-an", "-frames:v", "1", "-vf", vf, "-pix_fmt", "rgb24",
                            "-f", "rawvideo", "-"], capture_output=True)
        if r.returncode == 0 and len(r.stdout) >= w * h * 3:
            return r.stdout[:w * h * 3]
    return None


def nice_interval(total_seconds: float, per_sheet: int, max_sheets: int = 8) -> int:
    """Seconds between frames so a stretch of footage fits on a handful of sheets."""
    need = total_seconds / (per_sheet * max_sheets)
    for step in (2, 5, 10, 15, 20, 30, 60, 90, 120, 180, 300, 600):
        if step >= need:
            return step
    return 900


@dataclass
class Tile:
    time: dt.datetime
    clip: Clip
    offset: float
    speed: Optional[float] = None
    rgb: Optional[bytes] = None


def sample_tiles(clips: Sequence[Clip], cam: str, start: dt.datetime, end: dt.datetime, every: float) -> List[Tile]:
    """One frame every `every` seconds of one camera's footage between start and end."""
    tiles: List[Tile] = []
    order = {"normal": 0, "event": 1, "parking": 2}
    mine = sorted((c for c in clips if c.camera == cam and c.end > start and c.start < end),
                  key=lambda c: (order.get(c.kind, 3), c.start))
    t = start
    while t <= end:
        c = next((c for c in mine if c.start <= t and (t - c.start).total_seconds() < c.duration - 0.3), None)
        if c:
            tiles.append(Tile(t, c, (t - c.start).total_seconds()))
            t += dt.timedelta(seconds=every)
        else:
            # Skip ahead to the next footage rather than stepping through a gap.
            nxt = min((c.start for c in mine if c.start > t), default=None)
            if nxt is None:
                break
            t = max(t + dt.timedelta(seconds=every), nxt) if (nxt - t).total_seconds() < every else nxt
    return tiles


def render_sheet(tiles: Sequence[Tile], cols: int, tw: int, th: int, header: str, path: Path) -> bool:
    m, gap, head_h = 10, 6, 34
    scale = 2 if tw >= 220 else 1
    label_h = 7 * scale + 8
    rows = (len(tiles) + cols - 1) // cols
    W = 2 * m + cols * tw + (cols - 1) * gap
    H = head_h + m + rows * (th + label_h) + (rows - 1) * gap + m
    cv = Canvas(W, H)
    cv.text(m, 10, header, WHITE, 2 if text_width(header, 2) <= W - 2 * m else 1)
    for k, tile in enumerate(tiles):
        x = m + (k % cols) * (tw + gap)
        y = head_h + m + (k // cols) * (th + label_h + gap)
        if tile.rgb:
            cv.paste(x, y, tw, th, tile.rgb)
        else:
            cv.rect(x, y, tw, th, (40, 43, 48))
            cv.text(x + 8, y + 8, "NO PICTURE", GREY, scale)
        cv.rect(x, y + th, tw, label_h, (0, 0, 0))
        after = cv.text(x + 4, y + th + 4, f"{tile.time:%H:%M:%S}", WHITE, scale)
        if tile.speed is not None:
            cv.text(after + 6 * scale, y + th + 4, f"{tile.speed:.0f} KM/H", AMBER, scale)
        if tile.clip.kind == "event":
            tag = "EMERGENCY"
            cv.text(x + tw - text_width(tag, scale) - 4, y + th + 4, tag, (255, 90, 79), scale)
    return cv.save_jpeg(path)



# --------------------------------------------------------------------------- drive replay page

LEAFLET_TAGS = (
    '<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" '
    'integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=" crossorigin="">\n'
    '<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js" '
    'integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=" crossorigin=""></script>')

REPLAY_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="dashcam-toolkit">
<title>__TITLE__</title>
__LEAFLET__
<style>
:root { --bg:#141619; --panel:#1d2024; --line:#2c3036; --text:#ebe8e2; --muted:#9aa1a9; --amber:#ffb300;
        --red:#ff5a4f; --blue:#5aa9ff; --violet:#c77dff; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--text);
       font:14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", sans-serif; }
header { display:flex; flex-wrap:wrap; align-items:baseline; gap:6px 26px; padding:16px 22px 12px; }
h1 { font-size:18px; margin:0; font-weight:650; letter-spacing:-.01em; }
h2 { font-size:13px; margin:0 0 8px; font-weight:600; color:var(--muted); text-transform:uppercase; letter-spacing:.06em; }
.stats { display:flex; flex-wrap:wrap; gap:4px 20px; color:var(--muted); font-variant-numeric:tabular-nums; }
.stats b { color:var(--text); font-weight:600; }
main { display:grid; grid-template-columns:minmax(0,3fr) minmax(0,2fr); gap:14px; padding:0 22px 14px; }
@media (max-width:900px) { main { grid-template-columns:1fr; } }
.panel { background:var(--panel); border:1px solid var(--line); border-radius:12px; overflow:hidden; position:relative; }
.screen { position:relative; background:#000; }
#video { display:block; width:100%; background:#000; aspect-ratio:16/9; }
#pip { display:none; position:absolute; top:10px; right:10px; width:30%; z-index:4; cursor:pointer; background:#000;
       border:2px solid rgba(255,255,255,.75); border-radius:8px; box-shadow:0 4px 18px rgba(0,0,0,.5); }
.bar { display:flex; align-items:center; gap:10px; padding:9px 12px; border-top:1px solid var(--line); flex-wrap:wrap; }
.group { display:flex; gap:4px; }
button { font:inherit; color:var(--text); background:#2a2e34; border:1px solid var(--line); border-radius:8px;
         padding:4px 11px; cursor:pointer; }
button:hover { background:#33383f; }
button[aria-pressed="true"] { background:var(--amber); color:#1a1a1a; border-color:var(--amber); font-weight:600; }
.rates button { padding:4px 8px; font-variant-numeric:tabular-nums; }
.readout { margin-left:auto; display:flex; align-items:baseline; gap:16px; font-variant-numeric:tabular-nums; }
.readout .speed { color:var(--amber); font-weight:700; font-size:20px; }
.readout .muted { color:var(--muted); }
.map-panel { min-height:380px; display:flex; flex-direction:column; }
#map { flex:1; min-height:380px; background:#101214; }
#map > svg.route { width:100%; height:100%; display:block; }
.follow { position:absolute; left:10px; bottom:10px; z-index:1000; background:rgba(20,22,25,.85); padding:4px 9px;
          border-radius:8px; font-size:12px; color:var(--text); display:flex; gap:6px; align-items:center; }
.hud { position:absolute; top:10px; z-index:4; pointer-events:none; min-width:112px; max-width:260px;
       background:rgba(14,16,19,.58); border:1px solid rgba(255,255,255,.14); border-radius:10px; padding:6px 6px 4px;
       -webkit-backdrop-filter:blur(3px); backdrop-filter:blur(3px); }
.hud svg { width:100%; height:auto; display:block; }
.hud svg text { font-variant-numeric:tabular-nums; }
#ghud { left:10px; width:17%; }
#shud { left:50%; transform:translateX(-50%); width:21%; }
.screen.nohud .hud { display:none; }
@media (max-width:600px) { .hud { min-width:0; padding:3px; } #ghud { width:24%; } #shud { width:27%; } .gread { display:none; } }
.gread { color:#d6d3cd; font-size:12px; line-height:1.3; min-height:16px; text-align:center; font-variant-numeric:tabular-nums; }
#needle { transition:transform .2s linear; }
.screen:fullscreen { display:flex; align-items:center; justify-content:center; }
.screen:-webkit-full-screen { display:flex; align-items:center; justify-content:center; }
.screen:fullscreen #video { width:100%; height:100%; aspect-ratio:auto !important; object-fit:contain; }
.screen:-webkit-full-screen #video { width:100%; height:100%; aspect-ratio:auto !important; object-fit:contain; }
.records { grid-column:1 / -1; padding:12px 14px; }
.records ul { list-style:none; margin:0; padding:0; display:grid; gap:2px 18px;
              grid-template-columns:repeat(auto-fill, minmax(400px, 1fr)); }
.records li > * { width:100%; display:flex; gap:10px; align-items:baseline; padding:5px 8px; border-radius:8px;
                  background:transparent; border:0; text-align:left; }
.records li > button:hover { background:#262a30; }
.records .k { color:var(--muted); }
.records .v { margin-left:auto; font-weight:650; font-variant-numeric:tabular-nums; }
.records .t { color:var(--muted); font-size:12px; width:62px; text-align:right; font-variant-numeric:tabular-nums; }
.chart-panel { grid-column:1 / -1; padding:12px 14px 8px; }
.chart-head { display:flex; align-items:center; gap:12px; margin-bottom:6px; flex-wrap:wrap; }
.chart-head h2 { margin:0; }
.legend { margin-left:auto; color:var(--muted); font-size:12px; display:flex; gap:14px; }
.legend i { display:inline-block; width:14px; height:3px; border-radius:2px; vertical-align:middle; margin-right:5px; }
#chart { width:100%; height:180px; display:block; cursor:crosshair; user-select:none; }
#chart text { fill:var(--muted); font-size:11px; font-variant-numeric:tabular-nums; }
.moments { grid-column:1 / -1; padding:12px 14px; }
.moments ul { list-style:none; margin:0; padding:0; display:grid; gap:6px; }
.moments button { width:100%; text-align:left; display:flex; gap:12px; align-items:baseline; background:transparent; border:0; }
.moments button:hover { background:#262a30; }
.dot { width:9px; height:9px; border-radius:50%; flex:none; align-self:center; }
.when { font-variant-numeric:tabular-nums; color:var(--muted); }
.saved { margin-left:auto; color:var(--muted); font-size:12px; }
.msg { display:none; position:absolute; left:0; right:0; top:0; padding:14px 16px; background:rgba(20,22,25,.92);
       border-bottom:1px solid var(--line); z-index:5; }
.leaflet-container { background:#101214; font:inherit; }
.leaflet-tooltip { font:12px/1.3 inherit; }
.mapnote { position:absolute; left:10px; top:10px; z-index:1000; background:rgba(20,22,25,.9); padding:5px 9px;
           border-radius:8px; font-size:12px; display:none; }
footer { color:var(--muted); padding:0 22px 22px; font-size:12px; }
kbd { font:11px ui-monospace, Menlo, monospace; border:1px solid var(--line); border-radius:4px; padding:0 4px; }
</style>
</head>
<body>
<header><h1 id="title"></h1><div class="stats" id="stats"></div></header>
<main>
  <section class="panel">
    <div class="screen" id="screen">
      <video id="video" controls playsinline preload="metadata"></video>
      <video id="pip" muted playsinline preload="metadata" title="The other camera. Click to swap."></video>
      <div class="hud" id="ghud"><svg id="gmeter" viewBox="0 0 220 220" role="img" aria-label="G-force meter"></svg>
        <div class="gread" id="gread"></div></div>
      <div class="hud" id="shud"><svg id="speedo" viewBox="0 0 220 172" role="img" aria-label="Speedometer"></svg></div>
    </div>
    <div class="msg" id="msg"></div>
    <div class="bar">
      <div class="group" id="cams"></div>
      <div class="group rates" id="rates"></div>
      <div class="group" id="view"></div>
      <div class="readout"><span id="clock">--:--:--</span><span class="speed" id="speed">-- km/h</span>
        <span class="muted" id="heading"></span></div>
    </div>
  </section>
  <section class="panel map-panel"><div id="map"></div><div class="mapnote" id="mapnote"></div>
    <label class="follow"><input type="checkbox" id="follow" checked> Follow</label></section>
  <section class="panel records"><h2>This drive</h2><ul id="records"></ul></section>
  <section class="panel chart-panel">
    <div class="chart-head"><h2>Chart</h2><div class="group" id="tabs"></div><div class="legend" id="legend"></div></div>
    <svg id="chart" role="img" aria-label="Speed and G-force over time"></svg></section>
  <section class="panel moments" id="moments"><h2>Moments</h2><ul id="list"></ul></section>
</main>
<footer id="foot"></footer>
<script type="application/json" id="data">__DATA__</script>
<script>
(function () {
  "use strict";
  var D = JSON.parse(document.getElementById("data").textContent);
  var P = D.points;                    // [seconds from start, lat, lon, km/h, heading, forward g, sideways g]
  var $ = function (id) { return document.getElementById(id); };
  var video = $("video"), pip = $("pip");
  var COLORS = { "hard braking": "#ff5a4f", "sharp acceleration": "#ffd166", "sharp turn": "#c77dff",
                 "swerve": "#ff8fab", "emergency clip": "#5aa9ff" };
  var NS = "http://www.w3.org/2000/svg";
  var GAP = 5;                         // seconds without a GPS point that count as "no GPS signal"
  var RATES = [1, 2, 4, 8];

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  var hms = D.t0.split(" ")[1].split(":").map(Number), base = hms[0] * 3600 + hms[1] * 60 + hms[2];
  function clock(s) { var x = ((Math.floor(base + s) % 86400) + 86400) % 86400;
    return pad(Math.floor(x / 3600)) + ":" + pad(Math.floor(x / 60) % 60) + ":" + pad(x % 60); }
  function compass(h) { return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.floor(((h % 360) + 382.5) / 45) % 8]; }
  function dur(s) { s = Math.round(s); var h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
    return h ? h + " h " + m + " min" : m >= 10 ? m + " min" : m ? m + " min " + (s % 60) + " s" : s + " s"; }
  function gtext(g) { return Math.abs(g).toFixed(2) + " g"; }
  function svgEl(tag, attrs) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    return e;
  }

  $("title").textContent = D.title;
  document.title = D.title;
  $("stats").innerHTML = (D.when && D.title.indexOf(D.when) < 0 ? "<span><b>" + D.when + "</b></span>" : "") +
    "<span><b>" + dur(D.duration) + "</b> long</span><span><b>" + D.distance_km.toFixed(1) +
    " km</b></span><span>top speed <b>" + Math.round(D.max_speed) + " km/h</b></span><span><b>" +
    D.events.length + "</b> moment" + (D.events.length === 1 ? "" : "s") + "</span>";
  $("foot").innerHTML = "Made by dashcam-toolkit. Times are the dashcam clock. G-forces are worked out from the GPS " +
    "speed and heading over 2 seconds, so a short jolt reads lower than the camera's G-sensor would show. " +
    "Click the map, the chart, a record or a moment to jump the video there. Keys: <kbd>space</kbd> play or pause, " +
    "<kbd>&larr;</kbd> <kbd>&rarr;</kbd> 5 s (with <kbd>shift</kbd> 30 s), <kbd>C</kbd> switch camera, " +
    "<kbd>B</kbd> both cameras, <kbd>G</kbd> gauges, <kbd>F</kbd> full screen, <kbd>1</kbd>&ndash;<kbd>4</kbd> speed.";

  // ---------------------------------------------------------------- where the car was at a time
  var tMin = 0, tMax = Math.max(D.duration, P.length ? P[P.length - 1][0] : 1);    // the page's time span
  var gaps = [];                       // stretches with no GPS fix, e.g. a tunnel: {s0, s1, a: point before, b: after}
  if (P.length && P[0][0] - tMin > GAP) gaps.push({ s0: tMin, s1: P[0][0], a: null, b: P[0] });
  for (var gi = 1; gi < P.length; gi++)
    if (P[gi][0] - P[gi - 1][0] > GAP) gaps.push({ s0: P[gi - 1][0], s1: P[gi][0], a: P[gi - 1], b: P[gi] });
  if (P.length && tMax - P[P.length - 1][0] > GAP) gaps.push({ s0: P[P.length - 1][0], s1: tMax, a: P[P.length - 1], b: null });

  function mix(x, y, f) { return x == null || y == null ? (f < 0.5 ? x : y) : x + (y - x) * f; }
  function state(p, s, gps) { return { s: s, lat: p[1], lon: p[2], v: gps ? p[3] : null, h: gps ? p[4] : null,
    gl: gps ? p[5] : null, gt: gps ? p[6] : null, gps: gps }; }
  function at(s) {
    if (!P.length) return null;
    if (s <= P[0][0]) return state(P[0], s, P[0][0] - s <= GAP);
    var last = P[P.length - 1];
    if (s >= last[0]) return state(last, s, s - last[0] <= GAP);
    var lo = 0, hi = P.length - 1;
    while (hi - lo > 1) { var mid = (lo + hi) >> 1; if (P[mid][0] <= s) lo = mid; else hi = mid; }
    var a = P[lo], b = P[hi], f = (s - a[0]) / (b[0] - a[0]);
    var lat = a[1] + (b[1] - a[1]) * f, lon = a[2] + (b[2] - a[2]) * f;
    if (b[0] - a[0] > GAP) return { s: s, lat: lat, lon: lon, v: null, h: null, gl: null, gt: null, gps: false };
    return { s: s, lat: lat, lon: lon, v: a[3] + (b[3] - a[3]) * f, h: f < 0.5 ? a[4] : b[4],
             gl: mix(a[5], b[5], f), gt: mix(a[6], b[6], f), gps: true };
  }
  function index(s) {                  // first point at or after s
    var lo = 0, hi = P.length;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (P[mid][0] < s) lo = mid + 1; else hi = mid; }
    return lo;
  }
  function nearest(lat, lon) {
    var best = 0, bd = Infinity, k = Math.cos(lat * Math.PI / 180);
    for (var i = 0; i < P.length; i++) {
      var dy = P[i][1] - lat, dx = (P[i][2] - lon) * k, d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = i; }
    }
    return best;
  }
  function segments() {                // the track, split where GPS is missing
    var out = [[]];
    for (var i = 0; i < P.length; i++) {
      if (i && P[i][0] - P[i - 1][0] > GAP) out.push([]);
      out[out.length - 1].push(P[i]);
    }
    return out;
  }
  function gapNote(g) { return "No GPS signal for " + dur(g.s1 - g.s0) + ", " + clock(g.s0) + "-" + clock(g.s1) +
    " (in a tunnel, for example)." + (g.a && g.b ? " The dashed line joins where it was lost and found again." : ""); }

  // ---------------------------------------------------------------- video, and the other camera in the corner
  var camNames = [];
  D.videos.forEach(function (v) { if (camNames.indexOf(v.camera) < 0) camNames.push(v.camera); });
  var current = null, cam = camNames.length ? camNames[0] : null;
  var both = camNames.length > 1, pipCurrent = null, pipBroken = false;

  function toAbs(v, t) {
    for (var i = 0; i < v.timeline.length; i++) {
      var seg = v.timeline[i];
      if (t < seg[0] + seg[2] + 0.05 || i === v.timeline.length - 1) return seg[1] + (t - seg[0]);
    }
    return 0;
  }
  function minOf(a) { return a.reduce(function (x, y) { return y < x ? y : x; }, Infinity); }
  function maxOf(a) { return a.reduce(function (x, y) { return y > x ? y : x; }, -Infinity); }
  function toOffset(v, s) {
    for (var i = 0; i < v.timeline.length; i++) {
      var seg = v.timeline[i];
      if (s >= seg[1] - 0.05 && s <= seg[1] + seg[2]) return seg[0] + Math.max(0, s - seg[1]);
    }
    return null;
  }
  function videoFor(camera, s) {
    var list = D.videos.filter(function (v) { return v.camera === camera; });
    for (var i = 0; i < list.length; i++) if (toOffset(list[i], s) !== null) return list[i];
    return null;
  }
  function otherCam() { for (var i = 0; i < camNames.length; i++) if (camNames[i] !== cam) return camNames[i]; return null; }
  function now() { return current ? toAbs(current, video.currentTime) : (P.length ? P[0][0] : 0); }
  function showMsg(text) { var m = $("msg"); m.textContent = text; m.style.display = text ? "block" : "none"; }
  var pending = null;            // where to go: the latest place asked for, kept until the video can seek there
  function go() {
    if (!pending || video.readyState < 1) return;
    var t = pending;
    pending = null;
    video.currentTime = t.offset;
    if (t.play) video.play().catch(function () {});
    update(); syncPip(true);
  }
  video.addEventListener("loadedmetadata", go);
  function load(v, offset, play) {
    showMsg("");
    pending = { offset: offset, play: play };
    if (current !== v) {
      current = v;
      video.src = v.src;       // go() runs when its metadata is in
    } else go();
    markButtons();
  }
  function seek(s, play) {
    s = Math.min(tMax, Math.max(tMin, s));     // a moment in the first 5 s asks for a time before the start
    var v = videoFor(cam, s);
    if (!v) { update(s); showMsg("No " + cam + " video at " + clock(s) + "."); return; }
    load(v, toOffset(v, s), play);
    update(s);
  }
  function switchTo(c) { if (!c || c === cam) return; var s = now(), playing = !video.paused; cam = c; seek(s, playing); }
  video.addEventListener("ended", function () {
    var s = now(), next = null;
    D.videos.forEach(function (v) {
      if (v.camera === cam && v !== current && v.timeline[0][1] >= s - 2 &&
          (!next || v.timeline[0][1] < next.timeline[0][1])) next = v;
    });
    if (next) load(next, 0, true);
  });
  video.addEventListener("error", function () {
    showMsg("This browser can't play " + (current ? current.name : "the video") + ". Dashcams often record " +
      "in HEVC (H.265): open this page in Safari, or in Chrome or Edge on a computer that supports HEVC, or make " +
      "the page again with --share, which saves videos any browser can play.");
  });
  video.addEventListener("loadedmetadata", function () {
    if (video.videoWidth) video.style.aspectRatio = video.videoWidth + " / " + video.videoHeight;
  });

  function syncPip(force) {
    var other = otherCam(), s = now(), v = both && !pipBroken && other ? videoFor(other, s) : null;
    if (!v) { pip.style.display = "none"; if (!pip.paused) pip.pause(); return; }
    pip.style.display = "block";
    if (pipCurrent !== v) {
      pipCurrent = v;
      pip.src = v.src;
      pip.addEventListener("loadedmetadata", function () { syncPip(true); }, { once: true });
      return;
    }
    if (pip.readyState < 1) return;
    var target = toOffset(v, s);
    if (target === null) return;
    pip.playbackRate = video.playbackRate;
    if (force || Math.abs(pip.currentTime - target) > 0.4 + 0.15 * video.playbackRate) pip.currentTime = target;
    if (video.paused && !pip.paused) pip.pause();
    if (!video.paused && pip.paused) pip.play().catch(function () {});
  }
  pip.addEventListener("error", function () { pipBroken = true; pip.style.display = "none"; });
  pip.addEventListener("click", function () { switchTo(otherCam()); });

  function button(parent, label, title, onclick) {
    var b = document.createElement("button");
    b.textContent = label;
    if (title) b.title = title;
    b.onclick = onclick;
    parent.appendChild(b);
    return b;
  }
  camNames.forEach(function (c) {
    button($("cams"), c.charAt(0).toUpperCase() + c.slice(1), "Show the " + c + " camera (C)",
           function () { switchTo(c); }).dataset.cam = c;
  });
  var bothButton = camNames.length > 1 ? button($("cams"), "Both", "Show the other camera in the corner (B)",
    function () { both = !both; syncPip(true); markButtons(); }) : null;
  if (camNames.length < 2) $("cams").style.display = "none";
  RATES.forEach(function (r, i) {
    button($("rates"), r + "×", "Play at " + r + "x speed (" + (i + 1) + ")", function () { setRate(r); }).dataset.rate = r;
  });
  function setRate(r) { video.defaultPlaybackRate = r; video.playbackRate = r; syncPip(true); markButtons(); }
  var gauges = true;
  var gaugeButton = button($("view"), "Gauges", "Show the speedometer and G-force meter on the video (G)", function () {
    gauges = !gauges; $("screen").classList.toggle("nohud", !gauges); markButtons(); });
  function fullScreen() {            // the video with the other camera and the gauges, not the video alone
    var el = $("screen"), d = document;
    if (d.fullscreenElement || d.webkitFullscreenElement) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
    else if (el.requestFullscreen || el.webkitRequestFullscreen) (el.requestFullscreen || el.webkitRequestFullscreen).call(el);
  }
  button($("view"), "Full screen", "The video, the other camera and the gauges, full screen (F)", fullScreen);
  video.addEventListener("ratechange", markButtons);
  function markButtons() {
    Array.prototype.forEach.call($("cams").children, function (b) {
      b.setAttribute("aria-pressed", b === bothButton ? both : b.dataset.cam === cam);
    });
    Array.prototype.forEach.call($("rates").children, function (b) {
      b.setAttribute("aria-pressed", +b.dataset.rate === video.playbackRate);
    });
    if (gaugeButton) gaugeButton.setAttribute("aria-pressed", gauges);
  }

  // ---------------------------------------------------------------- map
  var map = null, marker = null, svgMarker = null, project = null;
  // Esri's tiles work from a page opened as a file. OpenStreetMap's own servers refuse those (their policy wants
  // a website address), so they're offered only when the page is on a website.
  var OSM = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  function esri(path, native, attr) {
    var o = { maxNativeZoom: native, maxZoom: 19 };
    if (attr) o.attribution = "Tiles &copy; Esri &mdash; " + attr;
    return L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/" + path + "/MapServer/tile/{z}/{y}/{x}", o);
  }
  var BASES = [                        // [name, make() -> [layer to add, tile layer to watch for errors]]
    ["Dark", function () { var t = esri("Canvas/World_Dark_Gray_Base", 16, "Esri, HERE, Garmin, " + OSM);
      return [L.layerGroup([t, esri("Canvas/World_Dark_Gray_Reference", 16)]), t]; }],
    ["Streets", function () { var t = esri("World_Street_Map", 19, "Esri, HERE, Garmin, USGS, " + OSM +
      ", and the GIS User Community"); return [t, t]; }],
    ["Satellite", function () { var t = esri("World_Imagery", 19, "Esri, Maxar, Earthstar Geographics, and the GIS " +
      "User Community"); return [t, t]; }]
  ];
  if (/^https?:$/.test(location.protocol))
    BASES.push(["OpenStreetMap", function () {
      var t = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: OSM });
      return [t, t]; }]);
  function mapNote(text) { var n = $("mapnote"); n.textContent = text; n.style.display = text ? "block" : "none"; }
  if (window.L && D.tiles && P.length) {
    map = L.map("map", { zoomControl: true, attributionControl: true });
    var layers = {}, order = [], saved = null;
    try { saved = localStorage.getItem("dashcam-replay-map"); } catch (e) {}
    BASES.forEach(function (b) {
      var made = b[1](), layer = made[0], tiles = made[1];
      layer.good = 0; layer.bad = 0;
      tiles.on("tileload", function () { layer.good++; });
      tiles.on("tileerror", function () {
        layer.bad++;
        // A tile server that refuses every tile (offline, or blocked): try the next one.
        if (!layer.good && layer.bad === 4 && map.hasLayer(layer)) {
          var next = order.filter(function (l) { return l !== layer && (l.good || !l.bad); })[0];
          map.removeLayer(layer);
          if (next) { next.addTo(map); mapNote(""); }
          else mapNote("The map tiles couldn't load (offline?), so only the route is shown.");
        }
      });
      layers[b[0]] = layer; order.push(layer);
    });
    (layers[saved] || order[0]).addTo(map);
    L.control.layers(layers, null, { position: "topright" }).addTo(map);
    map.on("baselayerchange", function (e) { try { localStorage.setItem("dashcam-replay-map", e.name); } catch (x) {} });
    var latlngs = segments().map(function (seg) { return seg.map(function (p) { return [p[1], p[2]]; }); });
    L.polyline(latlngs, { color: "#000", weight: 9, opacity: .35 }).addTo(map);
    var line = L.polyline(latlngs, { color: "#ffb300", weight: 5, opacity: .95 }).addTo(map);
    line.on("click", function (e) { seek(P[nearest(e.latlng.lat, e.latlng.lng)][0], !video.paused); });
    gaps.forEach(function (g) {
      if (!g.a || !g.b) return;
      L.polyline([[g.a[1], g.a[2]], [g.b[1], g.b[2]]], { color: "#ffb300", weight: 3, opacity: .9, dashArray: "2 8" })
        .bindTooltip(gapNote(g)).on("click", function () { seek(g.s0, !video.paused); }).addTo(map);
    });
    map.fitBounds(line.getBounds(), { padding: [28, 28] });
    D.events.forEach(function (ev) {
      L.circleMarker([ev.lat, ev.lon], { radius: 7, color: "#141619", weight: 2, fillColor: COLORS[ev.kind] || "#fff",
        fillOpacity: 1 }).bindTooltip(clock(ev.s) + " " + ev.label).on("click", function () { seek(ev.s - 5, true); }).addTo(map);
    });
    marker = L.circleMarker([P[0][1], P[0][2]], { radius: 8, color: "#fff", weight: 3, fillColor: "#ffb300",
      fillOpacity: 1, interactive: false }).addTo(map);
  } else if (P.length) {
    // No internet (or tiles turned off): draw the route on its own.
    var box = $("map"), W = 1000, H = 700;
    var lats = P.map(function (p) { return p[1]; }), lons = P.map(function (p) { return p[2]; });
    var la0 = minOf(lats), la1 = maxOf(lats);
    var lo0 = minOf(lons), lo1 = maxOf(lons);
    var k = Math.cos((la0 + la1) / 2 * Math.PI / 180);
    var sc = Math.min((W - 80) / Math.max((lo1 - lo0) * k, 1e-6), (H - 80) / Math.max(la1 - la0, 1e-6));
    var ox = (W - (lo1 - lo0) * k * sc) / 2, oy = (H - (la1 - la0) * sc) / 2;
    project = function (lat, lon) { return [ox + (lon - lo0) * k * sc, H - oy - (lat - la0) * sc]; };
    var svg = svgEl("svg", { "class": "route", viewBox: "0 0 " + W + " " + H });
    var d = segments().map(function (seg) {
      return seg.map(function (p, i) { var q = project(p[1], p[2]); return (i ? "L" : "M") + q[0].toFixed(1) + " " + q[1].toFixed(1); }).join("");
    }).join("");
    var dg = gaps.filter(function (g) { return g.a && g.b; }).map(function (g) {
      var a = project(g.a[1], g.a[2]), b = project(g.b[1], g.b[2]);
      return "M" + a[0].toFixed(1) + " " + a[1].toFixed(1) + "L" + b[0].toFixed(1) + " " + b[1].toFixed(1); }).join("");
    svg.innerHTML = '<path d="' + d + '" fill="none" stroke="#000" stroke-opacity=".4" stroke-width="10" stroke-linejoin="round" stroke-linecap="round"/>' +
      '<path d="' + d + '" fill="none" stroke="#ffb300" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/>' +
      '<path d="' + dg + '" fill="none" stroke="#ffb300" stroke-width="3" stroke-dasharray="2 10" stroke-linecap="round"/>';
    D.events.forEach(function (ev) {
      var q = project(ev.lat, ev.lon);
      var c = svgEl("circle", { cx: q[0], cy: q[1], r: 9, fill: COLORS[ev.kind] || "#fff", stroke: "#141619", "stroke-width": 3 });
      c.style.cursor = "pointer";
      c.appendChild(svgEl("title", {})).textContent = clock(ev.s) + " " + ev.label;
      c.addEventListener("click", function (e) { e.stopPropagation(); seek(ev.s - 5, true); });
      svg.appendChild(c);
    });
    svgMarker = svgEl("circle", { r: 11, fill: "#ffb300", stroke: "#fff", "stroke-width": 4 });
    svg.appendChild(svgMarker);
    var note = svgEl("text", { x: 16, y: H - 16, fill: "#9aa1a9", "font-size": 20 });
    note.textContent = D.tiles ? "Map tiles couldn't load (offline?), so the route is drawn on its own." : "Route (map tiles turned off).";
    svg.appendChild(note);
    svg.addEventListener("click", function (e) {
      var r = svg.getBoundingClientRect(), s = Math.min(r.width / W, r.height / H);
      var x = (e.clientX - r.left - (r.width - W * s) / 2) / s, y = (e.clientY - r.top - (r.height - H * s) / 2) / s;
      var lat = la0 + (H - oy - y) / sc, lon = lo0 + (x - ox) / (k * sc);
      seek(P[nearest(lat, lon)][0], !video.paused);
    });
    box.appendChild(svg);
    $("follow").parentNode.style.display = "none";
  }

  // ---------------------------------------------------------------- speedometer
  var SPMAX = Math.max(60, Math.ceil(((D.max_speed || 0) + 5) / 20) * 20);
  var SX = 110, SY = 112, SR = 88;
  function ang(v) { return -120 + 240 * Math.min(1, Math.max(0, v / SPMAX)); }
  function polar(r, a) { var t = a * Math.PI / 180; return [SX + r * Math.sin(t), SY - r * Math.cos(t)]; }
  function arc(r, a0, a1) {
    var p = polar(r, a0), q = polar(r, a1);
    return "M" + p[0].toFixed(1) + " " + p[1].toFixed(1) + "A" + r + " " + r + " 0 " + (a1 - a0 > 180 ? 1 : 0) +
           " 1 " + q[0].toFixed(1) + " " + q[1].toFixed(1);
  }
  (function drawSpeedo() {
    var h = '<path d="' + arc(SR, -120, 120) + '" fill="none" stroke="#2c3036" stroke-width="10" stroke-linecap="round"/>' +
            '<path id="sparc" d="" fill="none" stroke="#ffb300" stroke-width="10" stroke-linecap="round"/>';
    var label = SPMAX > 160 ? 40 : 20;
    for (var v = 0; v <= SPMAX; v += 10) {
      var a = ang(v), o = polar(SR - 9, a), i = polar(SR - (v % label ? 14 : 20), a);
      h += '<line x1="' + o[0].toFixed(1) + '" y1="' + o[1].toFixed(1) + '" x2="' + i[0].toFixed(1) + '" y2="' + i[1].toFixed(1) +
           '" stroke="' + (v % label ? "#4a5058" : "#9aa1a9") + '" stroke-width="' + (v % label ? 1.5 : 2) + '"/>';
      if (!(v % label)) { var t = polar(SR - 32, a);
        h += '<text x="' + t[0].toFixed(1) + '" y="' + (t[1] + 5).toFixed(1) + '" text-anchor="middle" fill="#c2c7cc" font-size="14">' + v + "</text>"; }
    }
    if (D.max_speed) { var m0 = polar(SR + 7, ang(D.max_speed)), m1 = polar(SR - 6, ang(D.max_speed));
      h += '<line x1="' + m0[0].toFixed(1) + '" y1="' + m0[1].toFixed(1) + '" x2="' + m1[0].toFixed(1) + '" y2="' + m1[1].toFixed(1) +
           '" stroke="#ff5a4f" stroke-width="3"><title>Top speed: ' + Math.round(D.max_speed) + " km/h</title></line>"; }
    h += '<g id="needle"><line x1="' + SX + '" y1="' + (SY + 10) + '" x2="' + SX + '" y2="' + (SY - SR + 16) +
         '" stroke="#ebe8e2" stroke-width="3" stroke-linecap="round"/></g><circle cx="' + SX + '" cy="' + SY + '" r="7" fill="#ebe8e2"/>' +
         '<text id="spnum" x="' + SX + '" y="' + (SY + 42) + '" text-anchor="middle" fill="#ffffff" font-size="34" font-weight="700">--</text>' +
         '<text id="spunit" x="' + SX + '" y="' + (SY + 58) + '" text-anchor="middle" fill="#c2c7cc" font-size="13">km/h</text>';
    $("speedo").innerHTML = h;
  })();
  function showSpeed(p) {
    var ok = p && p.gps, v = ok ? p.v : 0;
    $("needle").setAttribute("transform", "rotate(" + ang(v).toFixed(1) + " " + SX + " " + SY + ")");
    $("needle").style.opacity = ok ? 1 : .25;
    $("sparc").setAttribute("d", ok && v > 0.5 ? arc(SR, -120, ang(v)) : "");
    $("spnum").textContent = ok ? Math.round(v) : "--";
    $("spunit").textContent = p && !p.gps ? "no GPS signal" : "km/h";
  }

  // ---------------------------------------------------------------- G-force meter (a friction circle)
  var peakG = 0;
  P.forEach(function (p) { if (p[5] != null) peakG = Math.max(peakG, Math.abs(p[5])); if (p[6] != null) peakG = Math.max(peakG, Math.abs(p[6])); });
  var GM = Math.min(1.5, Math.max(0.5, Math.ceil(peakG * 4) / 4)), GX = 110, GY = 110, GR = 84;
  function gxy(gl, gt) {               // braking up, accelerating down, turning left left, turning right right
    var x = (gt || 0) / GM, y = (gl || 0) / GM, n = Math.sqrt(x * x + y * y);
    if (n > 1) { x /= n; y /= n; }
    return [GX + x * GR, GY + y * GR];
  }
  (function drawG() {
    var h = "";
    for (var g = 0.25; g <= GM + 1e-9; g += 0.25) {
      var r = g / GM * GR;
      h += '<circle cx="' + GX + '" cy="' + GY + '" r="' + r.toFixed(1) + '" fill="none" stroke="' + (g === GM ? "#4a5058" : "#2c3036") + '"/>' +
           '<text x="' + (GX + 3) + '" y="' + (GY - r + 12).toFixed(1) + '" fill="#8a9199" font-size="11">' + g.toFixed(2) + "</text>";
    }
    h += '<line x1="' + (GX - GR) + '" x2="' + (GX + GR) + '" y1="' + GY + '" y2="' + GY + '" stroke="#2c3036"/>' +
         '<line y1="' + (GY - GR) + '" y2="' + (GY + GR) + '" x1="' + GX + '" x2="' + GX + '" stroke="#2c3036"/>' +
         '<text x="' + GX + '" y="14" text-anchor="middle" fill="#c2c7cc" font-size="14">braking</text>' +
         '<text x="' + GX + '" y="218" text-anchor="middle" fill="#c2c7cc" font-size="14">accelerating</text>' +
         '<text x="2" y="' + (GY - 7) + '" fill="#c2c7cc" font-size="14">left</text>' +
         '<text x="218" y="' + (GY - 7) + '" text-anchor="end" fill="#c2c7cc" font-size="14">right</text>' +
         '<path id="gtrail" fill="none" stroke="#ffb300" stroke-opacity=".45" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>' +
         '<circle id="gdot" r="8" fill="#ffb300" stroke="#fff" stroke-width="2"/>';
    $("gmeter").innerHTML = h;
  })();
  function showG(s, p) {
    var d = "", i = index(s - 10), j = 0;
    for (; i < P.length && P[i][0] <= s; i++) {
      if (P[i][5] == null) continue;
      if (j && P[i][0] - P[i - 1][0] > GAP) j = 0;
      var q = gxy(P[i][5], P[i][6]);
      d += (j++ ? "L" : "M") + q[0].toFixed(1) + " " + q[1].toFixed(1);
    }
    var ok = p && p.gps && p.gl != null, dot = $("gdot");
    if (ok) { var c = gxy(p.gl, p.gt); d += (j ? "L" : "M") + c[0].toFixed(1) + " " + c[1].toFixed(1);
      dot.setAttribute("cx", c[0].toFixed(1)); dot.setAttribute("cy", c[1].toFixed(1)); }
    dot.style.display = ok ? "" : "none";
    $("gtrail").setAttribute("d", d);
    var words = [];
    if (ok) {
      if (Math.abs(p.gl) >= 0.05) words.push(gtext(p.gl) + (p.gl < 0 ? " braking" : " accelerating"));
      if (Math.abs(p.gt) >= 0.05) words.push(gtext(p.gt) + " turning " + (p.gt < 0 ? "left" : "right"));
    }
    $("gread").textContent = !p ? "" : !p.gps ? "no GPS signal" : p.gl == null ? "--" : words.join(", ") || "steady";
  }

  // ---------------------------------------------------------------- records for this drive
  (function records() {
    var top = null, brake = null, acc = null, turn = null, stopped = 0, moving = 0, dist = 0;
    for (var i = 0; i < P.length; i++) {
      var p = P[i];
      if (!top || p[3] > top[3]) top = p;
      if (p[5] != null && (!brake || p[5] < brake[5])) brake = p;
      if (p[5] != null && (!acc || p[5] > acc[5])) acc = p;
      if (p[6] != null && (!turn || Math.abs(p[6]) > Math.abs(turn[6]))) turn = p;
      if (i) { var step = P[i][0] - P[i - 1][0];
        if (step <= GAP) { if (p[3] < 3) stopped += step; else { moving += step; dist += step * p[3] / 3600; } } }
    }
    var rows = [];
    if (top) rows.push(["Top speed", Math.round(top[3]) + " km/h", top[0]]);
    if (brake && brake[5] < -0.05) rows.push(["Hardest braking", gtext(brake[5]), brake[0]]);
    if (acc && acc[5] > 0.05) rows.push(["Hardest acceleration", gtext(acc[5]), acc[0]]);
    if (turn && Math.abs(turn[6]) > 0.05) rows.push(["Sharpest turn", gtext(turn[6]) + (turn[6] < 0 ? " left" : " right"), turn[0]]);
    if (moving > 60) rows.push(["Average while moving", Math.round(dist / moving * 3600) + " km/h", null]);
    if (stopped >= 30) rows.push(["Stopped", dur(stopped), null]);
    var lost = gaps.reduce(function (t, g) { return t + g.s1 - g.s0; }, 0);
    if (gaps.length) rows.push(["No GPS signal", dur(lost) + (gaps.length > 1 ? " in " + gaps.length + " stretches" : ""), gaps[0].s0]);
    rows.forEach(function (r) {
      var li = document.createElement("li"), el = document.createElement(r[2] === null ? "div" : "button");
      el.innerHTML = '<span class="k"></span><span class="v"></span><span class="t"></span>';
      el.children[0].textContent = r[0];
      el.children[1].textContent = r[1];
      el.children[2].textContent = r[2] === null ? "" : clock(r[2]);
      if (r[2] !== null) { el.title = "Jump to " + clock(r[2]); el.onclick = function () { seek(Math.max(tMin, r[2] - 5), true); }; }
      li.appendChild(el); $("records").appendChild(li);
    });
    if (!rows.length) $("records").innerHTML = "<li style='color:var(--muted)'>No GPS track for this drive.</li>";
  })();

  // ---------------------------------------------------------------- chart: speed or G-force over time
  var chart = $("chart"), CH = 180, padL = 44, padR = 12, padT = 10, padB = 24, cw = 800, mode = "speed";
  var vMax = Math.max(20, Math.ceil(maxOf(P.map(function (p) { return p[3]; }).concat([0])) / 20) * 20);
  var gRange = Math.max(0.25, Math.ceil(peakG * 4) / 4);
  function yLo() { return mode === "speed" ? 0 : -gRange; }
  function yHi() { return mode === "speed" ? vMax : gRange; }
  function cx(s) { return padL + (s - tMin) / Math.max(1, tMax - tMin) * (cw - padL - padR); }
  function cy(v) { return padT + (yHi() - v) / (yHi() - yLo()) * (CH - padT - padB); }
  function pathOf(seg, col) {        // a line through the points that have this value
    var d = "", pen = false;
    seg.forEach(function (p) {
      if (p[col] == null) { pen = false; return; }
      d += (pen ? "L" : "M") + cx(p[0]).toFixed(1) + " " + cy(p[col]).toFixed(1); pen = true;
    });
    return d;
  }
  [["speed", "Speed"], ["g", "G-force"]].forEach(function (t) {
    button($("tabs"), t[1], "", function () { mode = t[0]; drawChart(); }).dataset.mode = t[0];
  });
  var playhead, hover;
  function drawChart() {
    Array.prototype.forEach.call($("tabs").children, function (b) { b.setAttribute("aria-pressed", b.dataset.mode === mode); });
    $("legend").innerHTML = mode === "speed" ? "" :
      '<span><i style="background:#5aa9ff"></i>accelerating up, braking down</span>' +
      '<span><i style="background:#c77dff"></i>turning right up, left down</span>';
    cw = Math.max(320, Math.round(chart.getBoundingClientRect().width) || 800);
    chart.setAttribute("viewBox", "0 0 " + cw + " " + CH);
    var h = '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">' +
            '<line y2="6" stroke="#9aa1a9" stroke-opacity=".25" stroke-width="3"/></pattern></defs>';
    var step = mode === "g" ? (gRange <= 0.5 ? 0.25 : 0.5) : vMax <= 60 ? 20 : vMax <= 140 ? 40 : 50;
    for (var v = yLo(); v <= yHi() + 1e-9; v += step)
      h += '<line x1="' + padL + '" x2="' + (cw - padR) + '" y1="' + cy(v) + '" y2="' + cy(v) + '" stroke="' +
           (Math.abs(v) < 1e-9 && mode === "g" ? "#4a5058" : "#2c3036") + '"/>' +
           '<text x="' + (padL - 6) + '" y="' + (cy(v) + 4) + '" text-anchor="end">' + (mode === "g" ? v.toFixed(2) : v) + "</text>";
    var span = tMax - tMin, steps = [30, 60, 120, 300, 600, 900, 1800, 3600, 7200], ts = steps[steps.length - 1];
    for (var i = 0; i < steps.length; i++) if (span / steps[i] <= Math.max(3, cw / 110)) { ts = steps[i]; break; }
    for (var s = Math.ceil((base + tMin) / ts) * ts - base; s <= tMax; s += ts)
      h += '<line x1="' + cx(s) + '" x2="' + cx(s) + '" y1="' + padT + '" y2="' + (CH - padB) + '" stroke="#24282d"/>' +
           '<text x="' + cx(s) + '" y="' + (CH - 6) + '" text-anchor="middle">' + clock(s).slice(0, ts < 60 ? 8 : 5) + "</text>";
    gaps.forEach(function (g) {
      var x0 = cx(g.s0), x1 = cx(g.s1);
      h += '<rect x="' + x0.toFixed(1) + '" y="' + padT + '" width="' + (x1 - x0).toFixed(1) + '" height="' + (CH - padT - padB) +
           '" fill="url(#hatch)"><title>' + gapNote(g) + "</title></rect>";
      if (x1 - x0 > 46) h += '<text x="' + ((x0 + x1) / 2).toFixed(1) + '" y="' + (CH - padB - 6) + '" text-anchor="middle">no GPS</text>';
    });
    segments().forEach(function (seg) {
      if (!seg.length) return;
      if (mode === "speed") {
        var d = pathOf(seg, 3);
        h += '<path d="' + d + "L" + cx(seg[seg.length - 1][0]).toFixed(1) + " " + cy(0) + "L" + cx(seg[0][0]).toFixed(1) + " " +
             cy(0) + 'Z" fill="#ffb300" fill-opacity=".12"/><path d="' + d + '" fill="none" stroke="#ffb300" stroke-width="2" stroke-linejoin="round"/>';
      } else {
        h += '<path d="' + pathOf(seg, 6) + '" fill="none" stroke="#c77dff" stroke-width="1.6" stroke-linejoin="round"/>' +
             '<path d="' + pathOf(seg, 5) + '" fill="none" stroke="#5aa9ff" stroke-width="1.6" stroke-linejoin="round"/>';
      }
    });
    D.events.forEach(function (ev, n) {
      var x = cx(ev.s), c = COLORS[ev.kind] || "#fff";
      h += '<g class="ev" data-n="' + n + '" style="cursor:pointer"><line x1="' + x + '" x2="' + x + '" y1="' + padT +
           '" y2="' + (CH - padB) + '" stroke="' + c + '" stroke-width="2" stroke-dasharray="3 3"/>' +
           '<circle cx="' + x + '" cy="' + (padT + 6) + '" r="6" fill="' + c + '"/><title>' + clock(ev.s) + " " +
           ev.label.replace(/</g, "&lt;") + "</title></g>";
    });
    h += '<line id="hoverline" y1="' + padT + '" y2="' + (CH - padB) + '" stroke="#ebe8e2" stroke-opacity=".35" visibility="hidden"/>' +
         '<text id="hovertext" y="' + (padT + 12) + '" visibility="hidden" style="fill:#ebe8e2"></text>' +
         '<line id="playhead" y1="' + (padT - 4) + '" y2="' + (CH - padB) + '" stroke="#fff" stroke-width="2"/>';
    chart.innerHTML = h;
    playhead = $("playhead"); hover = [$("hoverline"), $("hovertext")];
    Array.prototype.forEach.call(chart.querySelectorAll(".ev"), function (g) {
      g.addEventListener("click", function (e) { e.stopPropagation(); seek(D.events[+g.dataset.n].s - 5, true); });
    });
    update();
  }
  function chartTime(e) {
    var r = chart.getBoundingClientRect(), x = (e.clientX - r.left) * cw / r.width;
    return Math.min(tMax, Math.max(tMin, tMin + (x - padL) / (cw - padL - padR) * (tMax - tMin)));
  }
  chart.addEventListener("click", function (e) { seek(chartTime(e), !video.paused); });
  chart.addEventListener("mousemove", function (e) {
    var s = chartTime(e), p = at(s), x = cx(s), txt = clock(s);
    if (p && !p.gps) txt += "  no GPS";
    else if (p && mode === "speed") txt += "  " + Math.round(p.v) + " km/h";
    else if (p && p.gl != null) txt += "  forward " + p.gl.toFixed(2) + " g, sideways " + (p.gt || 0).toFixed(2) + " g";
    hover[0].setAttribute("x1", x); hover[0].setAttribute("x2", x); hover[0].setAttribute("visibility", "visible");
    hover[1].textContent = txt;
    hover[1].setAttribute("x", x + (x > cw - 260 ? -8 : 8)); hover[1].setAttribute("text-anchor", x > cw - 260 ? "end" : "start");
    hover[1].setAttribute("visibility", "visible");
  });
  chart.addEventListener("mouseleave", function () { hover.forEach(function (n) { n.setAttribute("visibility", "hidden"); }); });
  window.addEventListener("resize", drawChart);

  // ---------------------------------------------------------------- moments list
  if (!D.events.length) $("moments").innerHTML = "<h2>Moments</h2><p style='margin:0;color:var(--muted)'>No hard braking, " +
    "sharp acceleration, sharp turns or emergency clips on this drive.</p>";
  D.events.forEach(function (ev) {
    var li = document.createElement("li"), b = document.createElement("button");
    b.innerHTML = '<span class="dot" style="background:' + (COLORS[ev.kind] || "#fff") + '"></span><span class="when">' +
      clock(ev.s) + "</span><span></span><span class=\"saved\"></span>";
    b.children[2].textContent = ev.label;
    b.children[3].textContent = ev.note || "";
    b.onclick = function () { seek(ev.s - 5, true); window.scrollTo({ top: 0, behavior: "smooth" }); };
    li.appendChild(b); $("list").appendChild(li);
  });

  // ---------------------------------------------------------------- keep everything in step with the video
  function update(sForce) {
    var s = typeof sForce === "number" ? sForce : now(), p = at(s);
    $("clock").textContent = clock(s);
    $("speed").textContent = !p ? "-- km/h" : p.gps ? Math.round(p.v) + " km/h" : "no GPS";
    $("heading").textContent = p && p.gps ? Math.round(p.h) + "° " + compass(p.h) : "";
    if (p && marker) {
      marker.setLatLng([p.lat, p.lon]);
      marker.setStyle({ fillOpacity: p.gps ? 1 : 0.3 });
      if ($("follow").checked && !map.getBounds().pad(-0.15).contains(marker.getLatLng())) map.panTo(marker.getLatLng());
    }
    if (p && svgMarker) { var q = project(p.lat, p.lon); svgMarker.setAttribute("cx", q[0]); svgMarker.setAttribute("cy", q[1]);
      svgMarker.setAttribute("fill-opacity", p.gps ? 1 : 0.3); }
    if (playhead) { var x = cx(Math.min(tMax, Math.max(tMin, s))); playhead.setAttribute("x1", x); playhead.setAttribute("x2", x); }
    showSpeed(p);
    showG(s, p);
  }
  var lastSync = 0;
  function loop(t) {
    update();
    if (t - lastSync > 300) { lastSync = t; syncPip(false); }
    if (!video.paused && !video.ended) requestAnimationFrame(loop);
  }
  video.addEventListener("play", function () { syncPip(true); requestAnimationFrame(loop); });
  video.addEventListener("pause", function () { syncPip(true); });
  video.addEventListener("seeked", function () { update(); syncPip(true); });
  video.addEventListener("timeupdate", function () { if (video.paused) update(); });

  document.addEventListener("keydown", function (e) {
    var tag = e.target && e.target.tagName;
    if (e.metaKey || e.ctrlKey || e.altKey || tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
    var k = e.key, s = now(), handled = true;
    if (k === " " && tag !== "BUTTON") { if (video.paused) video.play().catch(function () {}); else video.pause(); }
    else if (k === "ArrowLeft" || k === "ArrowRight")
      seek(Math.min(tMax, Math.max(tMin, s + (k === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 30 : 5))), !video.paused);
    else if (k === "c" || k === "C") switchTo(otherCam());
    else if ((k === "b" || k === "B") && bothButton) bothButton.click();
    else if (k === "g" || k === "G") gaugeButton.click();
    else if (k === "f" || k === "F") fullScreen();
    else if (k >= "1" && k <= String(RATES.length)) setRate(RATES[+k - 1]);
    else handled = false;
    if (handled) e.preventDefault();
  }, true);

  drawChart();
  if (D.videos.length) load(D.videos[0], 0, false);
  else showMsg("No video was found for this drive.");
  markButtons();
})();
</script>
</body>
</html>
"""


def write_replay(path: Path, title: str, start: dt.datetime, duration: float, points: Sequence[GpsPoint],
                 videos: Sequence[Tuple[str, Path, Timeline]], manoeuvres: Sequence[Manoeuvre],
                 emergencies: Sequence[Clip], tiles: bool) -> None:
    from html import escape
    from urllib.parse import quote
    t0 = min([start] + [p.time for p in points[:1]])

    def rel(t: dt.datetime) -> float:
        return round((t - t0).total_seconds(), 2)

    def place(t: dt.datetime) -> Tuple[float, float]:
        p = min(points, key=lambda p: abs((p.time - t).total_seconds()))
        return p.lat, p.lon

    events = []
    for m in manoeuvres:
        events.append({"s": rel(m.time), "kind": m.kind, "label": m.label, "lat": m.lat, "lon": m.lon,
                       "note": f"saved by the camera ({m.saved_by})" if m.saved_by else "not saved by the camera"})
    for c in emergencies:
        lat, lon = place(c.trigger)
        events.append({"s": rel(c.trigger), "kind": "emergency clip", "label": "Emergency clip (the camera's G-sensor "
                       "or button)", "lat": lat, "lon": lon, "note": c.path.name})
    events.sort(key=lambda e: e["s"])
    forces = point_forces(points)
    end = start + dt.timedelta(seconds=duration)
    data = {
        "title": title,
        "when": f"{start:%d %b %Y, %H:%M}-{end:%H:%M}",
        "t0": t0.isoformat(sep=" ", timespec="seconds"),
        "duration": round(duration, 1),
        "distance_km": round(track_distance_km(points), 2),
        "max_speed": max((p.speed_kmh for p in points), default=0),
        "tiles": tiles,
        "points": [[rel(p.time), round(p.lat, 6), round(p.lon, 6), p.speed_kmh, p.heading] + list(g or (None, None))
                   for p, g in zip(points, forces)],
        "videos": [{"camera": cam, "name": f.name, "src": quote(f.name),
                    "timeline": [[round(off, 3), rel(start), round(d, 3)] for off, start, d in tl]}
                   for cam, f, tl in videos],
        "events": events,
    }
    blob = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    html = (REPLAY_HTML.replace("__TITLE__", escape(title)).replace("__LEAFLET__", LEAFLET_TAGS if tiles else "")
            .replace("__DATA__", blob))
    path.write_text(html, encoding="utf-8")


# --------------------------------------------------------------------------- road-trip film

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
        _HWACCEL = found          # set once it's known: worker threads asking meanwhile probe too, never get []
    return _HWACCEL


def film_encoder(final: bool) -> List[str]:
    """Intermediate pieces are near-lossless and fast; the final film is a normal, widely playable H.264."""
    if has_encoder("libx264"):
        if final:
            return ["-c:v", "libx264", "-preset", "medium", "-crf", "22", "-maxrate", "8M", "-bufsize", "16M",
                    "-profile:v", "high", "-pix_fmt", "yuv420p"]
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
    if src_w / usable >= target:                      # usable area is wider than the frame: trim the sides
        ch, cw = usable, int(usable * target)
    else:                                             # taller: keep the full width, sit the frame on the road
        cw, ch = src_w, int(src_w / target)
    cw, ch = cw // 2 * 2, ch // 2 * 2
    x, y = (src_w - cw) // 2, usable - ch
    if (cw, ch) == (src_w, src_h):
        return f"scale={out_w}:{out_h}"
    return f"crop={cw}:{ch}:{x}:{y},scale={out_w}:{out_h}"


def write_ppm(cv: Canvas, path: Path) -> None:
    with open(path, "wb") as f:
        f.write(f"P6 {cv.w} {cv.h} 255\n".encode())
        f.write(bytes(cv.px))


def render_still(cv: Canvas, seconds: float, out: Path) -> bool:
    with tempfile.TemporaryDirectory() as td:
        ppm = Path(td) / "card.ppm"
        write_ppm(cv, ppm)
        fade = min(0.5, seconds / 4)
        ok, err = run_ffmpeg(["-loop", "1", "-framerate", str(FILM_FPS), "-t", f"{seconds:.2f}", "-i", str(ppm),
                              "-vf", f"fade=t=in:d={fade}:st=0,fade=t=out:d={fade}:st={seconds - fade:.2f},format=yuv420p",
                              "-r", str(FILM_FPS)] + film_encoder(False) + [str(out)])
    if not ok:
        warn(err)
    return ok


def keyframe_interval(clip: Clip) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey", "-show_entries",
                        "frame=pts_time", "-read_intervals", "%+12", "-of", "csv=p=0", str(clip.path)],
                       capture_output=True, text=True)
    times = [float(x) for x in re.findall(r"[\d.]+", r.stdout)]
    if len(times) < 3:
        return 99.0
    return (times[-1] - times[0]) / (len(times) - 1)


@dataclass
class Piece:
    clip: Clip
    t0: float
    t1: float
    factor: float
    out: Path


def footage_pieces(cover: Pieces, ws: dt.datetime, we: dt.datetime, factor: float, out_dir: Path,
                   tag: str) -> List[Piece]:
    """The parts of the footage (from coverage()) between ws and we, to be sped up `factor` times."""
    pieces = []
    for k, (c, p0, p1) in enumerate(cover):
        t0 = max(p0, (ws - c.start).total_seconds())
        t1 = min(p1, (we - c.start).total_seconds())
        if t1 - t0 >= max(0.2, factor / FILM_FPS):
            pieces.append(Piece(c, t0, t1, factor, out_dir / f"{tag}_{k:04d}.mp4"))
    return pieces


def render_piece(piece: Piece, vf: str, gop: float) -> bool:
    keyframes = piece.factor >= FILM_FPS * gop * 1.05   # keyframes alone give a frame for every film frame
    hw = hwaccel_args()
    # -discard makes ffmpeg read only the keyframes from the file (5x less to read from an SD card)
    tail = (["-discard:v", "nokey", "-skip_frame", "nokey"] if keyframes else []) + [
        "-ss", f"{piece.t0:.3f}", "-t", f"{piece.t1 - piece.t0:.3f}", "-i", str(piece.clip.path), "-an",
        "-map", "0:v:0", "-vf", f"setpts=(PTS-STARTPTS)/{piece.factor:.4f},fps={FILM_FPS},{vf},format=yuv420p"
    ] + film_encoder(False) + [str(piece.out)]
    ok, err = run_ffmpeg(hw + tail)
    if not ok and hw:                                    # hardware decoding can fail on odd files: try without it
        ok, err = run_ffmpeg(tail)
    if ok and piece.out.exists() and media_duration(piece.out) > 0:
        return True
    warn(f"skipped part of {piece.clip.path.name}: {err.strip()[:200]}")
    return False


def fit_text(cv: Canvas, s: str, y: int, color, scale: int, margin: int = 80) -> None:
    while scale > 1 and text_width(s, scale) > cv.w - 2 * margin:
        scale -= 1
    cv.text((cv.w - text_width(s, scale)) // 2, y, s, color, scale)


def title_card(w: int, h: int, title: str, lines: Sequence[str]) -> Canvas:
    cv = Canvas(w, h, (20, 22, 25))
    big = max(4, h // 90)
    y = h // 2 - 7 * big
    fit_text(cv, title, y, WHITE, big)
    cv.rect((w - 6 * big * 4) // 2, y + 7 * big + 3 * big, 6 * big * 4, max(3, big // 2), AMBER)
    small = max(2, big // 2)
    for k, line in enumerate(lines):
        fit_text(cv, line, y + 7 * big + 6 * big + k * 10 * small, GREY if k else AMBER, small)
    return cv


def speed_color(v: float, vmax: float):
    """Teal when slow, amber in the middle, red at the top speed of the trip."""
    f = max(0.0, min(1.0, v / max(vmax, 1)))
    stops = [(0.0, (64, 196, 190)), (0.55, (255, 179, 0)), (1.0, (255, 90, 79))]
    for (f0, c0), (f1, c1) in zip(stops, stops[1:]):
        if f <= f1:
            k = (f - f0) / (f1 - f0)
            return tuple(int(a + (b - a) * k) for a, b in zip(c0, c1))
    return stops[-1][1]


def render_route(points: Sequence[GpsPoint], w: int, h: int, header: str, out: Path) -> bool:
    """An animated drawing of the route, coloured by speed, ending with a short hold."""
    pts = [p for p in points if p.lat or p.lon]
    if len(pts) < 2:
        return False
    step = max(1, len(pts) // 1500)
    pts = pts[::step] + ([pts[-1]] if (len(pts) - 1) % step else [])
    la0, la1 = min(p.lat for p in pts), max(p.lat for p in pts)
    lo0, lo1 = min(p.lon for p in pts), max(p.lon for p in pts)
    k = math.cos(math.radians((la0 + la1) / 2))
    top, margin = h // 6, h // 12
    sc = min((w - 2 * margin) / max((lo1 - lo0) * k, 1e-9), (h - top - 2 * margin) / max(la1 - la0, 1e-9))
    ox = (w - (lo1 - lo0) * k * sc) / 2
    oy = top + (h - top - (la1 - la0) * sc) / 2

    def xy(p: GpsPoint) -> Tuple[int, int]:
        return int(ox + (p.lon - lo0) * k * sc), int(oy + (la1 - p.lat) * sc)

    vmax = max(p.speed_kmh for p in pts)
    cv = Canvas(w, h, (20, 22, 25))
    scale = max(2, h // 180)
    fit_text(cv, header, h // 14, WHITE, scale)
    lw = max(3, h // 220)
    frames = FILM_FPS * 3                       # the line takes 3 s to draw, however many points there are
    log = tempfile.TemporaryFile()      # not a pipe: one nobody reads until the end fills up and stalls ffmpeg
    proc = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                             "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-framerate", str(FILM_FPS), "-i", "-",
                             "-vf", f"tpad=stop_mode=clone:stop_duration=2,fade=t=out:st={frames / FILM_FPS + 1.5:.2f}:d=0.5,"
                             "format=yuv420p"] + film_encoder(False) + [str(out)],
                            stdin=subprocess.PIPE, stderr=log)
    x0, y0 = xy(pts[0])
    cv.disc(x0, y0, lw * 3, (64, 196, 190))
    small = max(2, scale - 1)

    def label(p: GpsPoint, color) -> None:
        px, py = xy(p)
        s = f"{p.time:%H:%M}"
        tx = min(max(8, px + lw * 4), w - text_width(s, small) - 8)
        ty = min(max(top, py - 7 * small - lw * 4), h - 7 * small - 8)
        cv.text(tx, ty, s, color, small)

    label(pts[0], (64, 196, 190))
    i, n = 0, len(pts) - 1
    try:
        for f in range(frames):
            upto = round((f + 1) * n / frames)
            while i < upto:
                a, b = pts[i], pts[i + 1]
                if (b.time - a.time).total_seconds() <= 30:          # don't draw across gaps in the GPS track
                    cv.line(*xy(a), *xy(b), speed_color((a.speed_kmh + b.speed_kmh) / 2, vmax), lw)
                i += 1
            if f == frames - 1:
                cv.disc(*xy(pts[-1]), lw * 3, (255, 90, 79))
                label(pts[-1], (255, 90, 79))
            proc.stdin.write(bytes(cv.px))
        proc.stdin.close()
    except BrokenPipeError:
        pass
    proc.wait()
    log.seek(0)
    err = log.read().decode(errors="replace")
    log.close()
    if proc.returncode != 0:
        warn(err.strip()[:300])
    return proc.returncode == 0


def parse_keep(text: str, clips: Sequence[Clip]) -> Tuple[dt.datetime, dt.datetime]:
    """'2026-11-19 16:59:10+30' -> 30 seconds from then. Without '+SECONDS', 15 seconds."""
    when, plus, secs = text.rpartition("+")
    if not plus or not secs.strip().replace(".", "", 1).isdigit():
        when, secs = text, "15"
    start = parse_when(when, clips)
    return start, start + dt.timedelta(seconds=float(secs))


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", ascii_text(text).lower()).strip("-")
    return s[:60] or "road-trip"


def ascii_text(text: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def drawable(text: str) -> str:
    """Only the characters the pixel font has; others become spaces."""
    s = "".join(ch if ch.upper() in FONT_5X7 else " " for ch in ascii_text(text))
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------- card health

@dataclass
class Finding:
    status: str              # "ok", "check" or "problem"
    title: str
    details: List[str]

    def to_dict(self) -> dict:
        return {"status": self.status, "title": self.title, "details": self.details}


def card_volume(path: Path) -> Optional[Path]:
    """The mount point of a removable card or drive holding `path`, or None if it's on the computer's own disk."""
    p = path.resolve()
    if platform.system() == "Windows":
        drive = Path(p.anchor)
        return drive if p.anchor and not p.anchor.upper().startswith(os.environ.get("SystemDrive", "C:").upper()) else None
    for parent in [p, *p.parents]:
        if os.path.ismount(parent):
            parts = parent.parts
            if len(parts) >= 3 and parts[1] in ("Volumes", "media", "mnt") or parts[1:3] == ("run", "media"):
                return parent
            return None
    return None


def card_space(path: Path, size_gb: Optional[float], *, root_only: bool = False
               ) -> Tuple[Optional[Path], Optional[float], Optional[int]]:
    """Return the card's mount point, capacity and free bytes when known."""
    if size_gb:
        return None, size_gb * 1e9, None
    try:
        vol = card_volume(path)
        if vol and (not root_only or path.resolve() == vol):
            usage = shutil.disk_usage(vol)
            if 0 < usage.total <= 1.1e12:  # Larger volumes are likely to be backup drives.
                return vol, usage.total, usage.free
    except OSError:
        pass  # A capacity estimate is optional, even if the card has been ejected.
    return None, None, None


def recording_rates(files: Iterable[Tuple[Clip, int]]) -> Dict[str, int]:
    """Bytes per hour for each camera, weighted by normal recording duration."""
    seconds: Dict[str, float] = {}
    sizes: Dict[str, int] = {}
    for clip, size in files:
        cam = clip.camera
        seconds[cam] = seconds.get(cam, 0) + clip.duration
        sizes[cam] = sizes.get(cam, 0) + size
    return {cam: round(sizes[cam] * 3600 / seconds[cam])
            for cam in sorted(seconds, key=lambda k: CAMERA_ORDER.get(k, 9)) if seconds[cam] > 0}


def recording_hours(total: Optional[float], per_hour: int) -> Optional[float]:
    return total * 0.97 / per_hour if total and per_hour else None


def deep_check(clip: Clip) -> str:
    """Decode every keyframe; returns ffmpeg's first error, or "" if the clip decodes cleanly."""
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error"] + hwaccel_args() +
                       ["-discard:v", "nokey", "-skip_frame", "nokey", "-i", str(clip.path), "-map", "0:v:0",
                        "-f", "null", "-"],
                       capture_output=True, text=True)
    lines = [ln for ln in r.stderr.splitlines() if ln.strip()]
    if r.returncode != 0 and not lines:
        lines = ["ffmpeg couldn't decode it"]
    return lines[0] if lines else ""


def speed_near(clips: Sequence[Clip], t: dt.datetime) -> Optional[float]:
    """GPS speed within 3 s of t, reading only the clips recorded around then (GPS reads are slow on SD cards)."""
    near = [c for c in clips if c.start - dt.timedelta(seconds=3) <= t <= c.end + dt.timedelta(seconds=3)]
    best = None
    for c in near:
        for p in read_gps(c) or []:
            d = abs((p.time - t).total_seconds())
            if d <= 3 and (best is None or d < best[0]):
                best = (d, p.speed_kmh)
    return best[1] if best else None


def health_report(clips: Sequence[Clip], broken: Sequence[Clip], gap_min: float, deep: bool,
                  now: dt.datetime) -> Tuple[List[Finding], dict]:
    findings: List[Finding] = []
    normal = [c for c in clips if c.kind == "normal"]
    drives = group_trips(clips, gap_min)          # with the emergency clips that fill their gaps

    # 1. Files that can't be read.
    if broken:
        typical = {}
        for cam in {c.camera for c in normal}:
            durs = sorted(c.duration for c in normal if c.camera == cam)
            typical[cam] = durs[len(durs) // 2]
        last_of_drive, mid = [], []
        for b in broken:
            t, limit = b.name_time, typical.get(b.camera, 180) + 15
            nxt = b.kind == "normal" and t is not None and any(
                c.camera == b.camera and 0 < (c.start - t).total_seconds() <= limit for c in normal)
            (mid if nxt else last_of_drive).append(b)
        details = [f"{b.path.name}: recorded in the middle of a drive" for b in mid] + \
                  [f"{b.path.name}: " + ("the last clip before the camera stopped" if b.kind == "normal" else
                                         f"{b.kind} clip") for b in last_of_drive]
        if mid:
            findings.append(Finding("problem", f"{len(broken)} clip(s) can't be read, {len(mid)} of them in the middle "
                                    "of a drive", details))
        else:
            findings.append(Finding("check", f"{len(broken)} clip(s) can't be read; each was the last one before the "
                                    "camera stopped, which usually means the power was cut while saving", details))
    else:
        findings.append(Finding("ok", f"All {len(clips)} clips can be read", []))
    if deep:
        info(f"Decoding every keyframe of {len(clips)} clip(s) ...")
        with ThreadPoolExecutor(max_workers=3) as pool:
            errors = list(pool.map(deep_check, clips))
        bad = [(c, e) for c, e in zip(clips, errors) if e]
        if bad:
            findings.append(Finding("problem", f"{len(bad)} clip(s) have damaged video",
                                    [f"{c.path.name}: {e}" for c, e in bad[:20]]))
        else:
            findings.append(Finding("ok", "Every keyframe decodes cleanly", []))

    # 2. Gaps in the recording while driving, and cameras that recorded less than the others.
    gaps: List[dict] = []
    overlaps: List[str] = []
    short: List[str] = []
    typical = {}
    for cam in {c.camera for c in normal}:
        durs = sorted(c.duration for c in normal if c.camera == cam)
        typical[cam] = durs[len(durs) // 2] if len(durs) >= 3 else None
    for t in drives:
        for cam in t.cameras:
            pieces = coverage(t.camera_clips(cam))
            for (a, _, a1), (b, b0, _) in zip(pieces, pieces[1:]):
                a_end = a.start + dt.timedelta(seconds=a1)
                b_start = b.start + dt.timedelta(seconds=b0)
                gap = (b_start - a_end).total_seconds()
                unreadable = any(x.camera == cam and x.name_time and
                                 (a_end - x.name_time).total_seconds() <= 5 and x.name_time < b_start for x in broken)
                if gap > 2.0 and not unreadable:                  # an unreadable clip is reported above
                    speeds = [v for v in (speed_near(t.clips, a_end), speed_near(t.clips, b_start)) if v is not None]
                    gaps.append({"time": a_end, "cams": [cam], "secs": gap, "a": a, "b": b,
                                 "speed": max(speeds) if speeds else None})
                elif gap <= 2.0 and a.kind == "normal" and b.kind == "normal" and typical.get(cam) and \
                        a.duration < 0.9 * typical[cam] - 1 and a1 >= a.duration - 0.5:
                    # a new clip began straight away, with no emergency clip in between: the camera restarted
                    short.append(f"{a.path.name}: {human_dur(a.duration)}, usually {human_dur(typical[cam])}")
            mine = [c for c in t.camera_clips(cam) if c.kind == "normal"]
            for a, b in zip(mine, mine[1:]):
                if (b.start - a.end).total_seconds() < -5:
                    overlaps.append(f"{a.path.name} and {b.path.name} overlap by {human_dur((a.end - b.start).total_seconds())}")
    # The same pause on every camera is one event: the camera stopped recording.
    merged: List[dict] = []
    for g in sorted(gaps, key=lambda g: g["time"]):
        m = next((x for x in merged if abs((x["time"] - g["time"]).total_seconds()) <= 3
                  and abs(x["secs"] - g["secs"]) <= 3 and g["cams"][0] not in x["cams"]), None)
        if m:
            m["cams"] += g["cams"]
            if g["speed"] is not None:
                m["speed"] = max(m["speed"] or 0, g["speed"])
        else:
            merged.append(dict(g))

    def gap_line(g: dict) -> str:
        cams = " and ".join(sorted(g["cams"], key=lambda k: CAMERA_ORDER.get(k, 9)))
        at = f", at {g['speed']:.0f} km/h" if g["speed"] is not None else ""
        return (f"{fmt_time(g['time'])}: {cams} camera{'s' if len(g['cams']) > 1 else ''}, "
                f"{human_dur(g['secs'])} missing{at} (between {g['a'].path.name} and {g['b'].path.name})")
    moving = [g for g in merged if g["speed"] is None or g["speed"] >= 5]
    stopped = [g for g in merged if g["speed"] is not None and g["speed"] < 5]
    if moving:
        findings.append(Finding("problem" if len(moving) >= 3 else "check",
                                f"{len(moving)} gap(s) in the recording while driving", [gap_line(g) for g in moving[:20]]))
    else:
        findings.append(Finding("ok", "No gaps in the recording while driving", []))
    if stopped:
        findings.append(Finding("ok", f"{len(stopped)} pause(s) while the car was stopped (usually the engine was "
                                "switched off)", [gap_line(g) for g in stopped[:20]]))
    uneven = []
    for t in drives:
        cover = {cam: sum(c.duration for c in t.camera_clips(cam)) for cam in t.cameras}
        if len(cover) > 1:
            most = max(cover.values())
            for cam, secs in cover.items():
                if secs < 0.9 * most - 5:
                    uneven.append(f"drive {t.index} ({t.label()}): {cam} camera recorded {human_dur(secs)} "
                                  f"of {human_dur(most)}")
    if uneven:
        findings.append(Finding("check", "A camera recorded less than the others", uneven))

    # 3. Clips cut short: the camera started a new clip early with nothing in between.
    if short:
        findings.append(Finding("problem" if len(short) >= 3 else "check",
                                f"{len(short)} clip(s) cut short, with a new clip started straight away", short[:20]))

    # 4. The camera's clock.
    clock = []
    odd = [c for c in clips if c.name_time and (c.name_time.year < 2016 or c.name_time > now + dt.timedelta(days=1))]
    if odd:
        first = sorted(odd, key=lambda c: c.name_time)
        clock.append(f"{len(odd)} clip(s) dated {first[0].name_time:%Y-%m-%d}" +
                     (f" to {first[-1].name_time:%Y-%m-%d}" if first[-1].name_time.date() != first[0].name_time.date() else "") +
                     f", e.g. {first[0].path.name}: the clock was reset or never set")
    for cam, kind in {(c.camera, c.kind) for c in clips}:      # 70mai counts emergency clips separately
        seq = sorted((c for c in clips if (c.camera, c.kind) == (cam, kind) and c.seq is not None and c.name_time
                      and c not in odd), key=lambda c: c.seq)
        if len({c.seq for c in seq}) < len(seq):
            continue      # numbers repeat: the counter started over (a formatted card, or one that counts per day)
        for a, b in zip(seq, seq[1:]):
            back = (a.name_time - b.name_time).total_seconds()
            if 0 < b.seq - a.seq <= 5 and back > 600:
                clock.append(f"the clock went back {human_dur(back)} between {a.path.name} and {b.path.name}")
    clock += overlaps
    by_source = {}
    for c in clips:
        by_source[c.time_source] = by_source.get(c.time_source, 0) + 1
    if by_source.get("file modified time", 0) > len(clips) / 2:
        clock.append("most times come from the files' modified dates, which change if files are copied carelessly")
    if clock:
        findings.append(Finding("problem" if odd or any("went back" in x for x in clock) else "check",
                                "The camera's clock may be wrong", clock[:20]))
    else:
        findings.append(Finding("ok", "The camera's clock looks right", []))

    # 5. Emergency clips.
    events = [c for c in clips if c.kind == "event"]
    drive_hours = sum(t.duration for t in group_trips(clips, gap_min)) / 3600
    if events:
        groups = group_events(clips)
        per_hour = len(groups) / drive_hours if drive_hours > 0.25 else 0
        size = sum(c.size for c in events)
        detail = [f"{len(groups)} event(s), {len(events)} file(s), {human_size(size)}"]
        filled = sum(1 for t in drives for c in t.clips if c.kind != "normal")
        if filled:
            detail.append(f"This camera pauses normal recording while it saves an emergency clip ({filled} clip(s) "
                          "in these drives). That's normal; trips, replay and film fill those gaps with them.")
        if per_hour > 6:
            findings.append(Finding("check", f"Many emergency clips: {per_hour:.0f} per hour of driving",
                                    detail + ["The G-sensor may be set too sensitive; emergency clips aren't "
                                              "overwritten, so they slowly fill the card."]))
        else:
            findings.append(Finding("ok", f"{len(groups)} emergency clip(s)", detail))

    # Space: how fast footage is written and how long the card lasts.
    rates = recording_rates((c, c.size) for c in normal)
    dated = [c for c in clips if c not in odd]
    stats = {
        "clips": len(clips), "unreadable": len(broken), "size_bytes": sum(c.size for c in clips),
        "oldest": min((c.start for c in dated), default=None), "newest": max((c.end for c in dated), default=None),
        "oldest_normal": min((c.start for c in normal if c not in odd), default=None),
        "wrong_dates": len(odd),
        "bytes_per_hour": rates,
        "normal_hours": round(max([sum(c.duration for c in normal if c.camera == cam) for cam in rates] or [0]) / 3600, 2),
    }
    return findings, stats


# --------------------------------------------------------------------------- commands

def cmd_doctor(args) -> int:
    info(f"dashcam-toolkit {__version__}")
    info(f"Python      {platform.python_version()}  {'ok' if sys.version_info >= (3, 8) else 'too old: needs 3.8+'}")
    good = True
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if path:
            r = subprocess.run([tool, "-version"], capture_output=True, text=True)
            first = r.stdout.splitlines()[0] if r.stdout else tool
            info(f"{tool:<11} ok  ({first.split(' Copyright')[0]})")
        else:
            info(f"{tool:<11} MISSING")
            good = False
    if not good:
        info(f"\nInstall ffmpeg with:  {install_hint()}")
        return 1
    info("\nAll set.")
    return 0


def cmd_scan(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, broken = scan(paths)
    if args.json or args.clips:
        # every clip's GPS gets listed: read them side by side (cached for the loops below)
        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
            list(pool.map(read_gps, clips))
    if args.json:
        out = []
        for c in clips:
            gps = read_gps(c)
            out.append({"path": str(c.path), "start": c.start.isoformat(), "end": c.end.isoformat(),
                        "duration_s": round(c.duration, 3), "camera": c.camera, "kind": c.kind,
                        "brand": c.profile, "time_source": c.time_source, "video": c.vcodec,
                        "resolution": c.resolution, "fps": round(c.fps, 3), "audio": c.audio is not None,
                        "gps_points": len(gps) if gps else 0, "size": c.size})
        print(json.dumps({"clips": out, "broken": [str(c.path) for c in broken]}, indent=2))
        return 0
    if not clips:
        info("No readable dashcam videos found.")
        return 1
    total = sum(c.size for c in clips)
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    brands = sorted({c.profile for c in clips})
    info(f"Found {len(clips)} clip{'' if len(clips) == 1 else 's'} ({human_size(total)}) in {', '.join(str(p) for p in paths)}")
    info(f"Camera brand (from file names): {', '.join(brands)}")
    info(f"Cameras: {', '.join(cams)}")
    info(f"Recorded: {clips[0].start:%Y-%m-%d %H:%M} to {max(c.end for c in clips):%Y-%m-%d %H:%M}")
    info("")
    for kind in ("normal", "event", "parking"):
        ks = [c for c in clips if c.kind == kind]
        if not ks:
            continue
        per_cam = ", ".join(f"{cam} {sum(1 for c in ks if c.camera == cam)}" for cam in cams
                            if any(c.camera == cam for c in ks))
        label = {"normal": "Normal recording", "event": "Emergency clips", "parking": "Parking clips"}[kind]
        info(f"  {label:<17} {len(ks):>4} clip{' ' if len(ks) == 1 else 's'}  ({per_cam}), {human_dur(sum(c.duration for c in ks) / max(1, len(set(c.camera for c in ks))))} of footage")
    gps_cams = [cam for cam in cams if any(read_gps(c) for c in clips if c.camera == cam)]
    info("")
    info(f"GPS data:   {'yes, ' + ' and '.join(gps_cams) + ' camera' if gps_cams else 'none found in the files'}")
    info(f"Audio:      {'yes' if any(c.audio for c in clips) else 'no'}")
    info("Video:      " + ", ".join(sorted({f'{c.camera} {c.vcodec} {c.resolution} {c.fps:g} fps' for c in clips})))
    sources = sorted({c.time_source for c in clips})
    info(f"Times from: {', '.join(sources)}")
    if "file modified time" in sources:
        info("            (some clips had no time in their name; their times may be off)")
    trips = group_trips(clips, args.gap)
    if trips:
        info(f"\nDrives ({len(trips)}, split where recording stops for more than {args.gap:g} min):")
        for t in trips:
            info(f"  {t.index:>3}  {t.label()}  {human_dur(t.duration):>9}  {'+'.join(t.cameras):<12} "
                 f"{len(t.clips):>3} clips  {human_size(t.size)}")
    if args.clips:
        info("\nClips:")
        for c in clips:
            gps = read_gps(c)
            info(f"  {fmt_time(c.start)}  {c.kind:<7} {c.camera:<8} {human_dur(c.duration):>7}  "
                 f"{'gps' if gps else '   '}  {c.path.name}")
    return 0


def import_signature(st: os.stat_result) -> Tuple[int, ...]:
    # Ignore access time, which can change when we hash the file.
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@dataclass
class ImportMatch:
    source: os.stat_result
    target: os.stat_result
    digest: Optional[str] = None  # None for a quick size and timestamp match

    def unchanged(self, src: Path, dst: Path) -> bool:
        try:
            return (not dst.is_symlink()
                    and import_signature(src.stat()) == import_signature(self.source)
                    and import_signature(dst.stat()) == import_signature(self.target))
        except OSError:
            return False


def backup_summary(clips: Sequence[Clip], total: Optional[float], per_hour: int, today: dt.date) -> str:
    """Estimate the next backup from this import, including clips already in the library."""
    if not per_hour:
        return "Next backup: need readable normal recordings to estimate an interval."
    hours = recording_hours(total, per_hour)
    if not hours:
        return ("Next backup: card capacity unknown. Use --card-size GB with the original card's "
                "capacity (e.g. --card-size 256) for an estimate.")

    target = hours / 2
    lines = [f"Card capacity: {total / 1e9:.0f} GB at {per_hour / 1e9:.1f} GB/h",
             f"Estimated recording capacity: {hours:.1f} hours (less if space is reserved for events or parking)"]
    # Group cameras once and include emergency footage that fills gaps in normal recording.
    drives = group_trips([c for c in clips if c.kind in ("normal", "event")], 5)
    first, last = drives[0].start.date(), drives[-1].end.date()
    limit = human_dur(target * 3600) if target * 3600 >= 1 else "less than a second"
    if first.year < 2016 or last > today + dt.timedelta(days=1):
        lines.append(f"Next backup: after {limit} of driving. Check the camera clock before using a date.")
        return "\n".join(lines)

    span = (last - first).days + 1
    daily = sum(t.duration for t in drives) / span
    lines.append(f"Average daily driving: {human_dur(daily)} over {span} calendar day{'s' if span != 1 else ''}")
    # Leave half the estimated capacity for busy days and space reserved by the camera.
    days = min(7, int(target * 3600 / daily))
    if days < 1:
        lines.append(f"Recommended interval: every {limit} of driving.")
        lines.append(f"Next backup: {today} (today if driving).")
    else:
        interval = "every day" if days == 1 else f"every {days} days"
        lines.append(f"Recommended interval: {interval} or after {limit} of driving, whichever comes first.")
        lines.append(f"Next backup: {today + dt.timedelta(days=days)}")
    return "\n".join(lines)


def cmd_import(args) -> int:
    require_ffmpeg()
    src = Path(args.source).expanduser()
    dest = Path(args.dest).expanduser()
    if not src.exists():
        die(f"not found: {src}")
    if dest.resolve() == src.resolve() or src.resolve() in dest.resolve().parents:
        die("the destination can't be inside the source")
    info(f"Scanning {src} ...")
    clips, broken = scan([src])
    files = clips + broken
    if not files:
        info("No videos found to import.")
        return 1

    def target(c: Clip) -> Path:
        day = (c.start if c.ok else dt.datetime.fromtimestamp(c.path.stat().st_mtime)).strftime("%Y-%m-%d")
        sub = {"event": "events", "parking": "parking"}.get(c.kind, "")
        return dest / day / sub / c.path.name if sub else dest / day / c.path.name

    plan: List[Tuple[Clip, Path, Optional[ImportMatch]]] = []
    normal_files = []  # Save sizes now so --move never needs to reopen a deleted source.
    used = set()
    for index, c in enumerate(files, 1):
        t = base = target(c)
        source = c.path.stat()
        if c.kind == "normal" and c.ok:
            normal_files.append((c, source.st_size))
        source_hash = matched = None
        n = 1
        while t in used or t.exists() or t.is_symlink():
            if t.exists() and t.samefile(c.path):
                die(f"source and destination are the same file: {t}")
            if t not in used and not t.is_symlink() and t.is_file():
                existing = t.stat()
                if existing.st_size == source.st_size:
                    # verified_copy preserves the modification time. Never trust it for deletion.
                    if not args.move and existing.st_mtime_ns == source.st_mtime_ns:
                        matched = ImportMatch(source, existing)
                        break
                    info(f"  checking SHA-256 [{index}/{len(files)}]  {t.relative_to(dest)}")
                    source_hash = source_hash or sha256_file(c.path)
                    if sha256_file(t) == source_hash:
                        matched = ImportMatch(source, existing, source_hash)
                        break
            n += 1
            t = base.with_name(f"{c.camera}_{base.stem}{'' if n == 2 else f'-{n}'}{base.suffix}")
        used.add(t)
        plan.append((c, t, matched))

    need = sum(c.size for c, t, matched in plan if not matched)
    if not args.dry_run:
        # Reclaim space before the free-space check, once per destination folder.
        for folder in {t.parent for _, t, _ in plan}:
            cleanup_copies(folder)
    root = next((p for p in [dest, *dest.parents] if p.exists()), None)
    if root is None:
        die(f"can't reach the destination: {dest}")
    free = shutil.disk_usage(root).free
    info(f"Importing {len(plan)} files from {src} to {dest} ({human_size(need)} to copy, {human_size(free)} free)")
    if need > free:
        die("not enough free space at the destination")
    if args.dry_run:
        for c, t, matched in plan:
            state = "already there" if matched else "copy"
            info(f"  {state:<13} {c.path.relative_to(src) if src.is_dir() else c.path.name} -> {t.relative_to(dest)}")
        info("\nDry run: nothing was copied.")
        return 0
    dest.mkdir(parents=True, exist_ok=True)

    copied = skipped = failed = moved = 0
    listed: Dict[Path, set] = {}
    for c, t, matched in plan:
        rel = t.relative_to(dest)
        day_dir = dest / rel.parts[0]
        sums_file, in_day = day_dir / "SHA256SUMS", str(t.relative_to(day_dir))
        if matched:
            # A long import can leave time for either file to change after comparison.
            if not matched.unchanged(c.path, t) or (args.move and not matched.digest):
                failed += 1
                warn(f"{rel} changed during import; leaving the source in place")
                continue
            digest = matched.digest
            if digest is None:
                if sums_file not in listed:
                    try:
                        text = sums_file.read_text(encoding="utf-8")
                    except FileNotFoundError:
                        text = ""
                    listed[sums_file] = {line.partition("  ")[2] for line in text.splitlines()}
                if in_day not in listed[sums_file]:
                    # A run stopped between saving this copy and listing it.
                    info(f"  adding missing checksum  {rel}")
                    digest = sha256_file(t)
                    if sha256_file(c.path) != digest:
                        failed += 1
                        warn(f"{rel} has the source's size and time but different content; left both alone")
                        continue
                    listed[sums_file].add(in_day)
            skipped += 1
            info(f"  skip    {rel}  (already imported)")
            if digest is None:
                continue
        else:
            before = import_signature(c.path.stat())
            ok, digest = verified_copy(c.path, t, exclusive=True)
            if not ok:
                failed += 1
                info(f"  FAILED  {rel}  (original left on the card)")
                continue
            try:
                changed = import_signature(c.path.stat()) != before
            except OSError:
                changed = True
            if changed:
                # Still being written: the copy may hold only part of it.
                t.unlink(missing_ok=True)
                failed += 1
                warn(f"{rel} changed while it was being copied, so it wasn't saved. Import it again once it's complete")
                continue
            copied += 1
            info(f"  copied  {rel}  ({human_size(c.size)}, verified)")
        append_checksums(sums_file, [(digest, in_day)])     # before deleting, even if an earlier run stopped here
        if args.move:
            c.path.unlink()
            moved += 1
    info(f"\nDone: {copied} copied, {skipped} already there, {failed} failed."
         + (f" {moved} removed from the source after verifying." if args.move else ""))
    if broken:
        info(f"Note: {len(broken)} unreadable file(s) were copied as-is; they may be damaged.")
    info("Each day's folder has a SHA256SUMS file. Check it any time with:  cd <day folder> && shasum -a 256 -c SHA256SUMS")
    if failed:
        return 1
    _, total, _ = card_space(src, args.card_size, root_only=True)
    per_hour = sum(recording_rates(normal_files).values())
    info("\n" + backup_summary(clips, total, per_hour, dt.date.today()))
    return 0


def cmd_trips(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    kinds = ("normal", "event", "parking") if args.all_kinds else ("normal",)
    trips = group_trips(clips, args.gap, kinds)
    if not trips:
        info("No normal recordings found." + ("" if args.all_kinds else
             " Use --all-kinds to include emergency and parking clips."))
        return 1
    cams = [args.camera] if args.camera != "all" else None
    info(f"{len(trips)} drive(s), split where recording stops for more than {args.gap:g} min:")
    for t in trips:
        gps = bool(trip_gps(t))
        info(f"  {t.index:>3}  {t.label()}  {human_dur(t.duration):>9}  {'+'.join(t.cameras):<12} "
             f"{len(t.clips):>3} clips  {human_size(t.size):>8}  {'GPS' if gps else ''}")
    if args.list:
        return 0
    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "trips"))
    info(f"\nWriting to {out_dir}")
    failures = 0
    for t in trips:
        trip_points = None if args.no_telemetry else trip_gps(t)
        for cam in (cams or t.cameras):
            failures += join_drive(t, cam, out_dir, args.mute, trip_points)[1]
        if not args.no_gpx:
            pts = trip_gps(t)
            if pts:
                gpx = out_dir / f"{t.start:%Y-%m-%d_%H-%M}_to_{t.end:%H-%M}.gpx"
                if not gpx.exists():
                    write_gpx(pts, gpx, f"Drive {t.label()}")
                    info(f"  GPS   {gpx.name}  ({track_distance_km(pts):.1f} km, {len(pts)} points)")
    has_gps = any(trip_gps(t) for t in trips)
    if has_gps and not args.no_telemetry:
        info("\nSpeed and position are in each video as a subtitle track: turn on subtitles in your player to see them.")
    if has_gps and not args.no_gpx:
        info("Each drive's route is also saved as a .gpx file (for maps, Google Earth, Strava and similar).")
    return 1 if failures else 0


def join_drive(t: Trip, cam: str, out_dir: Path, mute: bool,
               points: Optional[Sequence[GpsPoint]], ws: Optional[dt.datetime] = None,
               we: Optional[dt.datetime] = None, share: bool = False) -> Tuple[List[Tuple[Path, Timeline]], int]:
    """Join one camera's footage of a drive losslessly: one file, or one per part where the format changes.
    Normal clips are joined whole; where an emergency clip fills a hole, the part of it that's missing
    is cut out (from a keyframe) and joined in. Files that already exist are kept.
    `points`: GPS track to add as a telemetry subtitle track. `ws`/`we`: only this part of the drive.
    `share`: re-encode as H.264 for any browser instead (no audio, GPS track or metadata; see encode_share).
    Returns ([(video, timeline)], failures)."""
    pieces = coverage(t.camera_clips(cam), ws, we)
    made: List[Tuple[Path, Timeline]] = []
    failures = 0
    if not pieces:
        return made, 0
    runs: List[Pieces] = []
    for pc in pieces:
        if runs and (share or runs[-1][-1][0].compat_key(not mute) == pc[0].compat_key(not mute)):
            runs[-1].append(pc)
        else:
            runs.append([pc])
    first = next(c for c, _, _ in pieces)
    stamp = "%Y-%m-%d_%H-%M-%S" if ws or we else "%Y-%m-%d_%H-%M"
    for k, run in enumerate(runs):
        rs = run[0][0].start + dt.timedelta(seconds=run[0][1])
        re_ = run[-1][0].start + dt.timedelta(seconds=run[-1][2])
        suffix = f"_part{k + 1}" if len(runs) > 1 else ""
        ext = ".mp4" if share else first.path.suffix.lower()
        name = f"{rs.strftime(stamp)}_to_{re_.strftime(stamp[9:])}_{cam}{suffix}{'_share' if share else ''}{ext}"
        out = out_dir / name
        whole = [not share and t0 < 0.05 and t1 > c.duration - 0.05 for c, t0, t1 in run]
        starts = [t0 if share else 0.0 if w else keyframe_before(c, t0) for (c, t0, _), w in zip(run, whole)]
        if out.exists():
            timeline, offset = [], 0.0
            for (c, _, t1), kf, w in zip(run, starts, whole):
                d = c.duration if w else t1 - kf
                timeline.append((offset, c.start + dt.timedelta(seconds=kf), d))
                offset += d
            info(f"  skip  {name} (already exists)")
            made.append((out, timeline))
            continue
        cut = sum(1 for c, _, _ in run if c.kind != "normal")
        info(f"  {'encoding' if share else 'joining'} {len(run)} clip(s)" +
             (f", {cut} of them emergency footage filling a gap" if cut else "") + f" -> {name} ...")
        with tempfile.TemporaryDirectory(dir=out_dir, prefix=".join-") as td:
            parts, timeline, offset, ok = [], [], 0.0, True
            for i, ((c, t0, t1), kf, w) in enumerate(zip(run, starts, whole)):
                if w:
                    parts.append(c.path)
                    d = c.duration
                else:
                    part = Path(td) / f"piece{i:04d}{ext}"
                    ok = encode_share(c, t0, t1, part) if share else cut_piece(c, t0, t1, part, mute, pad=0.0)
                    if not ok:
                        break
                    parts.append(part)
                    d = media_duration(part)
                timeline.append((offset, c.start + dt.timedelta(seconds=kf), d))
                offset += d
            srt = telemetry_srt(timeline, points) if points and ok and not share else ""
            ok = ok and concat_files(parts, None if share else run[0][0], out, mute or share, offset,
                                     srt=srt or None, faststart=share)
        if ok:
            ts = re_.timestamp()
            os.utime(out, (ts, ts))
            info(f"  DONE  {name}  ({human_dur(offset)}, {human_size(out.stat().st_size)})")
            made.append((out, timeline))
        else:
            failures += 1
            info(f"  FAIL  {name}")
    if len(runs) > 1:
        info(f"  note: {cam} camera changed format during drive {t.index}, so it was saved in {len(runs)} parts")
    return made, failures


def cmd_moment(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    when = parse_when(args.at, clips)
    ws = when - dt.timedelta(seconds=args.before)
    we = when + dt.timedelta(seconds=args.after)
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    if args.camera != "all":
        cams = [args.camera]
    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "moments"))
    info(f"Moment {fmt_time(when)}  (from {ws:%H:%M:%S} to {we:%H:%M:%S})")
    made = 0
    for cam in cams:
        cclips = clips_at(clips, cam, ws, we)
        if not cclips:
            info(f"  {cam}: no footage at this time")
            continue
        out = out_dir / f"{file_stamp(when)}_{cam}{cclips[0].path.suffix.lower()}"
        ok, covered, used, timeline = extract_window(cclips, ws, we, out, args.mute)
        if ok:
            made += 1
            info(f"  {cam}: {out.name}  ({human_dur(covered)} from {', '.join(c.path.name for c in used)})")
            if not args.no_telemetry:
                tele = gps_for_window(clips, timeline[0][1], timeline[-1][1] + dt.timedelta(seconds=timeline[-1][2]))
                if tele and add_telemetry(out, used[0], telemetry_srt(timeline, tele)):
                    info("         telemetry: speed and position added as a subtitle track")
            if covered < (we - ws).total_seconds() - 2:
                info(f"         note: only {human_dur(covered)} of the {human_dur((we - ws).total_seconds())} asked for was recorded")
            if not args.no_snapshot:
                src = next((c for c in used if c.start <= when <= c.end), used[0])
                jpg = out.with_suffix(".jpg")
                if snapshot(src, (when - src.start).total_seconds(), jpg):
                    info(f"         snapshot: {jpg.name}")
        else:
            info(f"  {cam}: FAILED")
    pts = gps_for_window(clips, when - dt.timedelta(seconds=1), when + dt.timedelta(seconds=1))
    if pts:
        p = min(pts, key=lambda p: abs((p.time - when).total_seconds()))
        info(f"\nAt that moment: {p.speed_kmh:.0f} km/h, heading {p.heading:.0f}°, at {dms(p.lon, 'E', 'W')}, "
             f"{dms(p.lat, 'N', 'S')}\n  {maps_link(p.lat, p.lon)}")
    info(f"\nSaved in {out_dir}" if made else "")
    info("Cuts are lossless, so each clip starts at the nearest keyframe at or before the requested time (dashcams: within ~1 s).")
    return 0 if made else 1


def group_events(clips: Sequence[Clip]) -> List[List[Clip]]:
    evs = sorted((c for c in clips if c.kind == "event"), key=lambda c: c.trigger)
    groups: List[List[Clip]] = []
    for c in evs:
        if groups and abs((c.trigger - groups[-1][0].trigger).total_seconds()) <= 3:
            groups[-1].append(c)
        else:
            groups.append([c])
    return groups


def cmd_events(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    groups = group_events(clips)
    if not groups:
        info("No emergency clips found. They're recognised by their name (e.g. 70mai 'EV...') or by a folder "
             "named Event, Emergency, EMR, Locked, RO or Protected.")
        return 0
    info(f"{len(groups)} emergency clip(s):")
    for k, g in enumerate(groups, 1):
        g.sort(key=lambda c: CAMERA_ORDER.get(c.camera, 9))
        pts = gps_for_window(g, min(c.start for c in g), max(c.end for c in g))
        line = f"  {k:>3}  {fmt_time(g[0].trigger)}  {'+'.join(c.camera for c in g):<12} {human_dur(max(c.duration for c in g)):>6}"
        if pts:
            speeds = [p.speed_kmh for p in pts]
            near = min(pts, key=lambda p: abs((p.time - g[0].trigger).total_seconds()))
            line += f"  {speed_range(speeds, '-')}  at {near.lat:.5f},{near.lon:.5f}"
        info(line)
        for c in g:
            info(f"         {c.path}")
    if args.collect:
        out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "events"))
        failed = 0
        for g in groups:
            folder = out_dir / file_stamp(g[0].trigger)
            cleanup_copies(folder)
            entries = []
            for c in g:
                dst = folder / copy_name(c, g)
                if dst.exists() and dst.stat().st_size == c.size:
                    continue
                ok, digest = verified_copy(c.path, dst)
                if ok:
                    entries.append((digest, dst.name))
                else:
                    failed += 1
            if entries:
                append_checksums(folder / "SHA256SUMS", entries)
        info(f"\nCopied into {out_dir} (one folder per event, verified" + (f"; {failed} failed)" if failed else ")"))
        return 1 if failed else 0
    info("\nUse --collect to copy them into one folder per event.")
    return 0


def cmd_pack(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    when = parse_when(args.at, clips)
    ws = when - dt.timedelta(seconds=args.before)
    we = when + dt.timedelta(seconds=args.after)
    base = Path(args.out).expanduser() if args.out else default_out(paths, "incidents")
    folder = ensure_output_dir(base) / f"incident_{file_stamp(when)}"
    cleanup_copies(folder / "originals")
    if folder.exists() and any(folder.iterdir()):
        die(f"{folder} already exists; remove it or use --out")
    (folder / "originals").mkdir(parents=True, exist_ok=True)
    info(f"Building evidence pack for {fmt_time(when)} in {folder}")

    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    rows, originals, notes = [], [], []
    for cam in cams:
        cclips = clips_at(clips, cam, ws, we)
        if not cclips:
            continue
        out = folder / f"clip_{cam}{cclips[0].path.suffix.lower()}"
        ok, covered, used, _ = extract_window(cclips, ws, we, out, mute=False)
        if ok:
            rows.append((out.name, cam, covered, used))
            info(f"  clip      {out.name}  ({human_dur(covered)})")
            src = next((c for c in used if c.start <= when <= c.end), used[0])
            if not (folder / "snapshot.jpg").exists() and \
                    snapshot(src, (when - src.start).total_seconds(), folder / "snapshot.jpg"):
                info(f"  snapshot  snapshot.jpg ({cam} camera)")
        for c in used:
            if c not in originals:
                originals.append(c)
    if not rows:
        die("no footage covers that time")
    copy_failed = 0
    for c in originals:
        name = copy_name(c, originals)
        ok, _ = verified_copy(c.path, folder / "originals" / name)
        info(f"  original  originals/{name}  ({'verified copy' if ok else 'COPY FAILED'})")
        if not ok:
            copy_failed += 1
            notes.append(f"Copying {c.path.name} failed.")
        if c.audio is None:
            notes.append(f"{c.path.name} has no audio track; it may have been edited before this pack was made.")

    pts = gps_for_window(clips, ws, we)
    at = min(pts, key=lambda p: abs((p.time - when).total_seconds())) if pts else None
    if pts:
        write_gpx(pts, folder / "route.gpx", f"Incident {fmt_time(when)}")
        info("  route     route.gpx")

    # Checksums for everything in the pack, so anyone can confirm nothing changed afterwards.
    entries = []
    for f in sorted(folder.rglob("*")):
        if f.is_file() and f.name not in ("SHA256SUMS", OUTPUT_MARKER) and not f.name.startswith("."):
            entries.append((sha256_file(f), str(f.relative_to(folder))))
    hashes = dict((rel, d) for d, rel in entries)

    r = [f"# Incident report: {when:%d %B %Y, %H:%M:%S}", ""]
    if args.note:
        r += [f"> {args.note}", ""]
    r += ["## Summary", "", "| | |", "|---|---|",
          f"| Date and time | {fmt_time(when)} (dashcam clock, local time) |",
          f"| Footage in this pack | {ws:%H:%M:%S} to {we:%H:%M:%S} ({human_dur((we - ws).total_seconds())}) |"]
    if at:
        r += [f"| Location | {at.lat:.6f}, {at.lon:.6f} ({dms(at.lat, 'N', 'S')}, {dms(at.lon, 'E', 'W')}) |",
              f"| Map | {maps_link(at.lat, at.lon)} |",
              f"| Speed at that moment | {at.speed_kmh:.0f} km/h, heading {at.heading:.0f}° |",
              f"| Speed in this footage | {speed_range([p.speed_kmh for p in pts], ' to ')} |"]
    else:
        r += ["| Location / speed | not available (no GPS data in these files) |"]
    r += ["", "## Clips", "", "| File | Camera | Length | Cut from |", "|---|---|---|---|"]
    for name, cam, covered, used in rows:
        r.append(f"| {name} | {cam} | {human_dur(covered)} | {', '.join(c.path.name for c in used)} |")
    r += ["", "The clips are cut without re-encoding: the picture is exactly as the camera recorded it. "
          "Each clip starts at the nearest keyframe (within about a second) before the requested time.", "",
          "## Original files", "", "Unmodified, byte-for-byte copies of the camera's files.", "",
          "| File | Camera | Recorded | SHA-256 |", "|---|---|---|---|"]
    for c in originals:
        rel = f"originals/{copy_name(c, originals)}"
        r.append(f"| {rel} | {c.camera} | {fmt_time(c.start)} to {c.end:%H:%M:%S} | `{hashes.get(rel, '')}` |")
    r += ["", "## How to check nothing was changed", "",
          "The `SHA256SUMS` file lists a fingerprint of every file in this pack. In a terminal, in this folder, run:",
          "", "```", "shasum -a 256 -c SHA256SUMS", "```", "",
          "Every line should end in `OK`. Any change to a file, however small, makes its line fail.", ""]
    if notes:
        r += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]
    r += [f"_Made with dashcam-toolkit {__version__} on {dt.datetime.now():%Y-%m-%d %H:%M}. "
          "Times come from the dashcam's clock, which may differ slightly from the real time._", ""]
    (folder / "report.md").write_text("\n".join(r), encoding="utf-8")
    entries.append((sha256_file(folder / "report.md"), "report.md"))
    (folder / "SHA256SUMS").write_text("".join(f"{d}  {rel}\n" for d, rel in sorted(entries, key=lambda e: e[1])), encoding="utf-8")
    info("  report    report.md")
    info("  checksums SHA256SUMS")
    if args.zip:
        archive = shutil.make_archive(str(folder), "zip", root_dir=folder.parent, base_dir=folder.name)
        info(f"  zip       {Path(archive).name}")
    if copy_failed:
        warn(f"{copy_failed} original file(s) couldn't be copied; the pack is incomplete")
        return 1
    info(f"\nDone. Pack is in {folder}")
    return 0


def private_args(c: Clip, out: Path, keep_audio: bool, blur: Optional[float], hardware: bool = True) -> List[str]:
    args = ["-i", str(c.path)]
    if blur:
        v = c.video or {}
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        sh = max(8, int(h * blur) // 2 * 2)
        y = h - sh
        # boxblur's radius can't exceed half the strip (a quarter for the half-size colour planes).
        lr, cr = max(1, min(24, sh // 2 - 1)), max(1, min(12, sh // 4 - 1))
        args += ["-filter_complex",
                 f"[0:v:0]split=2[base][s];[s]crop={w}:{sh}:0:{y},"
                 f"boxblur=luma_radius={lr}:luma_power=3:chroma_radius={cr}:chroma_power=3[b];[base][b]overlay=0:{y}[v]",
                 "-map", "[v]"]
    else:
        args += ["-map", "0:v:0"]
    if keep_audio:
        args += ["-map", "0:a?"]
    # Drop all metadata (location tags, camera info) but keep the recording date.
    args += ["-map_metadata", "-1", "-map_chapters", "-1"]
    created = c.meta.get("format", {}).get("tags", {}).get("creation_time")
    if created:
        args += ["-metadata", f"creation_time={created}"]
    if blur:
        enc = encoder_args(c, hardware)
        args += enc + (["-c:a", "copy"] if keep_audio else [])
        if any("hevc" in a or "x265" in a for a in enc) and out.suffix.lower() in (".mp4", ".mov", ".m4v"):
            args += ["-tag:v", "hvc1"]
    else:
        args += ["-c", "copy"] + hevc_tag(c, out)
    return args


def encoder_args(c: Clip, hardware: bool = True) -> List[str]:
    """Re-encode in the same codec at about the same bitrate; uses the Mac's hardware encoder when available."""
    try:
        bitrate = int((c.video or {}).get("bit_rate") or c.meta.get("format", {}).get("bit_rate") or 0)
    except ValueError:
        bitrate = 0
    if c.vcodec == "hevc":
        if hardware and has_encoder("hevc_videotoolbox") and bitrate:
            return ["-c:v", "hevc_videotoolbox", "-b:v", str(bitrate)]
        if has_encoder("libx265"):
            return ["-c:v", "libx265", "-crf", "20", "-preset", "medium"]
    if hardware and has_encoder("h264_videotoolbox") and bitrate and c.vcodec != "hevc":
        return ["-c:v", "h264_videotoolbox", "-b:v", str(bitrate)]
    return ["-c:v", "libx264", "-crf", "18", "-preset", "medium"]


def make_private(c: Clip, out: Path, root: Optional[Path], keep_audio: bool, blur: Optional[float]) -> str:
    """Return 'done' or 'skip'. Only replace a previous export we can identify, or an explicit --replace source."""
    def valid(path: Path) -> bool:
        result = parse_clip(path)
        return (result.ok and abs(result.duration - c.duration) <= 1.0
                and (result.audio is not None) == (keep_audio and c.audio is not None))

    receipt = None
    existing = None
    if root is not None:
        key = hashlib.sha256(os.fsencode(out.relative_to(root))).hexdigest()
        receipt = root / ".dashcam-privacy" / (key + ".json")
        settings = {"keep_audio": keep_audio, "blur": blur}
        source_hash = sha256_file(c.path)
        if out.exists() or out.is_symlink():
            try:
                previous = json.loads(receipt.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                previous = None
            if (not isinstance(previous, dict) or out.is_symlink() or not out.is_file() or out.samefile(c.path)
                    or previous.get("source") != source_hash or previous.get("output") != sha256_file(out)):
                raise ValueError(f"can't verify the existing copy at {out}. Use a different --out folder")
            existing = out.stat()
            if previous.get("settings") == settings and valid(out):
                return "skip"
        receipt.parent.mkdir(parents=True, exist_ok=True)

    # Keep the old file intact until ffmpeg and the checks have both succeeded.
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".privacy-") as td, \
            open(Path(td) / ".lock", "wb") as held:
        lock_copy(held)  # a later run removes this folder only if we were killed
        tmp = Path(td) / out.name
        if blur:
            info(f"  blurring {out.relative_to(root) if root is not None else out} ...")
        ok, err = run_ffmpeg(private_args(c, tmp, keep_audio, blur) + [str(tmp)],
                             progress_duration=c.duration if blur else 0)
        if not ok and blur and "videotoolbox" in " ".join(encoder_args(c)):
            info("    the hardware encoder failed; trying the software encoder (slower) ...")
            ok, err = run_ffmpeg(private_args(c, tmp, keep_audio, blur, hardware=False) + [str(tmp)],
                                 progress_duration=c.duration)
        if not ok:
            raise ValueError(err)
        if not valid(tmp):
            raise ValueError("the new file didn't pass the check (video, length or audio)")
        if receipt is not None:
            record = {"source": source_hash, "output": sha256_file(tmp), "settings": settings}
            pending = Path(td) / "receipt.json"
            pending.write_text(json.dumps(record), encoding="utf-8")
        st = c.path.stat()
        os.utime(tmp, (st.st_atime, st.st_mtime))
        if root is not None and existing is None:
            publish_new(tmp, out)
        else:
            if existing is not None and (out.is_symlink() or out.stat() != existing):
                raise ValueError("the existing copy changed during export")
            os.replace(tmp, out)
        if receipt is not None:
            os.replace(pending, receipt)
    return "done"


def cmd_privacy(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    blur = args.stamp_height if args.blur_stamp else None
    if blur is not None and not (0.02 <= blur <= 0.5):
        die("--stamp-height must be between 0.02 and 0.5 (a fraction of the picture's height)")
    out_root = None
    if not args.replace:
        out_root = Path(args.out).expanduser() if args.out else default_out(paths, "private")
        if any(out_root.resolve() == (p if p.is_dir() else p.parent).resolve() for p in paths):
            die("the privacy output folder must be different from the source folder")
        ensure_output_dir(out_root)
    what = (["audio removed"] if not args.keep_audio else []) + ["GPS track and location data removed"] + \
           (["stamp blurred (re-encoded)"] if blur else ["picture untouched"])
    info(f"{len(clips)} clip(s): " + ", ".join(what))
    done = skipped = failed = 0
    made, cleaned = set(), set()
    for index, c in enumerate(clips, 1):
        root = next((p for p in paths if p.is_dir() and p in c.path.parents), c.path.parent)
        rel = c.path.relative_to(root)
        out = c.path
        if out_root is not None:
            out, n = out_root / rel, 1
            while out in made:                          # the same path in two of the folders given
                n += 1
                out = (out_root / rel).with_name(f"{rel.stem}-{n}{rel.suffix}")
            made.add(out)
            rel = out.relative_to(out_root)
            if blur:
                info(f"  checking [{index}/{len(clips)}]  {rel}")
        if out.parent not in cleaned:
            cleaned.add(out.parent)
            cleanup_copies(out.parent)
        try:
            status = make_private(c, out, out_root, args.keep_audio, blur)
        except (OSError, ValueError) as e:
            failed += 1
            warn(f"FAIL  {rel}: {e}")
            continue
        if status == "skip":
            skipped += 1
            info(f"  skip  {rel} (verified, same settings)")
        else:
            done += 1
            info(f"  DONE  {rel}")
    info(f"\nFinished: {done} done, {skipped} skipped, {failed} failed.")
    if failed:
        warn("Do not share failed outputs. An older copy may still contain audio or an unblurred stamp.")
    elif args.replace:
        info("Originals were overwritten.")
    else:
        info(f"Private copies are in {out_root}")
    return 1 if failed else 0


def cmd_log(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    trips = group_trips(clips, args.gap)
    if not trips:
        info("No normal recordings found.")
        return 1
    rows = []
    for t in trips:
        pts = trip_gps(t)
        row = {"drive": t.index, "date": f"{t.start:%Y-%m-%d}", "start": f"{t.start:%H:%M}", "end": f"{t.end:%H:%M}",
               "duration_min": round(t.duration / 60, 1), "cameras": "+".join(t.cameras), "clips": len(t.clips),
               "size_gb": round(t.size / 1024 ** 3, 2), "distance_km": "", "max_speed_kmh": "", "avg_speed_kmh": "",
               "start_lat": "", "start_lon": "", "end_lat": "", "end_lon": "", "start_map": "", "end_map": ""}
        if pts:
            dist = track_distance_km(pts)
            span = (pts[-1].time - pts[0].time).total_seconds() / 3600
            row.update({"distance_km": round(dist, 2), "max_speed_kmh": round(max(p.speed_kmh for p in pts)),
                        "avg_speed_kmh": round(dist / span, 1) if span > 0 else "",
                        "start_lat": round(pts[0].lat, 6), "start_lon": round(pts[0].lon, 6),
                        "end_lat": round(pts[-1].lat, 6), "end_lon": round(pts[-1].lon, 6),
                        "start_map": maps_link(pts[0].lat, pts[0].lon), "end_map": maps_link(pts[-1].lat, pts[-1].lon)})
        rows.append(row)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    info(f"{'#':>3}  {'date':<10} {'time':<11} {'length':>9} {'distance':>9} {'max':>8} {'avg':>8}  cameras")
    for r in rows:
        dist = f"{r['distance_km']:.1f} km" if r["distance_km"] != "" else "-"
        mx = f"{r['max_speed_kmh']} km/h" if r["max_speed_kmh"] != "" else "-"
        avg = f"{r['avg_speed_kmh']} km/h" if r["avg_speed_kmh"] != "" else "-"
        info(f"{r['drive']:>3}  {r['date']:<10} {r['start']}-{r['end']:<5} {human_dur(r['duration_min'] * 60):>9} "
             f"{dist:>9} {mx:>8} {avg:>8}  {r['cameras']}")
    total_km = sum(r["distance_km"] for r in rows if r["distance_km"] != "")
    total_s = sum(r["duration_min"] for r in rows) * 60
    info(f"\nTotal: {len(rows)} drive(s), {human_dur(total_s)}" + (f", {total_km:.1f} km" if total_km else ""))
    if not any(r["distance_km"] != "" for r in rows):
        info("No GPS data in these files, so distance and speed are missing.")
    out = Path(args.csv).expanduser() if args.csv else ensure_output_dir(default_out(paths, "logs")) / "drive-log.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    info(f"Saved: {out}")
    return 0


def cmd_nearmiss(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths, quiet=args.json)
    if not clips:
        die("no readable dashcam videos found")
    points = all_gps(clips)
    if not points:
        info("No GPS track found in this footage. Finding near misses needs a camera that records GPS into its "
             "videos (70mai cameras are supported; for others, see references/formats.md).")
        return 1
    found, peak = find_manoeuvres(points, args.brake_g, args.accel_g, args.turn_g)
    mark_saved(found, clips)
    if args.json:
        print(json.dumps({"thresholds_g": {"braking": args.brake_g, "acceleration": args.accel_g, "turning": args.turn_g},
                          "strongest_g": {k: round(v, 3) for k, (v, _) in peak.items()},
                          "moments": [m.to_dict() for m in found]}, indent=2))
        return 0
    span = sum((r[-1].time - r[0].time).total_seconds() for r in _gps_runs(points))
    info(f"Checked {human_dur(span)} of GPS track ({track_distance_km(points):.1f} km) for hard braking "
         f"(>= {args.brake_g:.2f} g), sharp acceleration (>= {args.accel_g:.2f} g) and sharp turns or swerves "
         f"(>= {args.turn_g:.2f} g).")
    if found:
        info(f"\n{len(found)} moment(s), strongest first:")
        for k, m in enumerate(found, 1):
            saved = f"saved by the camera ({m.saved_by})" if m.saved_by else "NOT saved by the camera"
            info(f"  {k:>3}  {fmt_time(m.time)}  {m.label}")
            info(f"       {saved}; at {m.lat:.5f},{m.lon:.5f}  {maps_link(m.lat, m.lon)}")
    else:
        info("\nNothing that strong was found.")
    names = {"braking": "braking", "acceleration": "acceleration", "turning": "turning"}
    info("Strongest of each: " + ", ".join(f"{names[k]} {v:.2f} g" + (f" ({t:%H:%M:%S})" if t else "")
                                          for k, (v, t) in peak.items()) +
         ("" if found else ". Lower --brake-g, --accel-g or --turn-g to see milder moments."))
    info("Forces come from the GPS speed and heading (once a second) averaged over 2 seconds, so a short jolt "
         "reads lower than the camera's G-sensor would show.")
    if not found or not (args.clips or args.reel):
        if found:
            info("\nUse --clips to cut each moment out (lossless), or --reel to also join them into one video.")
        return 0

    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "near-misses"))
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    if args.camera != "all":
        cams = [args.camera]
    info(f"\nCutting {args.before:g} s before to {args.after:g} s after each moment into {out_dir}")
    reel: Dict[str, List[Tuple[Path, Timeline, Clip, Manoeuvre]]] = {}
    failed = 0
    for m in sorted(found, key=lambda m: m.time):
        ws, we = m.time - dt.timedelta(seconds=args.before), m.time + dt.timedelta(seconds=args.after)
        note = [(m.start - dt.timedelta(seconds=1), m.end + dt.timedelta(seconds=1), m.label)]
        for cam in cams:
            cclips = clips_at(clips, cam, ws, we)
            if not cclips:
                continue
            out = out_dir / f"{file_stamp(m.time)}_{m.slug}_{cam}{cclips[0].path.suffix.lower()}"
            ok, covered, used, timeline = extract_window(cclips, ws, we, out, mute=args.mute)
            if not ok:
                failed += 1
                info(f"  FAIL  {out.name}")
                continue
            add_telemetry(out, used[0], telemetry_srt(timeline, points, note))
            reel.setdefault(cam, []).append((out, timeline, used[0], m))
            info(f"  {out.name}  ({human_dur(covered)})")
    if args.reel:
        for cam, items in reel.items():
            first, last = items[0][3].time, items[-1][3].time
            name = f"near-misses_{first:%Y-%m-%d}" + (f"_to_{last:%Y-%m-%d}" if last.date() != first.date() else "")
            out = out_dir / f"{name}_{cam}{items[0][0].suffix}"
            timeline: Timeline = []
            notes = []
            offset = 0.0
            for f, tl, _, m in items:
                timeline += [(offset + off, start, d) for off, start, d in tl]
                offset += media_duration(f)
                notes.append((m.start - dt.timedelta(seconds=1), m.end + dt.timedelta(seconds=1), m.label))
            srt = telemetry_srt(timeline, points, notes)
            if concat_files([f for f, _, _, _ in items], items[0][2], out, args.mute, offset, srt=srt):
                info(f"  reel  {out.name}  ({len(items)} moments, {human_dur(offset)})")
            else:
                failed += 1
                info(f"  FAIL  {out.name} (the clips couldn't be joined; they're still saved one by one)")
    info("Each clip has the speed, position and what happened as a subtitle track.")
    return 1 if failed else 0


def cmd_sheet(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths, quiet=args.json)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    mine = [c for c in clips if c.camera == cam]
    if not mine:
        die(f"no {cam} camera footage here (cameras found: {', '.join(cams)})")
    start = parse_when(args.start, clips) if args.start else min(c.start for c in mine)
    end = parse_when(args.end, clips) if args.end else max(c.end for c in mine)
    if end <= start:
        die("--to must be after --from")
    # One set of sheets per drive, so a sheet never mixes two drives.
    drives = [t for t in group_trips(mine, args.gap, ("normal", "event", "parking")) if t.end > start and t.start < end]
    if not drives:
        die("no footage in that time range")
    per_sheet = args.cols * args.rows
    covered = sum((min(t.end, end) - max(t.start, start)).total_seconds() for t in drives)
    every = args.every or nice_interval(covered, per_sheet)
    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "sheets"))
    # only the clips these sheets show: reading GPS from a card takes about half a second per clip
    pad = dt.timedelta(seconds=5)
    gps = all_gps([c for c in clips if c.end > start - pad and c.start < end + pad])
    by_sec = {p.time.replace(microsecond=0): p for p in gps}
    sheets = []
    for t in drives:
        sheets += write_sheets(mine, cam, max(t.start, start), min(t.end, end), every, args.cols, args.rows,
                               args.tile_width, by_sec, out_dir, quiet=args.json)
    if args.json:
        print(json.dumps(sheets, indent=2))
        return 0
    info(f"\n{len(sheets)} sheet(s). Each picture is labelled with the dashcam time"
         + (" and GPS speed." if gps else "."))
    info("To look closer, run again with --from/--to around a time and a smaller --every (e.g. 1); "
         "then cut the moment with: dashcam.py moment PATH --at \"YYYY-MM-DD HH:MM:SS\"")
    return 0


def cmd_replay(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    lo = parse_when(args.start, clips) if args.start else None
    hi = parse_when(args.end, clips) if args.end else None
    if lo and hi and hi <= lo:
        die("--to must be after --from")
    trips = group_trips(clips, args.gap, ("normal",))
    if args.drive:
        trips = [t for t in trips if t.index in args.drive]
    trips = [t for t in trips if (lo is None or t.end > lo) and (hi is None or t.start < hi)]
    hide = dt.timedelta(minutes=max(0.0, args.hide_ends or 0.0))
    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "trips"))
    cams = None if args.camera == "all" else [args.camera]
    failures = made_pages = 0
    for t in trips:
        ws = max([t.start + hide] + ([lo] if lo else []))
        we = min([t.end - hide] + ([hi] if hi else []))
        if (we - ws).total_seconds() < 2:
            info(f"Drive {t.index}: {t.label()} is too short to replay after trimming it")
            continue
        whole = ws == t.start and we == t.end
        pts = [p for p in trip_gps(t) if ws <= p.time <= we]
        if not pts:
            info(f"Drive {t.index}: {t.label()} has no GPS track" + ("" if whole else " in that time") + ", skipped")
            continue
        info(f"Drive {t.index}: {t.label()} ({human_dur(t.duration)})" +
             ("" if whole else f", from {ws:%H:%M:%S} to {we:%H:%M:%S}"))
        videos = []
        for cam in (cams or t.cameras):
            made, f = join_drive(t, cam, out_dir, args.share, pts, None if whole else ws, None if whole else we,
                                 share=args.share)
            failures += f
            videos += [(cam, path, tl) for path, tl in made]
        found, _ = find_manoeuvres(pts)
        mark_saved(found, clips)
        groups = [g for g in group_events(clips) if ws <= g[0].trigger <= we]
        stem = f"{t.start:%Y-%m-%d_%H-%M}_to_{t.end:%H-%M}" if whole else f"{ws:%Y-%m-%d_%H-%M-%S}_to_{we:%H-%M-%S}"
        page = out_dir / f"{stem}_replay{'_share' if args.share else ''}.html"
        title = args.title or f"Drive {ws:%d %b %Y, %H:%M}-{we:%H:%M}"
        write_replay(page, title, ws, (we - ws).total_seconds(), pts, videos, found, [g[0] for g in groups],
                     tiles=not args.no_map)
        made_pages += 1
        info(f"  page  {page}")
        info(f"        {len(pts)} GPS points, {len(found)} near-miss moment(s), {len(groups)} emergency clip(s)")
    if not made_pages:
        info("No drives with a GPS track found" + (" in that time" if lo or hi else "") + ". The replay page needs "
             "normal recordings from a camera that saves GPS in its videos (70mai is supported).")
        return 1
    if args.share:
        info("\nThe page and its videos play in any browser. The videos have no audio, GPS track or metadata, but the "
             "page itself shows the route: publish it only if you're happy for people to see where you drove.")
    else:
        info("\nOpen the .html file in a browser (Safari plays HEVC dashcam video best; --share makes videos any "
             "browser plays). Keep it in the same folder as the videos.")
    info("The map loads tiles from Esri, so it needs the internet; without it the route is drawn on its own."
         if not args.no_map else "Map tiles are off: the route is drawn on its own.")
    return 1 if failures else 0


def cmd_health(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, broken = scan(paths, quiet=True)
    if not clips and not broken:
        die("no dashcam videos found")
    now = dt.datetime.now()
    if not args.json:
        info(f"Checking {len(clips) + len(broken)} clip(s) in {', '.join(str(p) for p in paths)} ...")
    findings, stats = health_report(clips, broken, args.gap, args.deep, now)
    vol, total, free = card_space(paths[0], args.card_size)
    per_hour = sum(stats["bytes_per_hour"].values())
    hours = recording_hours(total, per_hour)
    problems = [f for f in findings if f.status == "problem"]
    checks = [f for f in findings if f.status == "check"]
    if args.json:
        print(json.dumps({"findings": [f.to_dict() for f in findings], "stats": stats,
                          "card": {"path": str(vol) if vol else None, "size_bytes": total, "free_bytes": free,
                                   "hours_of_driving": round(hours, 1) if hours else None},
                          "verdict": "problem" if problems else "check" if checks else "ok"}, indent=2, default=str))
        return 0

    span = ""
    if stats["oldest"]:
        span = f", {stats['oldest']:%Y-%m-%d %H:%M} to {stats['newest']:%Y-%m-%d %H:%M}"
    info(f"  {stats['clips']} readable clip(s), {human_size(stats['size_bytes'])}{span}\n")
    label = {"ok": "[ok]     ", "check": "[check]  ", "problem": "[PROBLEM]"}
    for f in findings:
        info(f"  {label[f.status]} {f.title}")
        for d in f.details:
            info(f"              {d}")
    info("")
    if per_hour:
        parts = ", ".join(f"{cam} {v / 1e9:.1f} GB/h" for cam, v in stats["bytes_per_hour"].items())
        info(f"Recording uses about {per_hour / 1e9:.1f} GB per hour of driving ({parts}).")
    if total:
        where = f"Card ({vol}): " if vol else "Card: "
        info(f"{where}{total / 1e9:.0f} GB" + (f", {human_size(free)} free" if free is not None else "") +
             (f". It holds about {hours:.1f} hours of driving before the oldest footage is overwritten "
              "(less if the camera sets space aside for emergency and parking clips)." if hours else "."))
        if free is not None and total and free < 0.05 * total and stats["oldest_normal"]:
            info(f"The card is full, so the camera is recording over the oldest footage: anything before "
                 f"{stats['oldest_normal']:%Y-%m-%d %H:%M} is already gone.")
    elif per_hour:
        info("Give the card's size (e.g. --card-size 64) to see how many hours of driving it holds.")
    if stats["oldest"]:
        age = (now - stats["oldest"]).days
        info(f"Oldest footage here: {stats['oldest']:%Y-%m-%d %H:%M} ({age} day{'s' if age != 1 else ''} ago)." +
             (f" Oldest normal recording: {stats['oldest_normal']:%Y-%m-%d %H:%M}." if stats["oldest_normal"] and
              stats["oldest_normal"] != stats["oldest"] else ""))
    info("")
    if not problems and not checks:
        info("Verdict: all good.")
    else:
        bits = ([f"{len(problems)} problem(s)"] if problems else []) + ([f"{len(checks)} thing(s) to check"] if checks else [])
        info("Verdict: " + ", ".join(bits) + ".")
        titles = " ".join(f.title for f in problems + checks)
        if any(w in titles for w in ("can't be read", "gap", "damaged", "cut short")):
            info("  Gaps while driving, clips cut short and unreadable clips can mean a slow or failing card (or the "
                 "camera was busy, e.g. playing footage back in its app). If it keeps happening, back up the footage, "
                 "format the card in the camera, and use a high-endurance card (U3/V30).")
        if "clock" in titles:
            info("  Set the camera's clock in its app or menu. Wrong times make footage hard to find and weaker as "
                 "evidence.")
    return 0


def subtract(spans: List[Tuple[dt.datetime, dt.datetime]], cut: Tuple[dt.datetime, dt.datetime]):
    out = []
    for a, b in spans:
        if cut[1] <= a or cut[0] >= b:
            out.append((a, b))
            continue
        if cut[0] > a:
            out.append((a, cut[0]))
        if cut[1] < b:
            out.append((cut[1], b))
    return out


def long_stops(points: Sequence[GpsPoint], min_seconds: float) -> List[Tuple[dt.datetime, dt.datetime]]:
    """Stretches where the car stood still (under 3 km/h) for at least min_seconds, minus 3 s at each end."""
    stops, start, last = [], None, None
    for p in points:
        still = p.speed_kmh < 3
        if still and start is None:
            start = p.time
        if start is not None and (not still or (last and (p.time - last.time).total_seconds() > 5)):
            if (last.time - start).total_seconds() >= min_seconds:
                stops.append((start + dt.timedelta(seconds=3), last.time - dt.timedelta(seconds=3)))
            start = p.time if still else None
        last = p
    if start is not None and last and (last.time - start).total_seconds() >= min_seconds:
        stops.append((start + dt.timedelta(seconds=3), last.time - dt.timedelta(seconds=3)))
    return stops


def cmd_film(args) -> int:
    require_ffmpeg()
    music = Path(args.music).expanduser() if args.music else None
    if music and not music.is_file():
        die(f"music file not found: {music}")
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    drives = group_trips(clips, args.gap)
    if args.drive:
        drives = [t for t in drives if t.index in args.drive]
    if not drives:
        die("no drives match")
    driving = [c for t in drives for c in t.clips]          # a time without a date means a day with these drives
    lo = parse_when(args.start, driving) if args.start else None
    hi = parse_when(args.end, driving) if args.end else None
    if lo and hi and hi <= lo:
        die("--to must be after --from")
    windows = []
    for t in drives:
        a, b = max(t.start, lo) if lo else t.start, min(t.end, hi) if hi else t.end
        if b > a and t.camera_clips(cam):
            windows.append((t, a, b))
    if not windows:
        die(f"no normal recording from the {cam} camera in that range to make a film from")
    cover = coverage([c for t, _, _ in windows for c in t.camera_clips(cam)])
    mine = [c for c, _, _ in cover]
    keeps = sorted(parse_keep(k, [c for t, _, _ in windows for c in t.clips]) for k in (args.keep or []))
    points = [p for _, a, b in windows for p in gps_for_window(clips, a, b)]

    def covered(a: dt.datetime, b: dt.datetime) -> float:
        return sum(max(0.0, (min(c.start + dt.timedelta(seconds=t1), b) -
                             max(c.start + dt.timedelta(seconds=t0), a)).total_seconds()) for c, t0, t1 in cover)

    # Plan: timelapse for the drives, real time for the kept moments, a card when a later drive starts.
    plan: List[tuple] = []
    used_keeps = set()
    stops = [] if args.keep_stops else long_stops(points, 60)
    skipped_stops = 0.0
    for n, (t, a, b) in enumerate(windows):
        if n and (a - windows[n - 1][2]).total_seconds() >= 30 * 60:
            plan.append(("card", a, a))
        spans = [(a, b)]
        inside = [(ks, ke) for ks, ke in keeps if ke > a and ks < b]
        for ks, ke in inside:
            spans = subtract(spans, (ks, ke))
            used_keeps.add((ks, ke))
        for s in stops:
            before = sum(covered(x, y) for x, y in spans)
            spans = subtract(spans, s)
            skipped_stops += before - sum(covered(x, y) for x, y in spans)
        items = [("tl", x, y) for x, y in spans] + [("rt", max(ks, a), min(ke, b)) for ks, ke in inside]
        plan += sorted(items, key=lambda it: it[1])
    for k in keeps:
        if k not in used_keeps:
            warn(f"--keep {k[0]:%Y-%m-%d %H:%M:%S} isn't inside the drives being filmed; left out")
    tl = sum(covered(x, y) for kind, x, y in plan if kind == "tl")
    rt = sum(covered(x, y) for kind, x, y in plan if kind == "rt")
    title_s, card_s = 4.0, 2.0
    route_s = 5.0 if len(points) > 1 else 0.0
    budget = args.length - title_s - route_s - rt - card_s * sum(1 for p in plan if p[0] == "card")
    if tl and budget < 10:
        warn(f"--length {args.length:g} leaves under 10 s for the drive itself" +
             (f" after the kept moments ({human_dur(rt)})" if rt else "") + "; the film will be longer")
        budget = 10
    factor = max(1.0, tl / budget) if tl else 1.0

    # Title card text.
    first, last = windows[0][1], windows[-1][2]
    days = f"{first:%d %b %Y}" if first.date() == last.date() else (
        f"{first:%d}-{last:%d %b %Y}" if (first.year, first.month) == (last.year, last.month) else
        f"{first:%d %b} - {last:%d %b %Y}")
    title = drawable(args.title or "") or ("Road trip" if first.date() != last.date() else "Drive")
    driving = sum((b - a).total_seconds() for _, a, b in windows)
    stat = [f"{track_distance_km(points):.0f} km" if track_distance_km(points) >= 10 else
            f"{track_distance_km(points):.1f} km"] if points else []
    stat += [human_dur(driving)] + ([f"top {max(p.speed_kmh for p in points):.0f} km/h"] if points else [])
    lines = ["   ".join(stat), days.upper() + (f"   {first:%H:%M}-{last:%H:%M}" if first.date() == last.date() else "")]

    ref = (mine[0].video or {})
    src_w, src_h = int(ref.get("width") or 1920), int(ref.get("height") or 1080)
    H = min(1080, src_h // 2 * 2)
    if args.frame == "16:9":
        W = int(round(H * 16 / 9 / 2)) * 2
    else:
        W = int(round(H * src_w / src_h / 2)) * 2
    def vf(c: Clip) -> str:       # per clip: a camera's resolution setting can change between drives
        size = c.video or {}
        return frame_filter(int(size.get("width") or src_w), int(size.get("height") or src_h), W, H,
                            keep_stamp=args.frame == "full")
    gop = keyframe_interval(mine[0])

    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "films"))
    out = out_dir / f"{first:%Y-%m-%d}_{slugify(title)}.mp4"
    n = 2
    while out.exists():
        out = out_dir / f"{first:%Y-%m-%d}_{slugify(title)}-{n}.mp4"
        n += 1
    info(f"Making a film of {len(windows)} drive(s), {human_dur(driving)}, from the {cam} camera")
    if skipped_stops >= 1:
        info(f"  leaving out {human_dur(skipped_stops)} of standing still (--keep-stops to keep it)")
    info(f"  timelapse at {factor:.0f}x" + (f", plus {len(used_keeps)} moment(s) in real time ({human_dur(rt)})"
                                            if used_keeps else "") + "; this re-encodes the video")
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".film-") as tdir:
        td = Path(tdir)
        parts: List[Path] = []
        if render_still(title_card(W, H, title.upper(), lines), title_s, td / "a_title.mp4"):
            parts.append(td / "a_title.mp4")
        slots: List[List[Piece]] = []
        for k, (kind, a, b) in enumerate(plan):
            if kind == "card":
                cv = title_card(W, H, f"{a:%d %b}".upper(), [f"{a:%H:%M}"])
                p = td / f"b_{k:04d}_card.mp4"
                slots.append([Piece(mine[0], 0, 0, 0, p)] if render_still(cv, card_s, p) else [])
                continue
            f = 1.0 if kind == "rt" else factor
            what = "real time" if kind == "rt" else f"{f:.0f}x"
            info(f"  {a:%H:%M:%S}-{b:%H:%M:%S}  {what}  ({human_dur(covered(a, b))} of footage)")
            slots.append(footage_pieces(cover, a, b, f, td, f"c_{k:04d}"))
        todo = [pc for slot in slots for pc in slot if pc.factor]
        info(f"  rendering {len(todo)} piece(s) ...")
        with ThreadPoolExecutor(max_workers=3) as pool:      # decoding is the slow part; run a few side by side
            done = dict(zip((id(pc) for pc in todo), pool.map(lambda pc: render_piece(pc, vf(pc.clip), gop), todo)))
        parts += [pc.out for slot in slots for pc in slot if not pc.factor or done.get(id(pc))]
        if route_s:
            header = f"{lines[0]}".upper()
            if render_route(points, W, H, header, td / "z_route.mp4"):
                parts.append(td / "z_route.mp4")
        if not parts:
            die("nothing could be rendered")
        total = sum(media_duration(p) for p in parts)
        lst = td / "list.txt"
        lst.write_text("ffconcat version 1.0\n" + "".join(f"file {concat_escape(p)}\n" for p in parts), encoding="utf-8")
        args_ff = ["-f", "concat", "-safe", "0", "-i", str(lst)]
        maps = ["-map", "0:v:0"]
        audio = ["-an"]
        if music:
            args_ff += ["-stream_loop", "-1", "-i", str(music)]
            maps += ["-map", "1:a:0"]
            audio = ["-af", f"afade=t=in:d=1,afade=t=out:st={max(0.0, total - 3):.2f}:d=3", "-c:a", "aac",
                     "-b:a", "192k", "-shortest"]
        info(f"  putting it together ({human_dur(total)}) ...")
        tmp_out = out.with_name(f".{out.name}.partial.mp4")
        ok, err = run_ffmpeg(args_ff + maps + film_encoder(True) + ["-r", str(FILM_FPS)] + audio +
                             ["-movflags", "+faststart", str(tmp_out)])
        if not ok:
            if tmp_out.exists():
                tmp_out.unlink()
            die(f"couldn't make the film: {err.strip()[:300]}")
        os.replace(tmp_out, out)
    info(f"\nDone: {out}  ({human_dur(media_duration(out))}, {human_size(out.stat().st_size)})")
    if args.music:
        info("Make sure you have the right to use the music if you post the film.")
    return 0


# --------------------------------------------------------------------------- drawing: TrueType text, smooth shapes

class TrueType:
    """Just enough of a TrueType font to draw text: glyph outlines (simple and composite) and widths."""

    def __init__(self, path: Path):
        d = path.read_bytes()
        base = struct.unpack_from(">I", d, 12)[0] if d[:4] == b"ttcf" else 0     # a collection: its first font
        tables = {}
        for i in range(struct.unpack_from(">H", d, base + 4)[0]):
            tag, _, off, _ = struct.unpack_from(">4sIII", d, base + 12 + 16 * i)
            tables[tag] = off
        if not all(k in tables for k in (b"head", b"hhea", b"hmtx", b"loca", b"glyf", b"cmap")):
            raise ValueError("not a font with TrueType outlines")
        self.d, self.t = d, tables
        self.upem = self._u16(tables[b"head"] + 18)
        self.long_loca = self._s16(tables[b"head"] + 50) == 1
        self.n_hmetrics = self._u16(tables[b"hhea"] + 34)
        self.segments = self._cmap()
        self.cache: Dict[int, List[List[Tuple[float, float]]]] = {}

    def _u16(self, o: int) -> int:
        return struct.unpack_from(">H", self.d, o)[0]

    def _s16(self, o: int) -> int:
        return struct.unpack_from(">h", self.d, o)[0]

    def _cmap(self) -> List[Tuple[int, int, int, int, int]]:
        c = self.t[b"cmap"]
        for i in range(self._u16(c + 2)):
            pid, eid, off = struct.unpack_from(">HHI", self.d, c + 4 + 8 * i)
            sub = c + off
            if self._u16(sub) == 4 and (pid == 0 or (pid == 3 and eid == 1)):
                n2 = self._u16(sub + 6)
                ends, starts, deltas, ranges = sub + 14, sub + 16 + n2, sub + 16 + 2 * n2, sub + 16 + 3 * n2
                return [(self._u16(starts + k), self._u16(ends + k), self._s16(deltas + k), ranges + k,
                         self._u16(ranges + k)) for k in range(0, n2, 2)]
        raise ValueError("no Unicode character map")

    def glyph(self, ch: str) -> int:
        c = ord(ch)
        for start, end, delta, at, offset in self.segments:
            if start <= c <= end:
                if not offset:
                    return (c + delta) & 0xFFFF
                g = self._u16(at + offset + 2 * (c - start))
                return (g + delta) & 0xFFFF if g else 0
        return 0

    def advance(self, g: int) -> int:
        return self._u16(self.t[b"hmtx"] + 4 * min(g, self.n_hmetrics - 1))

    def width(self, s: str) -> int:
        return sum(self.advance(self.glyph(ch)) for ch in s)

    def outline(self, g: int, depth: int = 0) -> List[List[Tuple[float, float]]]:
        """The glyph's contours as polygons, in font units (y up)."""
        if g in self.cache:
            return self.cache[g]
        loca, out = self.t[b"loca"], []
        if self.long_loca:
            o0, o1 = struct.unpack_from(">II", self.d, loca + 4 * g)
        else:
            o0, o1 = (2 * v for v in struct.unpack_from(">HH", self.d, loca + 2 * g))
        if o1 > o0:
            p = self.t[b"glyf"] + o0
            n = self._s16(p)
            out = self._simple(p, n) if n >= 0 else self._composite(p, depth) if depth < 4 else []
        self.cache[g] = out
        return out

    def _simple(self, p: int, ncontours: int) -> List[List[Tuple[float, float]]]:
        d = self.d
        ends = [self._u16(p + 10 + 2 * i) for i in range(ncontours)]
        q = p + 10 + 2 * ncontours
        q += 2 + self._u16(q)                                  # skip the hinting instructions
        npts = ends[-1] + 1 if ends else 0
        flags: List[int] = []
        while len(flags) < npts:
            f = d[q]
            q += 1
            flags.append(f)
            if f & 8:                                         # repeated flag
                flags += [f] * d[q]
                q += 1
        flags = flags[:npts]
        coords = []
        for short, same in ((2, 16), (4, 32)):
            v, vals = 0, []
            for f in flags:
                if f & short:
                    v += d[q] if f & same else -d[q]
                    q += 1
                elif not f & same:
                    v += struct.unpack_from(">h", d, q)[0]
                    q += 2
                vals.append(v)
            coords.append(vals)
        out, start = [], 0
        for e in ends:
            pts = [(coords[0][i], coords[1][i], flags[i] & 1) for i in range(start, e + 1)]
            start = e + 1
            if len(pts) > 2:
                out.append(_flatten_quadratic(pts))
        return out

    def _composite(self, p: int, depth: int) -> List[List[Tuple[float, float]]]:
        q, out = p + 10, []
        while True:
            flags, g = struct.unpack_from(">HH", self.d, q)
            q += 4
            if flags & 1:
                a1, a2 = struct.unpack_from(">hh" if flags & 2 else ">HH", self.d, q)
                q += 4
            else:
                a1, a2 = struct.unpack_from(">bb" if flags & 2 else ">BB", self.d, q)
                q += 2
            xx, xy, yx, yy = 1.0, 0.0, 0.0, 1.0
            if flags & 8:
                xx = yy = self._s16(q) / 16384
                q += 2
            elif flags & 0x40:
                xx, yy = self._s16(q) / 16384, self._s16(q + 2) / 16384
                q += 4
            elif flags & 0x80:
                xx, xy, yx, yy = (self._s16(q + 2 * i) / 16384 for i in range(4))
                q += 8
            dx, dy = (a1, a2) if flags & 2 else (0, 0)       # (components placed by matching points aren't moved)
            for c in self.outline(g, depth + 1):
                out.append([(x * xx + y * yx + dx, x * xy + y * yy + dy) for x, y in c])
            if not flags & 0x20:
                return out


def _flatten_quadratic(pts: List[Tuple[int, int, int]], steps: int = 5) -> List[Tuple[float, float]]:
    """A TrueType contour (on- and off-curve points) as a polygon."""
    if not pts[0][2]:
        pts = ([pts[-1]] + pts[:-1]) if pts[-1][2] else \
            [((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2, 1)] + pts
    cur = (pts[0][0], pts[0][1])
    out, ctrl = [cur], None

    def curve(a, c, b):
        for i in range(1, steps + 1):
            t = i / steps
            u = 1 - t
            out.append((u * u * a[0] + 2 * u * t * c[0] + t * t * b[0], u * u * a[1] + 2 * u * t * c[1] + t * t * b[1]))

    for x, y, on in pts[1:] + pts[:1]:
        if on:
            if ctrl is None:
                out.append((x, y))
            else:
                curve(cur, ctrl, (x, y))
                ctrl = None
            cur = (x, y)
        elif ctrl is None:
            ctrl = (x, y)
        else:
            mid = ((ctrl[0] + x) / 2, (ctrl[1] + y) / 2)
            curve(cur, ctrl, mid)
            cur, ctrl = mid, (x, y)
    return out


FONT_FILES = {
    True: ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
           "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
           "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
           "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
           "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf"],
    False: ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
            "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf"],
}
_FONTS: Dict[bool, Optional[TrueType]] = {}


def get_font(bold: bool) -> Optional[TrueType]:
    """A system font (Arial, DejaVu Sans or Liberation Sans), or None: then text uses the pixel font."""
    if bold not in _FONTS:
        _FONTS[bold] = None
        for f in FONT_FILES[bold]:
            try:
                if Path(f).is_file():
                    _FONTS[bold] = TrueType(Path(f))
                    break
            except (ValueError, OSError, struct.error):
                continue
    return _FONTS[bold]


def measure(s: str, size: float, bold: bool = False) -> float:
    font = get_font(bold) or get_font(not bold)
    if font is None:
        return text_width(drawable(s), max(1, round(size / 9)))
    return font.width(s) * size / font.upem


def draw_text(cv: Canvas, x: float, y: float, s: str, size: float, color, bold: bool = False,
              anchor: str = "l") -> float:
    """Text with its baseline at y; anchor l(eft), m(iddle) or r(ight) at x. Returns the width."""
    font = get_font(bold) or get_font(not bold)
    w = measure(s, size, bold)
    x0 = x - (w / 2 if anchor == "m" else w if anchor == "r" else 0)
    if font is None:
        scale = max(1, round(size / 9))
        cv.text(int(x0), int(y - 7 * scale), drawable(s), color, scale)
        return w
    k, pen, contours = size / font.upem, 0.0, []
    for ch in s:
        g = font.glyph(ch)
        for c in font.outline(g):
            contours.append([(x0 + (pen + px) * k, y - py * k) for px, py in c])
        pen += font.advance(g)
    fill_path(cv, contours, color)
    return w


def fill_path(cv: Canvas, contours: Sequence[Sequence[Tuple[float, float]]], color, opacity: float = 1.0) -> None:
    """Fill polygons (pixel coordinates) with the non-zero winding rule, anti-aliased, onto an RGB or RGBA canvas
    (RGBA: drawn over what's there, so it builds up transparent sprites)."""
    ss = 4                                                  # sub-rows per pixel row; across, coverage is exact
    edges = []
    xmin, xmax = float("inf"), float("-inf")
    for pts in contours:
        for i in range(len(pts)):
            x0, y0 = pts[i - 1]
            x1, y1 = pts[i]
            xmin, xmax = min(xmin, x1), max(xmax, x1)
            if y0 < y1:
                edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), 1))
            elif y0 > y1:
                edges.append((y1, y0, x1, (x0 - x1) / (y0 - y1), -1))
    if not edges:
        return
    bx0, bx1 = max(0, int(xmin)), min(cv.w, int(math.ceil(xmax)) + 1)
    by0 = max(0, int(min(e[0] for e in edges)))
    by1 = min(cv.h, int(math.ceil(max(e[1] for e in edges))))
    if bx1 <= bx0 or by1 <= by0:
        return
    width, bpp, px = bx1 - bx0, cv.bpp, cv.px
    alpha = opacity * (color[3] / 255 if len(color) > 3 else 1.0)
    if alpha <= 0:
        return
    r, g, b = color[0], color[1], color[2]
    solid = bytes((r, g, b, 255)[:bpp])
    edges.sort()
    nxt, active, inv = 0, [], 1.0 / ss
    for py in range(by0, by1):
        while nxt < len(edges) and edges[nxt][0] < py + 1:
            active.append(edges[nxt])
            nxt += 1
        active = [e for e in active if e[1] > py]
        if not active:
            continue
        cov = [0.0] * (width + 1)
        run = [0.0] * (width + 2)
        for k in range(ss):
            sy = py + (k + 0.5) * inv
            xs = sorted((e[2] + (sy - e[0]) * e[3], e[4]) for e in active if e[0] <= sy < e[1])
            wind, start = 0, 0.0
            for x, d in xs:
                if wind == 0:
                    start = x
                wind += d
                if wind == 0:
                    a, z = max(0.0, start - bx0), min(float(width), x - bx0)
                    if z <= a:
                        continue
                    ia, iz = int(a), int(z)
                    if ia == iz:
                        cov[ia] += (z - a) * inv
                    else:
                        cov[ia] += (ia + 1 - a) * inv
                        run[ia + 1] += inv
                        run[iz] -= inv
                        cov[iz] += (z - iz) * inv
        acc, row = 0.0, (py * cv.w + bx0) * bpp
        for i in range(width):
            acc += run[i]
            c = cov[i] + acc
            if c < 0.004:
                continue
            a = (c if c < 1 else 1.0) * alpha
            o = row + i * bpp
            if a > 0.996:
                px[o:o + bpp] = solid
            elif bpp == 3:
                px[o] = int(px[o] + (r - px[o]) * a + 0.5)
                px[o + 1] = int(px[o + 1] + (g - px[o + 1]) * a + 0.5)
                px[o + 2] = int(px[o + 2] + (b - px[o + 2]) * a + 0.5)
            else:
                da = px[o + 3] / 255
                oa = a + da * (1 - a)
                f = da * (1 - a)
                px[o] = int((r * a + px[o] * f) / oa + 0.5)
                px[o + 1] = int((g * a + px[o + 1] * f) / oa + 0.5)
                px[o + 2] = int((b * a + px[o + 2] * f) / oa + 0.5)
                px[o + 3] = int(oa * 255 + 0.5)


def _clockwise(pts: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """All shapes filled together must turn the same way, or where they overlap they'd cancel out."""
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    return pts if area >= 0 else pts[::-1]


def circle(cx: float, cy: float, r: float, a0: float = 0.0, a1: float = 360.0,
           n: Optional[int] = None) -> List[Tuple[float, float]]:
    """Points on a circle from angle a0 to a1 (degrees clockwise from the top)."""
    n = n or max(12, int(abs(a1 - a0) / 360 * max(16, r * 1.6)))
    return [(cx + r * math.sin(math.radians(a0 + (a1 - a0) * i / n)),
             cy - r * math.cos(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + (a1 - a0 < 360))]


def ring(cx: float, cy: float, r: float, width: float) -> List[List[Tuple[float, float]]]:
    return [circle(cx, cy, r + width / 2), circle(cx, cy, r - width / 2)[::-1]]


def arc_stroke(cx: float, cy: float, r: float, a0: float, a1: float, width: float) -> List[List[Tuple[float, float]]]:
    """An arc with round ends."""
    if a1 - a0 < 0.5:
        return []
    band = circle(cx, cy, r + width / 2, a0, a1) + circle(cx, cy, r - width / 2, a1, a0)
    ends = [circle(cx + r * math.sin(math.radians(a)), cy - r * math.cos(math.radians(a)), width / 2) for a in (a0, a1)]
    return [_clockwise(band)] + [_clockwise(e) for e in ends]


def polyline_stroke(points: Sequence[Tuple[float, float]], width: float,
                    round_joins: bool = True) -> List[List[Tuple[float, float]]]:
    """A thick line through the points with round joins and ends, as shapes to fill together."""
    h, out = width / 2, []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        if L < 1e-6:
            continue
        nx, ny = -(y1 - y0) / L * h, (x1 - x0) / L * h
        out.append(_clockwise([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]))
    if round_joins:
        out += [_clockwise(circle(x, y, h, n=max(8, int(h * 2.5)))) for x, y in points]
    return out


def rounded_rect(x: float, y: float, w: float, h: float, r: float) -> List[Tuple[float, float]]:
    r = min(r, w / 2, h / 2)
    return (circle(x + w - r, y + r, r, 0, 90, 8) + circle(x + w - r, y + h - r, r, 90, 180, 8) +
            circle(x + r, y + h - r, r, 180, 270, 8) + circle(x + r, y + r, r, 270, 360, 8))


def panel(cv: Canvas, x: float, y: float, w: float, h: float, r: float, fill, border=None) -> None:
    """A rounded box, optionally with a 1.5 px border."""
    if border:
        fill_path(cv, [rounded_rect(x, y, w, h, r), rounded_rect(x + 1.5, y + 1.5, w - 3, h - 3, r - 1.5)[::-1]],
                  border)
        x, y, w, h, r = x + 1.5, y + 1.5, w - 3, h - 3, r - 1.5
    fill_path(cv, [rounded_rect(x, y, w, h, r)], fill)


def write_pam(cv: Canvas, path: Path) -> None:
    with open(path, "wb") as f:
        f.write(f"P7\nWIDTH {cv.w}\nHEIGHT {cv.h}\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n".encode())
        f.write(bytes(cv.px))


# --------------------------------------------------------------------------- a vertical video for social media

SOC_W, SOC_H, SOC_FPS = 1080, 1920, 30
C_BG, C_PANEL, C_LINE = (20, 22, 25), (29, 32, 36), (44, 48, 54)
C_TEXT, C_MUTED, C_RED, C_TEAL = (235, 232, 226), (154, 161, 169), (255, 90, 79), (64, 196, 190)
HUD_BG, HUD_LINE = (14, 16, 19, 150), (255, 255, 255, 40)
NO_GPS_SECONDS = 5          # longer than this between GPS points counts as a gap (a tunnel), as on the replay page


class Track:
    """A GPS track to look up by seconds from t0, with the G-forces and the distance so far."""

    def __init__(self, points: Sequence[GpsPoint], t0: dt.datetime):
        self.p = list(points)
        self.s = [(p.time - t0).total_seconds() for p in self.p]
        self.g = point_forces(self.p)
        self.km = [0.0]
        for a, b in zip(self.p, self.p[1:]):
            secs, d = (b.time - a.time).total_seconds(), haversine_km(a, b)
            self.km.append(self.km[-1] + (d if 0 < secs <= 30 and d / (secs / 3600) <= 300 else 0.0))

    def at(self, s: float):
        """(lat, lon, km/h, forward g, sideways g, km, gps). Without GPS the position is a straight-line guess
        (or the nearest end of the track) and gps is False."""
        i = bisect.bisect_right(self.s, s) - 1
        if i < 0 or i >= len(self.s) - 1:
            k = 0 if i < 0 else len(self.s) - 1
            p, ok = self.p[k], abs(s - self.s[k]) <= 1.5
            g = self.g[k] if ok else None
            return p.lat, p.lon, p.speed_kmh if ok else 0.0, g and g[0], g and g[1], self.km[k], ok
        a, b, span = self.p[i], self.p[i + 1], self.s[i + 1] - self.s[i]
        f = (s - self.s[i]) / span if span > 0 else 0.0
        ga, gb = self.g[i], self.g[i + 1]
        gl = gt = None
        if ga and gb:
            gl, gt = ga[0] + (gb[0] - ga[0]) * f, ga[1] + (gb[1] - ga[1]) * f
        elif ga or gb:
            gl, gt = ga or gb
        return (a.lat + (b.lat - a.lat) * f, a.lon + (b.lon - a.lon) * f,
                a.speed_kmh + (b.speed_kmh - a.speed_kmh) * f, gl, gt,
                self.km[i] + (self.km[i + 1] - self.km[i]) * f, span <= NO_GPS_SECONDS)


def world_px(lat: float, lon: float, z: int) -> Tuple[float, float]:
    """Web Mercator pixel position at zoom z (the tile servers' coordinates)."""
    n = 256 * 2 ** z
    s = math.sin(math.radians(max(-85.0, min(85.0, lat))))
    return (lon + 180) / 360 * n, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n


def esri_tiles(layer: str, z: int, xs: range, ys: range, td: Path) -> Dict[Tuple[int, int], Path]:
    import urllib.request

    def get(xy):
        x, y = xy
        url = f"https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/{layer}/MapServer/tile/{z}/{y}/{x}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "dashcam-toolkit"}),
                                        timeout=20) as r:
                data = r.read()
        except Exception:
            return xy, None
        if len(data) < 100:
            return xy, None
        dest = td / f"{layer}-{z}-{x}-{y}"
        dest.write_bytes(data)
        return xy, dest

    with ThreadPoolExecutor(max_workers=8) as pool:
        return {xy: p for xy, p in pool.map(get, [(x, y) for x in xs for y in ys]) if p}


def decode_tile(base: Path, labels: Optional[Path]) -> Optional[bytes]:
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(base)]
    if labels:
        args += ["-i", str(labels), "-filter_complex", "[0]format=rgba[a];[1]format=rgba[b];[a][b]overlay=format=rgb,format=rgba"]
    args += ["-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgba", "-"]
    r = subprocess.run(args, capture_output=True)
    return r.stdout if r.returncode == 0 and len(r.stdout) == 256 * 256 * 4 else None


def follow_map(points: Sequence[GpsPoint], view_w: int, view_h: int, tiles: bool, td: Path):
    """A map of the route big enough for a view_w x view_h window centred on any point of it.
    Returns (canvas, zoom, world x and y of its top-left corner, whether map tiles loaded)."""
    lats, lons = [p.lat for p in points], [p.lon for p in points]
    for z in range(16, 2, -1):
        (x0, y0), (x1, y1) = world_px(max(lats), min(lons), z), world_px(min(lats), max(lons), z)
        if x1 - x0 <= 2.5 * view_w and y1 - y0 <= 2.5 * view_h:
            break
    w, h = int(x1 - x0) + view_w + 4, int(y1 - y0) + view_h + 4
    ox, oy = x0 - view_w / 2 - 2, y0 - view_h / 2 - 2
    cv = Canvas(w, h, C_BG + (255,))
    loaded = False
    if tiles:
        xs, ys = range(int(ox // 256), int((ox + w) // 256) + 1), range(int(oy // 256), int((oy + h) // 256) + 1)
        base = esri_tiles("World_Dark_Gray_Base", z, xs, ys, td)
        labels = esri_tiles("World_Dark_Gray_Reference", z, xs, ys, td) if base else {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            done = pool.map(lambda xy: (xy, decode_tile(base[xy], labels.get(xy))), list(base))
            for (x, y), rgba in done:
                if rgba:
                    cv.paste(int(round(x * 256 - ox)), int(round(y * 256 - oy)), 256, 256, rgba)
                    loaded = True
    xy = [(wx - ox, wy - oy) for wx, wy in (world_px(p.lat, p.lon, z) for p in points)]
    runs, gaps = [[xy[0]]], []
    for k in range(1, len(points)):
        if (points[k].time - points[k - 1].time).total_seconds() > NO_GPS_SECONDS:
            gaps.append((xy[k - 1], xy[k]))
            runs.append([])
        runs[-1].append(xy[k])
    for (ax, ay), (bx, by) in gaps:                       # a dashed line across a tunnel
        n = max(1, int(math.hypot(bx - ax, by - ay) / 14))
        dashes = [[(ax + (bx - ax) * i / n, ay + (by - ay) * i / n),
                   (ax + (bx - ax) * (i + 0.5) / n, ay + (by - ay) * (i + 0.5) / n)] for i in range(n)]
        fill_path(cv, [c for d in dashes for c in polyline_stroke(d, 4)], AMBER + (170,))
    shapes = [c for r in runs if len(r) > 1 for c in polyline_stroke(r, 11)]
    fill_path(cv, shapes, (0, 0, 0, 120))
    fill_path(cv, [c for r in runs if len(r) > 1 for c in polyline_stroke(r, 6)], AMBER + (255,))
    return cv, z, ox, oy, loaded


def sprite_pixels(cv: Canvas, cx: float, cy: float) -> List[Tuple[int, int, int, int, int, float]]:
    """The visible pixels of an RGBA sprite, relative to (cx, cy), for stamping onto frames."""
    out = []
    for y in range(cv.h):
        for x in range(cv.w):
            o = (y * cv.w + x) * 4
            if cv.px[o + 3]:
                out.append((x - int(cx), y - int(cy), cv.px[o], cv.px[o + 1], cv.px[o + 2], cv.px[o + 3] / 255))
    return out


def stamp(fr: bytearray, pixels, x: int, y: int, fade: float = 1.0) -> None:
    """Draw a sprite's pixels over an RGBA frame."""
    for dx, dy, r, g, b, a in pixels:
        xx, yy = x + dx, y + dy
        if not (0 <= xx < SOC_W and 0 <= yy < SOC_H):
            continue
        a *= fade
        o = (yy * SOC_W + xx) * 4
        da = fr[o + 3]
        if da == 255:
            fr[o] = int(fr[o] + (r - fr[o]) * a)
            fr[o + 1] = int(fr[o + 1] + (g - fr[o + 1]) * a)
            fr[o + 2] = int(fr[o + 2] + (b - fr[o + 2]) * a)
        else:
            da /= 255
            oa = a + da * (1 - a)
            if oa <= 0:
                continue
            f = da * (1 - a)
            fr[o] = int((r * a + fr[o] * f) / oa)
            fr[o + 1] = int((g * a + fr[o + 1] * f) / oa)
            fr[o + 2] = int((b * a + fr[o + 2] * f) / oa)
            fr[o + 3] = int(oa * 255)


def blit(fr: bytearray, cv: Canvas, x: int, y: int) -> None:
    """Copy an RGBA canvas into the frame as it is (replacing what's there)."""
    row = cv.w * 4
    for yy in range(cv.h):
        o = ((y + yy) * SOC_W + x) * 4
        fr[o:o + row] = cv.px[yy * row:(yy + 1) * row]


def dot(r: float, fill, edge=(255, 255, 255, 255), edge_w: float = 2.5) -> Canvas:
    size = int(math.ceil(r + edge_w)) * 2 + 2
    cv = Canvas(size, size, (0, 0, 0, 0))
    c = size / 2
    if edge:
        fill_path(cv, [circle(c, c, r + edge_w)], edge)
    fill_path(cv, [circle(c, c, r)], fill)
    return cv


class Speedo:
    """The speedometer from the replay page, one picture per km/h."""

    def __init__(self, width: int, top: float):
        self.k = k = width / 220
        self.w, self.h = width, int(178 * k)
        self.max = max(60, int(math.ceil((top + 5) / 20) * 20))
        self.cx, self.cy, self.r = 110 * k, 112 * k, 88 * k
        cv = Canvas(self.w, self.h, (0, 0, 0, 0))
        panel(cv, 0, 0, self.w, self.h, 12, HUD_BG, HUD_LINE)
        fill_path(cv, arc_stroke(self.cx, self.cy, self.r, -120, 120, 10 * k), C_LINE + (255,))
        label = 40 if self.max > 160 else 20
        for v in range(0, self.max + 1, 10):
            a, major = self.angle(v), v % label == 0
            p0, p1 = self.polar(self.r - 9 * k, a), self.polar(self.r - (20 if major else 14) * k, a)
            fill_path(cv, polyline_stroke([p0, p1], (2 if major else 1.5) * k), (154, 161, 169, 255) if major else
                      (74, 80, 88, 255))
            if major:
                tx, ty = self.polar(self.r - 33 * k, a)
                draw_text(cv, tx, ty + 5 * k, str(v), 14 * k, (194, 199, 204, 255), anchor="m")
        if top:
            fill_path(cv, polyline_stroke([self.polar(self.r + 7 * k, self.angle(top)),
                                           self.polar(self.r - 6 * k, self.angle(top))], 3 * k), C_RED + (255,))
        self.face = cv
        self.cache: Dict[Optional[int], Canvas] = {}

    def angle(self, v: float) -> float:
        return -120 + 240 * min(1.0, max(0.0, v / self.max))

    def polar(self, r: float, a: float) -> Tuple[float, float]:
        return self.cx + r * math.sin(math.radians(a)), self.cy - r * math.cos(math.radians(a))

    def at(self, v: Optional[float]) -> Canvas:
        key = None if v is None else int(round(v))
        if key not in self.cache:
            k, cv = self.k, self.face.copy()
            if key:
                fill_path(cv, arc_stroke(self.cx, self.cy, self.r, -120, self.angle(key), 10 * k), AMBER + (255,))
            a = self.angle(key or 0)
            tip, tail = self.polar(self.r - 16 * k, a), self.polar(-10 * k, a)
            fill_path(cv, polyline_stroke([tail, tip], 3 * k), C_TEXT + (255,), 1.0 if key is not None else 0.3)
            fill_path(cv, [circle(self.cx, self.cy, 7 * k)], C_TEXT + (255,))
            draw_text(cv, self.cx, self.cy + 42 * k, "--" if key is None else str(key), 34 * k, (255, 255, 255, 255),
                      bold=True, anchor="m")
            draw_text(cv, self.cx, self.cy + 58 * k, "no GPS signal" if key is None else "km/h", 13 * k,
                      (194, 199, 204, 255), anchor="m")
            self.cache[key] = cv
        return self.cache[key]


class GMeter:
    """The friction circle from the replay page: braking up, accelerating down, turns to the sides."""

    def __init__(self, width: int, peak: float):
        self.k = k = width / 220
        self.w, self.h = width, int(258 * k)
        self.gm = min(1.5, max(0.5, math.ceil(peak * 4) / 4))
        self.cx, self.cy, self.r = 110 * k, 116 * k, 84 * k
        self.face = cv = Canvas(self.w, self.h, (0, 0, 0, 0))
        panel(cv, 0, 0, self.w, self.h, 12, HUD_BG, HUD_LINE)
        g = 0.25
        while g <= self.gm + 1e-9:
            rr = g / self.gm * self.r
            fill_path(cv, ring(self.cx, self.cy, rr, 1.5), (120, 126, 134, 255) if abs(g - self.gm) < 1e-9 else
                      (74, 80, 88, 255))
            draw_text(cv, self.cx + 4 * k, self.cy - rr + 13 * k, f"{g:.2f}", 11 * k, (138, 145, 153, 255))
            g += 0.25
        fill_path(cv, [rounded_rect(self.cx - self.r, self.cy - 0.75, 2 * self.r, 1.5, 0),
                       rounded_rect(self.cx - 0.75, self.cy - self.r, 1.5, 2 * self.r, 0)], (74, 80, 88, 255))
        lab = (194, 199, 204, 255)
        draw_text(cv, self.cx, 20 * k, "braking", 14 * k, lab, anchor="m")
        draw_text(cv, self.cx, self.cy + self.r + 20 * k, "accelerating", 14 * k, lab, anchor="m")
        draw_text(cv, 6 * k, self.cy - 7 * k, "left", 14 * k, lab)
        draw_text(cv, self.w - 6 * k, self.cy - 7 * k, "right", 14 * k, lab, anchor="r")
        self.read_box = (int(8 * k), int(self.cy + self.r + 27 * k), int(self.w - 16 * k), int(26 * k))
        self.cache: Dict[str, Canvas] = {}

    def xy(self, gl: float, gt: float) -> Tuple[float, float]:
        x, y = gt / self.gm, gl / self.gm
        n = math.hypot(x, y)
        if n > 1:
            x, y = x / n, y / n
        return self.cx + x * self.r, self.cy + y * self.r

    @staticmethod
    def words(gl: Optional[float], gt: Optional[float], gps: bool) -> str:
        if not gps:
            return "no GPS signal"
        if gl is None:
            return "--"
        if max(abs(gl), abs(gt or 0)) < 0.05:
            return "steady"
        if abs(gl) >= abs(gt or 0):
            return f"{abs(gl):.2f} g " + ("braking" if gl < 0 else "accelerating")
        return f"{abs(gt):.2f} g turning " + ("left" if gt < 0 else "right")

    def reading(self, text: str) -> Canvas:
        if text not in self.cache:
            x, y, w, h = self.read_box
            cv = Canvas(w, h, HUD_BG)
            draw_text(cv, w / 2, h * 0.75, text, 17 * self.k, (214, 211, 205, 255), anchor="m")
            self.cache[text] = cv
        return self.cache[text]


class Field:
    """A fixed box of text that changes (a clock, a distance), drawn once per value."""

    def __init__(self, w: int, h: int, size: float, color, bg, bold: bool = False, anchor: str = "l"):
        self.w, self.h, self.size, self.color, self.bg, self.bold, self.anchor = w, h, size, color, bg, bold, anchor
        self.cache: Dict[str, Canvas] = {}

    def __call__(self, text: str) -> Canvas:
        if text not in self.cache:
            cv = Canvas(self.w, self.h, self.bg)
            x = {"l": 0, "m": self.w / 2, "r": self.w}[self.anchor]
            draw_text(cv, x, self.h * 0.78, text, self.size, self.color, self.bold, self.anchor)
            self.cache[text] = cv
        return self.cache[text]


def badge(text: str, fill, color, h: int = 46) -> Canvas:
    size = h * 0.5
    w = int(measure(text, size, True) + h * 0.9)
    cv = Canvas(w, h, C_PANEL + (255,))
    fill_path(cv, [rounded_rect(0, 0, w, h, h / 2)], fill + (255,))
    draw_text(cv, w / 2, h * 0.68, text, size, color + (255,), bold=True, anchor="m")
    return cv


def fit_size(text: str, size: float, max_w: float, bold: bool) -> float:
    while size > 12 and measure(text, size, bold) > max_w:
        size -= 1
    return size


def nice_minutes(total_s: float, most: int = 6) -> int:
    for m in (1, 2, 5, 10, 15, 30, 60, 120):
        if total_s / 60 / m <= most:
            return m
    return 240


@dataclass
class SocialPiece:
    front: Clip
    f0: float
    rear: Optional[Clip]
    r0: float
    secs: float
    factor: float
    start: dt.datetime
    out: Path


def paired_pieces(front: Pieces, rear: Pieces, a: dt.datetime, b: dt.datetime, factor: float, td: Path,
                  tag: str) -> List[SocialPiece]:
    """[a, b] cut wherever either camera moves to another clip, so each piece reads one clip from each."""
    def spans(cover):
        return [(c, c.start + dt.timedelta(seconds=t0), c.start + dt.timedelta(seconds=t1)) for c, t0, t1 in cover]
    fs, rs = spans(front), spans(rear)
    cuts = sorted({a, b} | {x for _, s, e in fs + rs for x in (s, e) if a < x < b})
    out = []
    for x, y in zip(cuts, cuts[1:]):
        f = next((s for s in fs if s[1] <= x and y <= s[2]), None)
        if not f or (y - x).total_seconds() < max(0.2, factor / SOC_FPS):
            continue
        r = next((s for s in rs if s[1] <= x and y <= s[2]), None)
        out.append(SocialPiece(f[0], (x - f[0].start).total_seconds(), r[0] if r else None,
                               (x - r[0].start).total_seconds() if r else 0.0, (y - x).total_seconds(), factor, x,
                               td / f"{tag}_{len(out):03d}.mp4"))
    return out


_GOPS: Dict[Path, float] = {}


def render_social_piece(pc: SocialPiece, cam_w: int, cam_h: int, pip_w: int, pip_h: int) -> bool:
    """One piece of the camera picture, sped up, with the other camera in the corner."""
    def source(c: Clip, t0: float, hw: List[str]) -> List[str]:
        if c.path not in _GOPS:
            _GOPS[c.path] = keyframe_interval(c)
        keyframes = pc.factor >= SOC_FPS * _GOPS[c.path] * 1.05
        return hw + (["-discard:v", "nokey", "-skip_frame", "nokey"] if keyframes else []) + [
            "-ss", f"{t0:.3f}", "-t", f"{pc.secs:.3f}", "-i", str(c.path)]

    speed = f"setpts=(PTS-STARTPTS)/{pc.factor:.4f},fps={SOC_FPS}"
    graph = f"[0:v]{speed},scale={cam_w}:{cam_h}:flags=lanczos,format=yuv420p[v]"
    if pc.rear:
        graph = (f"[0:v]{speed},scale={cam_w}:{cam_h}:flags=lanczos[f];"
                 f"[1:v]{speed},scale={pip_w}:{pip_h},pad={pip_w + 6}:{pip_h + 6}:3:3:color=0xd8d8d8[r];"
                 f"[f][r]overlay={cam_w - pip_w - 22}:16:eof_action=pass,format=yuv420p[v]")
    for hw in ([hwaccel_args(), []] if hwaccel_args() else [[]]):
        args = source(pc.front, pc.f0, hw) + (source(pc.rear, pc.r0, hw) if pc.rear else [])
        ok, err = run_ffmpeg(args + ["-filter_complex", graph, "-map", "[v]", "-an"] + film_encoder(False) +
                             [str(pc.out)])
        if ok and pc.out.exists() and media_duration(pc.out) > 0:
            return True
    warn(f"skipped part of {pc.front.path.name}: {err.strip()[:200]}")
    return False


def cmd_social(args) -> int:
    require_ffmpeg()
    music = Path(args.music).expanduser() if args.music else None
    if music and not music.is_file():
        die(f"music file not found: {music}")
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    lo = parse_when(args.start, clips) if args.start else None
    hi = parse_when(args.end, clips) if args.end else None
    if lo and hi and hi <= lo:
        die("--to must be after --from")
    trips = group_trips(clips, args.gap, ("normal",))
    if args.drive:
        trips = [t for t in trips if t.index in args.drive]
    hide = dt.timedelta(minutes=max(0.0, args.hide_ends or 0.0))
    found = []
    for t in trips:
        ws = max([t.start + hide] + ([lo] if lo else []))
        we = min([t.end - hide] + ([hi] if hi else []))
        if (we - ws).total_seconds() >= 2:
            found.append((t, ws, we))
    if not found:
        die("no drive to make a video of" + (" in that time" if lo or hi else "") +
            (" after leaving out the ends" if hide else ""))
    if len(found) > 1:
        die(f"{len(found)} drives match. Choose one with --drive N or --from/--to:\n" +
            "\n".join(f"  {t.index}: {t.label()} ({human_dur(t.duration)})" for t, _, _ in found))
    t, ws, we = found[0]
    cam = args.camera if args.camera != "auto" else t.cameras[0]
    if cam not in t.cameras:
        die(f"drive {t.index} has no {cam} camera footage (it has: {', '.join(t.cameras)})")
    other = None if args.no_pip else next((c for c in t.cameras if c != cam), None)
    front = coverage(t.camera_clips(cam), ws, we)
    if not front:
        die(f"the {cam} camera has no footage from {ws:%H:%M:%S} to {we:%H:%M:%S}")
    rear = coverage(t.camera_clips(other), ws, we) if other else []
    near = [p for p in trip_gps(t) if ws - dt.timedelta(seconds=3) <= p.time <= we + dt.timedelta(seconds=3)]
    pts = [p for p in near if ws <= p.time <= we]
    if len(pts) < 2:
        die("this needs the GPS track the camera records in its videos (for the gauges and the map), and there "
            "isn't one here. `film` makes a video without it.")

    # The plan, as `film` makes it: a timelapse, with chosen moments in real time and long stops left out.
    keeps = sorted(parse_keep(k, t.clips) for k in (args.keep or []))
    keeps = [(max(a, ws), min(b, we)) for a, b in keeps if b > ws and a < we]
    spans = [(ws, we)]
    for k in keeps:
        spans = subtract(spans, k)
    if not args.keep_stops:
        for s in long_stops(pts, 60):
            spans = subtract(spans, s)

    def covered(a: dt.datetime, b: dt.datetime) -> float:
        return sum(max(0.0, (min(c.start + dt.timedelta(seconds=t1), b) -
                             max(c.start + dt.timedelta(seconds=t0), a)).total_seconds()) for c, t0, t1 in front)

    plan = sorted([("tl", a, b) for a, b in spans] + [("rt", a, b) for a, b in keeps], key=lambda it: it[1])
    tl = sum(covered(a, b) for kind, a, b in plan if kind == "tl")
    rt = sum(covered(a, b) for kind, a, b in plan if kind == "rt")
    budget = args.length - rt
    if tl and budget < 5:
        warn(f"--length {args.length:g} leaves under 5 s for the rest of the drive after the real-time moments")
        budget = 5
    factor = max(1.0, tl / budget) if tl else 1.0

    # Layout, top to bottom: title, camera (gauges on it), a bar, the speed chart, then a map that follows the car.
    ref = front[0][0].video or {}
    src_w, src_h = int(ref.get("width") or 1920), int(ref.get("height") or 1080)
    cam_h = min(1000, int(SOC_W * src_h / src_w) // 2 * 2)
    cam_y = 216
    bar_y = cam_y + cam_h
    chart_y = bar_y + 84
    map_y = chart_y + 206
    map_h = SOC_H - map_y
    pip_w = 324 if other else 0
    rref = (rear[0][0].video or {}) if rear else {}
    pip_h = int(pip_w * int(rref.get("height") or 9) / int(rref.get("width") or 16)) // 2 * 2

    title = args.title or "Drive"
    top = max(p.speed_kmh for p in pts)
    km = track_distance_km(pts)
    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "social"))
    out = out_dir / f"{ws:%Y-%m-%d_%H-%M}_{slugify(title)}_vertical.mp4"
    n = 2
    while out.exists():
        out = out_dir / f"{ws:%Y-%m-%d_%H-%M}_{slugify(title)}_vertical-{n}.mp4"
        n += 1
    info(f"Making a vertical video of drive {t.index}, {ws:%Y-%m-%d %H:%M:%S}-{we:%H:%M:%S}, from the {cam} camera" +
         (f" with the {other} camera in the corner" if other else ""))
    info(f"  timelapse at {factor:.0f}x" + (f", plus {len(keeps)} moment(s) in real time ({human_dur(rt)})"
                                            if keeps else "") + "; this re-encodes the video")

    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".social-") as tdir:
        td = Path(tdir)
        pieces: List[SocialPiece] = []
        for k, (kind, a, b) in enumerate(plan):
            f = 1.0 if kind == "rt" else factor
            info(f"  {a:%H:%M:%S}-{b:%H:%M:%S}  {'real time' if kind == 'rt' else f'{f:.0f}x'}")
            pieces += paired_pieces(front, rear, a, b, f, td, f"p{k:03d}")
        info(f"  rendering {len(pieces)} piece(s) of footage ...")
        with ThreadPoolExecutor(max_workers=3) as pool:
            ok = list(pool.map(lambda pc: render_social_piece(pc, SOC_W, cam_h, pip_w, pip_h), pieces))
        pieces = [pc for pc, good in zip(pieces, ok) if good]
        if not pieces:
            die("none of the footage could be rendered")
        timeline, o = [], 0.0                     # (start in the video, length, seconds into the drive, seconds of it)
        for pc in pieces:
            d = media_duration(pc.out)
            timeline.append((o, d, (pc.start - ws).total_seconds(), pc.secs, pc.factor))
            o += d
        total = o
        frames = int(total * SOC_FPS)

        info("  drawing the gauges, chart and map ...")
        track = Track(near, ws)
        peak = max([abs(v) for g in track.g if g for v in g] + [0.0])
        speedo = Speedo(280, top)
        gmeter = GMeter(240, peak)
        mp, z, mox, moy, loaded = follow_map(pts, SOC_W, map_h, not args.no_map, td)
        if not args.no_map and not loaded:
            warn("map tiles couldn't load (offline?), so the route is drawn on its own")

        base = Canvas(SOC_W, SOC_H, C_BG + (255,))
        base.rect(0, cam_y, SOC_W, cam_h, (0, 0, 0, 0))
        # title and the drive's numbers
        size = fit_size(title, 60, SOC_W - 80, True)
        draw_text(base, 40, 118, title, size, C_TEXT + (255,), bold=True)
        parts = [(f"{ws:%d %b %Y}, {ws:%H:%M}-{we:%H:%M}", True), ("   ", False),
                 (f"{km:.1f} km" if km < 100 else f"{km:.0f} km", True), ("   top speed ", False),
                 (f"{top:.0f} km/h", True)]
        line = "".join(s for s, _ in parts)
        size = fit_size(line, 32, SOC_W - 80, True)
        x = 40.0
        for s, strong in parts:
            x += draw_text(base, x, 174, s, size, (C_TEXT if strong else C_MUTED) + (255,), bold=strong)
        # the G-force meter (its face; the dot moves) on the camera picture
        gx, gy = 16, cam_y + 16
        base.paste(gx, gy, gmeter.w, gmeter.h, bytes(gmeter.face.px))
        sx, sy = (SOC_W - speedo.w) // 2, cam_y + 16
        # the bar under the picture
        base.rect(0, bar_y, SOC_W, 84, C_PANEL + (255,))
        clock = Field(170, 50, 34, C_TEXT + (255,), C_PANEL + (255,), bold=True, anchor="r")
        dist = Field(170, 50, 30, C_MUTED + (255,), C_PANEL + (255,), anchor="r")
        badges = {f: badge(f"{f:.0f}× timelapse" if f > 1.01 else "real time",
                           AMBER if f > 1.01 else (52, 57, 64), (26, 26, 26) if f > 1.01 else C_TEXT)
                  for f in {pc.factor for pc in pieces}}
        # the speed chart
        px0, px1, py0, py1 = 78, SOC_W - 28, chart_y + 54, chart_y + 206 - 44
        dur = (we - ws).total_seconds()
        vmax = speedo.max
        draw_text(base, 28, chart_y + 34, "SPEED", 19, C_MUTED + (255,), bold=True)
        step = 50 if vmax > 200 else 40 if vmax > 100 else 20
        for v in range(0, vmax + 1, step):
            y = py1 - (py1 - py0) * v / vmax
            base.rect(px0, int(y), px1 - px0, 1, C_LINE + (255,))
            draw_text(base, px0 - 12, y + 6, str(v), 18, C_MUTED + (255,), anchor="r")
        m = nice_minutes(dur)
        first = ws.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        first += dt.timedelta(minutes=(-first.minute) % m)
        tick = first
        while tick <= we:
            x = px0 + (px1 - px0) * (tick - ws).total_seconds() / dur
            base.rect(int(x), py1, 1, 6, C_MUTED + (255,))
            draw_text(base, x, py1 + 30, f"{tick:%H:%M}", 18, C_MUTED + (255,), anchor="m")
            tick += dt.timedelta(minutes=m)

        def cx(s: float) -> float:
            return px0 + (px1 - px0) * min(1.0, max(0.0, s / dur))

        cs = [((p.time - ws).total_seconds(), p.speed_kmh) for p in pts]
        runs, gaps = [[cs[0]]], []
        for a, b in zip(cs, cs[1:]):
            if b[0] - a[0] > NO_GPS_SECONDS:
                gaps.append((a[0], b[0]))
                runs.append([])
            runs[-1].append(b)
        if cs[0][0] > NO_GPS_SECONDS:
            gaps.insert(0, (0.0, cs[0][0]))
        if dur - cs[-1][0] > NO_GPS_SECONDS:
            gaps.append((cs[-1][0], dur))
        for a, b in gaps:
            fill_path(base, [rounded_rect(cx(a), py0, cx(b) - cx(a), py1 - py0, 0)], C_MUTED + (30,))
            if cx(b) - cx(a) > 70:
                draw_text(base, (cx(a) + cx(b)) / 2, py1 - 10, "no GPS", 16, C_MUTED + (255,), anchor="m")
        line_pts = [[(cx(s), py1 - (py1 - py0) * min(v, vmax) / vmax) for s, v in r] for r in runs if len(r) > 1]
        fill_path(base, [_clockwise(r + [(r[-1][0], py1), (r[0][0], py1)]) for r in line_pts], AMBER + (56,))
        fill_path(base, [c for r in line_pts for c in polyline_stroke(r, 3)], AMBER + (255,))
        # the map: the window onto the big map is copied in each frame; these sit on top
        attribution = Field(int(measure("Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors",
                                        15) + 16) if loaded else 10, 26, 15, C_MUTED + (255,), C_BG + (255,))
        attr = attribution("Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors" if loaded
                           else "")
        mini_w, mini_h = 190, 240
        mini = Canvas(mini_w, mini_h, C_PANEL + (255,))
        fill_path(mini, [rounded_rect(0, 0, mini_w, mini_h, 0), rounded_rect(1.5, 1.5, mini_w - 3, mini_h - 3, 0)[::-1]],
                  (255, 255, 255, 40))
        wxy = [world_px(p.lat, p.lon, 12) for p in pts]
        wx0, wx1 = min(x for x, _ in wxy), max(x for x, _ in wxy)
        wy0, wy1 = min(y for _, y in wxy), max(y for _, y in wxy)
        msc = min((mini_w - 32) / max(wx1 - wx0, 1e-6), (mini_h - 32) / max(wy1 - wy0, 1e-6))
        mox0 = (mini_w - (wx1 - wx0) * msc) / 2
        moy0 = (mini_h - (wy1 - wy0) * msc) / 2

        def mini_xy(lat: float, lon: float) -> Tuple[float, float]:
            x, y = world_px(lat, lon, 12)
            return mox0 + (x - wx0) * msc, moy0 + (y - wy0) * msc

        fill_path(mini, polyline_stroke([mini_xy(p.lat, p.lon) for p in pts], 3), AMBER + (230,))
        fill_path(mini, [circle(*mini_xy(pts[0].lat, pts[0].lon), 5)], C_TEAL + (255,))
        fill_path(mini, [circle(*mini_xy(pts[-1].lat, pts[-1].lon), 5)], C_RED + (255,))
        mini_x, mini_y = SOC_W - mini_w - 16, map_y + 16
        marker, marker_off = sprite_pixels(dot(11, AMBER + (255,), edge_w=4), 17, 17), \
            sprite_pixels(dot(10, C_MUTED + (255,), (255, 255, 255, 130), 3), 15, 15)
        gdot, trail = sprite_pixels(dot(8.5, AMBER + (255,)), 13, 13), sprite_pixels(dot(3.5, AMBER + (255,), None), 5, 5)
        mdot = sprite_pixels(dot(5.5, (255, 255, 255, 255), AMBER + (255,), 2.5), 10, 10)
        note_cv = Canvas(int(measure("no GPS signal", 24, True) + 36), 44, (0, 0, 0, 0))
        fill_path(note_cv, [rounded_rect(0, 0, note_cv.w, 44, 22)], (14, 16, 19, 210))
        draw_text(note_cv, note_cv.w / 2, 30, "no GPS signal", 24, C_TEXT + (255,), bold=True, anchor="m")
        note = sprite_pixels(note_cv, note_cv.w / 2, 0)
        mark_y = map_y + int(map_h * 0.45)
        base_px = bytes(base.px)

        info(f"  putting it together ({human_dur(total)}, {frames} frames) ...")
        lst = td / "list.txt"
        lst.write_text("ffconcat version 1.0\n" + "".join(f"file {concat_escape(pc.out)}\n" for pc in pieces), encoding="utf-8")
        inputs = ["-f", "concat", "-safe", "0", "-i", str(lst), "-f", "rawvideo", "-pix_fmt", "rgba",
                  "-s", f"{SOC_W}x{SOC_H}", "-framerate", str(SOC_FPS), "-i", "-"]
        audio = ["-an"]
        if music:
            inputs += ["-stream_loop", "-1", "-i", str(music)]
            audio = ["-map", "2:a:0", "-af", f"afade=t=in:d=1,afade=t=out:st={max(0.0, total - 3):.2f}:d=3",
                     "-c:a", "aac", "-b:a", "192k"]
        tmp_out = out.with_name(f".{out.name}.partial.mp4")
        graph = (f"[0:v]fps={SOC_FPS},setpts=N/{SOC_FPS}/TB,pad={SOC_W}:{SOC_H}:0:{cam_y}[c];"
                 f"[c][1:v]overlay=0:0:shortest=1,format=yuv420p[v]")
        log = tempfile.TemporaryFile()  # not a pipe: one nobody reads until the end fills up and stalls ffmpeg
        proc = subprocess.Popen(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + inputs +
                                ["-filter_complex", graph, "-map", "[v]"] + audio + film_encoder(True) +
                                ["-r", str(SOC_FPS), "-frames:v", str(frames), "-t", f"{frames / SOC_FPS:.3f}",
                                 "-map_metadata", "-1", "-movflags", "+faststart", str(tmp_out)],
                                stdin=subprocess.PIPE, stderr=log)
        k = 0
        try:
            for n in range(frames):
                tt = n / SOC_FPS
                while k + 1 < len(timeline) and tt >= timeline[k + 1][0]:
                    k += 1
                o0, d, s0, secs, f = timeline[k]
                s = s0 + min(1.0, max(0.0, (tt - o0) / d)) * secs if d > 0 else s0
                lat, lon, v, gl, gt, km_now, gps = track.at(s)
                fr = bytearray(base_px)
                # map
                wx, wy = world_px(lat, lon, z)
                vx, vy = int(round(wx - mox - SOC_W / 2)), int(round(wy - moy - (mark_y - map_y)))
                vx, vy = max(0, min(mp.w - SOC_W, vx)), max(0, min(mp.h - map_h, vy))
                row = SOC_W * 4
                for yy in range(map_h):
                    so = ((vy + yy) * mp.w + vx) * 4
                    o = ((map_y + yy) * SOC_W) * 4
                    fr[o:o + row] = mp.px[so:so + row]
                mx, my = int(round(wx - mox - vx)), map_y + int(round(wy - moy - vy))
                stamp(fr, marker if gps else marker_off, mx, my)
                if not gps:
                    stamp(fr, note, mx, my + 26)
                blit(fr, mini, mini_x, mini_y)
                ux, uy = mini_xy(lat, lon)
                stamp(fr, mdot, mini_x + int(ux), mini_y + int(uy), 1.0 if gps else 0.5)
                blit(fr, attr, 16, map_y + 14)
                # gauges
                blit(fr, speedo.at(v if gps else None), sx, sy)
                if gps:
                    for j in range(20, 0, -1):
                        q = track.at(s - j * 0.5)
                        if q[6] and q[3] is not None:
                            tx, ty = gmeter.xy(q[3], q[4] or 0)
                            stamp(fr, trail, gx + int(tx), gy + int(ty), 0.55 * (1 - j / 21))
                    if gl is not None:
                        dx, dy = gmeter.xy(gl, gt or 0)
                        stamp(fr, gdot, gx + int(dx), gy + int(dy))
                rb = gmeter.read_box
                blit(fr, gmeter.reading(GMeter.words(gl, gt, gps)), gx + rb[0], gy + rb[1])
                # the bar: speed-up, distance, clock
                bd = badges[f]
                blit(fr, bd, 24, bar_y + (84 - bd.h) // 2)
                now = ws + dt.timedelta(seconds=s + 0.5)           # to the nearest second
                blit(fr, clock(f"{now:%H:%M:%S}"), SOC_W - 24 - clock.w, bar_y + 16)
                blit(fr, dist(f"{km_now:.1f} km"), SOC_W - 24 - clock.w - 24 - dist.w, bar_y + 16)
                # where we are on the chart
                x = int(cx(s))
                for yy in range(py0 - 6, py1 + 1):
                    o = (yy * SOC_W + x) * 4
                    fr[o:o + 8] = b"\xff\xff\xff\xff\xff\xff\xff\xff"
                proc.stdin.write(fr)
            proc.stdin.close()
        except BrokenPipeError:
            pass
        proc.wait()
        log.seek(0)
        err = log.read().decode(errors="replace")
        log.close()
        if proc.returncode != 0 or not tmp_out.exists():
            if tmp_out.exists():
                tmp_out.unlink()
            die(f"couldn't make the video: {err.strip()[:300]}")
        os.replace(tmp_out, out)
    info(f"\nDone: {out}  ({human_dur(media_duration(out))}, {human_size(out.stat().st_size)}, {SOC_W}x{SOC_H})")
    info("It has no audio" + (" but your music" if args.music else "") + ", GPS track or metadata, but the picture "
         "shows the route, the times and the speeds (and the camera's stamp shows the position). "
         + ("" if args.hide_ends else "Use --hide-ends 5 to leave out where the drive starts and ends. ") +
         ("The map is from Esri." if loaded else ""))
    if args.music:
        info("Make sure you have the right to use the music if you post the video.")
    return 0


# --------------------------------------------------------------------------- light trails

TRAIL_CURVE = "0/0 0.8/0 0.92/0.85 1/1"  # only lights build up: lit paint, the road and the sky stay as they are
TRAIL_LEAD, TRAIL_HOLD = 1.5, 3.0        # seconds of plain footage before the trails start, and of the finished picture
TRAIL_DARK = 90                          # mean brightness (0-255) of night footage: lit roads ~40-70, day 110+
TRAIL_W = 1920
TRAIL_LOOK = "lenscorrection=k1=-0.12:k2=-0.02,hqdn3d=3:3:4:4"   # eases a wide lens's bulge, drops sensor noise
TRAIL_GRADE = "eq=contrast=1.08:brightness=-0.02:saturation=1.2,vignette=PI/5"


@dataclass
class TrailShot:
    clip: Clip
    t0: float                  # where the trails start, in seconds into the clip
    secs: float                # how long they build up
    stopped: bool
    trail: float = 0.0         # share of the picture the trails cover
    dark: float = 255.0        # mean brightness of the first frame

    @property
    def time(self) -> dt.datetime:
        return self.clip.start + dt.timedelta(seconds=self.t0)


def trail_shot(clips: Sequence[Clip], t: dt.datetime, secs: float, stopped: bool) -> Optional[TrailShot]:
    """The shot starting at t, from a clip that holds all of it and the plain footage before it.
    shortcut: a shot never spans two clips, so a few moments near clip ends can't be used; fine with 1-3 min clips."""
    for c in clips:
        t0 = (t - c.start).total_seconds()
        if t0 >= TRAIL_LEAD and t0 + secs <= c.duration - 0.3:
            return TrailShot(c, t0, secs, stopped)
    return None


def trail_candidates(points: Sequence[GpsPoint], clips: Sequence[Clip], secs: Optional[float]) -> List[TrailShot]:
    """Moments worth trying: every stop long enough (the car stands still while the traffic streaks past), and one
    moment a minute of driving at 30 km/h or more (the road itself streaks past)."""
    shots: List[TrailShot] = []
    stop_s, move_s = secs or 8, secs or 5
    for a, _ in long_stops(points, stop_s + 6):          # long_stops leaves out 3 s at each end
        shot = trail_shot(clips, a, stop_s, True)
        if shot:
            shots.append(shot)
    last = None
    for i, p in enumerate(points):
        if last is not None and (p.time - last).total_seconds() < 60:
            continue
        run = [q for q in points[i:i + int(move_s) + 3] if (q.time - p.time).total_seconds() <= move_s]
        if len(run) >= move_s and min(q.speed_kmh for q in run) >= 30:
            shot = trail_shot(clips, p.time, move_s, False)
            if shot:
                shots.append(shot)
                last = p.time
    return shots


def score_trail(shot: TrailShot) -> TrailShot:
    """How dark the shot is and how much of the picture its trails cover, from a small, quick render."""
    w, h = 192, 128
    # pick out the lights before shrinking the picture: shrunk first, small headlights fall below the threshold
    small = f"scale={w}:{h}:flags=area,format=gray"
    graph = (f"[0:v]scale=640:-2,format=gbrp,split[a][b];[a]trim=end_frame=1,{small}[first];"
             f"[b]curves=all='{TRAIL_CURVE}',lagfun=decay=1,{small}[acc]")
    with tempfile.TemporaryDirectory() as td:
        first, acc = Path(td) / "first.pgm", Path(td) / "acc.pgm"
        for hw in ([hwaccel_args(), []] if hwaccel_args() else [[]]):
            ok, _ = run_ffmpeg(hw + ["-ss", f"{shot.t0:.3f}", "-t", f"{shot.secs:.3f}", "-i", str(shot.clip.path),
                                     "-filter_complex", graph, "-map", "[first]", str(first),
                                     "-map", "[acc]", "-update", "1", str(acc)])
            if ok and first.exists() and acc.exists():
                a, b = first.read_bytes()[-w * h:], acc.read_bytes()[-w * h:]
                shot.dark = sum(a) / len(a)
                shot.trail = sum(1 for x, y in zip(a, b) if y > x + 60) / len(a)
                break
    return shot


def trail_caption(w: int, h: int, title: Optional[str], sub: str, top: Optional[int]) -> Canvas:
    """The words on the finished picture: bottom left over a dark fade, or centred below `top`."""
    cv = Canvas(w, h, (0, 0, 0, 0))
    if top is None:
        fade = 340
        for k in range(fade):
            cv.rect(0, h - fade + k, w, 1, (0, 0, 0, int(175 * (k / fade) ** 1.6)))
        x, y, anchor = 80, h - 70, "l"
    else:
        x, y, anchor = w // 2, top + (190 if title else 120), "m"
    size = 36 if title else 46
    draw_text(cv, x, y, sub, size, AMBER + (255,), bold=not title, anchor=anchor)
    if title:
        draw_text(cv, x, y - size - 34, title, fit_size(title, 66, w - 160, True), C_TEXT + (255,), bold=True,
                  anchor=anchor)
    return cv


def render_trails(shot: TrailShot, out_dir: Path, stem: str, title: Optional[str]) -> List[Path]:
    """The finished picture (JPEG) and a vertical and a horizontal video: plain footage, the trails building up,
    then the picture held with the caption."""
    v = shot.clip.video or {}
    sw, sh = int(v.get("width") or 1920), int(v.get("height") or 1080)
    usable = int(sh * 0.9) // 2 * 2                    # leave out the stamp (time, speed, position), as film does
    ph = round(usable * TRAIL_W / sw / 2) * 2
    fg_h = round(ph * SOC_W / TRAIL_W / 2) * 2
    fg_y = (SOC_H - fg_h) // 2 - 140
    lead = min(TRAIL_LEAD, shot.t0)
    done = lead + shot.secs
    t = shot.time
    sub = f"{t.day} {t:%b %Y} \u00b7 {t:%H:%M}"
    finals = [out_dir / f"{stem}{ext}" for ext in (".jpg", "_vertical.mp4", "_horizontal.mp4")]
    # made under hidden names and renamed once all three are done, so a failed run leaves no broken files
    still, tall, wide = (p.with_name(f".{p.name}.partial{p.suffix}") for p in finals)
    fade = f"format=rgba,fade=t=in:st={done:.2f}:d=0.6:alpha=1"
    graph = (
        f"[0:v]crop={sw}:{usable}:0:0,scale={TRAIL_W}:{ph},{TRAIL_LOOK},format=gbrp,setpts=PTS-STARTPTS,"
        f"split[live][hi];[hi]trim=start={lead:.3f},setpts=PTS-STARTPTS,curves=all='{TRAIL_CURVE}',lagfun=decay=1,"
        f"tpad=start_duration={lead:.3f}:color=black[acc];"
        # fps: blend's output has no frame rate, and tpad's hold would come out half as long
        f"[live][acc]blend=all_mode=lighten:shortest=1,fps={shot.clip.fps:g},{TRAIL_GRADE},format=yuv420p,"
        f"split=3[still][h0][v0];"
        f"[h0]tpad=stop_mode=clone:stop_duration={TRAIL_HOLD},"
        f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080:(iw-ow)/2:ih-oh[h1];"
        f"[1:v]{fade}[hc];[h1][hc]overlay=0:0:shortest=1,format=yuv420p[H];"
        f"[v0]tpad=stop_mode=clone:stop_duration={TRAIL_HOLD},split[va][vb];[va]scale={SOC_W}:{fg_h}[fg];"
        f"[vb]scale={SOC_W}:{SOC_H}:force_original_aspect_ratio=increase,crop={SOC_W}:{SOC_H},gblur=sigma=40,"
        f"eq=brightness=-0.22:saturation=0.8[bg];[bg][fg]overlay=0:{fg_y}[v1];"
        f"[2:v]{fade}[vc];[v1][vc]overlay=0:0:shortest=1,format=yuv420p[V]")
    with tempfile.TemporaryDirectory() as td:
        caps: List[str] = []
        for name, cv in (("h", trail_caption(1920, 1080, title, sub, None)),
                         ("v", trail_caption(SOC_W, SOC_H, title, sub, fg_y + fg_h))):
            write_pam(cv, Path(td) / f"{name}.pam")
            caps += ["-loop", "1", "-framerate", f"{shot.clip.fps:g}", "-t", f"{done + TRAIL_HOLD:.3f}",
                     "-i", str(Path(td) / f"{name}.pam")]
        tail = (["-ss", f"{shot.t0 - lead:.3f}", "-t", f"{done:.3f}", "-i", str(shot.clip.path)] + caps +
                ["-filter_complex", graph, "-map", "[still]", "-update", "1", "-q:v", "2", str(still),
                 "-map", "[H]"] + film_encoder(True) + ["-movflags", "+faststart", str(wide),
                 "-map", "[V]"] + film_encoder(True) + ["-movflags", "+faststart", str(tall)])
        err = ""
        for hw in ([hwaccel_args(), []] if hwaccel_args() else [[]]):
            ok, err = run_ffmpeg(hw + tail)
            if ok and all(p.exists() for p in (still, tall, wide)):
                for p, final in zip((still, tall, wide), finals):
                    os.replace(p, final)
                return finals
    for p in (still, tall, wide):
        if p.exists():
            p.unlink()
    warn(f"couldn't make the light trails at {fmt_time(t)}: {err.strip()[:300]}")
    return []


def cmd_trails(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    mine = sorted((c for c in clips if c.camera == cam), key=lambda c: c.start)
    if not mine:
        die(f"no {cam} camera footage here (cameras found: {', '.join(cams)})")
    shots: List[TrailShot] = []
    if args.at:
        for text in args.at:
            t = parse_when(text, clips)
            v = speed_near(clips, t)
            secs = args.seconds or (5 if v and v >= 3 else 8)
            c = next((c for c in mine if c.start <= t and (t - c.start).total_seconds() + 2 <= c.duration - 0.3), None)
            if c is None:
                die(f"no {cam} camera footage at {fmt_time(t)} (with at least 2 s after it in the same clip)")
            t0 = (t - c.start).total_seconds()
            shot = score_trail(TrailShot(c, t0, min(secs, c.duration - 0.3 - t0), v is not None and v < 3))
            if shot.dark > TRAIL_DARK:
                warn(f"{fmt_time(t)} looks like daylight; light trails need the dark (streetlights, headlights)")
            shots.append(shot)
    else:
        drives = group_trips(clips, args.gap)
        if args.drive:
            drives = [t for t in drives if t.index in args.drive]
        if not drives:
            die("no drives match")
        driving = [c for t in drives for c in t.clips]
        lo = parse_when(args.start, driving) if args.start else None
        hi = parse_when(args.end, driving) if args.end else None
        if lo and hi and hi <= lo:
            die("--to must be after --from")
        hide = dt.timedelta(minutes=max(0.0, args.hide_ends))
        if (lo or hi) and hide:
            info(f"Leaving out the first and last {args.hide_ends:g} min of each drive (--hide-ends 0 to keep them)")
        found: List[TrailShot] = []
        for t in drives:
            ws = max([t.start + hide] + ([lo] if lo else []))
            we = min([t.end - hide] + ([hi] if hi else []))
            pts = [p for p in trip_gps(t) if ws <= p.time <= we]
            found += trail_candidates(pts, t.camera_clips(cam), args.seconds)
        if not found:
            die("found no stops or stretches of driving to try (they come from the GPS track). "
                "Pick a moment yourself with --at TIME")
        info(f"Trying {len(found)} moments (stops and stretches of driving) ...")
        with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as pool:
            found = list(pool.map(score_trail, found))
        night = [s for s in found if s.dark <= TRAIL_DARK and s.trail >= 0.002]
        if not night:
            die("light trails need the dark, and none of these moments was at night (or nothing bright moved). "
                "Pick a moment yourself with --at TIME")
        best = {k: max((s.trail for s in night if s.stopped == k), default=1.0) for k in (True, False)}
        # stops and moving shots each ranked against their own best, so both kinds are picked (moving ones streak more)
        for s in sorted(night, key=lambda s: -s.trail / best[s.stopped]):
            if len(shots) < args.count and all(abs((s.time - o.time).total_seconds()) >= 60 for o in shots):
                shots.append(s)
        shots.sort(key=lambda s: s.time)
    out_dir = ensure_output_dir(Path(args.out).expanduser() if args.out else default_out(paths, "light-trails"))
    made = 0
    for s in shots:
        v = speed_near(clips, s.time)
        how = "standing still" if s.stopped else (f"at {v:.0f} km/h" if v is not None else "moving")
        info(f"\n{fmt_time(s.time)}, {how}: trails over {s.secs:g} s cover {s.trail:.0%} of the picture")
        files = render_trails(s, out_dir, f"{s.time:%Y-%m-%d_%H-%M-%S}_light-trails", args.title)
        for f in files:
            info(f"  {f}")
        made += bool(files)
    if not made:
        die("couldn't make any light trails")
    info(f"\n{made} light trail shot(s): a photo, and a vertical and a horizontal video (no audio) of the trails "
         f"building up.")
    info("The camera's stamp (time, speed, position) is cropped off. Before you post one, check for readable number "
         "plates, and that it doesn't show where you live or work.")
    return 0


# --------------------------------------------------------------------------- road memory

MEMORY_DIR = Path.home() / "dashcam-memory"
NOTE_LINE = re.compile(r"^\s*[-*]\s+(\d{1,2}:\d{2}(?::\d{2})?)\s*[-:]?\s+(\S.*)$")
NOTES_HEAD = """# Drive {label}

<!--
Road memory for this drive. Look at each picture in the sheets folder and add a line for each thing worth
remembering, starting with the time printed under the frame, like this:

- {example} yellow truck overtaking on the left

Write down what you can see: vehicles (colour and type), the road (tunnel, bridge, sea, junction, jam),
landmarks, signs, the weather, people, animals and anything that happened.
Search every drive with: dashcam.py recall WORDS
-->

"""


def write_sheets(mine: Sequence[Clip], cam: str, ws: dt.datetime, we: dt.datetime, every: float, cols: int,
                 rows: int, tile_width: int, by_sec: Dict[dt.datetime, GpsPoint], out_dir: Path,
                 quiet: bool) -> List[dict]:
    """Contact sheets of one camera between ws and we (one drive), with each frame's time and speed."""
    tiles = sample_tiles(mine, cam, ws, we, every)
    if not tiles:
        return []
    ref = mine[0].video or {}
    vw, vh = int(ref.get("width") or 4), int(ref.get("height") or 3)
    tw = max(120, tile_width // 2 * 2)
    th = max(68, int(round(tw * vh / vw / 2)) * 2)
    for tile in tiles:
        p = by_sec.get(tile.time.replace(microsecond=0)) or by_sec.get((tile.time - dt.timedelta(seconds=1)).replace(microsecond=0))
        tile.speed = p.speed_kmh if p else None
    if not quiet:
        info(f"{cam} camera, {fmt_time(ws)} to {we:%H:%M:%S}: {len(tiles)} frames, one every {every:g} s ...")
    with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 4)) as pool:
        rgbs = list(pool.map(lambda tl: grab_rgb(tl.clip, tl.offset, tw, th), tiles))
    for tile, rgb in zip(tiles, rgbs):
        tile.rgb = rgb
    per_sheet = cols * rows
    chunks = [tiles[i:i + per_sheet] for i in range(0, len(tiles), per_sheet)]
    sheets = []
    for k, chunk in enumerate(chunks, 1):
        name = f"{chunk[0].time:%Y-%m-%d_%H-%M-%S}_to_{chunk[-1].time:%H-%M-%S}_{cam}_every{every:g}s.jpg"
        header = (f"{chunk[0].time:%Y-%m-%d}  {cam}  {chunk[0].time:%H:%M:%S}-{chunk[-1].time:%H:%M:%S}  "
                  f"every {every:g} s  sheet {k}/{len(chunks)}")
        path = out_dir / name
        if not render_sheet(chunk, cols, tw, th, header, path):
            die(f"couldn't write {path}")
        sheets.append({"sheet": str(path), "camera": cam, "from": chunk[0].time.isoformat(sep=" "),
                       "to": chunk[-1].time.isoformat(sep=" "), "every_seconds": every,
                       "frames": [{"time": tl.time.isoformat(sep=" "), "speed_kmh": tl.speed,
                                   "clip": tl.clip.path.name, "offset_s": round(tl.offset, 1)} for tl in chunk]})
        if not quiet:
            info(f"  {path}")
    return sheets


def cmd_remember(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    cams = sorted({c.camera for c in clips}, key=lambda k: CAMERA_ORDER.get(k, 9))
    cam = args.camera if args.camera != "auto" else cams[0]
    mine = [c for c in clips if c.camera == cam]
    if not mine:
        die(f"no {cam} camera footage here (cameras found: {', '.join(cams)})")
    drives = group_trips(mine, args.gap, ("normal", "event", "parking"))
    if args.drive:
        drives = [t for t in drives if t.index in args.drive]
    if not drives:
        die("no drives match")
    mem = ensure_output_dir(Path(args.memory).expanduser())
    new = 0
    for t in drives:
        folder = mem / f"{t.start:%Y-%m-%d_%H-%M}"
        sheets_dir = folder / "sheets"
        notes = folder / "notes.md"
        if any(sheets_dir.glob("*.jpg")):
            info(f"Drive {t.index}: {t.label()} is already in memory: {folder}")
            continue
        sheets_dir.mkdir(parents=True, exist_ok=True)
        pts = trip_gps(t) or gps_for_window(clips, t.start, t.end)
        by_sec = {}
        for p in pts:
            by_sec.setdefault(p.time.replace(microsecond=0), p)
        with open(folder / "track.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["time", "lat", "lon", "speed_kmh"])
            for s, p in sorted(by_sec.items()):
                w.writerow([f"{s:%Y-%m-%d %H:%M:%S}", f"{p.lat:.6f}", f"{p.lon:.6f}", f"{p.speed_kmh:.0f}"])
        sheets = write_sheets(mine, cam, t.start, t.end, args.every, 4, 4, 384, by_sec, sheets_dir, quiet=True)
        if not notes.exists():                           # never overwrite notes
            notes.write_text(NOTES_HEAD.format(label=t.label(), example=f"{t.start:%H:%M:%S}"), encoding="utf-8")
        info(f"Drive {t.index}: {t.label()} ({human_dur(t.duration)}): {len(sheets)} sheet(s), one frame every "
             f"{args.every:g} s{'' if pts else ', no GPS'}\n  {folder}")
        new += 1
    if new:
        info("\nNext: look at each sheet in the sheets folders and write what you see into that drive's notes.md, "
             "one line per thing, starting with the time under the frame. Then search with: dashcam.py recall WORDS")
    return 0


def sheet_covering(sheets: Sequence[Path], t: dt.datetime) -> Optional[Path]:
    """The contact sheet (named <start>_to_<end>_...) with the frame at time t, or the nearest within a minute."""
    best: Optional[Tuple[float, Path]] = None
    for s in sheets:
        m = re.match(r"(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)_to_(\d\d-\d\d-\d\d)", s.name)
        if not m:
            continue
        a = dt.datetime.strptime(m.group(1), "%Y-%m-%d_%H-%M-%S")
        b = dt.datetime.combine(a.date(), dt.datetime.strptime(m.group(2), "%H-%M-%S").time())
        if b < a:
            b += dt.timedelta(days=1)
        off = 0.0 if a <= t <= b else min(abs((t - a).total_seconds()), abs((t - b).total_seconds()))
        if off <= 60 and (best is None or off < best[0]):
            best = (off, s)
    return best[1] if best else None


def read_memory(mem: Path) -> List[dict]:
    """Every note in road memory, with its date and time, and the speed and position then (from track.csv)."""
    found = []
    for notes in sorted(mem.glob("*/notes.md")):
        try:
            start = dt.datetime.strptime(notes.parent.name[:16], "%Y-%m-%d_%H-%M")
        except ValueError:
            warn(f"skipped {notes}: its folder's name should start with the drive's date and time")
            continue
        track: Dict[str, dict] = {}
        if (notes.parent / "track.csv").exists():
            with open(notes.parent / "track.csv", newline="", encoding="utf-8") as f:
                track = {row["time"]: row for row in csv.DictReader(f)}
        sheets = sorted((notes.parent / "sheets").glob("*.jpg"))
        in_comment = False
        for line in notes.read_text(encoding="utf-8").splitlines():
            line = re.sub(r"<!--.*?-->", "", line)
            if "<!--" in line:
                in_comment = True
            if in_comment:
                in_comment = "-->" not in line
                continue
            m = NOTE_LINE.match(line)
            if not m:
                continue
            hms = m.group(1) if m.group(1).count(":") == 2 else m.group(1) + ":00"
            try:
                t = dt.datetime.combine(start.date(), dt.datetime.strptime(hms, "%H:%M:%S").time())
            except ValueError:
                continue
            if t < start - dt.timedelta(minutes=5):      # the drive went on past midnight
                t += dt.timedelta(days=1)
            p = track.get(f"{t:%Y-%m-%d %H:%M:%S}") or track.get(f"{t - dt.timedelta(seconds=1):%Y-%m-%d %H:%M:%S}")
            sheet = sheet_covering(sheets, t)
            found.append({"time": t, "note": m.group(2).strip(), "drive": notes.parent.name,
                          "speed_kmh": float(p["speed_kmh"]) if p else None,
                          "lat": float(p["lat"]) if p else None, "lon": float(p["lon"]) if p else None,
                          "sheet": str(sheet) if sheet else None})
    return found


def cmd_recall(args) -> int:
    mem = Path(args.memory).expanduser()
    if not mem.is_dir():
        die(f"no road memory at {mem} yet. Make it with: dashcam.py remember FOOTAGE")
    notes = read_memory(mem)
    words = [w.lower() for w in args.words]
    hits = [n for n in notes if all(w in n["note"].lower() for w in words)]
    if args.json:
        print(json.dumps([dict(n, time=n["time"].isoformat(sep=" ")) for n in hits], indent=2))
        return 0
    drives = len({n["drive"] for n in notes})
    if not notes:
        info(f"Road memory at {mem} has no notes yet: look at the sheets and write what you see into notes.md.")
        return 1
    what = f'match "{" ".join(args.words)}"' if words else "in all"
    info(f"{len(hits)} note(s) {what} ({len(notes)} notes from {drives} drive(s) in {mem})\n")
    for n in hits:
        speed = f"{n['speed_kmh']:.0f} km/h" if n["speed_kmh"] is not None else "no GPS"
        info(f"{fmt_time(n['time'])}  {speed:>9}  {n['note']}")
        extra = ([maps_link(n["lat"], n["lon"])] if n["lat"] is not None else []) + \
                ([f"sheet: {n['sheet']}"] if n["sheet"] else [])
        if extra:
            info("    " + "   ".join(extra))
    if hits:
        info(f'\nTo cut one out (if the footage is still on the card or in your library): '
             f'dashcam.py moment FOOTAGE --at "{fmt_time(hits[0]["time"])}"')
    return 0 if hits else 1


# --------------------------------------------------------------------------- CLI

def above_zero(text: str) -> float:
    """argparse type for seconds and lengths: 0 or less would loop forever or divide by zero."""
    try:
        v = float(text)
    except ValueError:
        v = 0.0
    if not 0 < v < math.inf:
        raise argparse.ArgumentTypeError(f"needs a number above 0, not {text}")
    return v


def count_above_zero(text: str) -> int:
    """argparse type for counts and sizes in pixels."""
    if not text.isdigit() or int(text) == 0:
        raise argparse.ArgumentTypeError(f"needs a whole number above 0, not {text}")
    return int(text)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dashcam.py", description="Toolkit for dashcam footage (dashcam-toolkit).")
    p.add_argument("--version", action="version", version=f"dashcam-toolkit {__version__}")
    sub = p.add_subparsers(dest="command", metavar="command")

    def paths_arg(sp):
        sp.add_argument("paths", nargs="+", help="folders or files with dashcam footage (searched recursively)")

    sp = sub.add_parser("doctor", help="check that ffmpeg is installed")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("scan", help="summarise the footage in a folder or SD card")
    paths_arg(sp)
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--clips", action="store_true", help="also list every clip")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("import", help="copy footage (e.g. an SD card) into a library, verifying every file")
    sp.add_argument("source", help="SD card or folder to copy from")
    sp.add_argument("dest", help="library folder; files go into one folder per day")
    sp.add_argument("--move", action="store_true", help="delete each file from the source after it's verified")
    sp.add_argument("--dry-run", action="store_true", help="show what would happen, copy nothing")
    sp.add_argument("--card-size", type=above_zero, metavar="GB",
                    help="original card capacity for the next backup estimate (auto-detected at the card root)")
    sp.set_defaults(func=cmd_import)

    sp = sub.add_parser("trips", help="join clips into one video per drive (lossless)")
    paths_arg(sp)
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--mute", action="store_true", help="leave out the audio")
    sp.add_argument("--list", action="store_true", help="only list the drives, don't join anything")
    sp.add_argument("--all-kinds", action="store_true", help="include emergency and parking clips")
    sp.add_argument("--no-gpx", action="store_true", help="don't save the route as a .gpx file")
    sp.add_argument("--no-telemetry", action="store_true", help="don't add speed and position as a subtitle track")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/trips next to the footage)")
    sp.set_defaults(func=cmd_trips)

    sp = sub.add_parser("moment", help="cut the footage around a moment (lossless)")
    paths_arg(sp)
    sp.add_argument("--at", required=True, help='the moment, e.g. "2026-11-19 16:56:11" (dashcam clock)')
    sp.add_argument("--before", type=float, default=30, help="seconds before (default 30)")
    sp.add_argument("--after", type=float, default=30, help="seconds after (default 30)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--mute", action="store_true", help="leave out the audio")
    sp.add_argument("--no-snapshot", action="store_true", help="don't save a still image of the moment")
    sp.add_argument("--no-telemetry", action="store_true", help="don't add speed and position as a subtitle track")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/moments next to the footage)")
    sp.set_defaults(func=cmd_moment)

    sp = sub.add_parser("events", help="list emergency clips (and optionally collect them)")
    paths_arg(sp)
    sp.add_argument("--collect", action="store_true", help="copy them into one folder per event, verified")
    sp.add_argument("--out", help=f"output folder for --collect (default: {OUTPUT_DIR_NAME}/events)")
    sp.set_defaults(func=cmd_events)

    sp = sub.add_parser("pack", help="evidence pack for an incident: clips, originals, report, checksums")
    paths_arg(sp)
    sp.add_argument("--at", required=True, help='the moment of the incident, e.g. "2026-11-10 10:13:49"')
    sp.add_argument("--before", type=float, default=60, help="seconds before (default 60)")
    sp.add_argument("--after", type=float, default=60, help="seconds after (default 60)")
    sp.add_argument("--note", help="a short description to put at the top of the report")
    sp.add_argument("--zip", action="store_true", help="also make a .zip of the pack")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/incidents)")
    sp.set_defaults(func=cmd_pack)

    sp = sub.add_parser("privacy", help="remove audio, GPS and location data; optionally blur the stamp")
    paths_arg(sp)
    sp.add_argument("--keep-audio", action="store_true", help="keep the audio")
    sp.add_argument("--blur-stamp", action="store_true",
                    help="blur the speed/location stamp at the bottom of the picture (re-encodes the video)")
    sp.add_argument("--stamp-height", type=float, default=0.10,
                    help="height of the stamp strip as a fraction of the picture (default 0.10)")
    sp.add_argument("--replace", action="store_true", help="overwrite the originals (each file is checked first)")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/private)")
    sp.set_defaults(func=cmd_privacy)

    sp = sub.add_parser("log", help="drive log: times, distance and speed per drive (CSV)")
    paths_arg(sp)
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--csv", help=f"where to save the CSV (default: {OUTPUT_DIR_NAME}/logs/drive-log.csv)")
    sp.add_argument("--json", action="store_true", help="print JSON instead of a table (no CSV written)")
    sp.set_defaults(func=cmd_log)

    sp = sub.add_parser("nearmiss", help="find hard braking, sharp acceleration, sharp turns and swerves (from GPS)")
    paths_arg(sp)
    sp.add_argument("--brake-g", type=float, default=0.3, help="braking at least this hard, in g (default 0.3)")
    sp.add_argument("--accel-g", type=float, default=0.3, help="acceleration at least this hard, in g (default 0.3)")
    sp.add_argument("--turn-g", type=float, default=0.4, help="turns or swerves at least this sharp, in g (default 0.4)")
    sp.add_argument("--clips", action="store_true", help="cut each moment out (lossless, all cameras)")
    sp.add_argument("--reel", action="store_true", help="cut each moment out and join them into one video per camera")
    sp.add_argument("--before", type=float, default=10, help="seconds before each moment (default 10)")
    sp.add_argument("--after", type=float, default=10, help="seconds after each moment (default 10)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--mute", action="store_true", help="leave out the audio")
    sp.add_argument("--json", action="store_true", help="print the moments as JSON")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/near-misses)")
    sp.set_defaults(func=cmd_nearmiss)

    sp = sub.add_parser("sheet", help="contact sheets: a grid of frames labelled with time and speed")
    paths_arg(sp)
    sp.add_argument("--from", dest="start", help='start time, e.g. "2026-11-19 16:58" (default: start of the footage)')
    sp.add_argument("--to", dest="end", help="end time (default: end of the footage)")
    sp.add_argument("--every", type=above_zero, help="seconds between frames (default: chosen so each drive fits on a few sheets)")
    sp.add_argument("--camera", default="auto", choices=["auto", "front", "rear", "interior", "unknown"],
                    help="which camera (default: front, or the only one)")
    sp.add_argument("--cols", type=count_above_zero, default=4, help="frames across (default 4)")
    sp.add_argument("--rows", type=count_above_zero, default=4, help="frames down (default 4)")
    sp.add_argument("--tile-width", type=count_above_zero, default=384, help="width of each frame in pixels (default 384)")
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--json", action="store_true", help="print the sheets and their frame times as JSON")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/sheets)")
    sp.set_defaults(func=cmd_sheet)

    sp = sub.add_parser("replay", help="a page per drive: the video, a moving map and a speed chart, in sync")
    paths_arg(sp)
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--from", dest="start", help='only from this time, e.g. "2026-11-19 16:58" (and only the drives then)')
    sp.add_argument("--to", dest="end", help="only up to this time")
    sp.add_argument("--title", help='a title for the page, e.g. "Coastal road at night" (default: "Drive" and the '
                                     'date and time, which are shown under any title)')
    sp.add_argument("--hide-ends", type=float, metavar="MIN",
                    help="leave out the first and last MIN minutes of each drive, so the page doesn't show where it "
                         "starts and ends (your home, for example)")
    sp.add_argument("--share", action="store_true",
                    help="make videos any browser can play (H.264, at most 720p) with no audio, GPS track or metadata, "
                         "for putting the page online")
    sp.add_argument("--no-map", action="store_true",
                    help="don't load online map tiles (works offline; the route is drawn on its own)")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/trips, next to the joined videos)")
    sp.set_defaults(func=cmd_replay)

    sp = sub.add_parser("film", help="a short film of a drive or road trip: timelapse, real-time moments, the route")
    paths_arg(sp)
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list)")
    sp.add_argument("--from", dest="start", help='start time, e.g. "2026-11-19 16:58" (default: start of the footage)')
    sp.add_argument("--to", dest="end", help="end time (default: end of the footage)")
    sp.add_argument("--length", type=above_zero, default=120, help="length of the film in seconds (default 120)")
    sp.add_argument("--keep", action="append", metavar="TIME[+SECONDS]",
                    help='play this moment in real time, e.g. "16:59:10+20" (20 s; default 15). Repeat for more')
    sp.add_argument("--title", help='title card text (default "Road trip" or "Drive")')
    sp.add_argument("--music", help="an audio file to play under the film (looped and faded out)")
    sp.add_argument("--camera", default="auto", choices=["auto", "front", "rear", "interior", "unknown"],
                    help="which camera (default: front, or the only one)")
    sp.add_argument("--frame", default="16:9", choices=["16:9", "full"],
                    help="16:9 leaves out the camera's stamp (time, speed, position); full keeps the whole picture")
    sp.add_argument("--keep-stops", action="store_true", help="don't leave out stops of a minute or more")
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/films)")
    sp.set_defaults(func=cmd_film)

    sp = sub.add_parser("social", help="a vertical video for Reels, Shorts or TikTok: the drive with a speedometer, "
                                       "G-force meter, speed chart and a map that follows the car")
    paths_arg(sp)
    sp.add_argument("--drive", type=int, nargs="+", help="the drive (number from: trips --list)")
    sp.add_argument("--from", dest="start", help='start time, e.g. "2026-11-19 16:58" (default: start of the drive)')
    sp.add_argument("--to", dest="end", help="end time (default: end of the drive)")
    sp.add_argument("--hide-ends", type=float, metavar="MIN",
                    help="leave out the first and last MIN minutes of the drive (where you live, for example)")
    sp.add_argument("--length", type=above_zero, default=45, help="length of the video in seconds (default 45)")
    sp.add_argument("--keep", action="append", metavar="TIME[+SECONDS]",
                    help='play this moment in real time, e.g. "16:59:10+10" (default 15 s). Repeat for more')
    sp.add_argument("--title", help='title at the top (default "Drive")')
    sp.add_argument("--music", help="an audio file to play under the video (looped and faded out)")
    sp.add_argument("--camera", default="auto", choices=["auto", "front", "rear", "interior", "unknown"],
                    help="the main camera (default: front, or the only one)")
    sp.add_argument("--no-pip", action="store_true", help="don't show the other camera in the corner")
    sp.add_argument("--keep-stops", action="store_true", help="don't leave out stops of a minute or more")
    sp.add_argument("--no-map", action="store_true", help="don't download map tiles; draw the route on its own")
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/social)")
    sp.set_defaults(func=cmd_social)

    sp = sub.add_parser("trails", help="light trails: night traffic as a long-exposure photo, and a video of the "
                                       "trails building up (vertical and horizontal)")
    paths_arg(sp)
    sp.add_argument("--at", action="append", metavar="TIME",
                    help='make them at this moment, e.g. "2026-11-23 01:01:30" (default: try every stop and a moment '
                         'each minute of driving, and keep the best). Repeat for more')
    sp.add_argument("--count", type=count_above_zero, default=3, help="how many to make when picking them (default 3)")
    sp.add_argument("--seconds", type=above_zero,
                    help="how long the trails build up (default 8 s standing still, 5 s moving)")
    sp.add_argument("--title", help='a title on the finished picture, e.g. "Sea Link" (the date and time are always '
                                     'shown)')
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list)")
    sp.add_argument("--from", dest="start", help='only from this time, e.g. "2026-11-19 16:58"')
    sp.add_argument("--to", dest="end", help="only up to this time")
    sp.add_argument("--hide-ends", type=float, default=3, metavar="MIN",
                    help="when picking, leave out the first and last MIN minutes of each drive, where you live or "
                         "park (default 3)")
    sp.add_argument("--camera", default="auto", choices=["auto", "front", "rear", "interior", "unknown"],
                    help="which camera (default: front, or the only one)")
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/light-trails)")
    sp.set_defaults(func=cmd_trails)

    sp = sub.add_parser("remember", help="road memory: save each drive's contact sheets and GPS track, for notes on "
                                         "what was seen (to search later with recall)")
    paths_arg(sp)
    sp.add_argument("--memory", default=str(MEMORY_DIR), help=f"where road memory lives (default {MEMORY_DIR})")
    sp.add_argument("--every", type=above_zero, default=10, help="seconds between frames (default 10)")
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list --all-kinds)")
    sp.add_argument("--camera", default="auto", choices=["auto", "front", "rear", "interior", "unknown"],
                    help="which camera (default: front, or the only one)")
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.set_defaults(func=cmd_remember)

    sp = sub.add_parser("recall", help="search road memory: the notes on what was seen on every drive")
    sp.add_argument("words", nargs="*", help='words that must all be in a note, e.g. yellow truck (none: every note)')
    sp.add_argument("--memory", default=str(MEMORY_DIR), help=f"where road memory lives (default {MEMORY_DIR})")
    sp.add_argument("--json", action="store_true", help="print the notes as JSON")
    sp.set_defaults(func=cmd_recall)

    sp = sub.add_parser("health", help="check a card: recording gaps, damaged clips, the clock, how long it lasts")
    paths_arg(sp)
    sp.add_argument("--deep", action="store_true", help="also decode every keyframe of every clip (slower)")
    sp.add_argument("--card-size", type=float, metavar="GB",
                    help="the card's size in GB, when checking a copy rather than the card itself")
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp.set_defaults(func=cmd_health)
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return args.func(args) or 0
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # Output was piped into something that stopped reading (e.g. `| head`); exit quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    def terminate(signum, frame):
        # A normal kill should unwind the copy and export cleanup blocks, just like Ctrl-C.
        raise SystemExit(128 + signum)

    signal.signal(signal.SIGTERM, terminate)
    sys.exit(main())
