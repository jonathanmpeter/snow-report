#!/usr/bin/env python3
"""Animated banners (looping GIFs) for the pow alert email, drawn with Pillow. Same look as the pow rows on the snow page:
falling snow and "POW" words that swell and fade, snowier and darker at each level (1 pow, 2 deep pow, 3 epic pow day).

  title_banner(path, lv, text)                       the banner on top of the email
  resort_banner(path, lv, label, name, day, away)    one per resort: "EPIC POW DAY / Saddleback" on the left, "MON / in 3 days" on the right

  python3 pow_banner.py                              rebuilds the three top banners kept beside this file (jp1.gif, jp2.gif, jp3.gif)

All text is drawn as plain text; nothing in it is interpreted.
"""
import math, os, random, shutil, subprocess
from PIL import Image, ImageDraw, ImageFont

W, N, MS, SS = 690, 30, 110, 2                      # width in px (shown at 460), frames, ms per frame (a 3.3 s loop), supersampling for smooth flakes
BG = {1: (42, 98, 173), 2: (20, 58, 120), 3: (4, 13, 36)}
WORD = {1: ("pow", 30, (255, 255, 255)), 2: ("POW", 38, (255, 255, 255)), 3: ("POW!", 46, (140, 194, 255))}
FONTS = {False: ["/usr/share/fonts/opentype/inter/Inter-ExtraBold.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
         True: ["/usr/share/fonts/opentype/inter/Inter-ExtraBoldItalic.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]}


def font(size, italic=False):
    for p in FONTS[italic]:
        try: return ImageFont.truetype(p, size)
        except Exception: pass
    return ImageFont.load_default(size)


def snowflake(d, cx, cy, r, fill=(255, 255, 255, 255)):
    """A six-armed flake drawn with lines, so it does not depend on a font having the symbol."""
    w = max(2, round(r / 3.2))
    for k in range(3):
        a = math.pi / 2 + k * math.pi / 3; dx, dy = math.cos(a) * r, math.sin(a) * r
        d.line([cx - dx, cy - dy, cx + dx, cy + dy], fill=fill, width=w)
        for s in (1, -1):                                                   # small branches near each tip
            tx, ty = cx + s * dx * .62, cy + s * dy * .62
            for side in (1, -1):
                b = a + side * math.pi / 3.2; d.line([tx, ty, tx + s * math.cos(b) * r * .34, ty + s * math.sin(b) * r * .34], fill=fill, width=max(1, w - 1))


def build(path, lv, H, overlay, words):
    """overlay(draw, scale) draws the fixed text on a transparent layer; words = [(x 0-1, y 0-1, phase 0-1)] where the POW words pop."""
    lv = lv if lv in BG else 1
    bg, rng, HH = BG[lv], random.Random(7 * lv + H), H + 24
    flakes = []
    for _ in range({1: 26, 2: 60, 3: 120}[lv] * H // 126 + 6):
        big = rng.random() < {1: 0, 2: .2, 3: .35}[lv]
        flakes.append((rng.random() * W, rng.random() * HH, (3 + rng.random() * 2.2) if big else (1.5 + rng.random() * 1.2),
                       1 if lv == 1 else (1 + (rng.random() < .5)) if lv == 2 else (2 + (rng.random() < .5)), rng.random(), {1: .55, 2: .65, 3: .8}[lv] * (.9 if big else 1)))
    text, size, colour = WORD[lv]
    f = font(round(size * 1.9), italic=True); box = f.getbbox(text)
    word = Image.new("RGBA", (box[2] - box[0] + 12, box[3] - box[1] + 12), (0, 0, 0, 0)); ImageDraw.Draw(word).text((6 - box[0], 6 - box[1]), text, font=f, fill=colour + (255,))
    layer = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0)); overlay(ImageDraw.Draw(layer), SS, bg); layer = layer.resize((W, H), Image.LANCZOS)
    frames = []
    for i in range(N):
        t = i / N
        im = Image.new("RGB", (W * SS, H * SS), bg); d = ImageDraw.Draw(im)
        for x, y0, r, laps, ph, a in flakes:                                # every flake falls a whole number of screens per loop, so the loop has no jump
            y = (y0 + t * laps * HH) % HH - 12; xx = x + math.sin((t * laps + ph) * 2 * math.pi) * 5
            col = tuple(round(bg[k] * (1 - a) + 255 * a) for k in range(3))
            d.ellipse([(xx - r) * SS, (y - r) * SS, (xx + r) * SS, (y + r) * SS], fill=col)
        im = im.resize((W, H), Image.LANCZOS).convert("RGBA")
        for wx, wy, ph in words:                                            # each word swells and fades once per loop, in turn
            p = (t - ph) % 1
            if p > .5: continue
            q = p / .5; op = q / .25 * .75 if q < .25 else .75 - (q - .25) / .35 * .2 if q < .6 else .55 * (1 - (q - .6) / .4); sc = (.3 + q * 1.6) / 1.9
            w = word.resize((max(1, round(word.width * sc)), max(1, round(word.height * sc))), Image.LANCZOS).rotate(8, expand=True, resample=Image.BICUBIC)
            w.putalpha(w.getchannel("A").point(lambda v: round(v * op)))
            im.alpha_composite(w, (max(0, min(W - 1, round(wx * W - w.width / 2))), max(0, min(H - 1, round(wy * H - w.height / 2)))))
        im.alpha_composite(layer); frames.append(im.convert("RGB"))
    strip = Image.new("RGB", (W, H * 3)); [strip.paste(frames[k * N // 3], (0, k * H)) for k in range(3)]
    pal = strip.quantize(colors=40, method=Image.Quantize.MEDIANCUT)                                  # one small shared palette keeps the file small
    out = [fr.quantize(palette=pal, dither=Image.Dither.NONE) for fr in frames]
    out[0].save(path, save_all=True, append_images=out[1:], duration=MS, loop=0, optimize=False, disposal=1)
    ff = shutil.which("ffmpeg")                                          # optional second pass: stores only what changes between frames (about a third smaller)
    if ff:
        try:
            tmp = path + ".tmp.gif"
            r = subprocess.run([ff, "-loglevel", "error", "-y", "-i", path, "-filter_complex", "[0:v]split[a][b];[a]palettegen=max_colors=40:stats_mode=diff[p];[b][p]paletteuse=dither=none", "-loop", "0", tmp],
                               capture_output=True, timeout=60)
            if r.returncode == 0 and 0 < os.path.getsize(tmp) < os.path.getsize(path): os.replace(tmp, path)
            elif os.path.exists(tmp): os.remove(tmp)
        except Exception: pass
    return path


def plate(d, s, bg, x0, y0, x1, y1):
    d.rounded_rectangle([x0 * s, y0 * s, x1 * s, y1 * s], radius=10 * s, fill=bg + (190,))


def fit(text, size, width, s):
    """The font at the largest size, down from `size`, at which the text fits in `width`."""
    while size > 14:
        f = font(round(size * s))
        if f.getlength(text) <= width * s: return f
        size -= 2
    return font(round(14 * s))


def title_banner(path, lv, text):
    H = 110; text = str(text)[:60]
    def overlay(d, s, bg):
        f = fit(text, 40, W - 150, s); tw = f.getlength(text) / s; x0 = (W - tw) / 2
        plate(d, s, bg, x0 - 50, H / 2 - 32, x0 + tw + 50, H / 2 + 32)
        for side in (-1, 1): snowflake(d, (W / 2 + side * (tw / 2 + 25)) * s, H / 2 * s, 13 * s)
        d.text((W / 2 * s, H / 2 * s), text, font=f, fill=(255, 255, 255, 255), anchor="mm")
    return build(path, lv, H, overlay, {1: [(.1, .5, 0)], 2: [(.1, .45, 0), (.9, .55, .5)], 3: [(.1, .4, 0), (.9, .6, .25), (.14, .66, .5), (.88, .34, .75)]}.get(lv, []))


def resort_banner(path, lv, label, name, day, away):
    H = 96; label, name, day, away = str(label)[:24], str(name)[:40], str(day)[:8], str(away)[:14]
    def overlay(d, s, bg):
        fd = font(round(34 * s)); fa = font(round(19 * s)); rw = max(fd.getlength(day), fa.getlength(away)) / s          # right: the day, and how far off it is
        plate(d, s, bg, W - rw - 40, 10, W - 12, H - 10)
        d.text(((W - 26) * s, 36 * s), day, font=fd, fill=(255, 255, 255, 255), anchor="rm"); d.text(((W - 26) * s, 69 * s), away, font=fa, fill=(213, 227, 247, 255), anchor="rm")
        fl = font(round(19 * s)); fn = fit(name, 34, W - rw - 40 - 60, s); lw = lv * 24 + fl.getlength(label) / s + 6          # left: level, then the resort
        plate(d, s, bg, 12, 10, 26 + max(lw, fn.getlength(name) / s) + 16, H - 10)
        for k in range(lv): snowflake(d, (36 + k * 24) * s, 29 * s, 9 * s)
        d.text(((28 + lv * 24 + 4) * s, 29 * s), label, font=fl, fill=(255, 255, 255, 255), anchor="lm")
        d.text((26 * s, 62 * s), name, font=fn, fill=(255, 255, 255, 255), anchor="lm")
    return build(path, lv, H, overlay, {1: [(.62, .5, 0)], 2: [(.55, .45, 0), (.68, .6, .5)], 3: [(.5, .42, 0), (.66, .6, .25), (.58, .34, .5), (.7, .5, .75)]}.get(lv, []))


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    for lv in (1, 2, 3): print(title_banner(os.path.join(here, f"jp{lv}.gif"), lv, "Let's go skiing with JP!"), os.path.getsize(os.path.join(here, f"jp{lv}.gif")))
