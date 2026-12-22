"""Independent audit, 2026-12-22, app_part08 #1 and #2: what sanitize_jpeg let
through once the picture data had started.

It parsed markers up to the first scan and then copied everything to the LAST
FF D9 in the upload. EXIF between the scans of a progressive photo, and a whole
second photo appended after the first (phones do this), kept their GPS.
"""
import struct

import pytest

from app import PhotoRejected, sanitize_jpeg

GPS = b"GPS-51.5033-N-0.1276-W"


def _seg(marker, payload):
    return bytes((0xFF, marker)) + struct.pack(">H", len(payload) + 2) + payload


SOF = _seg(0xC2, struct.pack(">BHHB", 8, 48, 64, 1) + b"\x01\x11\x00")
DHT = _seg(0xC4, b"\x00" * 17)
SOS = _seg(0xDA, b"\x01\x01\x00\x00\x3f\x00")
EXIF = _seg(0xE1, b"Exif\x00\x00" + GPS)
# Entropy data with everything that LOOKS like a marker but is not: a stuffed
# FF 00, and restart markers.
SCAN1 = b"\x12\x34\xff\x00\xe1\xff\xd0\x56\x78\xff\xd7\x9a"
SCAN2 = b"\xab\xcd\xff\x00\xd9\xef"
EOI = b"\xff\xd9"


def _progressive(between=b""):
    return b"\xff\xd8" + SOF + DHT + SOS + SCAN1 + between + DHT + SOS + SCAN2 + EOI


@pytest.mark.parametrize("marker", [0xE0, 0xE1, 0xE2, 0xED, 0xEE, 0xFE])
def test_metadata_between_scans_is_dropped(marker):
    clean, w, h = sanitize_jpeg(_progressive(between=_seg(marker, b"Exif\x00\x00" + GPS)))
    assert GPS not in clean
    assert (w, h) == (64, 48)
    assert clean == _progressive()      # every scan byte kept, nothing else


def test_a_second_photo_after_the_first_is_dropped():
    second = b"\xff\xd8" + EXIF + SOF + SOS + SCAN1 + EOI
    clean, _w, _h = sanitize_jpeg(_progressive() + second)
    assert GPS not in clean
    assert clean == _progressive()


def test_anything_appended_after_the_end_is_dropped():
    clean, _w, _h = sanitize_jpeg(_progressive() + GPS + EOI)
    assert clean == _progressive()


def test_metadata_after_the_last_scan_is_dropped():
    raw = b"\xff\xd8" + SOF + SOS + SCAN1 + EXIF + EOI
    clean, _w, _h = sanitize_jpeg(raw)
    assert clean == b"\xff\xd8" + SOF + SOS + SCAN1 + EOI


@pytest.mark.parametrize("marker", [0x02, 0x4F, 0xBF, 0xC8, 0xF0, 0xF7, 0xFD])
def test_a_segment_no_decoder_needs_is_dropped(marker):
    """Reserved markers carry no picture, so they can only carry something else."""
    raw = b"\xff\xd8" + _seg(marker, GPS) + SOF + SOS + SCAN1 + EOI
    try:
        clean, _w, _h = sanitize_jpeg(raw)
    except PhotoRejected:
        return
    assert GPS not in clean


def test_a_photo_cut_off_mid_scan_is_closed_as_before():
    clean, _w, _h = sanitize_jpeg(b"\xff\xd8" + SOF + SOS + SCAN1)
    assert clean == b"\xff\xd8" + SOF + SOS + SCAN1 + EOI


def test_a_dangling_ff_at_the_end_is_not_doubled_into_a_marker():
    clean, _w, _h = sanitize_jpeg(b"\xff\xd8" + SOF + SOS + b"\x01\x02\xff")
    assert clean == b"\xff\xd8" + SOF + SOS + b"\x01\x02" + EOI


def test_cleaning_twice_changes_nothing():
    once, _w, _h = sanitize_jpeg(_progressive(between=EXIF))
    assert sanitize_jpeg(once)[0] == once
