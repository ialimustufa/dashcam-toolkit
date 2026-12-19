"""A single camera recording, with media metadata resolved on demand."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, List, Optional

from .. import ffmpeg

if TYPE_CHECKING:
    from ..gps import GpsPoint

GpsDecoder = Callable[["Clip"], Optional[List["GpsPoint"]]]

CAMERA_ORDER = {"front": 0, "rear": 1, "interior": 2, "unknown": 3}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".ts", ".mts", ".m2ts", ".avi"}


@dataclass
class Clip:
    path: Path
    name_time: dt.datetime | None
    camera: str
    kind: str
    profile: str
    seq: int | None = None
    _probe: dict | None = None
    _start: dt.datetime | None = None
    time_source: str = ""
    event_preroll: float = 0.0
    gps_decoder: GpsDecoder | None = None

    # -- media info (lazy, via ffprobe) --
    @property
    def meta(self) -> dict:
        if self._probe is None:
            self._probe = ffmpeg.probe(self.path)
        return self._probe

    @property
    def ok(self) -> bool:
        return bool(self.meta) and self.duration > 0 and self.video is not None

    @property
    def video(self) -> dict | None:
        return next(
            (
                s
                for s in self.meta.get("streams", [])
                if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
            ),
            None,
        )

    @property
    def audio(self) -> dict | None:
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

    def _resolve_start(self) -> tuple[dt.datetime, str]:
        if self.name_time:
            if self.event_preroll and self.kind == "event":
                return self.name_time - dt.timedelta(
                    seconds=self.event_preroll
                ), "file name (emergency clip pre-roll)"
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
        mtime = dt.datetime.fromtimestamp(self.path.stat().st_mtime)
        return (mtime - dt.timedelta(seconds=self.duration)).replace(microsecond=0), "file modified time"
