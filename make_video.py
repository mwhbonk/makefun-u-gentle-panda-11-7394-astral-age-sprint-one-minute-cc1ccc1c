"""Astral Age Sprint: One Minute of Star Magic -- video generator.

Builds the whole entry from nothing but code, on the builder's own
machine: a 60-second vertical (1080x1920, 24 fps) 80s New Age space
magic fantasy pilot, plus its original synth-pad soundtrack, plus
the 8-still contact sheet the judge sees.

Everything visual is drawn procedurally (numpy gradients, PIL
shapes, seeded starfields, glow layers). No downloaded images, no
stock footage, no borrowed music, no real people, no existing
characters. The hooded traveller -- one original silhouette, deep
violet cloak, cyan rim light, glowing orb staff -- opens shot 1 on
the ridge and returns to the same ridge for the finale in shot 8.

Usage:
    python3 make_video.py            # full 60 s render + audio + sheet
    python3 make_video.py --test     # 8 s test (1 s per shot) + sheet

Outputs (repo root): video.mp4, audio.wav, keyframes.jpg.
The sheet is made with the EXACT ffmpeg/ffprobe commands from the
bounty rules (8 stills at (i+0.5)*D/8, tiled 4x2, 1004x886).
"""

import math
import os
import random
import struct
import subprocess
import sys
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

W, H = 1080, 1920
FPS = 24
DUR = 60.0
SHOT_LEN = DUR / 8.0
NFRAMES = int(FPS * DUR)
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- helpers

def lerp(a, b, t):
    return a + (b - a) * t


def clamp(v, lo=0, hi=255):
    return max(lo, min(hi, int(v)))


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(c1, c2, t):
    return tuple(clamp(lerp(a, b, t)) for a, b in zip(c1, c2))


def vgrad(w, h, stops):
    """Vertical gradient through a list of (pos, hex) stops -> RGB image."""
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
    arr = np.zeros((h, w, 3), dtype=np.float32)
    cols = [hex2rgb(c) for _, c in stops]
    pos = [p for p, _ in stops]
    for ch in range(3):
        vals = [c[ch] for c in cols]
        arr[:, :, ch] = np.interp(ys, pos, vals)[:, None]
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def nebula_layer(w, h, seed, blobs, palette):
    """Soft cloudy nebula: low-res blobs, blurred, scaled up. RGBA."""
    rng = random.Random(seed)
    small = Image.new("RGBA", (w // 4, h // 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(small)
    for _ in range(blobs):
        x = rng.uniform(0, small.width)
        y = rng.uniform(0, small.height)
        r = rng.uniform(30, 130)
        col = rng.choice(palette)
        a = rng.randint(28, 70)
        d.ellipse([x - r, y - r * 0.7, x + r, y + r * 0.7],
                  fill=col + (a,))
    small = small.filter(ImageFilter.GaussianBlur(18))
    return small.resize((w, h), Image.BICUBIC)


def glow_spot(layer, cx, cy, r, color, alpha=140):
    """Radial glow: concentric circles, fading out. layer is RGBA."""
    d = ImageDraw.Draw(layer)
    steps = 14
    for i in range(steps, 0, -1):
        rr = r * i / steps
        a = int(alpha * (1 - i / steps) ** 1.6)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr],
                  fill=color + (a,))


def starfield(seed, n, x0, x1, y0, y1):
    rng = random.Random(seed)
    stars = []
    for _ in range(n):
        stars.append((rng.uniform(x0, x1), rng.uniform(y0, y1),
                      rng.uniform(0.7, 2.6), rng.uniform(0, 6.28),
                      rng.uniform(0.4, 1.6),
                      rng.choice([(255, 255, 255), (200, 230, 255),
                                  (255, 220, 240), (255, 240, 200)])))
    return stars


