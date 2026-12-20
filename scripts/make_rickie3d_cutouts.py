"""Cut Tim's approved 3D Rickie art out of its white / light-blue backgrounds
and write web-sized WebP stills (with alpha) to static/rickie3d/.

Pillow + numpy only (no model downloads). The background is found by a flood
fill from the crop's edges over "background-looking" pixels (very light and
not warm, so cream fur is never touched), so whites INSIDE Rickie (eye
highlights, teeth) are kept. A thin band along the edge gets a soft alpha from
how far each pixel's colour is from the local background, and that background
colour is un-mixed from the edge pixels so no white/blue halo is left.

    python3 scripts/make_rickie3d_cutouts.py [SOURCE_DIR]

SOURCE_DIR defaults to ~/Desktop/Streakfit/rickie-3d-reference-2026-12-19/from-chip
Canonical Rickie has NO bandana: the bandana images are never used.
"""
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'static', 'rickie3d')
SRC = (sys.argv[1] if len(sys.argv) > 1 else
       os.path.expanduser('~/Desktop/Streakfit/rickie-3d-reference-2026-12-19/from-chip'))

SHEET = 'model-sheet-v2.1.png'
MAIN = 'RICKIE_REFERENCE_by_Chip.webp'
# 'Rickie the Raccoon Gives a Thumbs-Up.png' is the same picture as MAIN
# (same pose and size), so it is not cut twice.
# 'Rickie the Welcoming Raccoon.png' wears the bandana: never used.

# name: (source file, crop box or None, seed edges, kill floor shadow)
# Seed edges are where the flood fill may start; a bust cut off by its tile's
# bottom edge must not be seeded from the bottom.
JOBS = {
    'main':      (MAIN, None, 'tlrb', True),
    # Head-and-shoulders of the main picture, for the small round avatars.
    'face':      (MAIN, (190, 0, 970, 680), 'tlr', False),
    'front':     (SHEET, (14, 112, 372, 470), 'tlrb', True),
    'side':      (SHEET, (372, 112, 632, 470), 'tlrb', True),
    'side_left': (SHEET, (668, 112, 938, 470), 'tlrb', True),
    'back':      (SHEET, (938, 112, 1238, 470), 'tlrb', True),
    'happy':     (SHEET, (21, 546, 252, 736), 'tlr', False),
    'curious':   (SHEET, (260, 530, 495, 736), 'tlr', False),
    'surprised': (SHEET, (504, 527, 740, 736), 'tlr', False),
    'thinking':  (SHEET, (749, 527, 989, 736), 'tlr', False),
    'oops':      (SHEET, (997, 527, 1245, 736), 'tlr', False),
    'proud':     (SHEET, (1254, 527, 1511, 736), 'tlr', False),
}

SHEET_LABELS = ((0, 98, 412, 138), (0, 510, 412, 548))

SIZES = (512, 256)   # output heights (lg, sm); never upscaled


def box_blur(a, r):
    """Separable box blur (edge-clamped) of a 2-D float array."""
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (r + 1, r)
        p = np.pad(a, pad, mode='edge')
        c = np.cumsum(p, axis=axis)
        if axis == 0:
            a = (c[2 * r + 1:] - c[:-2 * r - 1]) / (2 * r + 1)
        else:
            a = (c[:, 2 * r + 1:] - c[:, :-2 * r - 1]) / (2 * r + 1)
    return a


def background_candidates(rgb, kill_shadow):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mn = rgb.min(axis=2)
    mx = rgb.max(axis=2)
    warm = r - b                       # cream/beige fur is clearly warm
    cand = (mn > 205) & (warm < 10)
    if kill_shadow:
        # Soft grey floor shadow. Its colour is the same as the grey fur, so
        # it is told apart by place (the floor strip at the bottom), by being
        # lighter than the feet, and by being SMOOTH where fur is textured.
        h = rgb.shape[0]
        lum = rgb.mean(axis=2)
        var = box_blur(lum * lum, 3) - box_blur(lum, 3) ** 2
        floor = np.zeros_like(cand)
        floor[int(h * 0.86):] = True
        cand |= (floor & (mn > 125) & ((mx - mn) < 32) & (warm < 28)
                 & ((var < 150.0) | ((mn > 150) & (var < 600.0)) | (mn > 190)))
        # The darker contact shadow right under the feet: only in the last
        # few percent of rows, and only where it is smooth.
        low = np.zeros_like(cand)
        low[int(h * 0.93):] = True
        cand |= low & (mn > 95) & ((mx - mn) < 30) & (warm < 28) & (var < 80.0)
    return cand


