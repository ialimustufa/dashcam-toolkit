"""Card capacity, camera status and recording health analysis."""

from __future__ import annotations

import datetime as dt
import os
import platform
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .cameras import CAMERA_ORDER, Clip
from .common import fmt_time, human_dur, human_size, info
from .editing import coverage
from .evidence import group_events
from .ffmpeg import hwaccel_args
from .gps import read_gps
from .trips import group_trips


@dataclass
class Finding:
    status: str  # "ok", "check" or "problem"
    title: str
    details: List[str]

    def to_dict(self) -> dict:
        return {"status": self.status, "title": self.title, "details": self.details}


def card_volume(path: Path) -> Optional[Path]:
    """The mount point of a removable card or drive holding `path`, or None if it's on the computer's own disk."""
    p = path.resolve()
    if platform.system() == "Windows":
        drive = Path(p.anchor)
        return (
            drive
            if p.anchor and not p.anchor.upper().startswith(os.environ.get("SystemDrive", "C:").upper())
            else None
        )
    for parent in [p, *p.parents]:
        if os.path.ismount(parent):
            parts = parent.parts
            if (
                len(parts) >= 3
                and parts[1] in ("Volumes", "media", "mnt")
                or parts[1:3] == ("run", "media")
            ):
                return parent
            return None
    return None


