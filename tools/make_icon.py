"""Draws the Izaton icon (a TV outline with a yellow "IZ" on a purple tile) at any size.
Deliberately unlike the blue Padthru controller icon, so the two apps are easy to tell apart.
Uses plain shapes only (no font files), so it renders the same on every machine.

    python tools/make_icon.py
writes tv/icon.png (512 px), pc/assets/padthru.png (256 px) and pc/assets/padthru.ico.
"""
import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def draw(size):
    # draw at 4x and scale down for smooth edges
    big = size * 4
    s = big / 512.0
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    # background tile: diagonal gradient, violet (top left) to deep purple (bottom right)
    a, b = (124, 58, 237), (30, 16, 72)
    tile = Image.new("RGBA", (big, big))
    td = ImageDraw.Draw(tile)
    for i in range(2 * big):
        t = i / max(2 * big - 2, 1)
        c = tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3)) + (255,)
        td.line([(i, 0), (0, i)], fill=c)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=int(112 * s), fill=255)
    img.paste(tile, (0, 0), mask)

    d = ImageDraw.Draw(img)
    white = (255, 255, 255, 255)
    yellow = (250, 204, 21, 255)
    # TV: screen frame and stand
    d.rounded_rectangle((80 * s, 116 * s, 432 * s, 356 * s), radius=int(32 * s), outline=white, width=int(28 * s))
    d.rounded_rectangle((200 * s, 380 * s, 312 * s, 404 * s), radius=int(12 * s), fill=white)
    # "IZ" inside the screen
    d.rectangle((150 * s, 170 * s, 190 * s, 302 * s), fill=yellow)                       # I
    d.rectangle((218 * s, 170 * s, 362 * s, 204 * s), fill=yellow)                       # Z top
    d.polygon([(312 * s, 204 * s), (362 * s, 204 * s), (268 * s, 268 * s), (218 * s, 268 * s)], fill=yellow)
    d.rectangle((218 * s, 268 * s, 362 * s, 302 * s), fill=yellow)                       # Z bottom
    return img.resize((size, size), Image.LANCZOS)


def main():
    os.makedirs(os.path.join(ROOT, "pc", "assets"), exist_ok=True)
    draw(512).save(os.path.join(ROOT, "tv", "icon.png"))
    draw(256).save(os.path.join(ROOT, "pc", "assets", "padthru.png"))
    draw(256).save(os.path.join(ROOT, "pc", "assets", "padthru.ico"),
                   sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icons written")


if __name__ == "__main__":
    main()
