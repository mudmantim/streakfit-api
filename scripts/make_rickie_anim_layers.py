"""Cut the approved 3D Rickie (main pose) into layers that CSS can animate.

    python3 scripts/make_rickie_anim_layers.py [SOURCE_DIR]

Writes three same-size WebP layers to static/rickie3d/:

  rickie_anim_body.webp  everything except the raised (open-palm) arm, with
                         a short stub of the arm kept at the shoulder so a
                         raised arm never shows a hole in his side
  rickie_anim_upper.webp the upper arm, shoulder to just past the elbow
  rickie_anim_fore.webp  forearm and open hand, from the elbow out

All three share one canvas, so the page stacks them with `inset: 0` and only
the pivots (shoulder, elbow) need to be known. Those pivots and the eye
ellipses (for the drawn-on eyelids) are printed as JSON; static/rickie-anim.js
carries a copy in RIG.

Each layer overlaps the next under the cut and its alpha is feathered across
the cut, so when the forearm swings the upper arm's own fur shows in the gap
rather than a seam of background.

Pillow + numpy only; nothing is downloaded. The background is removed with the
same cutter make_rickie3d_cutouts.py uses. Canonical Rickie has NO bandana.
"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_rickie3d_cutouts as cutouts  # noqa: E402  (same folder)

ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, 'static', 'rickie3d')
SRC = (sys.argv[1] if len(sys.argv) > 1 else
       os.path.expanduser('~/Desktop/Streakfit/rickie-3d-reference-2026-12-19/from-chip'))

OUT_H = 512          # same height as the other _lg stills
PAD = 4

# Measured on the 1199x1312 reference (source pixels).
SHOULDER_A = (784.0, 500.0)    # top of the shoulder cut
SHOULDER_B = (856.0, 692.0)    # bottom of the shoulder cut
SHOULDER_PIVOT = (822.0, 598.0)
ELBOW_X = 962.0                # forearm starts here
ELBOW_PIVOT = (962.0, 552.0)
STUB = 26.0                    # arm kept in the body layer past the shoulder cut
ELBOW_OVERLAP = 34.0           # upper arm kept under the forearm past the elbow
FEATHER = 7.0
# Eye whites, measured by hand on a 2x zoom grid (an automatic pick of the
# white pixels misses the half of the right eye the iris covers). The lid
# ellipse adds a few pixels so no white rim shows round a closed lid.
EYES_SRC = ({'cx': 537.5, 'cy': 308.5, 'rx': 61.5, 'ry': 48.0},
            {'cx': 720.0, 'cy': 282.5, 'rx': 44.0, 'ry': 47.0})


def side_of_shoulder(xs, ys):
    """Signed distance (px) to the right of the shoulder cut line."""
    (ax, ay), (bx, by) = SHOULDER_A, SHOULDER_B
    dx, dy = bx - ax, by - ay
    n = np.hypot(dx, dy)
    # Right-hand normal of A->B points away from the body (towards the arm).
    return ((xs - ax) * dy - (ys - ay) * dx) / n


def ramp(d, width):
    return np.clip(0.5 + d / width, 0.0, 1.0)


def mask_colour(rgb, eyes):
    """Median colour of the dark mask fur in a ring around the eyes."""
    h, w, _ = rgb.shape
    yy, xx = np.mgrid[0:h, 0:w]
    ring = np.zeros((h, w), bool)
    for e in eyes:
        d = ((xx - e['cx']) / e['rx']) ** 2 + ((yy - e['cy']) / e['ry']) ** 2
        ring |= (d > 1.25) & (d < 1.9)
    px = rgb[ring].astype(int)
    dark = px[px.mean(axis=1) < 90]
    return [int(v) for v in np.median(dark, axis=0)]


def main():
    src = Image.open(os.path.join(SRC, cutouts.MAIN)).convert('RGB')
    rgb = np.asarray(src)
    full = cutouts.keep_largest(cutouts.cut(rgb, 'tlrb', True))
    a = np.asarray(full.getchannel('A')).astype(np.float64) / 255.0
    h, w = a.shape
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float64)

    d = side_of_shoulder(xs, ys)
    # Where the arm may be: right of the shoulder cut, and clear of the
    # cheek above it (the hand reaches higher, but only far out).
    region = (xs > 740) & (ys > 375) & (ys < 720) & ((xs > 900) | (ys > 492))
    in_arm = ramp(d, FEATHER) * region            # arm vs body, soft at the cut
    fore = ramp(xs - ELBOW_X, FEATHER) * in_arm    # forearm, soft at the elbow
    upper = in_arm * ramp(ELBOW_X + ELBOW_OVERLAP - xs, FEATHER)
    # Body keeps everything that is not arm, plus a short stub of arm.
    body = 1.0 - in_arm * ramp(d - STUB, FEATHER)

    bbox = full.getchannel('A').point(lambda v: 255 if v > 8 else 0).getbbox()
    scale = OUT_H / (bbox[3] - bbox[1] + 2 * PAD)

    def to_canvas(x, y):
        return ((x - bbox[0] + PAD) * scale, (y - bbox[1] + PAD) * scale)

    def save(name, weight):
        rgba = np.asarray(full).copy()
        rgba[..., 3] = np.round(a * weight * 255.0).astype(np.uint8)
        im = Image.fromarray(rgba, 'RGBA').crop(bbox)
        canvas = Image.new('RGBA', (im.width + 2 * PAD, im.height + 2 * PAD), (0, 0, 0, 0))
        canvas.paste(im, (PAD, PAD))
        out = canvas.resize((round(canvas.width * scale), OUT_H), Image.LANCZOS)
        path = os.path.join(OUT, f'rickie_anim_{name}.webp')
        out.save(path, 'WEBP', quality=84, method=6, exact=False)
        print(f'{os.path.relpath(path, ROOT)}  {out.width}x{out.height}  '
              f'{os.path.getsize(path)} B', file=sys.stderr)
        return out.size

    size = save('body', body)
    save('upper', upper)
    save('fore', fore)

    eyes = EYES_SRC
    rig = {
        'w': size[0], 'h': size[1],
        'shoulder': [round(v, 1) for v in to_canvas(*SHOULDER_PIVOT)],
        'elbow': [round(v, 1) for v in to_canvas(*ELBOW_PIVOT)],
        'eyes': [{
            'cx': round(to_canvas(e['cx'], e['cy'])[0], 1),
            'cy': round(to_canvas(e['cx'], e['cy'])[1], 1),
            'rx': round(e['rx'] * scale, 1), 'ry': round(e['ry'] * scale, 1),
        } for e in eyes],
        'lid': '#%02x%02x%02x' % tuple(mask_colour(rgb, eyes)),
        # Eyes in source pixels, for the face crop (make_rickie3d_cutouts 'face').
        'eyes_src': [{k: round(v, 1) for k, v in e.items()} for e in eyes],
    }
    # The round avatars show rickie_face_sm, a crop of the same picture
    # (make_rickie3d_cutouts 'face'). Redo that crop's trim to map the eyes
    # into its pixels, so the same lids work on the avatar.
    fname, box, edges, shadow = cutouts.JOBS['face']
    face = cutouts.keep_largest(cutouts.cut(rgb[box[1]:box[3], box[0]:box[2]], edges, shadow))
    fb = face.getchannel('A').point(lambda v: 255 if v > 8 else 0).getbbox()
    fh = fb[3] - fb[1] + 2 * PAD
    fw = fb[2] - fb[0] + 2 * PAD
    fs = 256 / fh
    rig['face'] = {
        'w': round(fw * fs), 'h': 256,
        'eyes': [{
            'cx': round((e['cx'] - box[0] - fb[0] + PAD) * fs, 1),
            'cy': round((e['cy'] - box[1] - fb[1] + PAD) * fs, 1),
            'rx': round(e['rx'] * fs, 1), 'ry': round(e['ry'] * fs, 1),
        } for e in eyes],
    }
    print(json.dumps(rig, indent=1))


if __name__ == '__main__':
    main()
