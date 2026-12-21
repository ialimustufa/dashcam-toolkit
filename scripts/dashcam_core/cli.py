"""Command-line interface for the local archive and creative exports."""

import argparse
import math
from pathlib import Path

from . import studio
from .library import run

DEFAULT = Path.home() / "dashcam-memory"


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


def location(text):
    try:
        lat, lon = map(float, text.split(","))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected LAT,LON")


def zone(text):
    coords, _, radius = text.rpartition(",")
    try:
        if 0 < float(radius) <= 20000:
            return (*location(coords), float(radius))
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected LAT,LON,RADIUS_KM")


def register(sub):
    def command(name, help_text):
        p = sub.add_parser(name, help=help_text)
        p.set_defaults(func=lambda args: run(name, args))
        p.add_argument(
            "--memory",
            type=Path,
            default=DEFAULT,
            help="local archive directory (default ~/dashcam-memory)",
        )
        p.add_argument("--json", action="store_true", help="return machine-readable results on stdout")
        p.add_argument(
            "--tz",
            default="local",
            help="camera time zone, e.g. Asia/Kolkata or +05:30 (default system local)",
        )
        p.add_argument(
            "--location", type=location, help="fallback LAT,LON for solar calculations without GPS"
        )
        p.add_argument("--gap", type=above_zero, default=5, help="gap between drives, in minutes")
        if name in ("trip-memory", "index", "ask"):
            ai = p.add_mutually_exclusive_group()
            ai.add_argument("--ai", action="store_true", default=None, help="use the installed CLIP add-on")
            ai.add_argument(
                "--model", help="custom local CLIP safetensors directory in this Python environment"
            )
            if name == "trip-memory":
                ai.add_argument(
                    "--no-ai", action="store_false", dest="ai", default=None, help="use standard selection"
                )
            p.add_argument(
                "--device",
                choices=("auto", "mps", "cpu"),
                default="auto",
                help="AI processor (auto prefers Apple GPU)",
            )
            p.add_argument(
                "--batch-size",
                type=count_above_zero,
                default=16,
                help="images per AI batch (1–64, default 16)",
            )
        if name in ("index", "wrapped"):
            p.add_argument(
                "--gps-log",
                type=Path,
                action="append",
                default=[],
                help="additional 70mai GPSData file (repeatable, card logs found automatically)",
            )
        if name != "ask":
            p.add_argument("paths", nargs="*", help="files or folders (omit to use the archive)")
            p.add_argument("--every", type=above_zero, help="sample interval in seconds, minimum 1")
        if name != "index":
            p.add_argument("--out", type=Path, help="export directory")
            p.add_argument("--title")
            if name == "trip-memory":
                p.set_defaults(
                    share=False,
                    hide_zone=[],
                    hide_ends=0,
                    camera=None,
                    firsts=False,
                    on_this_day=False,
                    frame_id=None,
                    near=None,
                    month=None,
                    year=None,
                )
                p.add_argument("--from", dest="start", help="inclusive camera date or timestamp")
                p.add_argument("--to", dest="end", help="inclusive date or exclusive timestamp")
                p.add_argument("--drive", nargs="+", type=count_above_zero)
                p.add_argument("--collection", help="restrict scenic choices to a saved collection")
                p.add_argument("--gps-log", type=Path, help="70mai GPSData log for an explicit time range")
                p.add_argument("--picks", type=Path, help="reviewed scenic frame IDs and captions in JSON")
                p.add_argument("--best", type=count_above_zero, default=72, help="photo limit (default 72)")
                p.add_argument("--album-only", action="store_true", help="skip both films")
                return p
            p.add_argument(
                "--share",
                action="store_true",
                help="omit GPS routes, exact coordinates, notes and source links",
            )
            p.add_argument(
                "--hide-zone",
                type=zone,
                action="append",
                default=[],
                help="exclude photos near LAT,LON,RADIUS_KM",
            )
            p.add_argument(
                "--hide-ends",
                type=above_zero,
                default=0,
                metavar="MIN",
                help="omit photos near either end of each drive",
            )
            p.add_argument("--year", type=int)
            p.add_argument("--month", help="YYYY-MM")
            p.add_argument("--from", dest="start", help="inclusive camera date or timestamp")
            p.add_argument("--to", dest="end", help="inclusive date or exclusive timestamp")
            p.add_argument("--drive", nargs="+", type=count_above_zero)
            p.add_argument(
                "--camera",
                choices=("front", "rear", "unknown", "interior"),
                help="restrict photos and highlights to one camera",
            )
            if name != "wrapped":
                p.add_argument("--near", type=location, help="centre LAT,LON")
                p.add_argument("--radius", type=above_zero, default=1, help="radius in kilometres")
                p.add_argument("--id", dest="frame_id", help="frame ID printed by ask")
                p.add_argument("--collection")
                p.add_argument("--on-this-day", action="store_true")
                p.add_argument("--firsts", action="store_true")
            else:
                p.set_defaults(near=None, collection=None, frame_id=None, on_this_day=False, firsts=False)
        return p

    command("trip-memory", "private scenic album, widescreen film and vertical dashboard highlights")
    p = command("index", "build or inspect the local drive archive")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--lite", action="store_true", help="metadata and GPS only")
    mode.add_argument("--deep", action="store_true", help="denser sampling with larger previews")
    p.add_argument("--ocr", action="store_true", help="index visible text with local Tesseract")
    p.add_argument("--status", "--stats", action="store_true")
    p.add_argument("--resume", action="store_true", help="rescan registered roots, reusing completed work")
    p.add_argument("--rebuild", action="store_true", help="refresh derived data without dropping annotations")
    p.add_argument("--verify", action="store_true", help="check SQLite integrity and source availability")
    p.add_argument("--cache-mb", type=int, help="trim uncollected online previews to this size")
    p = command("ask", "search and curate the memories you indexed")
    p.add_argument("words", nargs="*")
    p.add_argument("--like", type=Path, help="reference photo")
    p.add_argument("--limit", type=count_above_zero, default=100)
    p.add_argument("--gallery", action="store_true", help="build an offline gallery")
    p.add_argument("--save", help="name a standing text search")
    p.add_argument("--saved", help="run a saved text search")
    p.add_argument("--capsule", action="store_true", help="retain a full-size cropped still for this --id")
    p.add_argument("--note", help="set or replace a frame annotation (requires --id)")
    p.add_argument("--add-to", help="add a frame to an album (requires --id)")
    p.add_argument("--favorite", "--favourite", action="store_const", const="Favourites", dest="add_to")
    p.add_argument("--remove-from")
    p.add_argument("--clip", action="store_true", help="extract a muted 12-second excerpt around one match")
    p = command("postcard", "print or animate your best photographs")
    p.add_argument("--style", choices=studio.STYLES, default="classic")
    p.add_argument("--format", choices=studio.SIZES, default="print")
    p.add_argument("--caption")
    p.add_argument("--at", help="camera timestamp for an exact still")
    grouping = p.add_mutually_exclusive_group()
    grouping.add_argument("--one-per-drive", action="store_true")
    grouping.add_argument("--daily", action="store_true")
    grouping.add_argument("--monthly", action="store_true")
    grouping.add_argument("--best", type=count_above_zero, default=1)
    p.add_argument("--living", action="store_true")
    p.add_argument(
        "--original", action="store_true", help="also export the ungraded original-resolution still"
    )
    p.add_argument("--preview", action="store_true", help="show the selection as an HTML contact sheet only")
    p = command("sunset", "rank sunlight and twilight scenes and create an offline atlas")
    phases = p.add_mutually_exclusive_group()
    for name in ("sunrise", "sunset", "golden-hour", "blue-hour", "twilight"):
        phases.add_argument("--" + name, dest="phase", action="store_const", const=name)
    p.set_defaults(phase="sunset")
    p.add_argument("--best", type=count_above_zero, default=5)
    p.add_argument(
        "--look", choices=["silhouette", "dramatic", "reflection"], help="filter the visual estimates"
    )
    p.add_argument(
        "--calendar", action="store_true", help="include a daily gallery and export of solar candidates"
    )
    p.add_argument("--atlas", action="store_true", help="include all candidates in the gallery")
    p.add_argument("--film", action="store_true")
    p.add_argument("--timelapse", action="store_true")
    p.add_argument("--vertical", action="store_true")
    p = command("wrapped", "make an offline recap, poster and driving statistics")
    p.add_argument("--film", action="store_true", help="render a landscape highlight film")
    p.add_argument("--reel", action="store_true", help="render a vertical highlight film")
    p.add_argument("--stories", action="store_true", help="save individual story cards")
    p.add_argument("--photos", action="store_true", help="save the selected photographs")
    p.add_argument("--best", type=count_above_zero, default=12)