def draw_stars(d, stars, t, base_alpha=255):
    for x, y, r, ph, sp, col in stars:
        tw = 0.55 + 0.45 * math.sin(t * sp + ph)
        a = int(base_alpha * tw)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col + (a,))
        if r > 1.9:
            d.line([x - r * 2.4, y, x + r * 2.4, y], fill=col + (a // 3,),
                   width=1)
            d.line([x, y - r * 2.4, x, y + r * 2.4], fill=col + (a // 3,),
                   width=1)


def draw_sun(d, cx, cy, r, t, top="#ffd76a", mid="#ff7ab8", bot="#b14bff"):
    """Striped synthwave sun: gradient disc with widening gaps low down."""
    pulse = 1.0 + 0.012 * math.sin(t * 0.9)
    rr = r * pulse
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dl = ImageDraw.Draw(layer)
    n = 48
    for i in range(n):
        yy0 = cy - rr + 2 * rr * i / n
        yy1 = cy - rr + 2 * rr * (i + 1) / n
        frac = i / n
        col = mix(hex2rgb(top), hex2rgb(mid), min(1.0, frac * 1.6))
        col = mix(col, hex2rgb(bot), max(0.0, (frac - 0.55) / 0.45))
        dl.rectangle([cx - rr, yy0, cx + rr, yy1], fill=col + (255,))
    mask = Image.new("L", (W, H), 0)
    dm = ImageDraw.Draw(mask)
    dm.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=255)
    # horizontal slits, wider toward the bottom half
    ds = ImageDraw.Draw(layer)
    y = cy + rr * 0.05
    gap = 3
    while y < cy + rr:
        ds.rectangle([cx - rr - 2, y, cx + rr + 2, y + gap], fill=(0, 0, 0, 255))
        y += gap + 26
        gap = int(gap * 1.45) + 2
    layer.putalpha(Image.composite(layer.split()[3], Image.new("L", (W, H), 0), mask))
    d._image.paste(Image.alpha_composite(d._image.convert("RGBA"), layer),
                   (0, 0))


def draw_sigil(d, cx, cy, r, t, color=(140, 240, 255), rot=0.0):
    """Concentric rune rings: outer ticks, inner triangles, core glow."""
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, cx, cy, r * 1.15, (120, 80, 255), 60)
    d._image.paste(Image.alpha_composite(d._image.convert("RGBA"), glow), (0, 0))
    for rr, wd, al in ((r, 5, 220), (r * 0.78, 3, 180), (r * 0.55, 3, 200)):
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr],
                  outline=color + (al,), width=wd)
    n = 24
    for i in range(n):
        a = rot + 2 * math.pi * i / n
        x0 = cx + r * 0.92 * math.cos(a)
        y0 = cy + r * 0.92 * math.sin(a)
        x1 = cx + r * 1.06 * math.cos(a)
        y1 = cy + r * 1.06 * math.sin(a)
        d.line([x0, y0, x1, y1], fill=color + (200,), width=4)
    for k in range(3):
        a = rot * 1.7 + k * 2 * math.pi / 3
        pts = []
        for j in range(3):
            aa = a + j * 2 * math.pi / 3
            pts.append((cx + r * 0.42 * math.cos(aa),
                        cy + r * 0.42 * math.sin(aa)))
        d.polygon(pts, outline=(255, 220, 150, 230), width=3)
    d.ellipse([cx - r * 0.16, cy - r * 0.16, cx + r * 0.16, cy + r * 0.16],
              fill=(255, 240, 190, 235))


