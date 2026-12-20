"""Rickie, animated (Dec 2026): blink, wave, celebrate and an idle breath, done
in code (CSS transforms on layers of the approved 3D still, eyelids drawn in
SVG), with no video files. Tim approved building it 2026-12-20.

What these tests hold:
- the three layers exist, are small WebPs with alpha, share one canvas, and
  that canvas is the one rickie-anim.js's RIG describes;
- everything the feature adds stays small (under 300 KB together);
- the page loads the stylesheet and script, versioned, before app.js;
- prefers-reduced-motion stops every motion, Rickie Off hides the avatar
  wrapper, Minimal/Off keep the still picture, and one flag backs it all out;
- the celebration is tied to the full mission (the streak kept for the day);
- the demo page exists and is not indexed.
"""
import re
import struct
from pathlib import Path

import pytest

import app as appmod

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / 'static'
ART = STATIC / 'rickie3d'
JS = STATIC / 'rickie-anim.js'
CSS = STATIC / 'rickie-anim.css'
DEMO = STATIC / 'rickie-anim-demo.html'
LAYERS = ['body', 'upper', 'fore']


def _text(path):
    return path.read_text(encoding='utf-8')


def _webp_size(data):
    """Canvas size of a WebP without Pillow (the pinned venv has none)."""
    kind = data[12:16]
    if kind == b'VP8X':
        w = 1 + int.from_bytes(data[24:27], 'little')
        h = 1 + int.from_bytes(data[27:30], 'little')
        return w, h
    if kind == b'VP8L':
        b = struct.unpack('<I', data[21:25])[0]
        return (b & 0x3FFF) + 1, ((b >> 14) & 0x3FFF) + 1
    if kind == b'VP8 ':
        w, h = struct.unpack('<HH', data[26:30])
        return w & 0x3FFF, h & 0x3FFF
    raise AssertionError('not a WebP')


def _has_alpha(data):
    kind = data[12:16]
    if kind == b'VP8X':
        return bool(data[20] & 0x10) and (b'ALPH' in data or b'VP8L' in data)
    return kind == b'VP8L' and bool((data[24] >> 4) & 1)


def _rig():
    js = _text(JS)
    w = int(re.search(r'\bw:\s*(\d+),\s*h:\s*(\d+),\s*\n\s*shoulder', js).group(1))
    h = int(re.search(r'\bw:\s*(\d+),\s*h:\s*(\d+),\s*\n\s*shoulder', js).group(2))
    return w, h


@pytest.fixture()
def client():
    appmod.app.config['TESTING'] = True
    with appmod.app.test_client() as c:
        yield c


@pytest.mark.parametrize('layer', LAYERS)
def test_each_layer_is_a_small_webp_with_alpha(layer):
    data = (ART / f'rickie_anim_{layer}.webp').read_bytes()
    assert data[:4] == b'RIFF' and data[8:12] == b'WEBP'
    assert _has_alpha(data), f'{layer} has no alpha channel'
    assert len(data) < 100 * 1024


def test_layers_share_the_canvas_the_rig_describes():
    sizes = {_webp_size((ART / f'rickie_anim_{n}.webp').read_bytes()) for n in LAYERS}
    assert len(sizes) == 1, f'layers differ in size: {sizes}'
    assert sizes.pop() == _rig()


def test_the_face_lids_are_drawn_for_the_avatar_picture():
    js = _text(JS)
    m = re.search(r'face:\s*\{\s*w:\s*(\d+),\s*h:\s*(\d+)', js)
    assert m
    data = (ART / 'rickie_face_sm.webp').read_bytes()
    assert _webp_size(data) == (int(m.group(1)), int(m.group(2)))
    # The lids only blink while the avatar shows that picture.
    assert "FACE_SRC = 'rickie_face_sm.webp'" in js


def test_everything_added_stays_under_300_kb():
    files = [ART / f'rickie_anim_{n}.webp' for n in LAYERS] + [JS, CSS, DEMO]
    total = sum(f.stat().st_size for f in files)
    assert total < 300 * 1024, f'{total} bytes'


def test_page_loads_the_animation_before_app_js():
    html = _text(STATIC / 'index.html')
    i_anim = html.index('/static/rickie-anim.js')
    assert i_anim < html.index('/static/app.js')
    assert '/static/rickie-anim.css' in html


