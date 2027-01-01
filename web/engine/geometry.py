"""Koordinatalar.

local - sahifaning burilmagan ko'rinishi: nuqtalarda, (0,0) chap yuqori burchak, y pastga.
view  - sahifa `rot` gradusga (soat mili bo'yicha) burilgandagi ko'rinish.
PDF   - PDFium ishlatadigan koordinata: y yuqoriga, (left, top) - CropBox burchagi.
"""
from math import cos, radians, sin


def to_view(x, y, rot, w, h):
    return {0: (x, y), 90: (h - y, x), 180: (w - x, h - y), 270: (y, w - x)}[rot % 360]


def to_local(x, y, rot, w, h):
    """w, h - burilmagan sahifa o'lchami."""
    return {0: (x, y), 90: (y, h - x), 180: (w - x, h - y), 270: (w - y, x)}[rot % 360]


def view_size(rot, w, h):
    return (h, w) if rot % 180 else (w, h)


def box_to_view(box, rot, w, h):
    ax, ay = to_view(box[0], box[1], rot, w, h)
    bx, by = to_view(box[2], box[3], rot, w, h)
    return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


def around(cx, cy, dx, dy, angle):
    """Markazi (cx, cy) bo'lgan, soat mili bo'yicha burilgan quti ichidagi nuqta."""
    a = radians(angle)
    return cx + dx * cos(a) - dy * sin(a), cy + dx * sin(a) + dy * cos(a)


def mul(m, n):
    """PDF matritsalari: avval m, keyin n qo'llanadi."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D,
            e * A + f * C + E, e * B + f * D + F)


def bounds(box, m):
    l, b, r, t = box
    pts = [(x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5])
           for x in (l, r) for y in (b, t)]
    xs, ys = zip(*pts)
    return min(xs), min(ys), max(xs), max(ys)


def rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))
