"""Shared output policy and bounded parallel rendering for foreground and queued exports."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import common, jobs


def output_folder(args, paths, category):
    target = Path(args.out).expanduser() if args.out else common.default_out(paths, category)
    return common.ensure_output_dir(jobs.destination(target))


def pieces(items, render, *, until):
    """Render in parallel, retaining successful pieces and their source fingerprints on resume."""

    def execute(item):
        key, sources = item.checkpoint()
        with jobs.stage(key, item.out, *sources) as needed:
            if not needed:
                return True
            ok = render(item)
            if not ok and jobs.is_active():
                raise ValueError(f"Failed to render {item.out.name}. Reconnect footage and resume.")
            return ok

    results = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for index, ok in enumerate(pool.map(execute, items), 1):
            results.append(ok)
            jobs.progress(10 + (until - 10) * index / len(items), f"Rendered piece {index}/{len(items)}")
    return results
