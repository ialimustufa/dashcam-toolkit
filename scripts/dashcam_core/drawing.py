"""Raster drawing, fonts, colour and image serialization."""

from __future__ import annotations

import math
import re
import struct
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

# A tiny 5x7 pixel font, so tiles can be labelled without ffmpeg's drawtext (often not built in).
FONT_5X7 = {
    " ": "00000000000000",
    "0": "0e11131519110e",
    "1": "040c040404040e",
    "2": "0e11010204081f",
    "3": "1f02040201110e",
    "4": "02060a121f0202",
    "5": "1f101e0101110e",
    "6": "0608101e11110e",
    "7": "1f010204080808",
    "8": "0e11110e11110e",
    "9": "0e11110f01020c",
    "A": "0e1111111f1111",
    "B": "1e11111e11111e",
    "C": "0e11101010110e",
    "D": "1c12111111121c",
    "E": "1f10101e10101f",
    "F": "1f10101e101010",
    "G": "0e11101711110f",
    "H": "1111111f111111",
    "I": "0e04040404040e",
    "J": "0702020202120c",
    "K": "11121418141211",
    "L": "1010101010101f",
    "M": "111b1515111111",
    "N": "11111915131111",
    "O": "0e11111111110e",
    "P": "1e11111e101010",
    "Q": "0e11111115120d",
    "R": "1e11111e141211",
    "S": "0f10100e01011e",
    "T": "1f040404040404",
    "U": "1111111111110e",
    "V": "11111111110a04",
    "W": "1111111515150a",
    "X": "11110a040a1111",
    "Y": "1111110a040404",
    "Z": "1f01020408101f",
    ":": "000c0c000c0c00",
    "-": "0000001f000000",
    "/": "00010204081000",
    ".": "00000000000c0c",
    ",": "000000000c0408",
    "(": "02040808080402",
    ")": "08040202020408",
    "+": "0004041f040400",
    "#": "0a0a1f0a1f0a0a",
    ">": "08040201020408",
    "%": "18190204081303",
    "?": "0e110102040004",
    "_": "0000000000001f",
    "°": "0c12120c000000",
    "!": "04040404040004",
    "'": "0c040800000000",
    '"': "0a0a0000000000",
    "&": "0c12140815120d",
    "=": "00001f001f0000",
}
FONT_5X7 = {k: [int(v[i : i + 2], 16) for i in range(0, 14, 2)] for k, v in FONT_5X7.items()}

WHITE, AMBER, GREY, DARK = (240, 238, 232), (255, 179, 0), (150, 156, 162), (24, 26, 29)


class Canvas:
    """An RGB image in memory, written out as a JPEG by ffmpeg. With a 4-value colour it's RGBA instead."""

    def __init__(self, w: int, h: int, color=DARK):
        self.w, self.h, self.bpp = w, h, len(color)
        self.px = bytearray(bytes(color) * (w * h))

    def copy(self) -> "Canvas":
        cv = Canvas.__new__(Canvas)
        cv.w, cv.h, cv.bpp, cv.px = self.w, self.h, self.bpp, bytearray(self.px)
        return cv

    def rect(self, x: int, y: int, w: int, h: int, color) -> None:
        x0, x1 = max(0, x), min(self.w, x + w)
        if x1 <= x0:
            return
        row = bytes(color) * (x1 - x0)
        for yy in range(max(0, y), min(self.h, y + h)):
            o = (yy * self.w + x0) * self.bpp
            self.px[o : o + len(row)] = row

    def paste(self, x: int, y: int, w: int, h: int, rgb: bytes) -> None:
        """Copy in raw pixels (as many bytes per pixel as this canvas has), clipped to the canvas."""
        b = self.bpp
        x0, x1 = max(0, x), min(self.w, x + w)
        if x1 <= x0:
            return
        for yy in range(max(0, -y), min(h, self.h - y)):
            o = ((y + yy) * self.w + x0) * b
            i = (yy * w + x0 - x) * b
            self.px[o : o + (x1 - x0) * b] = rgb[i : i + (x1 - x0) * b]

    def text(self, x: int, y: int, s: str, color, scale: int = 2) -> int:
        """Draw text; returns the x after it."""
        for ch in s.upper():
            rows = FONT_5X7.get(ch, FONT_5X7["?"])
            for r, bits in enumerate(rows):
                for c in range(5):
                    if bits & (0x10 >> c):
                        self.rect(x + c * scale, y + r * scale, scale, scale, color)
            x += 6 * scale
        return x

    def disc(self, cx: int, cy: int, r: int, color) -> None:
        for dy in range(-r, r + 1):
            half = int(math.sqrt(max(0, r * r - dy * dy)))
            self.rect(cx - half, cy + dy, 2 * half + 1, 1, color)

    def line(self, x0: int, y0: int, x1: int, y1: int, color, width: int = 3) -> None:
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        half = width // 2
        for i in range(steps + 1):
            x = x0 + (x1 - x0) * i // steps
            y = y0 + (y1 - y0) * i // steps
            self.rect(x - half, y - half, width, width, color)

    def save_jpeg(self, path: Path) -> bool:
        r = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgb24",
                "-s",
                f"{self.w}x{self.h}",
                "-i",
                "-",
                "-frames:v",
                "1",
                "-q:v",
                "3",
                str(path),
            ],
            input=bytes(self.px),
            capture_output=True,
        )
        return r.returncode == 0