def enclosed_white(rgb, bg, frac_from_top):
    """Pure-white pockets the edge flood could not reach (between legs and
    tail, walled off by the floor shadow). Only below `frac_from_top` of the
    image, so eye highlights and teeth are never touched."""
    h, w = bg.shape
    mn = rgb.min(axis=2)
    pocket = (mn > 236) & ((rgb[..., 0] - rgb[..., 2]) < 8) & ~bg
    pocket[:int(h * frac_from_top)] = False
    # In the floor strip a walled-off patch of lit floor is greyer than white.
    pocket[int(h * 0.86):] |= ((mn > 175) & ((rgb[..., 0] - rgb[..., 2]) < 28)
                               & ~bg)[int(h * 0.86):]
    m = Image.fromarray((pocket * 255).astype(np.uint8), 'L').copy()
    px = m.load()
    out = np.zeros_like(bg)
    ys, xs = np.nonzero(pocket)
    for y, x in zip(ys[::7], xs[::7]):
        if px[int(x), int(y)] == 255:
            ImageDraw.floodfill(m, (int(x), int(y)), 100)
            comp = np.asarray(m) == 100
            if comp.sum() >= 150:
                out |= comp
            m.paste(0 if comp.sum() >= 150 else 50, mask=Image.fromarray((comp * 255).astype(np.uint8)))
            px = m.load()
    return out


def flood_from_edges(cand, edges):
    h, w = cand.shape
    m = Image.fromarray((cand * 255).astype(np.uint8), 'L').copy()  # own buffer: floodfill writes in place
    seeds = []
    if 't' in edges:
        seeds += [(x, 0) for x in range(w)]
    if 'b' in edges:
        seeds += [(x, h - 1) for x in range(w)]
    if 'l' in edges:
        seeds += [(0, y) for y in range(h)]
    if 'r' in edges:
        seeds += [(w - 1, y) for y in range(h)]
    px = m.load()
    for s in seeds:
        if px[s] == 255:
            ImageDraw.floodfill(m, s, 128)
    return np.asarray(m) == 128


def dilate(mask, n):
    out = mask.copy()
    for _ in range(n):
        o = out.copy()
        o[1:] |= out[:-1]; o[:-1] |= out[1:]
        o[:, 1:] |= out[:, :-1]; o[:, :-1] |= out[:, 1:]
        out = o
    return out


def cut(rgb, edges, kill_shadow):
    rgb = rgb.astype(np.float64)
    cand = background_candidates(rgb, kill_shadow)
    bg = flood_from_edges(cand, edges)
    if kill_shadow:
        bg |= enclosed_white(rgb, bg, 0.55)
    # Local background colour, spread into the subject by normalised blur.
    w = bg.astype(np.float64)
    den = box_blur(w, 12) + 1e-6
    local = np.stack([box_blur(rgb[..., i] * w, 12) / den for i in range(3)], axis=2)
    fallback = rgb[bg].mean(axis=0) if bg.any() else np.array([255., 255., 255.])
    local[den < 1e-3] = fallback
    dist = np.sqrt(((rgb - local) ** 2).sum(axis=2))
    band = dilate(bg, 3) & ~bg
    alpha = np.ones(bg.shape)
    alpha[bg] = 0.0
    soft = np.clip((dist - 12.0) / 70.0, 0.0, 1.0)
    alpha[band] = soft[band]
    # Un-mix the background from semi-transparent edge pixels.
    a3 = np.clip(alpha, 1e-3, 1.0)[..., None]
    fg = (rgb - (1.0 - a3) * local) / a3
    fg = np.clip(fg, 0, 255)
    fg[alpha >= 1.0] = rgb[alpha >= 1.0]
    rgba = np.dstack([fg, alpha * 255.0]).round().astype(np.uint8)
    im = Image.fromarray(rgba, 'RGBA')
    # Feather the alpha edge by a hair so the cut never looks jagged.
    a = im.getchannel('A').filter(ImageFilter.GaussianBlur(0.6))
    a = Image.fromarray(np.minimum(np.asarray(a), np.asarray(im.getchannel('A'))))
    im.putalpha(a)
    return im


