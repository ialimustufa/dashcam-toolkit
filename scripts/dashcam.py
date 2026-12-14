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

Run `dashcam.py <command> --help` for the options of each command.
Needs Python 3.8+ and ffmpeg/ffprobe. No other dependencies.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

__version__ = "1.0.0"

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
    """Degrees and decimal minutes, like the dashcam's own stamp: 72°50.799'E."""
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


def run_ffmpeg(args: List[str]) -> Tuple[bool, str]:
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"] + args
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode == 0, r.stderr.strip()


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


def verified_copy(src: Path, dst: Path) -> Tuple[bool, str]:
    """Copy src to dst through a temp file, then re-read the copy and compare SHA-256.
    Returns (ok, sha256-of-source)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.copying")
    h = hashlib.sha256()
    try:
        with open(src, "rb") as fin, open(tmp, "wb") as fout:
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
            tmp.unlink()
            return False, src_hash
        shutil.copystat(src, tmp)
        os.replace(tmp, dst)
        return True, src_hash
    except OSError as e:
        warn(f"copy failed for {src.name}: {e}")
        if tmp.exists():
            tmp.unlink()
        return False, ""


def append_checksums(sums_file: Path, entries: List[Tuple[str, str]]) -> None:
    """Append 'hash  relative/path' lines (shasum -a 256 -c compatible), skipping duplicates."""
    existing = set()
    if sums_file.exists():
        existing = {line.strip() for line in sums_file.read_text().splitlines() if line.strip()}
    with open(sums_file, "a") as f:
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
# store them in 2-second steps.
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


def parse_clip(path: Path, root: Path) -> Clip:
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
        root = p if p.is_dir() else p.parent
        clips += [parse_clip(f, root) for f in iter_videos(p)]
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
    except OSError:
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
    path.write_text("\n".join(lines))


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
    pool = sorted((c for c in clips if c.kind in kinds), key=lambda c: c.start)
    trips: List[List[Clip]] = []
    current_end: Optional[dt.datetime] = None
    for c in pool:
        if current_end is None or (c.start - current_end).total_seconds() > gap_min * 60:
            trips.append([])
            current_end = c.end
        trips[-1].append(c)
        current_end = max(current_end, c.end)
    return [Trip(i + 1, t) for i, t in enumerate(trips)]


def trip_gps(trip: Trip) -> List[GpsPoint]:
    for cam in trip.cameras:
        pts = gps_for_window(trip.camera_clips(cam), trip.start, trip.end)
        if pts:
            return pts
    return []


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


def concat_files(parts: Sequence[Path], ref: Clip, out: Path, mute: bool, expected: float) -> bool:
    """Join files losslessly with ffmpeg's concat demuxer; checks the result's length."""
    tmp_out = out.with_name(f".{out.name}.partial{out.suffix}")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as lst:
        lst.write("ffconcat version 1.0\n")
        for p in parts:
            lst.write(f"file {concat_escape(p)}\n")
        list_path = lst.name
    try:
        maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0?"])
        # By default the concat demuxer rewrites H.264 to repeat its setup data in every keyframe.
        # When every clip has identical setup data that isn't needed, so packets stay bit-identical.
        same_setup = len({extradata_hash(p) for p in parts}) == 1
        demux = ["-f", "concat", "-safe", "0"] + (["-auto_convert", "0"] if same_setup else [])
        ok, err = run_ffmpeg(demux + ["-i", list_path] + maps +
                             ["-c", "copy"] + hevc_tag(ref, out) + [str(tmp_out)])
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
        if tmp_out.exists():
            tmp_out.unlink()


def cut_piece(clip: Clip, t0: float, t1: float, out: Path, mute: bool) -> bool:
    """Lossless cut. Starts at the keyframe at or before t0 (dashcams: every ~1 s)."""
    maps = ["-map", "0:v:0"] + ([] if mute else ["-map", "0:a:0?"])
    length = min(t1 - t0 + 1.0, clip.duration - t0)
    ok, err = run_ffmpeg(["-ss", f"{t0:.3f}", "-i", str(clip.path), "-t", f"{length:.3f}"] + maps +
                         ["-c", "copy", "-avoid_negative_ts", "make_zero"] + hevc_tag(clip, out) + [str(out)])
    if not ok:
        warn(err)
    return ok


def extract_window(clips: Sequence[Clip], ws: dt.datetime, we: dt.datetime, out: Path,
                   mute: bool) -> Tuple[bool, float, List[Clip]]:
    """Cut [ws, we] out of one camera's clips (joining across clip boundaries).
    Returns (ok, seconds covered, source clips used)."""
    pieces = []
    rank = {"normal": 0, "event": 1, "parking": 2}
    for c in clips:
        t0 = max(0.0, (ws - c.start).total_seconds())
        t1 = min(c.duration, (we - c.start).total_seconds())
        if t1 - t0 >= 0.5:
            pieces.append((c, t0, t1))
    # In time order; where normal and emergency footage start together, prefer normal recording.
    pieces.sort(key=lambda x: (x[0].start + dt.timedelta(seconds=x[1]), rank.get(x[0].kind, 3)))
    if not pieces:
        return False, 0.0, []
    # Drop pieces that overlap an earlier one (e.g. an emergency clip covering normal footage).
    chosen, covered_until = [], None
    for c, t0, t1 in pieces:
        abs0 = c.start + dt.timedelta(seconds=t0)
        abs1 = c.start + dt.timedelta(seconds=t1)
        if covered_until and abs1 <= covered_until:
            continue
        if covered_until and abs0 < covered_until:
            t0 += (covered_until - abs0).total_seconds()
        chosen.append((c, t0, t1))
        covered_until = c.start + dt.timedelta(seconds=t1)
    covered = sum(t1 - t0 for _, t0, t1 in chosen)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(f".{out.name}.partial{out.suffix}")
    if len(chosen) == 1:
        c, t0, t1 = chosen[0]
        ok = cut_piece(c, t0, t1, tmp_out, mute)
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
                ok = ok and cut_piece(c, t0, t1, part, mute)
                parts.append(part)
            if ok:
                expected = sum(media_duration(p) for p in parts)
                ok = concat_files(parts, chosen[0][0], tmp_out, mute, expected)
    if ok and tmp_out.exists():
        os.replace(tmp_out, out)
    elif tmp_out.exists():
        tmp_out.unlink()
    return ok, covered, [c for c, _, _ in chosen]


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
    info(f"Video:      " + ", ".join(sorted({f'{c.camera} {c.vcodec} {c.resolution} {c.fps:g} fps' for c in clips})))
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


def cmd_import(args) -> int:
    require_ffmpeg()
    src = Path(args.source).expanduser()
    dest = Path(args.dest).expanduser()
    if not src.exists():
        die(f"not found: {src}")
    if dest.resolve() == src.resolve() or src.resolve() in dest.resolve().parents:
        die("the destination can't be inside the source")
    clips, broken = scan([src])
    files = clips + broken
    if not files:
        info("No videos found to import.")
        return 1

    def target(c: Clip) -> Path:
        day = (c.start if c.ok else dt.datetime.fromtimestamp(c.path.stat().st_mtime)).strftime("%Y-%m-%d")
        sub = {"event": "events", "parking": "parking"}.get(c.kind, "")
        return dest / day / sub / c.path.name if sub else dest / day / c.path.name

    plan: List[Tuple[Clip, Path]] = []
    used: Dict[Path, Path] = {}
    for c in files:
        t = target(c)
        if t in used and used[t] != c.path:
            t = t.with_name(f"{c.camera}_{t.name}")
        used[t] = c.path
        plan.append((c, t))

    need = sum(c.size for c, t in plan if not (t.exists() and t.stat().st_size == c.size))
    dest.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(dest).free
    info(f"Importing {len(plan)} files from {src} to {dest} ({human_size(need)} to copy, {human_size(free)} free)")
    if need > free:
        die("not enough free space at the destination")
    if args.dry_run:
        for c, t in plan:
            state = "already there" if t.exists() and t.stat().st_size == c.size else "copy"
            info(f"  {state:<13} {c.path.relative_to(src) if src.is_dir() else c.path.name} -> {t.relative_to(dest)}")
        info("\nDry run: nothing was copied.")
        return 0

    copied = skipped = failed = moved = 0
    sums: Dict[Path, List[Tuple[str, str]]] = {}
    for c, t in plan:
        rel = t.relative_to(dest)
        day_dir = dest / rel.parts[0]
        if t.exists() and t.stat().st_size == c.size:
            skipped += 1
            info(f"  skip    {rel}  (already imported)")
            if args.move:
                if sha256_file(t) == sha256_file(c.path):
                    c.path.unlink()
                    moved += 1
                else:
                    warn(f"{rel} exists but differs from the card's copy; left both alone")
            continue
        ok, digest = verified_copy(c.path, t)
        if ok:
            copied += 1
            sums.setdefault(day_dir, []).append((digest, str(t.relative_to(day_dir))))
            info(f"  copied  {rel}  ({human_size(c.size)}, verified)")
            if args.move:
                c.path.unlink()
                moved += 1
        else:
            failed += 1
            info(f"  FAILED  {rel}  (copy didn't match the original; original left on the card)")
    for day_dir, entries in sums.items():
        append_checksums(day_dir / "SHA256SUMS", entries)
    info(f"\nDone: {copied} copied, {skipped} already there, {failed} failed."
         + (f" {moved} removed from the source after verifying." if args.move else ""))
    if broken:
        info(f"Note: {len(broken)} unreadable file(s) were copied as-is; they may be damaged.")
    info(f"Each day's folder has a SHA256SUMS file. Check it any time with:  cd <day folder> && shasum -a 256 -c SHA256SUMS")
    return 1 if failed else 0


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
        for cam in (cams or t.cameras):
            cclips = t.camera_clips(cam)
            if not cclips:
                continue
            runs = compatible_runs(cclips, with_audio=not args.mute)
            for k, run in enumerate(runs):
                rs, re_ = run[0].start, run[-1].end
                suffix = f"_part{k + 1}" if len(runs) > 1 else ""
                name = f"{rs:%Y-%m-%d_%H-%M}_to_{re_:%H-%M}_{cam}{suffix}{cclips[0].path.suffix.lower()}"
                out = out_dir / name
                if out.exists():
                    info(f"  skip  {name} (already exists)")
                    continue
                expected = sum(c.duration for c in run)
                info(f"  joining {len(run)} clip(s) -> {name} ...")
                if concat_files([c.path for c in run], run[0], out, args.mute, expected):
                    ts = run[-1].end.timestamp()
                    os.utime(out, (ts, ts))
                    info(f"  DONE  {name}  ({human_dur(expected)}, {human_size(out.stat().st_size)})")
                else:
                    failures += 1
                    info(f"  FAIL  {name}")
            if len(runs) > 1:
                info(f"  note: {cam} camera changed format during drive {t.index}, so it was saved in {len(runs)} parts")
        if not args.no_gpx:
            pts = trip_gps(t)
            if pts:
                gpx = out_dir / f"{t.start:%Y-%m-%d_%H-%M}_to_{t.end:%H-%M}.gpx"
                if not gpx.exists():
                    write_gpx(pts, gpx, f"Drive {t.label()}")
                    info(f"  GPS   {gpx.name}  ({track_distance_km(pts):.1f} km, {len(pts)} points)")
    if not args.no_gpx:
        info("\nJoined videos don't keep the camera's hidden GPS track, so each drive's route is saved as a .gpx file.")
    return 1 if failures else 0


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
        ok, covered, used = extract_window(cclips, ws, we, out, args.mute)
        if ok:
            made += 1
            info(f"  {cam}: {out.name}  ({human_dur(covered)} from {', '.join(c.path.name for c in used)})")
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
            entries = []
            for c in g:
                dst = folder / c.path.name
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
        ok, covered, used = extract_window(cclips, ws, we, out, mute=False)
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
    for c in originals:
        dst = folder / "originals" / c.path.name
        ok, _ = verified_copy(c.path, dst)
        info(f"  original  originals/{c.path.name}  ({'verified copy' if ok else 'COPY FAILED'})")
        if not ok:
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
        rel = f"originals/{c.path.name}"
        r.append(f"| {rel} | {c.camera} | {fmt_time(c.start)} to {c.end:%H:%M:%S} | `{hashes.get(rel, '')}` |")
    r += ["", "## How to check nothing was changed", "",
          "The `SHA256SUMS` file lists a fingerprint of every file in this pack. In a terminal, in this folder, run:",
          "", "```", "shasum -a 256 -c SHA256SUMS", "```", "",
          "Every line should end in `OK`. Any change to a file, however small, makes its line fail.", ""]
    if notes:
        r += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]
    r += [f"_Made with dashcam-toolkit {__version__} on {dt.datetime.now():%Y-%m-%d %H:%M}. "
          "Times come from the dashcam's clock, which may differ slightly from the real time._", ""]
    (folder / "report.md").write_text("\n".join(r))
    entries.append((sha256_file(folder / "report.md"), "report.md"))
    (folder / "SHA256SUMS").write_text("".join(f"{d}  {rel}\n" for d, rel in sorted(entries, key=lambda e: e[1])))
    info("  report    report.md")
    info("  checksums SHA256SUMS")
    if args.zip:
        archive = shutil.make_archive(str(folder), "zip", root_dir=folder.parent, base_dir=folder.name)
        info(f"  zip       {Path(archive).name}")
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


def cmd_privacy(args) -> int:
    require_ffmpeg()
    paths = [Path(p).expanduser() for p in args.paths]
    clips, _ = scan(paths)
    if not clips:
        die("no readable dashcam videos found")
    blur = args.stamp_height if args.blur_stamp else None
    if blur and not (0.02 <= blur <= 0.5):
        die("--stamp-height must be between 0.02 and 0.5 (a fraction of the picture's height)")
    out_root = None if args.replace else ensure_output_dir(
        Path(args.out).expanduser() if args.out else default_out(paths, "private"))
    what = (["audio removed"] if not args.keep_audio else []) + ["GPS track and location data removed"] + \
           (["stamp blurred (re-encoded)"] if blur else ["picture untouched"])
    info(f"{len(clips)} clip(s): " + ", ".join(what))
    done = skipped = failed = 0
    for c in clips:
        root = next((p for p in paths if p.is_dir() and p in c.path.parents), c.path.parent)
        rel = c.path.relative_to(root)
        if args.replace:
            out = c.path.with_name(f".{c.path.stem}.private{c.path.suffix}")
        else:
            out = out_root / rel
            if out.exists():
                skipped += 1
                info(f"  skip  {rel} (already done)")
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
        if blur:
            info(f"  blurring {rel} ...")
        ok, err = run_ffmpeg(private_args(c, out, args.keep_audio, blur) + [str(out)])
        if not ok and blur and "videotoolbox" in " ".join(encoder_args(c)):
            # The hardware encoder can be unavailable (e.g. in a virtual machine): use the software one.
            info("    the hardware encoder failed; trying the software encoder (slower) ...")
            if out.exists():
                out.unlink()
            ok, err = run_ffmpeg(private_args(c, out, args.keep_audio, blur, hardware=False) + [str(out)])
        if ok:
            got = media_duration(out)
            if abs(got - c.duration) > 1.0 or (not args.keep_audio and audio_count(out)):
                ok, err = False, "the new file didn't pass the check (length or audio)"
        if ok:
            st = c.path.stat()
            os.utime(out, (st.st_atime, st.st_mtime))
            if args.replace:
                os.replace(out, c.path)
            done += 1
            info(f"  DONE  {rel}")
        else:
            failed += 1
            info(f"  FAIL  {rel}: {err}" + ("  (original left unchanged)" if args.replace else ""))
            if out.exists():
                out.unlink()
    info(f"\nFinished: {done} done, {skipped} skipped, {failed} failed.")
    info("Originals were overwritten." if args.replace else f"Private copies are in {out_root}")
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
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    info(f"Saved: {out}")
    return 0


# --------------------------------------------------------------------------- CLI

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
    sp.set_defaults(func=cmd_import)

    sp = sub.add_parser("trips", help="join clips into one video per drive (lossless)")
    paths_arg(sp)
    sp.add_argument("--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--mute", action="store_true", help="leave out the audio")
    sp.add_argument("--list", action="store_true", help="only list the drives, don't join anything")
    sp.add_argument("--all-kinds", action="store_true", help="include emergency and parking clips")
    sp.add_argument("--no-gpx", action="store_true", help="don't save the route as a .gpx file")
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
    sys.exit(main())