def card_space(
    path: Path, size_gb: Optional[float], *, root_only: bool = False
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
    return {
        cam: round(sizes[cam] * 3600 / seconds[cam])
        for cam in sorted(seconds, key=lambda k: CAMERA_ORDER.get(k, 9))
        if seconds[cam] > 0
    }


def recording_hours(total: Optional[float], per_hour: int) -> Optional[float]:
    return total * 0.97 / per_hour if total and per_hour else None


def deep_check(clip: Clip) -> str:
    """Decode every keyframe; returns ffmpeg's first error, or "" if the clip decodes cleanly."""
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error"]
        + hwaccel_args()
        + [
            "-discard:v",
            "nokey",
            "-skip_frame",
            "nokey",
            "-i",
            str(clip.path),
            "-map",
            "0:v:0",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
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


def health_report(
    clips: Sequence[Clip], broken: Sequence[Clip], gap_min: float, deep: bool, now: dt.datetime
) -> Tuple[List[Finding], dict]:
    findings: List[Finding] = []
    normal = [c for c in clips if c.kind == "normal"]
    drives = group_trips(clips, gap_min)  # with the emergency clips that fill their gaps

    # 1. Files that can't be read.
    if broken:
        typical = {}
        for cam in {c.camera for c in normal}:
            durs = sorted(c.duration for c in normal if c.camera == cam)
            typical[cam] = durs[len(durs) // 2]
        last_of_drive, mid = [], []
        for b in broken:
            t, limit = b.name_time, typical.get(b.camera, 180) + 15
            nxt = (
                b.kind == "normal"
                and t is not None
                and any(c.camera == b.camera and 0 < (c.start - t).total_seconds() <= limit for c in normal)
            )
            (mid if nxt else last_of_drive).append(b)
        details = [f"{b.path.name}: recorded in the middle of a drive" for b in mid] + [
            f"{b.path.name}: "
            + ("the last clip before the camera stopped" if b.kind == "normal" else f"{b.kind} clip")
            for b in last_of_drive
        ]
        if mid:
            findings.append(
                Finding(
                    "problem",
                    f"{len(broken)} clip(s) can't be read, {len(mid)} of them in the middle of a drive",
                    details,
                )
            )
        else:
            findings.append(
                Finding(
                    "check",
                    f"{len(broken)} clip(s) can't be read; each was the last one before the "
                    "camera stopped, which usually means the power was cut while saving",
                    details,
                )
            )
    else:
        findings.append(Finding("ok", f"All {len(clips)} clips can be read", []))
    if deep:
        info(f"Decoding every keyframe of {len(clips)} clip(s) ...")
        with ThreadPoolExecutor(max_workers=3) as pool:
            errors = list(pool.map(deep_check, clips))
        bad = [(c, e) for c, e in zip(clips, errors) if e]
        if bad:
            findings.append(
                Finding(
                    "problem",
                    f"{len(bad)} clip(s) have damaged video",
                    [f"{c.path.name}: {e}" for c, e in bad[:20]],
                )
            )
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
                unreadable = any(
                    x.camera == cam
                    and x.name_time
                    and (a_end - x.name_time).total_seconds() <= 5
                    and x.name_time < b_start
                    for x in broken
                )
                if gap > 2.0 and not unreadable:  # an unreadable clip is reported above
                    speeds = [
                        v
                        for v in (speed_near(t.clips, a_end), speed_near(t.clips, b_start))
                        if v is not None
                    ]
                    gaps.append(
                        {
                            "time": a_end,
                            "cams": [cam],
                            "secs": gap,
                            "a": a,
                            "b": b,
                            "speed": max(speeds) if speeds else None,
                        }
                    )
                elif (
                    gap <= 2.0
                    and a.kind == "normal"
                    and b.kind == "normal"
                    and typical.get(cam)
                    and a.duration < 0.9 * typical[cam] - 1
                    and a1 >= a.duration - 0.5
                ):
                    # a new clip began straight away, with no emergency clip in between: the camera restarted
                    short.append(
                        f"{a.path.name}: {human_dur(a.duration)}, usually {human_dur(typical[cam])}"
                    )
            mine = [c for c in t.camera_clips(cam) if c.kind == "normal"]
            for a, b in zip(mine, mine[1:]):
                if (b.start - a.end).total_seconds() < -5:
                    overlaps.append(
                        f"{a.path.name} and {b.path.name} overlap by {human_dur((a.end - b.start).total_seconds())}"
                    )
    # The same pause on every camera is one event: the camera stopped recording.
    merged: List[dict] = []
    for g in sorted(gaps, key=lambda g: g["time"]):
        m = next(
            (
                x
                for x in merged
                if abs((x["time"] - g["time"]).total_seconds()) <= 3
                and abs(x["secs"] - g["secs"]) <= 3
                and g["cams"][0] not in x["cams"]
            ),
            None,
        )
        if m:
            m["cams"] += g["cams"]
            if g["speed"] is not None:
                m["speed"] = max(m["speed"] or 0, g["speed"])
        else:
            merged.append(dict(g))

    def gap_line(g: dict) -> str:
        cams = " and ".join(sorted(g["cams"], key=lambda k: CAMERA_ORDER.get(k, 9)))
        at = f", at {g['speed']:.0f} km/h" if g["speed"] is not None else ""
        return (
            f"{fmt_time(g['time'])}: {cams} camera{'s' if len(g['cams']) > 1 else ''}, "
            f"{human_dur(g['secs'])} missing{at} (between {g['a'].path.name} and {g['b'].path.name})"
        )

    moving = [g for g in merged if g["speed"] is None or g["speed"] >= 5]
    stopped = [g for g in merged if g["speed"] is not None and g["speed"] < 5]
    if moving:
        findings.append(
            Finding(
                "problem" if len(moving) >= 3 else "check",
                f"{len(moving)} gap(s) in the recording while driving",
                [gap_line(g) for g in moving[:20]],
            )
        )
    else:
        findings.append(Finding("ok", "No gaps in the recording while driving", []))
    if stopped:
        findings.append(
            Finding(
                "ok",
                f"{len(stopped)} pause(s) while the car was stopped (usually the engine was switched off)",
                [gap_line(g) for g in stopped[:20]],
            )
        )
    uneven = []
    for t in drives:
        cover = {cam: sum(c.duration for c in t.camera_clips(cam)) for cam in t.cameras}
        if len(cover) > 1:
            most = max(cover.values())
            for cam, secs in cover.items():
                if secs < 0.9 * most - 5:
                    uneven.append(
                        f"drive {t.index} ({t.label()}): {cam} camera recorded {human_dur(secs)} "
                        f"of {human_dur(most)}"
                    )
    if uneven:
        findings.append(Finding("check", "A camera recorded less than the others", uneven))

    # 3. Clips cut short: the camera started a new clip early with nothing in between.
    if short:
        findings.append(
            Finding(
                "problem" if len(short) >= 3 else "check",
                f"{len(short)} clip(s) cut short, with a new clip started straight away",
                short[:20],
            )
        )

    # 4. The camera's clock.
    clock = []
    odd = [
        c
        for c in clips
        if c.name_time and (c.name_time.year < 2016 or c.name_time > now + dt.timedelta(days=1))
    ]
    if odd:
        first = sorted(odd, key=lambda c: c.name_time)
        clock.append(
            f"{len(odd)} clip(s) dated {first[0].name_time:%Y-%m-%d}"
            + (
                f" to {first[-1].name_time:%Y-%m-%d}"
                if first[-1].name_time.date() != first[0].name_time.date()
                else ""
            )
            + f", e.g. {first[0].path.name}: the clock was reset or never set"
        )
    for cam, kind in {(c.camera, c.kind) for c in clips}:  # 70mai counts emergency clips separately
        seq = sorted(
            (
                c
                for c in clips
                if (c.camera, c.kind) == (cam, kind) and c.seq is not None and c.name_time and c not in odd
            ),
            key=lambda c: c.seq,
        )
        if len({c.seq for c in seq}) < len(seq):
            continue  # numbers repeat: the counter started over (a formatted card, or one that counts per day)
        for a, b in zip(seq, seq[1:]):
            back = (a.name_time - b.name_time).total_seconds()
            if 0 < b.seq - a.seq <= 5 and back > 600:
                clock.append(
                    f"the clock went back {human_dur(back)} between {a.path.name} and {b.path.name}"
                )
    clock += overlaps
    by_source = {}
    for c in clips:
        by_source[c.time_source] = by_source.get(c.time_source, 0) + 1
    if by_source.get("file modified time", 0) > len(clips) / 2:
        clock.append(
            "most times come from the files' modified dates, which change if files are copied carelessly"
        )
    if clock:
        findings.append(
            Finding(
                "problem" if odd or any("went back" in x for x in clock) else "check",
                "The camera's clock may be wrong",
                clock[:20],
            )
        )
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
            detail.append(
                f"This camera pauses normal recording while it saves an emergency clip ({filled} clip(s) "
                "in these drives). That's normal; trips, replay and film fill those gaps with them."
            )
        if per_hour > 6:
            findings.append(
                Finding(
                    "check",
                    f"Many emergency clips: {per_hour:.0f} per hour of driving",
                    detail
                    + [
                        "The G-sensor may be set too sensitive; emergency clips aren't "
                        "overwritten, so they slowly fill the card."
                    ],
                )
            )
        else:
            findings.append(Finding("ok", f"{len(groups)} emergency clip(s)", detail))

    # Space: how fast footage is written and how long the card lasts.
    rates = recording_rates((c, c.size) for c in normal)
    dated = [c for c in clips if c not in odd]
    stats = {
        "clips": len(clips),
        "unreadable": len(broken),
        "size_bytes": sum(c.size for c in clips),
        "oldest": min((c.start for c in dated), default=None),
        "newest": max((c.end for c in dated), default=None),
        "oldest_normal": min((c.start for c in normal if c not in odd), default=None),
        "wrong_dates": len(odd),
        "bytes_per_hour": rates,
        "normal_hours": round(
            max([sum(c.duration for c in normal if c.camera == cam) for cam in rates] or [0]) / 3600, 2
        ),
    }
    return findings, stats
