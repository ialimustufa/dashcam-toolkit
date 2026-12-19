"""Camera discovery, filename adapters and lazy recording metadata."""

from .adapters import CameraAdapter, CameraRegistry
from .discovery import iter_videos, scan
from .model import CAMERA_ORDER, VIDEO_EXTS, Clip, GpsDecoder
from .profiles import (
    BLACKVUE,
    EVENT_PREROLL_70MAI,
    MAI70,
    NEXTBASE,
    VIOFO,
    parse_clip,
    registry,
)

__all__ = [
    "BLACKVUE",
    "CAMERA_ORDER",
    "EVENT_PREROLL_70MAI",
    "MAI70",
    "NEXTBASE",
    "VIDEO_EXTS",
    "VIOFO",
    "CameraAdapter",
    "CameraRegistry",
    "Clip",
    "GpsDecoder",
    "iter_videos",
    "parse_clip",
    "registry",
    "scan",
]
