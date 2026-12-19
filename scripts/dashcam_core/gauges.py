"""Compose dashboard instruments, sprites and text."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from .drawing import (
    AMBER,
    Canvas,
    arc_stroke,
    circle,
    draw_text,
    fill_path,
    measure,
    panel,
    polyline_stroke,
    ring,
    rounded_rect,
)

SOC_W, SOC_H = 1080, 1920

C_BG, C_PANEL, C_LINE = (20, 22, 25), (29, 32, 36), (44, 48, 54)
C_TEXT, C_MUTED, C_RED, C_TEAL = (235, 232, 226), (154, 161, 169), (255, 90, 79), (64, 196, 190)
HUD_BG, HUD_LINE = (14, 16, 19, 150), (255, 255, 255, 40)


def sprite_pixels(cv: Canvas, cx: float, cy: float) -> List[Tuple[int, int, int, int, int, float]]:
    """The visible pixels of an RGBA sprite, relative to (cx, cy), for stamping onto frames."""
    out = []
    for y in range(cv.h):
        for x in range(cv.w):
            o = (y * cv.w + x) * 4
            if cv.px[o + 3]:
                out.append(
                    (x - int(cx), y - int(cy), cv.px[o], cv.px[o + 1], cv.px[o + 2], cv.px[o + 3] / 255)
                )
    return out


def stamp(fr: bytearray, pixels, x: int, y: int, fade: float = 1.0) -> None:
    """Draw a sprite's pixels over an RGBA frame."""
    for dx, dy, r, g, b, a in pixels:
        xx, yy = x + dx, y + dy
        if not (0 <= xx < SOC_W and 0 <= yy < SOC_H):
            continue
        a *= fade
        o = (yy * SOC_W + xx) * 4
        da = fr[o + 3]
        if da == 255:
            fr[o] = int(fr[o] + (r - fr[o]) * a)
            fr[o + 1] = int(fr[o + 1] + (g - fr[o + 1]) * a)
            fr[o + 2] = int(fr[o + 2] + (b - fr[o + 2]) * a)
        else:
            da /= 255
            oa = a + da * (1 - a)
            if oa <= 0:
                continue
            f = da * (1 - a)
            fr[o] = int((r * a + fr[o] * f) / oa)
            fr[o + 1] = int((g * a + fr[o + 1] * f) / oa)
            fr[o + 2] = int((b * a + fr[o + 2] * f) / oa)
            fr[o + 3] = int(oa * 255)


def blit(fr: bytearray, cv: Canvas, x: int, y: int) -> None:
    """Copy an RGBA canvas into the frame as it is (replacing what's there)."""
    row = cv.w * 4
    for yy in range(cv.h):
        o = ((y + yy) * SOC_W + x) * 4
        fr[o : o + row] = cv.px[yy * row : (yy + 1) * row]


def dot(r: float, fill, edge=(255, 255, 255, 255), edge_w: float = 2.5) -> Canvas:
    size = int(math.ceil(r + edge_w)) * 2 + 2
    cv = Canvas(size, size, (0, 0, 0, 0))
    c = size / 2
    if edge:
        fill_path(cv, [circle(c, c, r + edge_w)], edge)
    fill_path(cv, [circle(c, c, r)], fill)
    return cv


class Speedo:
    """The speedometer from the replay page, one picture per km/h."""

    def __init__(self, width: int, top: float):
        self.k = k = width / 220
        self.w, self.h = width, int(178 * k)
        self.max = max(60, int(math.ceil((top + 5) / 20) * 20))
        self.cx, self.cy, self.r = 110 * k, 112 * k, 88 * k
        cv = Canvas(self.w, self.h, (0, 0, 0, 0))
        panel(cv, 0, 0, self.w, self.h, 12, HUD_BG, HUD_LINE)
        fill_path(cv, arc_stroke(self.cx, self.cy, self.r, -120, 120, 10 * k), C_LINE + (255,))
        label = 40 if self.max > 160 else 20
        for v in range(0, self.max + 1, 10):
            a, major = self.angle(v), v % label == 0
            p0, p1 = self.polar(self.r - 9 * k, a), self.polar(self.r - (20 if major else 14) * k, a)
            fill_path(
                cv,
                polyline_stroke([p0, p1], (2 if major else 1.5) * k),
                (154, 161, 169, 255) if major else (74, 80, 88, 255),
            )
            if major:
                tx, ty = self.polar(self.r - 33 * k, a)
                draw_text(cv, tx, ty + 5 * k, str(v), 14 * k, (194, 199, 204, 255), anchor="m")
        if top:
            fill_path(
                cv,
                polyline_stroke(
                    [
                        self.polar(self.r + 7 * k, self.angle(top)),
                        self.polar(self.r - 6 * k, self.angle(top)),
                    ],
                    3 * k,
                ),
                C_RED + (255,),
            )
        self.face = cv
        self.cache: Dict[Optional[int], Canvas] = {}

    def angle(self, v: float) -> float:
        return -120 + 240 * min(1.0, max(0.0, v / self.max))

    def polar(self, r: float, a: float) -> Tuple[float, float]:
        return self.cx + r * math.sin(math.radians(a)), self.cy - r * math.cos(math.radians(a))

    def at(self, v: Optional[float]) -> Canvas:
        key = None if v is None else int(round(v))
        if key not in self.cache:
            k, cv = self.k, self.face.copy()
            if key:
                fill_path(
                    cv, arc_stroke(self.cx, self.cy, self.r, -120, self.angle(key), 10 * k), AMBER + (255,)
                )
            a = self.angle(key or 0)
            tip, tail = self.polar(self.r - 16 * k, a), self.polar(-10 * k, a)
            fill_path(
                cv, polyline_stroke([tail, tip], 3 * k), C_TEXT + (255,), 1.0 if key is not None else 0.3
            )
            fill_path(cv, [circle(self.cx, self.cy, 7 * k)], C_TEXT + (255,))
            draw_text(
                cv,
                self.cx,
                self.cy + 42 * k,
                "--" if key is None else str(key),
                34 * k,
                (255, 255, 255, 255),
                bold=True,
                anchor="m",
            )
            draw_text(
                cv,
                self.cx,
                self.cy + 58 * k,
                "no GPS signal" if key is None else "km/h",
                13 * k,
                (194, 199, 204, 255),
                anchor="m",
            )
            self.cache[key] = cv
        return self.cache[key]