def text_width(s: str, scale: int) -> int:
    return len(s) * 6 * scale - scale


def write_ppm(cv: Canvas, path: Path) -> None:
    with open(path, "wb") as f:
        f.write(f"P6 {cv.w} {cv.h} 255\n".encode())
        f.write(bytes(cv.px))


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", ascii_text(text).lower()).strip("-")
    return s[:60] or "road-trip"


def ascii_text(text: str) -> str:
    import unicodedata

    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def drawable(text: str) -> str:
    """Only the characters the pixel font has; others become spaces."""
    s = "".join(ch if ch.upper() in FONT_5X7 else " " for ch in ascii_text(text))
    return re.sub(r"\s+", " ", s).strip()


class TrueType:
    """Just enough of a TrueType font to draw text: glyph outlines (simple and composite) and widths."""

    def __init__(self, path: Path):
        d = path.read_bytes()
        base = struct.unpack_from(">I", d, 12)[0] if d[:4] == b"ttcf" else 0  # a collection: its first font
        tables = {}
        for i in range(struct.unpack_from(">H", d, base + 4)[0]):
            tag, _, off, _ = struct.unpack_from(">4sIII", d, base + 12 + 16 * i)
            tables[tag] = off
        if not all(k in tables for k in (b"head", b"hhea", b"hmtx", b"loca", b"glyf", b"cmap")):
            raise ValueError("not a font with TrueType outlines")
        self.d, self.t = d, tables
        self.upem = self._u16(tables[b"head"] + 18)
        self.long_loca = self._s16(tables[b"head"] + 50) == 1
        self.n_hmetrics = self._u16(tables[b"hhea"] + 34)
        self.segments = self._cmap()
        self.cache: Dict[int, List[List[Tuple[float, float]]]] = {}

    def _u16(self, o: int) -> int:
        return struct.unpack_from(">H", self.d, o)[0]

    def _s16(self, o: int) -> int:
        return struct.unpack_from(">h", self.d, o)[0]

    def _cmap(self) -> List[Tuple[int, int, int, int, int]]:
        c = self.t[b"cmap"]
        for i in range(self._u16(c + 2)):
            pid, eid, off = struct.unpack_from(">HHI", self.d, c + 4 + 8 * i)
            sub = c + off
            if self._u16(sub) == 4 and (pid == 0 or (pid == 3 and eid == 1)):
                n2 = self._u16(sub + 6)
                ends, starts, deltas, ranges = sub + 14, sub + 16 + n2, sub + 16 + 2 * n2, sub + 16 + 3 * n2
                return [
                    (
                        self._u16(starts + k),
                        self._u16(ends + k),
                        self._s16(deltas + k),
                        ranges + k,
                        self._u16(ranges + k),
                    )
                    for k in range(0, n2, 2)
                ]
        raise ValueError("no Unicode character map")

    def glyph(self, ch: str) -> int:
        c = ord(ch)
        for start, end, delta, at, offset in self.segments:
            if start <= c <= end:
                if not offset:
                    return (c + delta) & 0xFFFF
                g = self._u16(at + offset + 2 * (c - start))
                return (g + delta) & 0xFFFF if g else 0
        return 0

    def advance(self, g: int) -> int:
        return self._u16(self.t[b"hmtx"] + 4 * min(g, self.n_hmetrics - 1))

    def width(self, s: str) -> int:
        return sum(self.advance(self.glyph(ch)) for ch in s)

    def outline(self, g: int, depth: int = 0) -> List[List[Tuple[float, float]]]:
        """The glyph's contours as polygons, in font units (y up)."""
        if g in self.cache:
            return self.cache[g]
        loca, out = self.t[b"loca"], []
        if self.long_loca:
            o0, o1 = struct.unpack_from(">II", self.d, loca + 4 * g)
        else:
            o0, o1 = (2 * v for v in struct.unpack_from(">HH", self.d, loca + 2 * g))
        if o1 > o0:
            p = self.t[b"glyf"] + o0
            n = self._s16(p)
            out = self._simple(p, n) if n >= 0 else self._composite(p, depth) if depth < 4 else []
        self.cache[g] = out
        return out

    def _simple(self, p: int, ncontours: int) -> List[List[Tuple[float, float]]]:
        d = self.d
        ends = [self._u16(p + 10 + 2 * i) for i in range(ncontours)]
        q = p + 10 + 2 * ncontours
        q += 2 + self._u16(q)  # skip the hinting instructions
        npts = ends[-1] + 1 if ends else 0
        flags: List[int] = []
        while len(flags) < npts:
            f = d[q]
            q += 1
            flags.append(f)
            if f & 8:  # repeated flag
                flags += [f] * d[q]
                q += 1
        flags = flags[:npts]
        coords = []
        for short, same in ((2, 16), (4, 32)):
            v, vals = 0, []
            for f in flags:
                if f & short:
                    v += d[q] if f & same else -d[q]
                    q += 1
                elif not f & same:
                    v += struct.unpack_from(">h", d, q)[0]
                    q += 2
                vals.append(v)
            coords.append(vals)
        out, start = [], 0
        for e in ends:
            pts = [(coords[0][i], coords[1][i], flags[i] & 1) for i in range(start, e + 1)]
            start = e + 1
            if len(pts) > 2:
                out.append(_flatten_quadratic(pts))
        return out

    def _composite(self, p: int, depth: int) -> List[List[Tuple[float, float]]]:
        q, out = p + 10, []
        while True:
            flags, g = struct.unpack_from(">HH", self.d, q)
            q += 4
            if flags & 1:
                a1, a2 = struct.unpack_from(">hh" if flags & 2 else ">HH", self.d, q)
                q += 4
            else:
                a1, a2 = struct.unpack_from(">bb" if flags & 2 else ">BB", self.d, q)
                q += 2
            xx, xy, yx, yy = 1.0, 0.0, 0.0, 1.0
            if flags & 8:
                xx = yy = self._s16(q) / 16384
                q += 2
            elif flags & 0x40:
                xx, yy = self._s16(q) / 16384, self._s16(q + 2) / 16384
                q += 4
            elif flags & 0x80:
                xx, xy, yx, yy = (self._s16(q + 2 * i) / 16384 for i in range(4))
                q += 8
            dx, dy = (
                (a1, a2) if flags & 2 else (0, 0)
            )  # (components placed by matching points aren't moved)
            for c in self.outline(g, depth + 1):
                out.append([(x * xx + y * yx + dx, x * xy + y * yy + dy) for x, y in c])
            if not flags & 0x20:
                return out


