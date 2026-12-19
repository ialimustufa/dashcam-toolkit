"""Plan and execute verified library imports and estimate backup dates."""

from __future__ import annotations

import datetime as dt
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .cameras import VIDEO_EXTS, Clip, scan
from .common import die, human_dur, human_size, info, warn
from .copying import append_checksums, cleanup_copies, sha256_file, verified_copy
from .ffmpeg import require_ffmpeg
from .health import card_space, recording_hours, recording_rates
from .trips import group_trips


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
            return (
                not dst.is_symlink()
                and import_signature(dst.stat()) == import_signature(self.target)
                and import_signature(src.stat()) == import_signature(self.source)
            )
        except OSError:
            return False


def backup_summary(clips: Sequence[Clip], total: Optional[float], per_hour: int, today: dt.date) -> str:
    """Estimate the next backup from this import, including clips already in the library."""
    if not per_hour:
        return "Next backup: need readable normal recordings to estimate an interval."
    hours = recording_hours(total, per_hour)
    if not hours:
        return (
            "Next backup: card capacity unknown. Use --card-size GB with the original card's "
            "capacity (e.g. --card-size 256) for an estimate."
        )

    target = hours / 2
    lines = [
        f"Card capacity: {total / 1e9:.0f} GB at {per_hour / 1e9:.1f} GB/h",
        f"Estimated recording capacity: {hours:.1f} hours (less if space is reserved for events or parking)",
    ]
    # Group cameras once and include emergency footage that fills gaps in normal recording.
    drives = group_trips([c for c in clips if c.kind in ("normal", "event")], 5)
    first, last = drives[0].start.date(), drives[-1].end.date()
    limit = human_dur(target * 3600) if target * 3600 >= 1 else "less than a second"
    if first.year < 2016 or last > today + dt.timedelta(days=1):
        lines.append(f"Next backup: after {limit} of driving. Check the camera clock before using a date.")
        return "\n".join(lines)

    span = (last - first).days + 1
    daily = sum(t.duration for t in drives) / span
    lines.append(
        f"Average daily driving: {human_dur(daily)} over {span} calendar day{'s' if span != 1 else ''}"
    )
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
    info(
        f"Importing {len(plan)} files from {src} to {dest} ({human_size(need)} to copy, {human_size(free)} free)"
    )
    if need > free:
        die("not enough free space at the destination")
    if args.dry_run:
        for c, t, matched in plan:
            state = "already there" if matched else "copy"
            info(
                f"  {state:<13} {c.path.relative_to(src) if src.is_dir() else c.path.name} -> {t.relative_to(dest)}"
            )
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
            before = c.path.stat()
            ok, digest = verified_copy(c.path, t, exclusive=True)
            if not ok:
                failed += 1
                info(f"  FAILED  {rel}  (original left on the card)")
                continue
            try:
                matched = ImportMatch(before, t.stat(), digest)
                changed = import_signature(c.path.stat()) != import_signature(before)
            except OSError:
                failed += 1
                warn(f"{rel} could not be rechecked after copying. Leaving both paths alone.")
                continue
            if changed:
                # Still being written: the copy may hold only part of it.
                t.unlink(missing_ok=True)
                failed += 1
                warn(
                    f"{rel} changed while it was being copied, so it wasn't saved. Import it again once it's complete"
                )
                continue
            copied += 1
            info(f"  copied  {rel}  ({human_size(c.size)}, verified)")
        append_checksums(
            sums_file, [(digest, in_day)]
        )  # before deleting, even if an earlier run stopped here
        if args.move:
            # Check again after checksum I/O, including for a previously verified library copy.
            if not matched.unchanged(c.path, t):
                failed += 1
                warn(f"{rel} changed before removal. Leaving the source in place.")
                continue
            try:
                c.path.unlink()
            except OSError as exc:
                failed += 1
                warn(f"Could not remove {c.path.name} after verifying the copy. {exc}")
                continue
            moved += 1
    info(
        f"\nDone: {copied} copied, {skipped} already there, {failed} failed."
        + (f" {moved} removed from the source after verifying." if args.move else "")
    )
    if broken:
        info(f"Note: {len(broken)} unreadable file(s) were copied as-is; they may be damaged.")
    info(
        "Each day's folder has a SHA256SUMS file. Check it any time with:  cd <day folder> && shasum -a 256 -c SHA256SUMS"
    )
    if failed:
        return 1
    _, total, _ = card_space(src, args.card_size, root_only=True)
    per_hour = sum(recording_rates(normal_files).values())
    info("\n" + backup_summary(clips, total, per_hour, dt.date.today()))

    if args.remember:
        from contextlib import closing

        from . import archive, card_logs

        root = (args.memory or Path.home() / "dashcam-memory").expanduser()
        with closing(archive.open_db(root)) as db:
            _, report = archive.update(db, [dest])
            card_logs.remember(db, card_logs.discover([src, dest], VIDEO_EXTS))
            info(f"Indexed {report['processed']} new clips in {root}")
            return int(bool(report["failed"]))
    return 0
