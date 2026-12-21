"""Command registration and process-level error handling."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional, Sequence

from . import __version__, addon, cli, jobs
from .cli import above_zero, count_above_zero
from .common import OUTPUT_DIR_NAME, DashcamError
from .diagnostics import cmd_doctor, cmd_scan
from .drive_commands import (
    cmd_health,
    cmd_log,
    cmd_moment,
    cmd_nearmiss,
    cmd_replay,
    cmd_sheet,
    cmd_trips,
)
from .evidence import cmd_events, cmd_pack
from .film_command import cmd_film
from .importer import cmd_import
from .privacy import cmd_privacy
from .social import cmd_social
from .trails import cmd_trails


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dashcam.py", description="Toolkit for dashcam footage (dashcam-toolkit)."
    )
    p.add_argument("--version", action="version", version=f"dashcam-toolkit {__version__}")
    sub = p.add_subparsers(dest="command", metavar="command")

    def paths_arg(sp):
        sp.add_argument(
            "paths", nargs="+", help="folders or files with dashcam footage (searched recursively)"
        )

    sp = sub.add_parser("doctor", help="check that ffmpeg is installed")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("scan", help="summarise the footage in a folder or SD card")
    paths_arg(sp)
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--clips", action="store_true", help="also list every clip")
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser(
        "import", help="copy footage (e.g. an SD card) into a library, verifying every file"
    )
    sp.add_argument("source", help="SD card or folder to copy from")
    sp.add_argument("dest", help="library folder; files go into one folder per day")
    sp.add_argument(
        "--move", action="store_true", help="delete each file from the source after it's verified"
    )
    sp.add_argument("--dry-run", action="store_true", help="show what would happen, copy nothing")
    sp.add_argument(
        "--card-size",
        type=above_zero,
        metavar="GB",
        help="original card capacity for the next backup estimate (auto-detected at the card root)",
    )
    sp.add_argument(
        "--remember", action="store_true", help="update Road Memory from the verified library after import"
    )
    sp.add_argument("--memory", type=Path, help="archive directory for --remember")
    sp.set_defaults(func=cmd_import)

    sp = sub.add_parser("trips", help="join clips into one video per drive (lossless)")
    paths_arg(sp)
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--mute", action="store_true", help="leave out the audio")
    sp.add_argument("--list", action="store_true", help="only list the drives, don't join anything")
    sp.add_argument("--all-kinds", action="store_true", help="include emergency and parking clips")
    sp.add_argument("--no-gpx", action="store_true", help="don't save the route as a .gpx file")
    sp.add_argument(
        "--no-telemetry", action="store_true", help="don't add speed and position as a subtitle track"
    )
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
    sp.add_argument(
        "--no-telemetry", action="store_true", help="don't add speed and position as a subtitle track"
    )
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
    sp.add_argument(
        "--blur-stamp",
        action="store_true",
        help="blur the speed/location stamp at the bottom of the picture (re-encodes the video)",
    )
    sp.add_argument(
        "--stamp-height",
        type=float,
        default=0.10,
        help="height of the stamp strip as a fraction of the picture (default 0.10)",
    )
    sp.add_argument(
        "--replace", action="store_true", help="overwrite the originals (each file is checked first)"
    )
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/private)")
    sp.set_defaults(func=cmd_privacy)

    sp = sub.add_parser("log", help="drive log: times, distance and speed per drive (CSV)")
    paths_arg(sp)
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--csv", help=f"where to save the CSV (default: {OUTPUT_DIR_NAME}/logs/drive-log.csv)")
    sp.add_argument("--json", action="store_true", help="print JSON instead of a table (no CSV written)")
    sp.set_defaults(func=cmd_log)

    sp = sub.add_parser(
        "nearmiss", help="find hard braking, sharp acceleration, sharp turns and swerves (from GPS)"
    )
    paths_arg(sp)
    sp.add_argument(
        "--brake-g", type=float, default=0.3, help="braking at least this hard, in g (default 0.3)"
    )
    sp.add_argument(
        "--accel-g", type=float, default=0.3, help="acceleration at least this hard, in g (default 0.3)"
    )
    sp.add_argument(
        "--turn-g", type=float, default=0.4, help="turns or swerves at least this sharp, in g (default 0.4)"
    )
    sp.add_argument("--clips", action="store_true", help="cut each moment out (lossless, all cameras)")
    sp.add_argument(
        "--reel", action="store_true", help="cut each moment out and join them into one video per camera"
    )
    sp.add_argument("--before", type=float, default=10, help="seconds before each moment (default 10)")
    sp.add_argument("--after", type=float, default=10, help="seconds after each moment (default 10)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument("--mute", action="store_true", help="leave out the audio")
    sp.add_argument("--json", action="store_true", help="print the moments as JSON")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/near-misses)")
    sp.set_defaults(func=cmd_nearmiss)

    sp = sub.add_parser("sheet", help="contact sheets: a grid of frames labelled with time and speed")
    paths_arg(sp)
    sp.add_argument(
        "--from", dest="start", help='start time, e.g. "2026-11-19 16:58" (default: start of the footage)'
    )
    sp.add_argument("--to", dest="end", help="end time (default: end of the footage)")
    sp.add_argument(
        "--every",
        type=above_zero,
        help="seconds between frames (default: chosen so each drive fits on a few sheets)",
    )
    sp.add_argument(
        "--camera",
        default="auto",
        choices=["auto", "front", "rear", "interior", "unknown"],
        help="which camera (default: front, or the only one)",
    )
    sp.add_argument("--cols", type=count_above_zero, default=4, help="frames across (default 4)")
    sp.add_argument("--rows", type=count_above_zero, default=4, help="frames down (default 4)")
    sp.add_argument(
        "--tile-width",
        type=count_above_zero,
        default=384,
        help="width of each frame in pixels (default 384)",
    )
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--json", action="store_true", help="print the sheets and their frame times as JSON")
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/sheets)")
    sp.set_defaults(func=cmd_sheet)

    sp = sub.add_parser(
        "replay", help="a page per drive: the video, a moving map and a speed chart, in sync"
    )
    paths_arg(sp)
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list)")
    sp.add_argument("--camera", default="all", choices=["all", "front", "rear", "interior", "unknown"])
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument(
        "--from",
        dest="start",
        help='only from this time, e.g. "2026-11-19 16:58" (and only the drives then)',
    )
    sp.add_argument("--to", dest="end", help="only up to this time")
    sp.add_argument(
        "--title",
        help='a title for the page, e.g. "Coastal road at night" (default: "Drive" and the '
        "date and time, which are shown under any title)",
    )
    sp.add_argument(
        "--hide-ends",
        type=float,
        metavar="MIN",
        help="leave out the first and last MIN minutes of each drive, so the page doesn't show where it "
        "starts and ends (your home, for example)",
    )
    sp.add_argument(
        "--share",
        action="store_true",
        help="make videos any browser can play (H.264, at most 720p) with no audio, GPS track or metadata, "
        "for putting the page online",
    )
    sp.add_argument(
        "--no-map",
        action="store_true",
        help="don't load online map tiles (works offline; the route is drawn on its own)",
    )
    sp.add_argument(
        "--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/trips, next to the joined videos)"
    )
    sp.set_defaults(func=cmd_replay)

    sp = sub.add_parser(
        "film", help="a short film of a drive or road trip: timelapse, real-time moments, the route"
    )
    paths_arg(sp)
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list)")
    sp.add_argument(
        "--from", dest="start", help='start time, e.g. "2026-11-19 16:58" (default: start of the footage)'
    )
    sp.add_argument("--to", dest="end", help="end time (default: end of the footage)")
    sp.add_argument(
        "--length", type=above_zero, default=120, help="length of the film in seconds (default 120)"
    )
    sp.add_argument(
        "--keep",
        action="append",
        metavar="TIME[+SECONDS]",
        help='play this moment in real time, e.g. "16:59:10+20" (20 s; default 15). Repeat for more',
    )
    sp.add_argument("--title", help='title card text (default "Road trip" or "Drive")')
    sp.add_argument("--music", help="an audio file to play under the film (looped and faded out)")
    sp.add_argument(
        "--camera",
        default="auto",
        choices=["auto", "front", "rear", "interior", "unknown"],
        help="which camera (default: front, or the only one)",
    )
    sp.add_argument(
        "--frame",
        default="16:9",
        choices=["16:9", "full"],
        help="16:9 leaves out the camera's stamp (time, speed, position); full keeps the whole picture",
    )
    sp.add_argument("--keep-stops", action="store_true", help="don't leave out stops of a minute or more")
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/films)")
    sp.set_defaults(func=cmd_film)

    sp = sub.add_parser(
        "social",
        help="a vertical video for Reels, Shorts or TikTok: the drive with a speedometer, "
        "G-force meter, speed chart and a map that follows the car",
    )
    paths_arg(sp)
    sp.add_argument("--drive", type=int, nargs="+", help="the drive (number from: trips --list)")
    sp.add_argument(
        "--from", dest="start", help='start time, e.g. "2026-11-19 16:58" (default: start of the drive)'
    )
    sp.add_argument("--to", dest="end", help="end time (default: end of the drive)")
    sp.add_argument(
        "--hide-ends",
        type=float,
        metavar="MIN",
        help="leave out the first and last MIN minutes of the drive (where you live, for example)",
    )
    sp.add_argument(
        "--length", type=above_zero, default=45, help="length of the video in seconds (default 45)"
    )
    sp.add_argument(
        "--keep",
        action="append",
        metavar="TIME[+SECONDS]",
        help='play this moment in real time, e.g. "16:59:10+10" (default 15 s). Repeat for more',
    )
    sp.add_argument("--title", help='title at the top (default "Drive")')
    sp.add_argument("--music", help="an audio file to play under the video (looped and faded out)")
    sp.add_argument(
        "--camera",
        default="auto",
        choices=["auto", "front", "rear", "interior", "unknown"],
        help="the main camera (default: front, or the only one)",
    )
    sp.add_argument("--no-pip", action="store_true", help="don't show the other camera in the corner")
    sp.add_argument("--keep-stops", action="store_true", help="don't leave out stops of a minute or more")
    sp.add_argument(
        "--no-map", action="store_true", help="don't download map tiles; draw the route on its own"
    )
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/social)")
    sp.set_defaults(func=cmd_social)

    sp = sub.add_parser(
        "trails",
        help="light trails: night traffic as a long-exposure photo, and a video of the "
        "trails building up (vertical and horizontal)",
    )
    paths_arg(sp)
    sp.add_argument(
        "--at",
        action="append",
        metavar="TIME",
        help='make them at this moment, e.g. "2026-11-23 01:01:30" (default: try every stop and a moment '
        "each minute of driving, and keep the best). Repeat for more",
    )
    sp.add_argument(
        "--count", type=count_above_zero, default=3, help="how many to make when picking them (default 3)"
    )
    sp.add_argument(
        "--seconds",
        type=above_zero,
        help="how long the trails build up (default 8 s standing still, 5 s moving)",
    )
    sp.add_argument(
        "--title",
        help='a title on the finished picture, e.g. "Sea Link" (the date and time are always shown)',
    )
    sp.add_argument("--drive", type=int, nargs="+", help="only these drives (numbers from: trips --list)")
    sp.add_argument("--from", dest="start", help='only from this time, e.g. "2026-11-19 16:58"')
    sp.add_argument("--to", dest="end", help="only up to this time")
    sp.add_argument(
        "--hide-ends",
        type=float,
        default=3,
        metavar="MIN",
        help="when picking, leave out the first and last MIN minutes of each drive, where you live or "
        "park (default 3)",
    )
    sp.add_argument(
        "--camera",
        default="auto",
        choices=["auto", "front", "rear", "interior", "unknown"],
        help="which camera (default: front, or the only one)",
    )
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--out", help=f"output folder (default: {OUTPUT_DIR_NAME}/light-trails)")
    sp.set_defaults(func=cmd_trails)

    addon.register(sub)
    cli.register(sub)
    jobs.register(sub)

    sp = sub.add_parser(
        "health", help="check a card: recording gaps, damaged clips, the clock, how long it lasts"
    )
    paths_arg(sp)
    sp.add_argument("--deep", action="store_true", help="also decode every keyframe of every clip (slower)")
    sp.add_argument(
        "--card-size",
        type=float,
        metavar="GB",
        help="the card's size in GB, when checking a copy rather than the card itself",
    )
    sp.add_argument(
        "--gap", type=float, default=5, help="minutes without recording that end a drive (default 5)"
    )
    sp.add_argument("--json", action="store_true", help="machine-readable output")
    sp.set_defaults(func=cmd_health)
    return p


def main(argv: Optional[Sequence[str]] = None, *, launcher=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        addon.configure(args, launcher)
        return args.func(args) or 0
    except (DashcamError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # Output was piped into something that stopped reading (e.g. `| head`); exit quietly.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
