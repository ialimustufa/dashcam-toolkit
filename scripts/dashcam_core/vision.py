"""Small, deterministic frame descriptors. No model or network needed."""

import math
import statistics
import subprocess
import tempfile
from pathlib import Path


def describe(rgb, w=96, h=54):
    pixels = list(zip(rgb[::3], rgb[1::3], rgb[2::3]))
    light = [(r * 3 + g * 6 + b) / 10 for r, g, b in pixels]
    edges = sum(abs(a - b) for i, (a, b) in enumerate(zip(light, light[1:])) if (i + 1) % w) / len(light)
    contrast = statistics.pstdev(light)
    clipped = sum(v < 9 or v > 247 for v in light) / len(light)
    sat = sum(max(p) - min(p) for p in pixels) / len(pixels)
    sky = pixels[: len(pixels) // 2]
    warm = sum(r > 85 and r > b * 1.35 and r > g * 1.08 and g > b * 0.8 for r, g, b in sky) / len(sky)
    cool = sum(b > r * 1.3 and 40 < b < 210 for r, g, b in sky) / len(sky)
    signature = []
    for y in range(0, h, h // 3):
        for x in range(0, w, w // 4):
            box = [pixels[j * w + i] for j in range(y, y + h // 3, 2) for i in range(x, x + w // 4, 2)]
            signature.extend(round(sum(c) / len(c)) for c in zip(*box))
    symmetry = sum(
        abs(light[i * w + j] - light[i * w + w - 1 - j]) for i in range(h) for j in range(w // 2)
    )
    symmetry = max(0, 1 - symmetry / (len(light) * 40))
    score = (
        25 * min(edges / 12, 1)
        + 22 * min(contrast / 62, 1)
        + 15 * min(sat / 85, 1)
        + 25 * (1 - clipped)
        + 8 * symmetry
        + 5 * min(warm * 3, 1)
    )
    tags = []
    if warm > 0.12:
        tags.append("warm sky")
    if cool > 0.22:
        tags.append("blue sky")
    if sum(light) / len(light) < 55:
        tags.append("dark")
    if contrast > 65:
        tags.append("high contrast")
    if sat < 13:
        tags.append("muted")
    if symmetry > 0.65 and edges > 4:
        tags.append("symmetrical")
    sky_mean = sum(light[: len(sky)]) / len(sky)
    ground_mean = sum(light[len(sky) :]) / len(sky)
    if sky_mean > 115 and ground_mean < sky_mean * 0.45:
        tags.append("silhouette")
    if statistics.pstdev(light[: len(sky)]) > 52 and sat > 28:
        tags.append("dramatic sky")
    if (
        warm > 0.12
        and ground_mean > 45
        and sum(r > b * 1.35 and r > 95 for r, g, b in pixels[len(sky) :]) > len(sky) * 0.1
    ):
        tags.append("possible reflection")
    return {
        "score": round(score, 2),
        "warm": round(warm, 4),
        "cool": round(cool, 4),
        "visual": signature,
        "tags": tags,
        "palette": palette(pixels),
    }


def palette(pixels):
    groups = {}
    for p in pixels:
        key = tuple(c // 40 for c in p)
        groups.setdefault(key, []).append(p)
    result = []
    for group in sorted(groups.values(), key=len, reverse=True):
        color = [round(sum(c) / len(c)) for c in zip(*group)]
        if all(math.dist(color, p) > 42 for p in result):
            result.append(color)
        if len(result) == 5:
            break
    return ["#{:02x}{:02x}{:02x}".format(*tuple(p)) for p in result]


def sample(path, offset, deep=False):
    """Decode once for the thumbnail and descriptor. Crop the usual camera stamp."""
    with tempfile.TemporaryDirectory() as td:
        jpg = Path(td) / "frame.jpg"
        width = 960 if deep else 480
        graph = (
            f"[0:v:0]crop=iw:trunc(ih*0.88/2)*2:0:0,scale={width}:-2,split[a][b];"
            "[b]scale=96:54,format=rgb24[c]"
        )
        proc = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-ss",
                str(offset),
                "-i",
                str(path),
                "-filter_complex",
                graph,
                "-map",
                "[a]",
                "-frames:v",
                "1",
                "-q:v",
                "4",
                str(jpg),
                "-map",
                "[c]",
                "-frames:v",
                "1",
                "-f",
                "rawvideo",
                "-",
            ],
            check=False,
            capture_output=True,
        )
        if proc.returncode or len(proc.stdout) != 96 * 54 * 3 or not jpg.is_file():
            raise ValueError(f"cannot decode frame at {offset:.2f}s in {path.name}")
        return describe(proc.stdout), jpg.read_bytes()


def similar_image(path):
    p = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "scale=96:54",
            "-frames:v",
            "1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        check=False,
        capture_output=True,
    )
    if p.returncode or len(p.stdout) != 96 * 54 * 3:
        raise ValueError("cannot read reference image")
    return describe(p.stdout)["visual"]


def diverse(items, count, key="score"):
    """Lead with the front view. A rear cut can punctuate a longer sequence."""
    front = [f for f in items if f["camera"] == "front"]
    if not front or not any(f["camera"] == "rear" for f in items):
        return _rank(items, count, key)

    # Budget against the actual possible sequence, not just a large requested --best.
    # Don't pad a sparse front selection with rear footage, or flip cameras at the ends.
    main = _rank(front, count, key)
    budget = min(2, count // 4, len(main) // 3)
    if not budget:
        return main
    rear = _rank([f for f in items if f["camera"] == "rear"], budget, key)
    size = min(count, len(main) + len(rear))
    result = main[: size - len(rear)]
    for i, cut in enumerate(rear, 1):
        result.insert(i * size // (len(rear) + 1), cut)
    return result


def front_per_drive(items):
    """Keep time sequences consistent while allowing drives recorded with only one camera."""
    front = {f["drive"] for f in items if f["camera"] == "front"}
    return [f for f in items if f["camera"] == "front" or f["drive"] not in front]


def _rank(items, count, key):
    """Prefer different compositions and drives, then fill remaining requested slots."""
    ordered = sorted(items, key=lambda r: ("Favourites" not in r["collections"], -r[key]))
    kept, later = [], []
    for row in ordered:
        if len(kept) == count:
            break
        if any(
            (row["drive"] == p["drive"] and abs((row["time"] - p["time"]).total_seconds()) < 12)
            or math.dist(row["visual"], p["visual"]) < 120
            for p in kept
        ):
            later.append(row)
        else:
            kept.append(row)
    return (kept + later)[:count]


def capsule(frame):
    if not frame["path"]:
        raise ValueError("reconnect the original footage to save a full-size capsule")
    p = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(frame["offset"]),
            "-i",
            frame["path"],
            "-an",
            "-map_metadata",
            "-1",
            "-vf",
            "crop=iw:trunc(ih*0.88/2)*2:0:0",
            "-frames:v",
            "1",
            "-q:v",
            "2",
            "-c:v",
            "mjpeg",
            "-f",
            "image2pipe",
            "-",
        ],
        check=False,
        capture_output=True,
    )
    if p.returncode or not p.stdout:
        raise ValueError("could not save full-size frame")
    return p.stdout