def keep_largest(im):
    """Drop every opaque island except Rickie himself (a sliver of tail at a
    crop edge, a stray speck). Found on a quarter-size mask for speed."""
    a = np.asarray(im.getchannel('A'))
    small = Image.fromarray(((a > 40) * 255).astype(np.uint8)).resize(
        (max(1, im.width // 4), max(1, im.height // 4)), Image.BILINEAR)
    m = small.point(lambda v: 255 if v > 0 else 0).copy()
    px = m.load()
    best, best_n, label = None, 0, 1
    for y in range(m.height):
        for x in range(m.width):
            if px[x, y] == 255:
                ImageDraw.floodfill(m, (x, y), label)
                n = int((np.asarray(m) == label).sum())
                if n > best_n:
                    best, best_n = label, n
                label += 1
                if label == 255:
                    label = 1  # never reached in practice; keeps values < 255
    if best is None:
        return im
    keep = Image.fromarray(((np.asarray(m) == best) * 255).astype(np.uint8))
    keep = keep.resize(im.size, Image.BILINEAR).filter(ImageFilter.MaxFilter(9))
    a2 = np.where(np.asarray(keep) > 0, a, 0).astype(np.uint8)
    im = im.copy()
    im.putalpha(Image.fromarray(a2))
    return im


def trim(im, pad=4):
    bbox = im.getchannel('A').point(lambda v: 255 if v > 8 else 0).getbbox()
    im = im.crop(bbox)
    out = Image.new('RGBA', (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
    out.paste(im, (pad, pad))
    return out


def main():
    os.makedirs(OUT, exist_ok=True)
    cache = {}
    for name, (fname, box, edges, shadow) in JOBS.items():
        if fname not in cache:
            cache[fname] = Image.open(os.path.join(SRC, fname)).convert('RGB')
            if fname == SHEET:
                # Paint out the two blue section-title pills that sit just
                # above the front view and the Curious tile.
                # Only bluish / near-white pixels go: an ear that pokes into
                # the box is brown and stays.
                a = np.asarray(cache[fname]).copy()
                for x0, y0, x1, y1 in SHEET_LABELS:
                    reg = a[y0:y1, x0:x1].astype(int)
                    blue = (((reg[..., 2] - reg[..., 0]) > 8)
                            | ((reg.min(axis=2) > 165)
                               & (reg[..., 2] >= reg[..., 0] - 2)))
                    a[y0:y1, x0:x1][blue] = 255
                cache[fname] = Image.fromarray(a)
        src = cache[fname]
        crop = src.crop(box) if box else src
        im = trim(keep_largest(cut(np.asarray(crop), edges, shadow)))
        for tag, h in (('lg', SIZES[0]), ('sm', SIZES[1])):
            # Never upscale: small model-sheet crops keep their own height.
            h = min(h, im.height)
            if tag == 'sm' and im.height < 300:
                h = 128   # model-sheet busts are ~217px; their small size is 128
            w = max(1, round(im.width * h / im.height))
            out = im.resize((w, h), Image.LANCZOS)
            path = os.path.join(OUT, f'rickie_{name}_{tag}.webp')
            out.save(path, 'WEBP', quality=86, method=6, exact=False)
            print(f'{os.path.relpath(path, ROOT)}  {out.width}x{out.height}  {os.path.getsize(path)} B')


if __name__ == '__main__':
    main()
