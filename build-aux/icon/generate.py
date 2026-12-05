#!/usr/bin/env python3
"""Generate Lectern's colour app icon from a 3D model of a lectern.

The lectern is modelled as a handful of solids -- foot, tapered column,
sloped board, a page lying on the board and a ledge along its lower edge --
turned by YAW, seen from ELEV above, projected orthographically and drawn as
flat-shaded faces. Every part shares the one projection, which is what the
hand-drawn icons never managed (see ICON.md).

    build-aux/icon/generate.py [--yaw 26] [--elev 28] [--slope 45]

writes data/icons/hicolor/scalable/apps/. The symbolic icon is not generated:
reduced to one colour, every projection of this model read as a monitor at
16px (ICON.md), so that one stays hand-drawn.
"""
import argparse
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_ID = 'io.github.osandum.Lectern'
OUT = ROOT / 'data/icons/hicolor/scalable/apps' / f'{APP_ID}.svg'

# Light in camera space: upper left, mostly from the viewer.
LIGHT = (-0.4, 0.45, 0.8)

# (shadow, lit) pairs; a face is mixed between them by its Lambert term.
WOOD = ('#5a3d26', '#deb894')
WOOD_DARK = ('#3d2a1a', '#a87a52')
PAGE = '#ffffff'
PAGE_EDGE = '#c0bfbc'
HEADING = '#3584e4'
TEXT = '#9a9996'


def add(a, b): return tuple(x + y for x, y in zip(a, b))
def sub(a, b): return tuple(x - y for x, y in zip(a, b))
def mul(a, k): return tuple(x * k for x in a)
def dot(a, b): return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    return mul(a, 1 / math.sqrt(dot(a, a)))


class Model:
    """Projected faces, each tagged with the part it belongs to."""

    def __init__(self, yaw, elev, slope):
        self.yaw, self.elev = math.radians(yaw), math.radians(elev)
        self.faces = []  # (part, layer, depth, 2d points, tone, normal)
        self._build(math.radians(slope))

    def view(self, p):
        """World (x right, y up, z towards the viewer) to camera space."""
        x, y, z = p
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        ce, se = math.cos(self.elev), math.sin(self.elev)
        x, z = x * cy + z * sy, -x * sy + z * cy
        y, z = y * ce - z * se, y * se + z * ce
        return (x, y, z)

    def quad(self, part, layer, pts, tone):
        v = [self.view(p) for p in pts]
        n = norm(cross(sub(v[1], v[0]), sub(v[2], v[0])))
        if n[2] <= 1e-6:  # facing away
            return
        depth = sum(p[2] for p in v) / len(v)
        self.faces.append((part, layer, depth, [(p[0], p[1]) for p in v], tone, n))

    def box(self, part, layer, c0, ex, ey, ez, tone):
        """Parallelepiped at corner c0 spanned by ex, ey, ez (right-handed)."""
        P = lambda i, j, k: add(add(add(c0, mul(ex, i)), mul(ey, j)), mul(ez, k))
        for f in ([P(0, 0, 1), P(1, 0, 1), P(1, 1, 1), P(0, 1, 1)],
                  [P(1, 0, 0), P(0, 0, 0), P(0, 1, 0), P(1, 1, 0)],
                  [P(0, 1, 1), P(1, 1, 1), P(1, 1, 0), P(0, 1, 0)],
                  [P(0, 0, 0), P(1, 0, 0), P(1, 0, 1), P(0, 0, 1)],
                  [P(1, 0, 1), P(1, 0, 0), P(1, 1, 0), P(1, 1, 1)],
                  [P(0, 0, 0), P(0, 0, 1), P(0, 1, 1), P(0, 1, 0)]):
            self.quad(part, layer, f, tone)

    def frustum(self, part, layer, y0, y1, w0, d0, w1, d1, tone):
        """Column tapering from w0 x d0 at y0 to w1 x d1 at y1, on the y axis."""
        B = lambda sx, sz: (sx * w0 / 2, y0, sz * d0 / 2)
        T = lambda sx, sz: (sx * w1 / 2, y1, sz * d1 / 2)
        for a, b in (((-1, 1), (1, 1)), ((1, 1), (1, -1)), ((-1, -1), (-1, 1)), ((1, -1), (-1, -1))):
            self.quad(part, layer, [B(*a), B(*b), T(*b), T(*a)], tone)

    def _build(self, slope):
        self.box('stand', 0, (-0.8, 0, -0.5), (1.6, 0, 0), (0, 0.2, 0), (0, 0, 1.0), WOOD)
        self.frustum('stand', 1, 0.2, 1.45, 0.75, 0.55, 0.36, 0.3, WOOD_DARK)

        # The board, front edge low: u runs across it, v up the slope.
        u = (1, 0, 0)
        v = (0, math.sin(slope), -math.cos(slope))
        n = cross(u, v)
        W, L, TH = 2.15, 1.6, 0.16
        c0 = sub(sub((0, 1.75, 0.05), mul(u, W / 2)), mul(v, L / 2))
        self.box('board', 2, sub(c0, mul(n, TH)), mul(u, W), mul(v, L), mul(n, TH), WOOD)

        def on_board(a, b, du, dv, lift):
            o = add(add(add(c0, mul(u, a)), mul(v, b)), mul(n, lift))
            return [o, add(o, mul(u, du)), add(add(o, mul(u, du)), mul(v, dv)), add(o, mul(v, dv))]

        # A portrait page flush with the board's top edge, so the board shows
        # as a desk at its sides rather than a frame all round: framed
        # evenly, it reads as a monitor in its bezel.
        PW, PL = 1.25, 1.52
        px, py = (W - PW) / 2, 0.08
        self.quad('page', 3, on_board(px, py, PW, PL, 0.005), PAGE)
        self.quad('heading', 4, on_board(px + 0.17, py + PL - 0.38, 0.55, 0.14, 0.01), HEADING)
        for top, w in ((0.58, 0.9), (0.88, 0.7), (1.18, 0.9)):
            self.quad('text', 4, on_board(px + 0.17, py + PL - top - 0.11, w, 0.11, 0.01), TEXT)

        LH, LD = 0.2, 0.18
        self.box('ledge', 5, add(sub(c0, mul(v, LD * 0.3)), (-0.06, 0, 0)),
                 (W + 0.12, 0, 0), mul(n, LH), mul(v, -LD), WOOD_DARK)

    def fitted(self, size, margin):
        """Faces in painting order, mapped onto a size x size grid, y down."""
        pts = [p for f in self.faces for p in f[3]]
        minx, maxx = min(p[0] for p in pts), max(p[0] for p in pts)
        miny, maxy = min(p[1] for p in pts), max(p[1] for p in pts)
        s = (size - 2 * margin) / max(maxx - minx, maxy - miny)
        ox, oy = size / 2 - (minx + maxx) / 2 * s, size / 2 + (miny + maxy) / 2 * s
        for part, layer, depth, poly, tone, n in sorted(self.faces, key=lambda f: (f[1], f[2])):
            yield part, [(ox + x * s, oy - y * s) for x, y in poly], tone, n


