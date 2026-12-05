"""Draws the Izaton icon (a bold "Z" with a spark on a warm orange-to-magenta tile) at any size.
Deliberately unlike the blue Padthru controller icon, so the two apps are easy to tell apart.

    python tools/make_icon.py
writes tv/icon.png (512 px), pc/assets/padthru.png (256 px) and pc/assets/padthru.ico.
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def draw(size):
    s = size / 512.0
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # background tile: diagonal gradient, orange (top left) to magenta (bottom right)
    a, b = (255, 140, 26), (214, 24, 120)
    tile = Image.new("RGBA", (size, size))
    td = ImageDraw.Draw(tile)
    for i in range(2 * size):
        t = i / max(2 * size - 2, 1)
        c = tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3)) + (255,)
        td.line([(i, 0), (0, i)], fill=c)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=int(112 * s), fill=255)
    img.paste(tile, (0, 0), mask)

    fg = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(fg)
    white = (255, 255, 255, 255)
    # bold "Z": top bar, diagonal, bottom bar
    d.polygon([(120 * s, 112 * s), (392 * s, 112 * s), (392 * s, 176 * s), (120 * s, 176 * s)], fill=white)
    d.polygon([(318 * s, 176 * s), (392 * s, 176 * s), (194 * s, 336 * s), (120 * s, 336 * s)], fill=white)
    d.polygon([(120 * s, 336 * s), (392 * s, 336 * s), (392 * s, 400 * s), (120 * s, 400 * s)], fill=white)
    # spark: a small four-point star at the top right
    cx, cy, r, w = 418, 86, 46, 12
    d.polygon([((cx) * s, (cy - r) * s), ((cx + w) * s, (cy - w) * s), ((cx + r) * s, cy * s), ((cx + w) * s, (cy + w) * s),
               (cx * s, (cy + r) * s), ((cx - w) * s, (cy + w) * s), ((cx - r) * s, cy * s), ((cx - w) * s, (cy - w) * s)],
              fill=white)
    # underline dots: keyboard / mouse / headset / mic, the four things Izaton adds
    for i in range(4):
        x = 168 + i * 58
        d.ellipse(((x - 14) * s, (438 - 14) * s, (x + 14) * s, (438 + 14) * s), fill=(255, 255, 255, 200))
    img.alpha_composite(fg)
    return img


def main():
    os.makedirs(os.path.join(ROOT, "pc", "assets"), exist_ok=True)
    draw(512).save(os.path.join(ROOT, "tv", "icon.png"))
    draw(256).save(os.path.join(ROOT, "pc", "assets", "padthru.png"))
    big = draw(256)
    big.save(os.path.join(ROOT, "pc", "assets", "padthru.ico"),
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icons written")


if __name__ == "__main__":
    main()
