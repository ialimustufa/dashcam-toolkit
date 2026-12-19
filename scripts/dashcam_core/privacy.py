"""Remove identifying tracks and blur camera stamps."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import List, Optional

from .cameras import Clip, parse_clip, scan
from .common import default_out, die, ensure_output_dir, info, warn
from .copying import cleanup_copies, lock_copy, publish_new, sha256_file
from .ffmpeg import has_encoder, require_ffmpeg, run_ffmpeg
from .telemetry import hevc_tag


def private_args(
    c: Clip, out: Path, keep_audio: bool, blur: Optional[float], hardware: bool = True
) -> List[str]:
    args = ["-i", str(c.path)]
    if blur:
        v = c.video or {}
        w, h = int(v.get("width", 0)), int(v.get("height", 0))
        sh = max(8, int(h * blur) // 2 * 2)
        y = h - sh
        # boxblur's radius can't exceed half the strip (a quarter for the half-size colour planes).
        lr, cr = max(1, min(24, sh // 2 - 1)), max(1, min(12, sh // 4 - 1))
        args += [
            "-filter_complex",
            f"[0:v:0]split=2[base][s];[s]crop={w}:{sh}:0:{y},"
            f"boxblur=luma_radius={lr}:luma_power=3:chroma_radius={cr}:chroma_power=3[b];[base][b]overlay=0:{y}[v]",
            "-map",
            "[v]",
        ]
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
        return (
            result.ok
            and abs(result.duration - c.duration) <= 1.0
            and (result.audio is not None) == (keep_audio and c.audio is not None)
        )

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
            if (
                not isinstance(previous, dict)
                or out.is_symlink()
                or not out.is_file()
                or out.samefile(c.path)
                or previous.get("source") != source_hash
                or previous.get("output") != sha256_file(out)
            ):
                raise ValueError(f"can't verify the existing copy at {out}. Use a different --out folder")
            existing = out.stat()
            if previous.get("settings") == settings and valid(out):
                return "skip"
        receipt.parent.mkdir(parents=True, exist_ok=True)

    # Keep the old file intact until ffmpeg and the checks have both succeeded.
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".privacy-") as td, open(
        Path(td) / ".lock", "wb"
    ) as held:
        lock_copy(held)  # a later run removes this folder only if we were killed
        tmp = Path(td) / out.name
        if blur:
            info(f"  blurring {out.relative_to(root) if root is not None else out} ...")
        ok, err = run_ffmpeg(
            private_args(c, tmp, keep_audio, blur) + [str(tmp)], progress_duration=c.duration if blur else 0
        )
        if not ok and blur and "videotoolbox" in " ".join(encoder_args(c)):
            info("    the hardware encoder failed; trying the software encoder (slower) ...")
            ok, err = run_ffmpeg(
                private_args(c, tmp, keep_audio, blur, hardware=False) + [str(tmp)],
                progress_duration=c.duration,
            )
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
    what = (
        (["audio removed"] if not args.keep_audio else [])
        + ["GPS track and location data removed"]
        + (["stamp blurred (re-encoded)"] if blur else ["picture untouched"])
    )
    info(f"{len(clips)} clip(s): " + ", ".join(what))
    done = skipped = failed = 0
    made, cleaned = set(), set()
    for index, c in enumerate(clips, 1):
        root = next((p for p in paths if p.is_dir() and p in c.path.parents), c.path.parent)
        rel = c.path.relative_to(root)
        out = c.path
        if out_root is not None:
            out, n = out_root / rel, 1
            while out in made:  # the same path in two of the folders given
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