def _flatten_quadratic(pts: List[Tuple[int, int, int]], steps: int = 5) -> List[Tuple[float, float]]:
    """A TrueType contour (on- and off-curve points) as a polygon."""
    if not pts[0][2]:
        pts = (
            ([pts[-1]] + pts[:-1])
            if pts[-1][2]
            else [((pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2, 1)] + pts
        )
    cur = (pts[0][0], pts[0][1])
    out, ctrl = [cur], None

    def curve(a, c, b):
        for i in range(1, steps + 1):
            t = i / steps
            u = 1 - t
            out.append(
                (
                    u * u * a[0] + 2 * u * t * c[0] + t * t * b[0],
                    u * u * a[1] + 2 * u * t * c[1] + t * t * b[1],
                )
            )

    for x, y, on in pts[1:] + pts[:1]:
        if on:
            if ctrl is None:
                out.append((x, y))
            else:
                curve(cur, ctrl, (x, y))
                ctrl = None
            cur = (x, y)
        elif ctrl is None:
            ctrl = (x, y)
        else:
            mid = ((ctrl[0] + x) / 2, (ctrl[1] + y) / 2)
            curve(cur, ctrl, mid)
            cur, ctrl = mid, (x, y)
    return out


FONT_FILES = {
    True: [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/segoeuib.ttf",
    ],
    False: [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ],
}
fonts: Dict[bool, Optional[TrueType]] = {}


def get_font(bold: bool) -> Optional[TrueType]:
    """A system font (Arial, DejaVu Sans or Liberation Sans), or None: then text uses the pixel font."""
    if bold not in fonts:
        fonts[bold] = None
        for f in FONT_FILES[bold]:
            try:
                if Path(f).is_file():
                    fonts[bold] = TrueType(Path(f))
                    break
            except (ValueError, OSError, struct.error):
                continue
    return fonts[bold]


def measure(s: str, size: float, bold: bool = False) -> float:
    font = get_font(bold) or get_font(not bold)
    if font is None:
        return text_width(drawable(s), max(1, round(size / 9)))
    return font.width(s) * size / font.upem


def draw_text(
    cv: Canvas, x: float, y: float, s: str, size: float, color, bold: bool = False, anchor: str = "l"
) -> float:
    """Text with its baseline at y; anchor l(eft), m(iddle) or r(ight) at x. Returns the width."""
    font = get_font(bold) or get_font(not bold)
    w = measure(s, size, bold)
    x0 = x - (w / 2 if anchor == "m" else w if anchor == "r" else 0)
    if font is None:
        scale = max(1, round(size / 9))
        cv.text(int(x0), int(y - 7 * scale), drawable(s), color, scale)
        return w
    k, pen, contours = size / font.upem, 0.0, []
    for ch in s:
        g = font.glyph(ch)
        for c in font.outline(g):
            contours.append([(x0 + (pen + px) * k, y - py * k) for px, py in c])
        pen += font.advance(g)
    fill_path(cv, contours, color)
    return w


def fill_path(
    cv: Canvas, contours: Sequence[Sequence[Tuple[float, float]]], color, opacity: float = 1.0
) -> None:
    """Fill polygons (pixel coordinates) with the non-zero winding rule, anti-aliased, onto an RGB or RGBA canvas
    (RGBA: drawn over what's there, so it builds up transparent sprites)."""
    ss = 4  # sub-rows per pixel row; across, coverage is exact
    edges = []
    xmin, xmax = float("inf"), float("-inf")
    for pts in contours:
        for i in range(len(pts)):
            x0, y0 = pts[i - 1]
            x1, y1 = pts[i]
            xmin, xmax = min(xmin, x1), max(xmax, x1)
            if y0 < y1:
                edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0), 1))
            elif y0 > y1:
                edges.append((y1, y0, x1, (x0 - x1) / (y0 - y1), -1))
    if not edges:
        return
    bx0, bx1 = max(0, int(xmin)), min(cv.w, int(math.ceil(xmax)) + 1)
    by0 = max(0, int(min(e[0] for e in edges)))
    by1 = min(cv.h, int(math.ceil(max(e[1] for e in edges))))
    if bx1 <= bx0 or by1 <= by0:
        return
    width, bpp, px = bx1 - bx0, cv.bpp, cv.px
    alpha = opacity * (color[3] / 255 if len(color) > 3 else 1.0)
    if alpha <= 0:
        return
    r, g, b = color[0], color[1], color[2]
    solid = bytes((r, g, b, 255)[:bpp])
    edges.sort()
    nxt, active, inv = 0, [], 1.0 / ss
    for py in range(by0, by1):
        while nxt < len(edges) and edges[nxt][0] < py + 1:
            active.append(edges[nxt])
            nxt += 1
        active = [e for e in active if e[1] > py]
        if not active:
            continue
        cov = [0.0] * (width + 1)
        run = [0.0] * (width + 2)
        for k in range(ss):
            sy = py + (k + 0.5) * inv
            xs = sorted((e[2] + (sy - e[0]) * e[3], e[4]) for e in active if e[0] <= sy < e[1])
            wind, start = 0, 0.0
            for x, d in xs:
                if wind == 0:
                    start = x
                wind += d
                if wind == 0:
                    a, z = max(0.0, start - bx0), min(float(width), x - bx0)
                    if z <= a:
                        continue
                    ia, iz = int(a), int(z)
                    if ia == iz:
                        cov[ia] += (z - a) * inv
                    else:
                        cov[ia] += (ia + 1 - a) * inv
                        run[ia + 1] += inv
                        run[iz] -= inv
                        cov[iz] += (z - iz) * inv
        acc, row = 0.0, (py * cv.w + bx0) * bpp
        for i in range(width):
            acc += run[i]
            c = cov[i] + acc
            if c < 0.004:
                continue
            a = (c if c < 1 else 1.0) * alpha
            o = row + i * bpp
            if a > 0.996:
                px[o : o + bpp] = solid
            elif bpp == 3:
                px[o] = int(px[o] + (r - px[o]) * a + 0.5)
                px[o + 1] = int(px[o + 1] + (g - px[o + 1]) * a + 0.5)
                px[o + 2] = int(px[o + 2] + (b - px[o + 2]) * a + 0.5)
            else:
                da = px[o + 3] / 255
                oa = a + da * (1 - a)
                f = da * (1 - a)
                px[o] = int((r * a + px[o] * f) / oa + 0.5)
                px[o + 1] = int((g * a + px[o + 1] * f) / oa + 0.5)
                px[o + 2] = int((b * a + px[o + 2] * f) / oa + 0.5)
                px[o + 3] = int(oa * 255 + 0.5)


