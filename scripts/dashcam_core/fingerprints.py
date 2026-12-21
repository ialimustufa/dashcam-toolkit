"""Bounded media fingerprints for catalogue and join reuse, separate from verified copies."""

import hashlib
from functools import lru_cache
from pathlib import Path


def samples(path, size):
    """Preserve the original catalogue sample positions and order, including on short clips."""
    with path.open("rb") as f:
        for pos in sorted({0, max(0, size // 2 - 32768), max(0, size - 65536)}):
            f.seek(pos)
            block = f.read(65536)
            if len(block) != min(size - pos, 65536):
                raise OSError(f"File changed while sampling {path.name}")
            yield block


def snapshot(path):
    """Volatile stat fields are useful within a run, never as persistent media identity."""
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


@lru_cache(maxsize=4096)
def _signature(path, before):
    # Cache repeated checks (e.g. several frames from a clip) only while its stat is unchanged.
    size, modified = before[2:4]
    digest = hashlib.sha256()
    for block in samples(path, size):
        digest.update(block)
    if snapshot(path) != before:
        raise OSError(f"File changed while sampling {path.name}")
    return f"v2:{size}:{modified}:{digest.hexdigest()}"


def signature(path):
    path = Path(path)
    return _signature(path, snapshot(path))