def shade(tone, n):
    if isinstance(tone, str):
        return tone
    t = max(0.0, dot(n, norm(LIGHT)))
    t = 0.1 + 0.9 * t ** 1.3
    rgb = lambda c: [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    a, b = rgb(tone[0]), rgb(tone[1])
    return '#%02x%02x%02x' % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def header(size, args):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
            f'viewBox="0 0 {size} {size}">\n'
            f'  <!-- Generated by build-aux/icon/generate.py (yaw {args.yaw}, elev {args.elev}, '
            f'slope {args.slope}); edit the model there, not this file. See ICON.md. -->\n')


def colour_svg(model, args):
    out = [header(128, args)]
    for part, poly, tone, n in model.fitted(128, 8):
        fill = shade(tone, n)
        # A same-colour round stroke softens the corners; the page gets a
        # grey edge instead, or its top melts into a light background.
        edge = PAGE_EDGE if part == 'page' else fill
        d = ' '.join('%.1f,%.1f' % p for p in poly)
        out.append(f'  <polygon points="{d}" fill="{fill}" stroke="{edge}" '
                   'stroke-width="1" stroke-linejoin="round"/>\n')
    out.append('</svg>\n')
    return ''.join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--yaw', type=float, default=26, help='turn, degrees')
    ap.add_argument('--elev', type=float, default=28, help='camera height, degrees')
    ap.add_argument('--slope', type=float, default=45, help='board slope, degrees')
    ap.add_argument('--out', type=Path, default=OUT)
    args = ap.parse_args()
    model = Model(args.yaw, args.elev, args.slope)
    args.out.write_text(colour_svg(model, args))
    print(f'wrote {args.out}')


if __name__ == '__main__':
    main()
