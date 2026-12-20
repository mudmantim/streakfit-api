"""Rickie's 3D stills (Dec 2026): the hand-drawn 2D SVGs were swapped for Tim's
approved 3D art in static/rickie3d/ (Tim approved the swap 2026-12-19).

What these tests hold:
- every Rickie picture the app points at exists, is a real WebP with an alpha
  channel, and stays small;
- nothing the app serves still points at the old 2D poses (those files are
  kept on disk, with their generator, so a revert is one commit);
- the swap kept the behaviour around the art: photo-filter overlays are
  still recognised as Rickie (so Rickie Off strips them), the walk "cycle"
  bob is switched off under prefers-reduced-motion, and the art is decorative
  or labelled exactly as before.
"""
import re
from pathlib import Path

import pytest

import app as appmod

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / 'static'
ART = STATIC / 'rickie3d'

SOURCES = {
    'app.js': STATIC / 'app.js',
    'rickie-roam.js': STATIC / 'rickie-roam.js',
    'kids.js': STATIC / 'kids.js',
    'index.html': STATIC / 'index.html',
    'kids.html': STATIC / 'kids.html',
    'app.py': ROOT / 'app.py',
}

OLD_POSES = ['rickie'] + [f'rickie_{p}' for p in (
    'acorn', 'cheer', 'curious', 'happy', 'hop', 'peek', 'proud', 'rest',
    'sit', 'stretch', 'walk_a', 'walk_b', 'yawn')]

MAX_BYTES = 150 * 1024


def _text(path):
    return path.read_text(encoding='utf-8')


def _referenced_3d_paths():
    found = set()
    for path in SOURCES.values():
        found |= set(re.findall(r'/static/rickie3d/[A-Za-z0-9_]+\.webp', _text(path)))
    return found


def test_the_app_points_at_3d_art():
    refs = _referenced_3d_paths()
    # Roamer, avatars, kids mode and photo filters all use the new art.
    for name in ('rickie_main_sm', 'rickie_face_sm', 'rickie_side_sm',
                 'rickie_happy_lg', 'rickie_curious_lg', 'rickie_proud_lg'):
        assert f'/static/rickie3d/{name}.webp' in refs, name


@pytest.mark.parametrize('url', sorted(_referenced_3d_paths()))
def test_every_referenced_3d_still_exists_and_is_a_small_webp_with_alpha(url):
    path = STATIC / url[len('/static/'):]
    assert path.is_file(), f'{url} is referenced but missing'
    data = path.read_bytes()
    assert data[:4] == b'RIFF' and data[8:12] == b'WEBP', f'{url} is not a WebP'
    assert len(data) < MAX_BYTES, f'{url} is {len(data)} bytes'
    # Alpha without Pillow (the pinned venv has none): an extended WebP
    # (VP8X) with the alpha flag set and an ALPH chunk, or lossless VP8L
    # with its alpha bit set.
    kind = data[12:16]
    if kind == b'VP8X':
        assert data[20] & 0x10, f'{url} has no alpha flag'
        assert b'ALPH' in data or b'VP8L' in data, f'{url} has no alpha data'
    else:
        assert kind == b'VP8L' and (data[24] >> 4) & 1, f'{url} has no alpha channel'


def test_each_still_has_both_sizes_and_the_mapping_is_written_down():
    readme = _text(ART / 'README.md')
    for lg in ART.glob('*_lg.webp'):
        sm = lg.with_name(lg.name.replace('_lg.webp', '_sm.webp'))
        assert sm.is_file(), f'{lg.name} has no small size'
        assert lg.stem[:-3] in readme, f'{lg.stem[:-3]} is not in the README mapping'
    for old in OLD_POSES:
        assert f'{old}.svg' in readme, f'{old}.svg has no row in the README mapping'


@pytest.mark.parametrize('name', sorted(SOURCES))
def test_no_served_page_or_script_still_uses_the_2d_poses(name):
    text = _text(SOURCES[name])
    for old in OLD_POSES:
        assert not re.search(rf"/static/{old}\.svg", text), f'{name} still uses {old}.svg'
    # kids.js used to build '/static/' + pose + '.svg'.
    assert "+ '.svg'" not in text


def test_the_2d_art_is_kept_for_an_easy_revert():
    for old in OLD_POSES:
        assert (STATIC / f'{old}.svg').is_file(), f'{old}.svg was deleted'
    assert (ROOT / 'scripts' / 'make_rickie_poses.py').is_file()


def test_photo_filter_overlays_are_still_recognised_as_rickie():
    """Rickie Off strips overlays by the '/static/rickie' prefix; the new
    folder must still fall under it or his picture would survive Off."""
    srcs = [o['src'] for f in appmod.PHOTO_FILTERS
            for o in (f.get('render') or {}).get('overlays', [])]
    rickie = [s for s in srcs if 'rickie' in s.lower()]
    assert rickie, 'no Rickie overlays found'
    for s in rickie:
        assert s.startswith(appmod._RICKIE_ART_PREFIX), s
        assert s.startswith('/static/rickie3d/'), s
        assert (STATIC / s[len('/static/'):]).is_file(), s


def test_walk_bob_is_off_under_reduced_motion():
    css = _text(STATIC / 'style.css')
    assert re.search(r'\.rickie-roam\[data-pose="walk_a"\]\s*\.rickie-roam-img,\s*'
                     r'\.rickie-roam\[data-pose="walk_b"\]\s*\.rickie-roam-img\s*\{\s*'
                     r'animation:\s*rickie-roam-step', css)
    reduced = re.findall(r'@media \(prefers-reduced-motion: reduce\)\s*\{(.*?)\n\}', css, re.S)
    assert any('data-pose="walk_a"' in block and 'animation: none' in block
               for block in reduced), 'the walk bob is not disabled under reduced motion'
    roam = _text(STATIC / 'rickie-roam.js')
    assert "el.setAttribute('data-pose', name)" in roam


def test_non_square_art_is_fitted_not_stretched():
    css = _text(STATIC / 'style.css')
    assert re.search(r'img\[src\*="/static/rickie3d/"\]\s*\{[^}]*object-fit:\s*cover', css)
    assert re.search(r'img\.rickie-roam-img\[src\*="/static/rickie3d/"\]\s*\{[^}]*'
                     r'object-fit:\s*contain', css)
    kids_css = _text(STATIC / 'kids.css')
    assert re.search(r'\.kids-rickie\s*\{[^}]*object-fit:\s*contain', kids_css)


def test_alt_text_is_unchanged_by_the_swap():
    """Decorative copies stay alt="" and the labelled ones stay "Rickie"."""
    index = _text(STATIC / 'index.html')
    imgs = re.findall(r'<img src="/static/rickie3d/[^"]+"[^>]*>', index)
    assert len(imgs) == 4
    assert sum('alt=""' in i for i in imgs) == 2
    assert sum('alt="Rickie"' in i for i in imgs) == 2
    kids = _text(STATIC / 'kids.html')
    assert re.search(r'<img id="kids-rickie"[^>]*src="/static/rickie3d/[^"]+"[^>]*alt="Rickie"',
                     kids.replace('\n', ' '))
    roam = _text(STATIC / 'rickie-roam.js')
    assert "img.alt = '';" in roam and "setAttribute('aria-hidden', 'true')" in roam


def test_the_dashboard_versions_the_webp_refs():
    client = appmod.app.test_client()
    html = client.get('/').get_data(as_text=True)
    assert re.search(r'/static/rickie3d/rickie_face_sm\.webp\?v=[0-9a-f]{16}', html)
