"""Filename recognition and the shared fallback for unrecognised cameras."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Pattern

from .model import Clip, GpsDecoder

CAMERA_LETTERS = {"F": "front", "B": "rear", "R": "rear", "I": "interior"}
GENERIC_TIME = re.compile(r"(20\d{2})[-_]?(\d{2})[-_]?(\d{2})[-_ T]?(\d{2})[-_:.]?(\d{2})[-_:.]?(\d{2})")
FOLDER_KIND = {
    **dict.fromkeys(
        ["event", "events", "emr", "emergency", "lock", "locked", "ro", "protected", "manual", "sos"],
        "event",
    ),
    **dict.fromkeys(("parking", "park"), "parking"),
    **dict.fromkeys(("normal", "loop", "no", "video", "movie"), "normal"),
}
FOLDER_CAMERA = {
    **dict.fromkeys(("front", "f"), "front"),
    **dict.fromkeys(("back", "rear", "b", "r"), "rear"),
    **dict.fromkeys(("inside", "interior", "cabin", "inner"), "interior"),
}


@dataclass(frozen=True)
class CameraAdapter:
    """Match one filename convention. Override match() for nonstandard naming."""

    name: str
    pattern: Pattern[str]
    time_format: str
    kinds: Mapping[str, str] = field(default_factory=dict)
    cameras: Mapping[str, str] = field(default_factory=lambda: CAMERA_LETTERS.copy())
    event_preroll: float = 0.0
    date_prefix: str = ""
    gps_decoder: GpsDecoder | None = None

    def match(self, path: Path) -> Clip | None:
        match = self.pattern.fullmatch(path.stem)
        if not match:
            return None
        fields = match.groupdict()
        try:
            timestamp = dt.datetime.strptime(self.date_prefix + fields["stamp"], self.time_format)
        except ValueError:
            return None
        code = (fields.get("kind") or "").upper()
        # An unfamiliar event code must never silently enter the normal recording set.
        kind = self.kinds.get(code, "other" if code else "")
        camera = self.cameras.get((fields.get("cam") or "").upper(), "unknown")
        seq = int(fields["seq"]) if fields.get("seq") else None
        return Clip(
            path,
            timestamp,
            camera,
            kind,
            self.name,
            seq,
            event_preroll=self.event_preroll,
            gps_decoder=self.gps_decoder,
        )


def generic(path: Path) -> Clip:
    timestamp = None
    match = GENERIC_TIME.search(path.stem)
    if match:
        try:
            timestamp = dt.datetime(*map(int, match.groups()))
        except ValueError:
            pass  # Clip.start will try metadata, then the file's modified time.
    return Clip(path, timestamp, "unknown", "", "generic")


class CameraRegistry:
    """Try adapters in registration order before consulting generic timestamps and folders."""

    def __init__(self, adapters: Iterable[CameraAdapter] = ()):
        self.adapters: dict[str, CameraAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: CameraAdapter) -> None:
        if adapter.name == "generic" or adapter.name in self.adapters:
            raise ValueError(f"camera adapter already registered: {adapter.name}")
        self.adapters[adapter.name] = adapter

    def parse(self, path: Path) -> Clip:
        for adapter in self.adapters.values():
            clip = adapter.match(path)
            if clip is not None:
                break
        else:
            clip = generic(path)
        # The nearest containing folder wins, unless the adapter gave an explicit value.
        for folder in reversed(path.parent.parts[-3:]):
            if not clip.kind:
                clip.kind = FOLDER_KIND.get(folder.lower(), "")
            if clip.camera == "unknown":
                clip.camera = FOLDER_CAMERA.get(folder.lower(), "unknown")
        clip.kind = clip.kind or "normal"
        return clip