def draw_traveller(d, cx, base_y, s, t, raise_orb=0.0, lean=0.0):
    """The hooded traveller: one original silhouette.

    Deep violet cloak, cyan rim light, black hood void with two
    glowing eyes, staff topped by a bright orb. `s` is height in px.
    `raise_orb` 0..1 lifts the staff arm; `lean` tilts the cloak.
    """
    bob = 4 * s / 600 * math.sin(t * 1.4)
    top = base_y - s + bob
    hip = base_y - s * 0.42 + bob
    sh = s * 0.16  # shoulder half-width
    hem = s * 0.30
    lx = lean * s * 0.06
    cloak = [(cx - sh + lx * 0.4, top + s * 0.16),
             (cx + sh + lx * 0.4, top + s * 0.16),
             (cx + hem * 0.62 + lx, base_y),
             (cx - hem + lx * 0.3, base_y + 6),
             (cx - hem * 0.85 + lx * 0.2, hip),
             (cx - sh * 0.9 + lx * 0.3, top + s * 0.30)]
    # soft glow behind the figure
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, cx, top + s * 0.45, s * 0.55, (90, 60, 200), 46)
    d._image.paste(Image.alpha_composite(d._image.convert("RGBA"), glow), (0, 0))
    d.polygon(cloak, fill=(16, 8, 42, 255))
    d.line(cloak + [cloak[0]], fill=(120, 235, 255, 235), width=4)
    # gold sash at the hip, so the cloak reads as a figure, not a tower
    sy = hip + s * 0.03
    d.line([cx - hem * 0.82 + lx * 0.25, sy, cx + hem * 0.60 + lx, sy],
           fill=(255, 205, 110, 170), width=5)
    # hood: pointed cowl over a black face void
    hood = [(cx - s * 0.115 + lx * 0.4, top + s * 0.17),
            (cx + lx * 0.4, top - s * 0.015),
            (cx + s * 0.115 + lx * 0.4, top + s * 0.17),
            (cx + s * 0.085 + lx * 0.4, top + s * 0.10),
            (cx - s * 0.085 + lx * 0.4, top + s * 0.10)]
    d.polygon(hood, fill=(22, 10, 52, 255))
    d.line(hood + [hood[0]], fill=(120, 235, 255, 220), width=3)
    fx, fy = cx + lx * 0.4, top + s * 0.085
    d.ellipse([fx - s * 0.052, fy - s * 0.030, fx + s * 0.052, fy + s * 0.030],
              fill=(2, 2, 8, 255))
    for dx in (-s * 0.024, s * 0.024):
        d.ellipse([fx + dx - 3, fy - 3, fx + dx + 3, fy + 3],
                  fill=(150, 245, 255, 255))
    # staff + orb, on the figure's right; arm rises with raise_orb
    sx = cx + sh * 1.25 + lx * 0.5
    oy = top + s * (0.30 - 0.34 * raise_orb)
    d.line([sx, base_y - 4, sx, oy], fill=(200, 170, 120, 255), width=6)
    og = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(og, sx, oy, s * 0.16, (255, 210, 110), 150)
    d._image.paste(Image.alpha_composite(d._image.convert("RGBA"), og), (0, 0))
    d.ellipse([sx - s * 0.045, oy - s * 0.045, sx + s * 0.045, oy + s * 0.045],
              fill=(255, 236, 170, 255))
    d.ellipse([sx - s * 0.02, oy - s * 0.02, sx + s * 0.02, oy + s * 0.02],
              fill=(255, 255, 255, 255))


def draw_grid(d, horizon, vp_x, t, color=(90, 220, 255), speed=1.0):
    """Perspective chrome grid floor, scrolling toward the viewer."""
    for i in range(-9, 10):
        x_bottom = vp_x + i * 150
        d.line([vp_x + i * 22, horizon, x_bottom, H],
               fill=color + (150,), width=3)
    z = (t * 90 * speed) % 130
    y = horizon + 26 + z
    while y < H:
        wdt = int(2 + (y - horizon) / (H - horizon) * 4)
        d.line([0, y, W, y], fill=color + (120,), width=wdt)
        y += int(60 + (y - horizon) * 0.55)


def ridge(d, y_base, amp, seed, color=(10, 6, 26)):
    rng = random.Random(seed)
    pts = [(0, H)]
    x = 0
    while x <= W:
        pts.append((x, y_base + rng.uniform(-amp, amp)))
        x += 90
    pts.append((W, H))
    d.polygon(pts, fill=color + (255,))


# ---------------------------------------------------------------- shots
# Each shot returns a fresh full frame for local time tl in [0, 7.5)
# and global time tg. Static layers are cached per shot.

_cache = {}


