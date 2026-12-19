"""Self-contained HTML. Nothing is fetched, including fonts and map tiles."""

import base64
import json
import shlex
import sys
from pathlib import Path

from .archive import preview


def record(f, share=False):
    if share:
        return {
            "camera": f["camera"],
            "palette": f["palette"],
            "tags": f["phases"],
            "availability": "photo",
        }
    return {k: v for k, v in f.items() if k not in ("visual", "clip")}


def page(db, path, title, kind, frames, share=False, stats=None, files=None):
    cards = []
    if not share:
        memory = Path(db.execute("PRAGMA database_list").fetchone()[2]).parent
        script = Path(__file__).resolve().parents[1] / "dashcam.py"
    for i, f in enumerate(frames):
        row = record(f, share)
        img = files[i].read_bytes() if files else preview(db, f)
        if img:
            row["image"] = "data:image/jpeg;base64," + base64.b64encode(img).decode("ascii")
        if not share and f.get("path"):
            row["video"] = Path(f["path"]).as_uri() + "#t={:.3f}".format(f["offset"])
            if db.execute("SELECT 1 FROM frames WHERE id=?", (f["id"],)).fetchone():
                row["command"] = shlex.join(
                    [sys.executable, str(script), "ask", "--memory", str(memory), "--id", f["id"], "--clip"]
                )
        cards.append(row)
    payload = json.dumps(
        {"title": title, "kind": kind, "share": share, "frames": cards, "stats": stats},
        default=str,
        ensure_ascii=True,
        allow_nan=False,
    ).replace("<", "\\u003c")
    template = Path(__file__).with_name("gallery.html").read_text(encoding="utf-8")
    path.write_text(template.replace("__ARCHIVE_PAYLOAD__", payload), encoding="utf-8")
