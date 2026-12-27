"""Turns a wide picture into a tall one: two panels stacked, or one box shown whole over a blurred copy of itself."""
from __future__ import annotations

import re
from dataclasses import dataclass

WIDE, TALL = 1080, 1920
SEEN = (1280, 720)      # the size of the pictures Claude looks at
SHORTEST_PANEL = 640
SMALLEST = 0.06         # a box narrower or lower than this part of the picture is a mistake


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int
    face_x: int
    face_y: int


@dataclass(frozen=True)
class Frame:
    boxes: tuple[Box, ...]
    sure: bool


def whole(width: int, height: int, sure: bool = False) -> Frame:
    return Frame((Box(0, 0, width, height, width // 2, height // 2),), sure)


def _box(found: list, face: list, width: int, height: int) -> Box:
    sx, sy = width / SEEN[0], height / SEEN[1]
    x, y, w, h = (float(v) for v in found)
    left, top, right, bottom = max(0, x * sx), max(0, y * sy), min(width, (x + w) * sx), min(height, (y + h) * sy)
    if right - left < width * SMALLEST or bottom - top < height * SMALLEST:
        raise ValueError("too small")
    fx, fy = (float(face[0]) * sx, float(face[1]) * sy) if len(face or []) == 2 else ((left + right) / 2, (top + bottom) / 2)
    return Box(round(left), round(top), round(right - left), round(bottom - top), round(fx), round(fy))


def _shared(a: Box, b: Box) -> float:
    w, h = min(a.x + a.w, b.x + b.w) - max(a.x, b.x), min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
    return max(0, w) * max(0, h) / min(a.w * a.h, b.w * b.h)


def read(answer: object, width: int, height: int) -> Frame:
    """Claude's answer, scaled to the real picture. Anything odd becomes the whole picture, marked unsure."""
    try:
        first = _box(answer["top"], answer.get("top_focus"), width, height)
        if answer["layout"] == "whole":
            return Frame((first,), answer["sure"] is True)
        if answer["layout"] != "stack":
            raise ValueError("unknown layout")
        second = _box(answer["bottom"], answer.get("bottom_focus"), width, height)
        if _shared(first, second) > 0.3:
            raise ValueError("the same box twice")
        return Frame((first, second), answer["sure"] is True)
    except (KeyError, TypeError, ValueError, AttributeError):
        return whole(width, height)


def heights(f: Frame) -> tuple[int, int]:
    """How to share the height between two panels so that neither loses much."""
    def lost(b: Box, h: int) -> float:
        a, cell = b.w / b.h, WIDE / h
        return 1 - min(a, cell) / max(a, cell)
    options = range(SHORTEST_PANEL, TALL - SHORTEST_PANEL + 1, 40)
    top = min(options, key=lambda h: (round(max(lost(f.boxes[0], h), lost(f.boxes[1], TALL - h)), 2), abs(h - TALL // 2)))
    return top, TALL - top


def crop(b: Box, cell_w: int, cell_h: int) -> tuple[int, int, int, int]:
    """The part of a panel that fills its cell, as near to the face as the panel's edges allow."""
    w, h = min(b.w, b.h * cell_w / cell_h), min(b.h, b.w * cell_h / cell_w)
    w, h = int(w) // 2 * 2, int(h) // 2 * 2
    x = min(max(b.face_x - w / 2, b.x), b.x + b.w - w)
    y = min(max(b.face_y - h * 0.45, b.y), b.y + b.h - h)
    return int(x), int(y), w, h


def _shown(b: Box) -> int:
    return min(TALL, round(WIDE * b.h / b.w)) // 2 * 2


def places(f: Frame) -> tuple[int, int]:
    """Where the middle of the title and of the captions go, from the top."""
    if len(f.boxes) == 2:
        seam = heights(f)[0]
        return seam, 1580
    edge = (TALL - _shown(f.boxes[0])) // 2
    return max(250, edge - 170), min(1560, TALL - edge + 130)


def same(a: Frame, b: Frame, width: int) -> bool:
    """Close enough that switching between them would only look like a small jump."""
    return len(a.boxes) == len(b.boxes) and all(abs(getattr(p, k) - getattr(q, k)) <= width * 0.02
                                               for p, q in zip(a.boxes, b.boxes) for k in ("x", "y", "w", "h"))


def graph(f: Frame, tag: str = "") -> str:
    """The ffmpeg steps from [wide] to [tall]. A tag keeps the names of several parts in one command apart."""
    return re.sub(r"\[(\w+)\]", rf"[\g<1>{tag}]", _steps(f))


def _steps(f: Frame) -> str:
    if len(f.boxes) == 2:
        parts = []
        for n, (b, h) in enumerate(zip(f.boxes, heights(f))):
            x, y, w, t = crop(b, WIDE, h)
            parts.append(f"[in{n}]crop={w}:{t}:{x}:{y},scale={WIDE}:{h}:flags=lanczos,setsar=1[p{n}]")
        return f"[wide]split[in0][in1];{';'.join(parts)};[p0][p1]vstack[tall]"
    b = f.boxes[0]
    w, h = b.w // 2 * 2, b.h // 2 * 2
    return (f"[wide]crop={w}:{h}:{b.x}:{b.y},split[a][b];"
            f"[a]scale={WIDE // 4}:{TALL // 4}:force_original_aspect_ratio=increase,crop={WIDE // 4}:{TALL // 4},gblur=sigma=12,"
            f"eq=brightness=-0.12,scale={WIDE}:{TALL},setsar=1[back];"
            f"[b]scale={WIDE}:{TALL}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos,setsar=1[front];"
            "[back][front]overlay=(W-w)/2:(H-h)/2[tall]")
