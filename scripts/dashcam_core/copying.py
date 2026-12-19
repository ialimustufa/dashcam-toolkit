"""Verified copies, safe publication and checksums."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import List, Sequence, Tuple

from .cameras import Clip
from .common import info, warn

CHUNK = 4 * 1024 * 1024


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def publish_new(tmp: Path, dst: Path) -> None:
    """Claim a new name even on drives without hard links. Never replace an existing file."""
    dst.touch(exist_ok=False)
    try:
        os.replace(tmp, dst)
    except OSError:
        dst.unlink(missing_ok=True)
        raise


def lock_copy(f) -> bool:
    """Hold a copy until publication. Windows already prevents deleting an open file."""
    if os.name == "nt":
        return True
    import fcntl

    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def cleanup_copies(folder: Path) -> None:
    """Remove copies and privacy exports an interrupted run left behind, unless a running one holds them."""
    for path in folder.glob(".dashcam-copy-*.partial"):
        if not re.fullmatch(r"\.dashcam-copy-[a-z0-9_]{8}\.partial", path.name):
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            if os.name == "nt":
                path.unlink()  # fails while another process is copying
            else:
                with path.open("rb") as f:
                    if not lock_copy(f):
                        continue
                    path.unlink()
            info(f"  removed interrupted copy  {path}")
        except OSError:
            continue
    for path in folder.glob(".privacy-*"):
        if not re.fullmatch(r"\.privacy-[a-z0-9_]{8}", path.name) or path.is_symlink() or not path.is_dir():
            continue
        lock = path / ".lock"
        try:
            if os.name == "nt":
                lock.unlink()  # fails while the export that made it is running
            else:
                with lock.open("rb") as f:
                    if not lock_copy(f):
                        continue
            shutil.rmtree(path)
            info(f"  removed interrupted export  {path}")
        except OSError:
            continue


def verified_copy(src: Path, dst: Path, *, exclusive: bool = False) -> Tuple[bool, str]:
    """Copy src to dst through a temp file, then re-read the copy and compare SHA-256.
    Returns (ok, sha256-of-source)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    h = hashlib.sha256()
    try:
        with open(src, "rb") as fin, tempfile.NamedTemporaryFile(
            dir=dst.parent, prefix=".dashcam-copy-", suffix=".partial", delete=False
        ) as fout:
            tmp = Path(fout.name)
            lock_copy(fout)  # on filesystems without locks cleanup also leaves the file alone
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
                return False, src_hash
            if os.name == "nt":
                fout.close()  # Windows requires a closed handle for rename
            shutil.copystat(src, tmp)
            if exclusive:
                publish_new(tmp, dst)
            else:
                os.replace(tmp, dst)
            return True, src_hash
    except OSError as e:
        warn(f"copy failed for {src.name}: {e}")
        return False, ""
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def copy_name(c: Clip, group: Sequence[Clip]) -> str:
    """The clip's file name, made unique among the clips copied together: some cameras name front and rear
    files alike and tell them apart only by folder. The camera goes in front, then a number if that's not enough
    (two folders the tool can't tell apart are both the "unknown" camera)."""
    same = [o for o in group if o.path.name == c.path.name]
    if len(same) == 1:
        return c.path.name
    n = [o for o in same if o.camera == c.camera].index(c) + 1
    return f"{c.camera}_{c.path.stem}{f'-{n}' if n > 1 else ''}{c.path.suffix}"


def append_checksums(sums_file: Path, entries: List[Tuple[str, str]]) -> None:
    """Append 'hash  relative/path' lines (shasum -a 256 -c compatible), skipping duplicates."""
    existing = set()
    if sums_file.exists():
        existing = {
            line.strip() for line in sums_file.read_text(encoding="utf-8").splitlines() if line.strip()
        }
    with open(sums_file, "a", encoding="utf-8") as f:
        for digest, rel in entries:
            line = f"{digest}  {rel}"
            if line not in existing:
                f.write(line + "\n")
                existing.add(line)