def test_served_page_versions_the_new_assets(client):
    html = client.get('/').get_data(as_text=True)
    for name in ('rickie-anim.js', 'rickie-anim.css'):
        assert re.search(r'/static/' + re.escape(name) + r'\?v=[0-9a-f]{16}"', html), name


@pytest.mark.parametrize('path', [
    '/static/rickie-anim.js', '/static/rickie-anim.css', '/static/rickie-anim-demo.html',
    '/static/rickie3d/rickie_anim_body.webp', '/static/rickie3d/rickie_anim_upper.webp',
    '/static/rickie3d/rickie_anim_fore.webp'])
def test_assets_are_served(client, path):
    assert client.get(path).status_code == 200


def test_reduced_motion_stops_every_motion():
    css = _text(CSS)
    block = css[css.index('@media (prefers-reduced-motion: reduce)'):]
    assert 'animation: none !important' in block
    assert '.rka-confetti { display: none; }' in block
    js = _text(JS)
    assert "matchMedia('(prefers-reduced-motion: reduce)')" in js
    # play(), confetti() and startIdle() all go through moving().
    for fn in ('function play', 'function confetti', 'function startIdle'):
        body = js[js.index(fn):js.index(fn) + 400]
        assert 'moving()' in body, fn


def test_motion_is_transform_and_opacity_only():
    css = _text(CSS)
    for frames in re.findall(r'@keyframes [\w-]+ \{(.*?)\n\}', css, re.S):
        props = set(re.findall(r'([a-z-]+)\s*:', frames))
        assert props <= {'transform', 'opacity', 'animation-timing-function'}, props


def test_one_flag_and_a_per_device_switch_back_it_out():
    js = _text(JS)
    assert 'var RICKIE_ANIM_ENABLED = true;' in js
    assert "localStorage.getItem('rickie_anim') === 'off'" in js
    app_js = _text(STATIC / 'app.js')
    # app.js reaches the module only through two helpers, and checks it is there.
    assert app_js.count('window.RickieAnim') == 2
    assert 'if (!A || !A.enabled()) return;' in app_js


def test_quiet_modes_and_off_keep_the_still_picture():
    app_js = _text(STATIC / 'app.js')
    sync = app_js[app_js.index('function _syncRickieAnim'):]
    sync = sync[:sync.index('\n}\n')]
    assert 'if (_rickieNeutral()) A.stopIdle' in sync
    cel = app_js[app_js.index('function _rickieAnimCelebrate'):]
    cel = cel[:cel.index('\n}\n')]
    assert '_rickieNeutral()' in cel
    assert 'body.rickie-off .rka-face { display: none; }' in _text(CSS)


def test_celebrate_is_tied_to_the_full_mission():
    app_js = _text(STATIC / 'app.js')
    # The avatar is often scrolled away by the fifth tap: then the roaming
    # Rickie, who is on screen, throws the streak confetti instead.
    cel = app_js[app_js.index('function _rickieAnimCelebrate'):]
    cel = cel[:cel.index('\n}\n')]
    assert '_onScreen(face)' in cel and '.rickie-roam:not(.rickie-roam-hidden)' in cel
    # ...and the avatar keeps its hop for when it is scrolled back into view.
    assert 'new IntersectionObserver' in cel and 'RICKIE_CELEBRATE_WAIT_MS' in cel
    assert 'if (wasPerfectMission) _rickieAnimCelebrate();' in app_js
    assert 'if (guestDone) _rickieAnimCelebrate();' in app_js


def test_animated_parts_are_decorative_and_never_block_a_tap():
    js = _text(JS)
    css = _text(CSS)
    assert ".rka { position: relative; pointer-events: none; }" in css
    assert "setAttribute('aria-hidden', 'true')" in js
    assert 'pointer-events: none' in css[css.index('.rka-confetti {'):]


def test_demo_page_is_not_indexed_and_uses_only_the_module():
    html = _text(DEMO)
    assert '<meta name="robots" content="noindex">' in html
    assert '/static/rickie-anim.js' in html and '/static/rickie-anim.css' in html
    assert 'http://' not in html.replace('http://www.w3.org', '')
    assert 'https://' not in html


def test_layer_generator_downloads_nothing():
    src = _text(ROOT / 'scripts' / 'make_rickie_anim_layers.py')
    for word in ('urllib', 'requests', 'http', 'socket', 'subprocess'):
        assert word not in src, word