def clockwise(pts: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """All shapes filled together must turn the same way, or where they overlap they'd cancel out."""
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    return pts if area >= 0 else pts[::-1]


def circle(
    cx: float, cy: float, r: float, a0: float = 0.0, a1: float = 360.0, n: Optional[int] = None
) -> List[Tuple[float, float]]:
    """Points on a circle from angle a0 to a1 (degrees clockwise from the top)."""
    n = n or max(12, int(abs(a1 - a0) / 360 * max(16, r * 1.6)))
    return [
        (
            cx + r * math.sin(math.radians(a0 + (a1 - a0) * i / n)),
            cy - r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
        )
        for i in range(n + (a1 - a0 < 360))
    ]


def ring(cx: float, cy: float, r: float, width: float) -> List[List[Tuple[float, float]]]:
    return [circle(cx, cy, r + width / 2), circle(cx, cy, r - width / 2)[::-1]]


def arc_stroke(
    cx: float, cy: float, r: float, a0: float, a1: float, width: float
) -> List[List[Tuple[float, float]]]:
    """An arc with round ends."""
    if a1 - a0 < 0.5:
        return []
    band = circle(cx, cy, r + width / 2, a0, a1) + circle(cx, cy, r - width / 2, a1, a0)
    ends = [
        circle(cx + r * math.sin(math.radians(a)), cy - r * math.cos(math.radians(a)), width / 2)
        for a in (a0, a1)
    ]
    return [clockwise(band)] + [clockwise(e) for e in ends]


def polyline_stroke(
    points: Sequence[Tuple[float, float]], width: float, round_joins: bool = True
) -> List[List[Tuple[float, float]]]:
    """A thick line through the points with round joins and ends, as shapes to fill together."""
    h, out = width / 2, []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        L = math.hypot(x1 - x0, y1 - y0)
        if L < 1e-6:
            continue
        nx, ny = -(y1 - y0) / L * h, (x1 - x0) / L * h
        out.append(
            clockwise([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)])
        )
    if round_joins:
        out += [clockwise(circle(x, y, h, n=max(8, int(h * 2.5)))) for x, y in points]
    return out