def base_sky(stops, neb_seed, neb_blobs, neb_palette, stars_seed, nstars,
             sy1=0, sy2=1100):
    key = ("sky", tuple(stops), neb_seed)
    if key in _cache:
        return _cache[key]
    img = vgrad(W, H, stops)
    img.paste(Image.alpha_composite(
        img.convert("RGBA"),
        nebula_layer(W, H, neb_seed, neb_blobs, neb_palette)), (0, 0))
    _cache[key] = (img, starfield(stars_seed, nstars, 0, W, sy1, sy2))
    return _cache[key]


def shot0(tl, tg):
    img, stars = base_sky([(0.0, "#0a0620"), (0.45, "#2a1050"),
                           (0.75, "#6b1e6e"), (1.0, "#160a2e")],
                          101, 14, [(255, 90, 180), (120, 80, 255),
                                    (255, 140, 90)], 201, 260)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    draw_sun(d, W // 2, 880, 330 + 26 * math.sin(tl * 0.35), tg)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, W // 2, 880, 520, (255, 110, 190), 60)
    img.paste(Image.alpha_composite(img.convert("RGBA"), glow), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    ridge(d, 1560, 60, 7)
    draw_traveller(d, W // 2, 1560, 560, tg, raise_orb=0.15, lean=0.1)
    return img


def shot1(tl, tg):
    img, stars = base_sky([(0.0, "#070418"), (0.5, "#1c0f45"),
                           (0.8, "#3d1660"), (1.0, "#0c0620")],
                          202, 12, [(255, 100, 170), (90, 200, 255)], 202, 300)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    # two moons
    for mx, my, mr, col in ((830, 300, 64, (235, 240, 255)),
                            (210, 210, 34, (255, 220, 180))):
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        glow_spot(glow, mx, my, mr * 2.4, col, 90)
        img.paste(Image.alpha_composite(img.convert("RGBA"), glow), (0, 0))
        d = ImageDraw.Draw(img, "RGBA")
        d.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=col + (255,))
        d.ellipse([mx - mr * 0.55, my - mr * 0.3, mx - mr * 0.1, my + mr * 0.1],
                  fill=(200, 200, 220, 255))
    # floating chrome tetrahedron + rings
    cx, cy = 540, 700 + 24 * math.sin(tl * 0.5)
    pts = [(cx, cy - 190), (cx - 165, cy + 120), (cx + 165, cy + 120)]
    d.polygon(pts, fill=(150, 160, 200, 255))
    d.polygon([(cx, cy - 190), (cx - 165, cy + 120), (cx, cy + 120)],
              fill=(210, 220, 245, 255))
    d.polygon([(cx, cy - 190), (cx, cy + 120), (cx + 165, cy + 120)],
              fill=(90, 95, 140, 255))
    d.line(pts + [pts[0]], fill=(220, 245, 255, 255), width=5)
    d.line([cx, cy - 190, cx, cy + 120], fill=(240, 250, 255, 255), width=4)
    for k, rr in enumerate((250, 330)):
        a = tl * 0.25 + k
        rx = rr * (0.55 + 0.45 * abs(math.sin(a)))
        d.ellipse([cx - rx, cy - 40, cx + rx, cy + 40],
                  outline=(140, 235, 255, 200), width=5)
    draw_grid(d, 1180, W // 2, tl, speed=1.0)
    draw_traveller(d, 300 + 26 * tl, 1500, 430, tg, raise_orb=0.1, lean=0.25)
    return img


def shot2(tl, tg):
    img, stars = base_sky([(0.0, "#0b0424"), (0.5, "#2c0f55"),
                           (1.0, "#120826")],
                          303, 16, [(255, 110, 190), (120, 90, 255),
                                    (90, 220, 255)], 203, 240)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    draw_sigil(d, W // 2, 780, 330 + 14 * math.sin(tl * 0.6), tg,
               rot=tl * 0.12)
    # orbiting light motes
    for k in range(9):
        a = tl * 0.5 + k * 2 * math.pi / 9
        mx = W // 2 + 430 * math.cos(a)
        my = 780 + 300 * math.sin(a)
        d.ellipse([mx - 7, my - 7, mx + 7, my + 7], fill=(255, 220, 150, 230))
    draw_traveller(d, W // 2, 1620, 620, tg, raise_orb=0.85, lean=0.0)
    ridge(d, 1700, 40, 8)
    return img


def shot3(tl, tg):
    img, stars = base_sky([(0.0, "#05030f"), (0.45, "#160a3d"),
                           (0.8, "#4a1468"), (1.0, "#0a0518")],
                          404, 15, [(255, 100, 180), (100, 140, 255)], 204, 320)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    # giant portal ring
    cx, cy, r = W // 2, 820, 430
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, cx, cy, r * 1.5, (150, 90, 255), 70)
    img.paste(Image.alpha_composite(img.convert("RGBA"), glow), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    neb = nebula_layer(W, H, 405, 10, [(255, 120, 200), (90, 220, 255)])
    circ = Image.new("L", (W, H), 0)
    ImageDraw.Draw(circ).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    img.paste(Image.composite(neb.convert("RGB"), img, circ), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    for rr, wd, al in ((r, 14, 255), (r * 0.86, 5, 200), (r * 1.12, 4, 160)):
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr],
                  outline=(190, 240, 255, al), width=wd)
    for k in range(12):
        a = tl * 0.2 + k * math.pi / 6
        x0 = cx + r * 1.12 * math.cos(a)
        y0 = cy + r * 1.12 * math.sin(a)
        x1 = cx + r * 1.24 * math.cos(a)
        y1 = cy + r * 1.24 * math.sin(a)
        d.line([x0, y0, x1, y1], fill=(190, 240, 255, 220), width=6)
    # floating shards
    rng = random.Random(406)
    for _ in range(10):
        sx, sy = rng.uniform(80, 1000), rng.uniform(200, 1500)
        s2 = rng.uniform(14, 44)
        d.polygon([(sx, sy - s2), (sx + s2 * 0.7, sy + s2 * 0.5),
                   (sx - s2 * 0.7, sy + s2 * 0.5)],
                  fill=(180, 190, 230, 200),
                  outline=(220, 245, 255, 255))
    draw_traveller(d, W // 2, 1560, 500, tg, raise_orb=0.3, lean=0.05)
    ridge(d, 1640, 50, 9)
    return img


def shot4(tl, tg):
    img, stars = base_sky([(0.0, "#08031c"), (0.5, "#241052"),
                           (0.85, "#7a2060"), (1.0, "#100722")],
                          505, 14, [(255, 120, 190), (110, 220, 255)], 205, 300)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    # aurora bands
    aur = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    da = ImageDraw.Draw(aur)
    for k, col in enumerate(((90, 255, 200), (255, 110, 200), (140, 160, 255))):
        pts = []
        for x in range(0, W + 40, 40):
            y = 420 + k * 130 + 70 * math.sin(x / 260.0 + tl * 0.4 + k * 2)
            pts.append((x, y))
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            da.line([x0, y0, x1, y1], fill=col + (95,), width=64)
    aur = aur.filter(ImageFilter.GaussianBlur(14))
    img.paste(Image.alpha_composite(img.convert("RGBA"), aur), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    # glowing bridge deck: two rails converging to the horizon, cross planks
    d.line([140, H, 500, 1150], fill=(150, 235, 255, 230), width=8)
    d.line([940, H, 580, 1150], fill=(150, 235, 255, 230), width=8)
    for k in range(9):
        f = k / 8.0
        y = int(lerp(1150, H, f * f))
        x0 = int(lerp(500, 140, f * f))
        x1 = int(lerp(580, 940, f * f))
        d.line([x0, y, x1, y], fill=(150, 235, 255, 200), width=5)
    # star sea below the deck: scattered glints
    rng = random.Random(506)
    for _ in range(90):
        gx = rng.uniform(0, W)
        gy = rng.uniform(1350, 1900)
        gr = rng.uniform(1, 3)
        d.ellipse([gx - gr, gy - gr, gx + gr, gy + gr],
                  fill=(200, 235, 255, rng.randint(60, 180)))
    # planet rising
    px, py, pr = 800, 330, 120
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, px, py, pr * 2.2, (255, 150, 120), 80)
    img.paste(Image.alpha_composite(img.convert("RGBA"), glow), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(255, 190, 150, 255))
    d.ellipse([px - pr - 30, py - 26, px + pr + 30, py + 26],
              outline=(255, 230, 200, 200), width=6)
    draw_traveller(d, 520 + 10 * tl, 1330, 460, tg, raise_orb=0.2, lean=0.3)
    return img


def shot5(tl, tg):
    img, stars = base_sky([(0.0, "#0a0522"), (0.5, "#33135c"),
                           (0.8, "#8a2a6d"), (1.0, "#140826")],
                          606, 13, [(255, 110, 190), (130, 200, 255)], 206, 280)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    # crystal spires with neon edges
    rng = random.Random(607)
    bases = sorted(rng.uniform(60, 1020) for _ in range(7))
    for bx in bases:
        hgt = rng.uniform(500, 1050)
        wd = rng.uniform(70, 150)
        top = 1650 - hgt
        d.polygon([(bx - wd, 1650), (bx, top), (bx + wd, 1650)],
                  fill=(120, 130, 190, 255))
        d.polygon([(bx - wd, 1650), (bx, top), (bx, 1650)],
                  fill=(190, 200, 240, 255))
        d.line([(bx - wd, 1650), (bx, top), (bx + wd, 1650)],
               fill=(150, 240, 255, 230), width=4)
        d.line([bx, top, bx, 1650], fill=(255, 150, 220, 170), width=3)
    # small floating sigils
    for k in range(3):
        sx = 220 + k * 320
        sy = 480 + 60 * math.sin(tl * 0.7 + k * 2.1)
        d.ellipse([sx - 52, sy - 52, sx + 52, sy + 52],
                  outline=(150, 240, 255, 200), width=4)
        d.ellipse([sx - 8, sy - 8, sx + 8, sy + 8], fill=(255, 220, 150, 230))
    draw_traveller(d, W // 2, 1700, 470, tg, raise_orb=0.25, lean=-0.08)
    return img


def shot6(tl, tg):
    img, stars = base_sky([(0.0, "#060218"), (0.5, "#1a0e48"),
                           (0.8, "#5c1d68"), (1.0, "#0d061f")],
                          707, 14, [(255, 110, 180), (140, 200, 255)], 207, 300)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    # giant ringed planet-moon
    cx, cy, r = 540, 640, 300
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, cx, cy, r * 1.6, (200, 220, 255), 80)
    img.paste(Image.alpha_composite(img.convert("RGBA"), glow), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(225, 232, 250, 255))
    rng = random.Random(708)
    for _ in range(9):
        mx = cx + rng.uniform(-r * 0.7, r * 0.7)
        my = cy + rng.uniform(-r * 0.7, r * 0.7)
        mr = rng.uniform(12, 42)
        d.ellipse([mx - mr, my - mr, mx + mr, my + mr],
                  fill=(195, 205, 225, 255))
    d.ellipse([cx - r - 130, cy - 40, cx + r + 130, cy + 40],
              outline=(255, 220, 170, 210), width=8)
    # constellation lines
    cons = [(150, 250), (330, 180), (520, 260), (700, 170), (900, 270)]
    for (x0, y0), (x1, y1) in zip(cons, cons[1:]):
        d.line([x0, y0, x1, y1], fill=(180, 230, 255, 150), width=3)
    for x, y in cons:
        d.ellipse([x - 6, y - 6, x + 6, y + 6], fill=(255, 255, 255, 240))
    ridge(d, 1520, 70, 10)
    draw_traveller(d, W // 2, 1520, 540, tg, raise_orb=0.95, lean=0.0)
    return img


def shot7(tl, tg):
    # Finale: the same ridge as shot 1, brighter -- the traveller returns.
    img, stars = base_sky([(0.0, "#0d0726"), (0.45, "#33135e"),
                           (0.75, "#8a2a7d"), (1.0, "#1a0a30")],
                          808, 18, [(255, 120, 200), (130, 220, 255),
                                    (255, 220, 150)], 208, 320)
    img = img.copy()
    d = ImageDraw.Draw(img, "RGBA")
    draw_stars(d, stars, tg)
    draw_sun(d, W // 2, 880, 350 + 20 * math.sin(tl * 0.4), tg)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow_spot(glow, W // 2, 880, 560, (255, 130, 200), 70)
    glow_spot(glow, W // 2, 900, 300, (255, 220, 150), 90)
    img.paste(Image.alpha_composite(img.convert("RGBA"), glow), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    # rising light motes
    rng = random.Random(809)
    for _ in range(26):
        mx = rng.uniform(60, 1020)
        my = 1650 - ((rng.uniform(0, 900) + tl * 60) % 900)
        mr = rng.uniform(3, 9)
        d.ellipse([mx - mr, my - mr, mx + mr, my + mr],
                  fill=(255, 230, 170, 200))
    # soft beams from the raised orb (same spot as the staff orb: the
    # traveller stands at cx=W/2, height 560, staff x = cx + 0.16*560*1.25)
    ox = W // 2 + 112
    oy = 1560 - 560 - 22 + 4 * math.sin(tg * 1.4)
    beams = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    db = ImageDraw.Draw(beams)
    for ang in (-38, -18, 0, 18, 38):
        rad = math.radians(ang - 90)
        x1 = ox + 900 * math.cos(rad)
        y1 = oy + 900 * math.sin(rad)
        db.line([ox, oy, x1, y1], fill=(255, 240, 190, 110), width=16)
    beams = beams.filter(ImageFilter.GaussianBlur(10))
    img.paste(Image.alpha_composite(img.convert("RGBA"), beams), (0, 0))
    d = ImageDraw.Draw(img, "RGBA")
    ridge(d, 1560, 60, 7)
    draw_traveller(d, W // 2, 1560, 560, tg, raise_orb=1.0, lean=0.0)
    return img


SHOTS = [shot0, shot1, shot2, shot3, shot4, shot5, shot6, shot7]


def frame_at(fi):
    tg = fi / FPS
    si = min(7, int(tg // SHOT_LEN))
    tl = tg - si * SHOT_LEN
    return SHOTS[si](tl, tg).convert("RGB")


# ---------------------------------------------------------------- audio

def synth_audio(path, dur=DUR, sr=44100):
    """Original synth-pad soundtrack: four slow chords, detuned saws
    built from sine stacks, a soft bell arpeggio, no samples."""
    rng = random.Random(99)
    # chords: Am9, Fmaj7, Cmaj7, G6 -- 15 s each
    chords = [
        [110.00, 130.81, 164.81, 246.94, 329.63],
        [87.31, 130.81, 174.61, 220.00, 261.63],
        [130.81, 164.81, 196.00, 246.94, 329.63],
        [98.00, 146.83, 196.00, 246.94, 293.66],
    ]
    n = int(sr * dur)
    t = np.arange(n, dtype=np.float32) / sr
    mix_out = np.zeros(n, dtype=np.float32)
    chord_len = dur / len(chords)
    for ci, freqs in enumerate(chords):
        start = int(ci * chord_len * sr)
        end = int(min(n, (ci + 1) * chord_len * sr))
        seg = np.arange(end - start, dtype=np.float32) / sr
        env = np.minimum(1.0, seg / 2.5) * np.minimum(
            1.0, (chord_len - seg) / 2.5 + 0.25)
        env = np.clip(env, 0, 1)
        pad = np.zeros(end - start, dtype=np.float32)
        for f in freqs:
            for det in (-0.997, 1.0, 1.004):
                pad += np.sin(2 * np.pi * f * det * seg + rng.uniform(0, 6.28))
            pad += 0.5 * np.sin(2 * np.pi * f * 2 * seg)
        pad *= 0.05 * env
        # slow breathing LFO
        pad *= 0.85 + 0.15 * np.sin(2 * np.pi * 0.07 * seg + ci)
        mix_out[start:end] += pad
    # bell arpeggio on the A minor pentatonic, seeded pattern
    notes = [440.0, 523.25, 587.33, 659.25, 783.99, 880.0]
    step = 0
    tt = 1.0
    while tt < dur - 1:
        f = notes[rng.randrange(len(notes))]
        s0 = int(tt * sr)
        ln = int(1.6 * sr)
        s1 = min(n, s0 + ln)
        seg = np.arange(s1 - s0, dtype=np.float32) / sr
        bell = (np.sin(2 * np.pi * f * seg)
                + 0.4 * np.sin(2 * np.pi * f * 2.76 * seg)) \
            * np.exp(-seg * 2.2) * 0.10
        mix_out[s0:s1] += bell
        tt += rng.choice([0.75, 1.0, 1.5])
        step += 1
    # gentle fade in/out
    fade = np.minimum(1.0, t / 1.5) * np.minimum(1.0, (dur - t) / 2.0)
    mix_out *= np.clip(fade, 0, 1)
    peak = np.max(np.abs(mix_out)) or 1.0
    mix_out = (mix_out / peak * 0.75)
    stereo = np.stack([mix_out, mix_out * 0.98], axis=1)
    pcm = (stereo * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


# ---------------------------------------------------------------- build

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("FAILED:", " ".join(cmd))
        print(r.stdout[-2000:])
        print(r.stderr[-2000:])
        sys.exit(1)
    return r


def make_keyframes():
    """The EXACT commands from the bounty rules."""
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", os.path.join(HERE, "video.mp4")])
    dur = r.stdout.strip()
    for i in range(8):
        tt = subprocess.run(
            ["awk", "-v", f"i={i}", "-v", f"d={dur}",
             "BEGIN { printf \"%.3f\", (i + 0.5) * d / 8 }"],
            capture_output=True, text=True).stdout.strip()
        run(["ffmpeg", "-v", "error", "-y", "-ss", tt, "-i",
             os.path.join(HERE, "video.mp4"), "-frames:v", "1",
             "-vf", "scale=248:441:force_original_aspect_ratio=decrease,"
                    "pad=248:441:(ow-iw)/2:(oh-ih)/2:black",
             os.path.join(HERE, f"still-{i}.png")])
    run(["ffmpeg", "-v", "error", "-y", "-i",
         os.path.join(HERE, "still-%d.png"),
         "-vf", "tile=4x2:padding=4:color=black", "-frames:v", "1",
         "-q:v", "3", os.path.join(HERE, "keyframes.jpg")])
    for i in range(8):
        os.remove(os.path.join(HERE, f"still-{i}.png"))


def main():
    test = "--test" in sys.argv
    frames = int(FPS * (8 if test else DUR))
    print(f"rendering {frames} frames ({W}x{H} @ {FPS} fps)", flush=True)
    synth_audio(os.path.join(HERE, "audio.wav"))
    ff = ["ffmpeg", "-v", "error", "-y",
          "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
          "-r", str(FPS), "-i", "-",
          "-i", os.path.join(HERE, "audio.wav"),
          "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
          "-preset", "medium", "-c:a", "aac", "-b:a", "128k",
          "-shortest", os.path.join(HERE, "video.mp4")]
    proc = subprocess.Popen(ff, stdin=subprocess.PIPE)
    for fi in range(frames):
        img = frame_at(fi)
        try:
            proc.stdin.write(img.tobytes())
        except BrokenPipeError:
            break
        if fi % 120 == 0:
            print(f"  frame {fi}/{frames}", flush=True)
    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0:
        print("ffmpeg encode failed")
        sys.exit(1)
    make_keyframes()
    for name in ("video.mp4", "keyframes.jpg"):
        p = os.path.join(HERE, name)
        print(name, os.path.getsize(p), "bytes")
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "format=duration,size", "-show_entries",
             "stream=codec_name,codec_type,width,height",
             "-of", "default=noprint_wrappers=1",
             os.path.join(HERE, "video.mp4")])
    print(r.stdout)
    r = run(["ffprobe", "-v", "error", "-show_entries",
             "stream=width,height", "-of", "csv=p=0",
             os.path.join(HERE, "keyframes.jpg")])
    print("keyframes.jpg dims:", r.stdout.strip())


if __name__ == "__main__":
    main()
