import json

import pytest

from openrfid.core import ScanResult, TagType
from openrfid.parsers.ndef_tag_processor import NdefRecord
from openrfid.parsers.openspool import OpenspoolTagProcessor


def decode(**fields):
    data = {"protocol": "openspool", "type": "PLA", "color_hex": "FF0000", **fields}
    record = NdefRecord(json.dumps(data).encode(), 2, mime_type="application/json")
    scan = ScanResult(TagType.MifareUltralight, b"1234", b"", b"", b"")
    return OpenspoolTagProcessor().parse_record(scan, record).filament


@pytest.mark.parametrize(
    "alpha, expected",
    [
        (255, 255),
        (128, 128),
        (0, 0),
        (80, 80),
        (127.6, 127),
        (300, 255),
        (-5, 0),
        ("FF", 255),
        ("80", 128),
        ("c0", 192),
        ("#40", 64),
        ("0", 0),
        ("zz", 255),
        ("", 255),
        (None, 255),
        (True, 255),
        ([128], 255),
        ({"a": 1}, 255),
    ],
)
def test_alpha_number_is_decimal_string_is_hex(alpha, expected):
    filament = decode(alpha=alpha)
    assert filament.appearance.colors_argb == ((expected << 24) | 0xFF0000,)
    assert filament.to_dict()["appearance"]["colors_alpha_hex"] == [f"{expected:02X}"]


def test_missing_alpha_is_opaque():
    assert decode().appearance.colors_argb == (0xFFFF0000,)