def rounded_rect(x: float, y: float, w: float, h: float, r: float) -> List[Tuple[float, float]]:
    r = min(r, w / 2, h / 2)
    return (
        circle(x + w - r, y + r, r, 0, 90, 8)
        + circle(x + w - r, y + h - r, r, 90, 180, 8)
        + circle(x + r, y + h - r, r, 180, 270, 8)
        + circle(x + r, y + r, r, 270, 360, 8)
    )


def panel(cv: Canvas, x: float, y: float, w: float, h: float, r: float, fill, border=None) -> None:
    """A rounded box, optionally with a 1.5 px border."""
    if border:
        fill_path(
            cv,
            [rounded_rect(x, y, w, h, r), rounded_rect(x + 1.5, y + 1.5, w - 3, h - 3, r - 1.5)[::-1]],
            border,
        )
        x, y, w, h, r = x + 1.5, y + 1.5, w - 3, h - 3, r - 1.5
    fill_path(cv, [rounded_rect(x, y, w, h, r)], fill)


def write_pam(cv: Canvas, path: Path) -> None:
    with open(path, "wb") as f:
        f.write(
            f"P7\nWIDTH {cv.w}\nHEIGHT {cv.h}\nDEPTH 4\nMAXVAL 255\nTUPLTYPE RGB_ALPHA\nENDHDR\n".encode()
        )
        f.write(bytes(cv.px))
