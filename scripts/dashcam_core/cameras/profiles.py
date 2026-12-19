"""Built-in adapters. Register new filename conventions here."""

import re
from pathlib import Path

from .adapters import CameraAdapter, CameraRegistry
from .model import Clip

# Measured against the burned-in time on 70mai footage. The trigger occurs 5–6 s into the clip.
EVENT_PREROLL_70MAI = 5.5

MAI70 = CameraAdapter(
    name="70mai",
    pattern=re.compile(
        r"(?P<kind>[A-Z]{2})(?P<stamp>\d{8}-\d{6})-(?P<seq>\d+)(?P<cam>[FBRI])?", re.IGNORECASE
    ),
    time_format="%Y%m%d-%H%M%S",
    kinds={"NO": "normal", "EV": "event", "PA": "parking"},
    event_preroll=EVENT_PREROLL_70MAI,
)

BLACKVUE = CameraAdapter(
    name="blackvue",
    pattern=re.compile(r"(?P<stamp>\d{8}_\d{6})_(?P<kind>[A-Z])(?P<cam>[FRI])[LS]?", re.IGNORECASE),
    time_format="%Y%m%d_%H%M%S",
    kinds={"N": "normal", "E": "event", "M": "event", "P": "parking"},
)

VIOFO = CameraAdapter(
    name="viofo",
    pattern=re.compile(r"(?P<stamp>\d{4}_\d{4}_\d{6})_(?P<seq>\d+)[A-Z]?(?P<cam>[FRI])", re.IGNORECASE),
    time_format="%Y_%m%d_%H%M%S",
)

NEXTBASE = CameraAdapter(
    name="nextbase",
    pattern=re.compile(r"(?P<stamp>\d{6}_\d{6})_(?P<seq>\d+)_(?P<cam>[FR])[HL]?", re.IGNORECASE),
    date_prefix="20",
    time_format="%Y%m%d_%H%M%S",
)

registry = CameraRegistry([MAI70, BLACKVUE, VIOFO, NEXTBASE])


def parse_clip(path: Path) -> Clip:
    return registry.parse(path)
