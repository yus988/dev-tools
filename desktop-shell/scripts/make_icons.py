"""Draws the app icons: icons/<name>.png (512 px) and icons/<name>.ico (16-256 px).

A rounded square in one background colour with a white picture: fit-lab a caliper, adscope a waveform.
Change BG to recolour every icon, then run again (npm run icons) and rebuild the installers.

    uv run --no-project --with pillow python scripts/make_icons.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

BG = "#0f766e"          # the colour of the tool group (provisional); the only place to change it
FG = "#ffffff"
SIZE = 512
SS = 4                  # supersampling for smooth edges
OUT = Path(__file__).resolve().parent.parent / "icons"
ICO_SIZES = [16, 24, 32, 48, 64, 128, 256]


def canvas():
    n = SIZE * SS
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = round(n * 0.03)
    d.rounded_rectangle([m, m, n - m, n - m], radius=round(n * 0.22), fill=BG)
    return img, d, n


def s(v):
    """Coordinates are written for a 512 px icon."""
    return round(v * SS)


def caliper(d):
    # main beam (ruler) with tick marks cut out of it
    d.rounded_rectangle([s(96), s(150), s(420), s(206)], radius=s(10), fill=FG)
    for i, x in enumerate(range(176, 410, 24)):
        h = 26 if i % 2 == 0 else 16
        d.rectangle([s(x - 3), s(150), s(x + 3), s(150 + h)], fill=BG)
    # fixed jaw (left) and sliding jaw
    d.polygon([(s(96), s(150)), (s(152), s(150)), (s(152), s(380)), (s(124), s(410)), (s(96), s(380))], fill=FG)
    d.polygon([(s(222), s(190)), (s(290), s(190)), (s(290), s(240)), (s(262), s(240)), (s(262), s(352)),
               (s(238), s(380)), (s(222), s(352))], fill=FG)
    d.rounded_rectangle([s(214), s(132), s(300), s(224)], radius=s(12), outline=FG, width=s(14))
    # small upper jaws (inside measure)
    d.polygon([(s(110), s(150)), (s(140), s(150)), (s(140), s(104)), (s(126), s(90)), (s(110), s(104))], fill=FG)
    d.polygon([(s(236), s(132)), (s(262), s(132)), (s(262), s(104)), (s(250), s(92)), (s(236), s(104))], fill=FG)


def waveform(d):
    # faint grid of a scope screen
    for x in range(136, 400, 64):
        d.line([(s(x), s(120)), (s(x), s(392))], fill=(255, 255, 255, 90), width=s(4))
    for y in (188, 256, 324):
        d.line([(s(104), s(y)), (s(408), s(y))], fill=(255, 255, 255, 90), width=s(4))
    pts = []
    for i in range(0, 301):
        x = 104 + i
        t = i / 300
        y = 256 - 100 * math.sin(2 * math.pi * 1.5 * t) * (0.55 + 0.45 * math.cos(math.pi * (t - 0.5)))
        pts.append((s(x), s(y)))
    d.line(pts, fill=FG, width=s(26), joint="curve")
    for p in (pts[0], pts[-1]):
        r = s(13)
        d.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=FG)


PICTURES = {"fit-lab": caliper, "adscope": waveform}


def main():
    OUT.mkdir(exist_ok=True)
    for name, draw in PICTURES.items():
        img, d, n = canvas()
        draw(d)
        img = img.resize((SIZE, SIZE), Image.LANCZOS)
        img.save(OUT / f"{name}.png")
        img.save(OUT / f"{name}.ico", sizes=[(k, k) for k in ICO_SIZES])
        print(f"icons/{name}.png, icons/{name}.ico")


if __name__ == "__main__":
    main()
