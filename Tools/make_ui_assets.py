"""Generate World/Assets/Afterglow/UI/AfterglowIcons.png (DEV tool, needs Pillow).

A 640x512 monochrome atlas: 5 columns x 4 rows of 128 px glyphs, Lucide-style
(24 unit grid, 2 unit round stroke) so every icon stays crisp at 20-40 px in
VR. The sprite names and order below are the single source of truth; the
Unity builder slices the atlas with the same table (AfterglowUiAssets.cs).
"""
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

CELL, COLS, ROWS, SS = 128, 5, 4, 4
NAMES = ("play", "pause", "stop", "volume", "mute",
         "sun", "expand", "shrink", "pin", "retry",
         "cast", "settings", "close", "search", "prev",
         "next", "home", "hand", "plus", "minus")
K = CELL * SS / 24.0
W = 2.0 * K


def arc(cx, cy, r, a0, a1, n=48):
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


class Glyph:
    def __init__(self):
        self.im = Image.new("L", (CELL * SS, CELL * SS), 0)
        self.d = ImageDraw.Draw(self.im)

    def line(self, pts, width=2.0, close=False):
        pts = [(x * K, y * K) for x, y in pts]
        if close:
            pts = pts + [pts[0]]
        w = width * K
        self.d.line(pts, fill=255, width=int(round(w)), joint="curve")
        for x, y in (pts if not close else pts[:-1]):
            self.d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)
        if not close:
            for x, y in (pts[0], pts[-1]):
                self.d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)

    def fill(self, pts):
        self.d.polygon([(x * K, y * K) for x, y in pts], fill=255)

    def circle(self, cx, cy, r, fill=False, width=2.0):
        if fill:
            self.d.ellipse(((cx - r) * K, (cy - r) * K, (cx + r) * K, (cy + r) * K), fill=255)
        else:
            self.line(arc(cx, cy, r, 0, 360, 72), width)

    def erase_circle(self, cx, cy, r):
        self.d.ellipse(((cx - r) * K, (cy - r) * K, (cx + r) * K, (cy + r) * K), fill=0)

    def rrect(self, x0, y0, x1, y1, r):
        self.d.rounded_rectangle((x0 * K, y0 * K, x1 * K, y1 * K), radius=r * K, fill=255)

    def done(self):
        return self.im.resize((CELL, CELL), Image.LANCZOS)


def speaker(g):
    pts = [(11, 5), (6, 9), (2.5, 9), (2.5, 15), (6, 15), (11, 19)]
    g.line(pts, close=True)


def draw(name):
    g = Glyph()
    if name == "play":
        tri = [(7, 4), (19.5, 12), (7, 20)]
        g.fill(tri); g.line(tri, 1.6, close=True)
    elif name == "pause":
        g.rrect(5.5, 4, 10, 20, 1.6); g.rrect(14, 4, 18.5, 20, 1.6)
    elif name == "stop":
        g.rrect(5.5, 5.5, 18.5, 18.5, 2.2)
    elif name == "volume":
        speaker(g)
        g.line(arc(11, 12, 5.2, -45, 45), 2); g.line(arc(11, 12, 9.2, -45, 45), 2)
    elif name == "mute":
        speaker(g)
        g.line([(16, 9), (22, 15)]); g.line([(22, 9), (16, 15)])
    elif name == "sun":
        g.circle(12, 12, 4)
        for i in range(8):
            a = math.radians(i * 45)
            g.line([(12 + 8 * math.cos(a), 12 + 8 * math.sin(a)),
                    (12 + 10.2 * math.cos(a), 12 + 10.2 * math.sin(a))])
    elif name == "expand":
        for pts in ([(3, 9), (3, 3), (9, 3)], [(15, 3), (21, 3), (21, 9)],
                    [(21, 15), (21, 21), (15, 21)], [(9, 21), (3, 21), (3, 15)]):
            g.line(pts)
    elif name == "shrink":
        for pts in ([(9, 3), (9, 9), (3, 9)], [(15, 3), (15, 9), (21, 9)],
                    [(21, 15), (15, 15), (15, 21)], [(3, 15), (9, 15), (9, 21)]):
            g.line(pts)
    elif name == "pin":
        body = [(12, 22)] + arc(12, 10, 8, 130, 410, 60) + [(12, 22)]
        g.line(body)
        g.circle(12, 10, 3)
    elif name == "retry":
        g.line(arc(12, 12, 9, 0, 315, 64) + [(21, 8)])
        g.line([(21, 3), (21, 8), (16, 8)])
    elif name == "cast":
        g.line([(2, 8), (2, 4), (22, 4), (22, 20), (14, 20)])
        g.line(arc(2, 20, 8, -90, 0, 24)); g.line(arc(2, 20, 4, -90, 0, 16))
        g.circle(2, 20, 1.2, fill=True)
    elif name == "settings":
        for y, cx in ((6, 8), (12, 16), (18, 10)):
            g.line([(3, y), (cx - 2.4, y)]); g.line([(cx + 2.4, y), (21, y)])
            g.circle(cx, y, 2.4)
    elif name == "close":
        g.line([(6, 6), (18, 18)]); g.line([(18, 6), (6, 18)])
    elif name == "search":
        g.circle(11, 11, 7); g.line([(16.2, 16.2), (21, 21)])
    elif name == "prev":
        g.line([(15, 5), (8, 12), (15, 19)])
    elif name == "next":
        g.line([(9, 5), (16, 12), (9, 19)])
    elif name == "home":
        g.line([(3, 11), (12, 3), (21, 11)])
        g.line([(5.5, 9.5), (5.5, 21), (18.5, 21), (18.5, 9.5)])
        g.line([(10, 21), (10, 14.5), (14, 14.5), (14, 21)])
    elif name == "hand":
        for x, top in ((8, 6), (11.7, 3.5), (15.4, 5), (19, 8.5)):
            g.line([(x, top), (x, 12.5)])
        g.line([(4.5, 11), (8, 15.5)])
        g.line([(19, 12.5), (19, 16)] + arc(14, 16, 5, 0, 90, 12) + [(11, 21)] +
               arc(10.5, 17.5, 3.5, 90, 150, 8))
    elif name == "plus":
        g.line([(12, 5), (12, 19)]); g.line([(5, 12), (19, 12)])
    elif name == "minus":
        g.line([(5, 12), (19, 12)])
    else:
        raise SystemExit("unknown glyph " + name)
    return g.done()


def main(out):
    atlas = Image.new("RGBA", (CELL * COLS, CELL * ROWS), (255, 255, 255, 0))
    for i, name in enumerate(NAMES):
        mask = draw(name)
        tile = Image.new("RGBA", (CELL, CELL), (255, 255, 255, 0))
        tile.putalpha(mask)
        atlas.paste(tile, ((i % COLS) * CELL, (i // COLS) * CELL))
    atlas.save(out, optimize=True)
    print("wrote", out, atlas.size, len(NAMES), "glyphs")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else root / "World/Assets/Afterglow/UI/AfterglowIcons.png")