class GMeter:
    """The friction circle from the replay page: braking up, accelerating down, turns to the sides."""

    def __init__(self, width: int, peak: float):
        self.k = k = width / 220
        self.w, self.h = width, int(258 * k)
        self.gm = min(1.5, max(0.5, math.ceil(peak * 4) / 4))
        self.cx, self.cy, self.r = 110 * k, 116 * k, 84 * k
        self.face = cv = Canvas(self.w, self.h, (0, 0, 0, 0))
        panel(cv, 0, 0, self.w, self.h, 12, HUD_BG, HUD_LINE)
        g = 0.25
        while g <= self.gm + 1e-9:
            rr = g / self.gm * self.r
            fill_path(
                cv,
                ring(self.cx, self.cy, rr, 1.5),
                (120, 126, 134, 255) if abs(g - self.gm) < 1e-9 else (74, 80, 88, 255),
            )
            draw_text(cv, self.cx + 4 * k, self.cy - rr + 13 * k, f"{g:.2f}", 11 * k, (138, 145, 153, 255))
            g += 0.25
        fill_path(
            cv,
            [
                rounded_rect(self.cx - self.r, self.cy - 0.75, 2 * self.r, 1.5, 0),
                rounded_rect(self.cx - 0.75, self.cy - self.r, 1.5, 2 * self.r, 0),
            ],
            (74, 80, 88, 255),
        )
        lab = (194, 199, 204, 255)
        draw_text(cv, self.cx, 20 * k, "braking", 14 * k, lab, anchor="m")
        draw_text(cv, self.cx, self.cy + self.r + 20 * k, "accelerating", 14 * k, lab, anchor="m")
        draw_text(cv, 6 * k, self.cy - 7 * k, "left", 14 * k, lab)
        draw_text(cv, self.w - 6 * k, self.cy - 7 * k, "right", 14 * k, lab, anchor="r")
        self.read_box = (int(8 * k), int(self.cy + self.r + 27 * k), int(self.w - 16 * k), int(26 * k))
        self.cache: Dict[str, Canvas] = {}

    def xy(self, gl: float, gt: float) -> Tuple[float, float]:
        x, y = gt / self.gm, gl / self.gm
        n = math.hypot(x, y)
        if n > 1:
            x, y = x / n, y / n
        return self.cx + x * self.r, self.cy + y * self.r

    @staticmethod
    def words(gl: Optional[float], gt: Optional[float], gps: bool) -> str:
        if not gps:
            return "no GPS signal"
        if gl is None:
            return "--"
        if max(abs(gl), abs(gt or 0)) < 0.05:
            return "steady"
        if abs(gl) >= abs(gt or 0):
            return f"{abs(gl):.2f} g " + ("braking" if gl < 0 else "accelerating")
        return f"{abs(gt):.2f} g turning " + ("left" if gt < 0 else "right")

    def reading(self, text: str) -> Canvas:
        if text not in self.cache:
            x, y, w, h = self.read_box
            cv = Canvas(w, h, HUD_BG)
            draw_text(cv, w / 2, h * 0.75, text, 17 * self.k, (214, 211, 205, 255), anchor="m")
            self.cache[text] = cv
        return self.cache[text]


class Field:
    """A fixed box of text that changes (a clock, a distance), drawn once per value."""

    def __init__(self, w: int, h: int, size: float, color, bg, bold: bool = False, anchor: str = "l"):
        self.w, self.h, self.size, self.color, self.bg, self.bold, self.anchor = (
            w,
            h,
            size,
            color,
            bg,
            bold,
            anchor,
        )
        self.cache: Dict[str, Canvas] = {}

    def __call__(self, text: str) -> Canvas:
        if text not in self.cache:
            cv = Canvas(self.w, self.h, self.bg)
            x = {"l": 0, "m": self.w / 2, "r": self.w}[self.anchor]
            draw_text(cv, x, self.h * 0.78, text, self.size, self.color, self.bold, self.anchor)
            self.cache[text] = cv
        return self.cache[text]


def badge(text: str, fill, color, h: int = 46) -> Canvas:
    size = h * 0.5
    w = int(measure(text, size, True) + h * 0.9)
    cv = Canvas(w, h, C_PANEL + (255,))
    fill_path(cv, [rounded_rect(0, 0, w, h, h / 2)], fill + (255,))
    draw_text(cv, w / 2, h * 0.68, text, size, color + (255,), bold=True, anchor="m")
    return cv


def fit_size(text: str, size: float, max_w: float, bold: bool) -> float:
    while size > 12 and measure(text, size, bold) > max_w:
        size -= 1
    return size


def nice_minutes(total_s: float, most: int = 6) -> int:
    for m in (1, 2, 5, 10, 15, 30, 60, 120):
        if total_s / 60 / m <= most:
            return m
    return 240
