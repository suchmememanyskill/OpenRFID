from pathlib import Path

import pytest

from openrfid.core import ColorMode, ScanResult, TagType
from openrfid.parsers import InvalidTagData
from openrfid.parsers.tigertag import TigerTagProcessor

CAPTURE = (
    Path(__file__).parent
    / "tags/Tigertag/eSun PLA Basic Refill Cold White TigerTag+.bin"
)


@pytest.fixture
def tag():
    return bytearray(CAPTURE.read_bytes())


def decode(tag):
    scan = ScanResult(TagType.MifareUltralight, b"1234", b"", b"", b"")
    return TigerTagProcessor().parse(scan, bytes(tag)).filament


@pytest.mark.parametrize(
    "first,second,count,mode",
    [
        (104, 252, 2, ColorMode.SEGMENTED),
        (252, 104, 2, ColorMode.SEGMENTED),
        (104, 24, 3, ColorMode.SEGMENTED),
        (145, 0, 3, ColorMode.GRADIENT),
        (252, 24, 3, ColorMode.SEGMENTED),
        (145, 252, 2, ColorMode.SEGMENTED),
        (24, 145, 3, ColorMode.GRADIENT),
        (104, 0, 1, None),
    ],
)
def test_color_composition(tag, first, second, count, mode):
    # Synthetic variants of the eSUN capture, using physical memory offsets.
    tag[26:28] = bytes([first, second])
    tag[35] = 0x80
    tag[52:59] = bytes.fromhex("1e90ff 00 ff4500")
    filament = decode(tag)
    assert (
        filament.appearance.colors_argb == (0x80DDE5ED, 0x801E90FF, 0x80FF4500)[:count]
    )
    assert filament.appearance.color_mode is mode
    assert (
        filament.to_dict()["appearance"]["colors_rgba_hex"]
        == ["DDE5ED80", "1E90FF80", "FF450080"][:count]
    )


@pytest.mark.parametrize("end,count", [(52, 1), (54, 1), (55, 2), (58, 2), (59, 3)])
def test_only_complete_rgb_slots_are_read(tag, end, count):
    tag[27] = 24
    tag[35] = 0
    tag[52:59] = bytes.fromhex("000000 12 010203")
    assert (
        decode(tag[:end]).appearance.colors_argb == (0x00DDE5ED, 0, 0x00010203)[:count]
    )


@pytest.mark.parametrize(
    "payload,expected",
    [
        (b"Galaxy Black", "Galaxy Black"),
        ("🌌 Noir étoilé".encode(), "🌌 Noir étoilé"),
        (b"A" * 28, "A" * 28),
        (b"first\x00ignored", "first"),
        (b"bad\xffbyte", "bad\ufffdbyte"),
    ],
)
def test_custom_message(tag, payload, expected):
    tag[64:92] = payload.ljust(28, b"\x00")
    tag[92:96] = b"next"
    filament = decode(tag)
    assert filament.to_dict()["metadata"]["message"] == expected
    assert "color_name" not in filament.metadata
    assert filament.printing.bed.min_c == 45
    assert filament.printing.bed.max_c == 65


def test_blank_and_truncated_messages_are_omitted(tag):
    tag[64:92] = b" " * 28
    assert "message" not in decode(tag).metadata
    tag[64:69] = b"short"
    assert "message" not in decode(tag[:91]).metadata


def test_reserved_material_is_invalid_before_middleware(tag):
    tag[24:26] = b"\xff\xff"
    with pytest.raises(InvalidTagData, match="65535"):
        decode(tag)


def test_generic_brand_is_allowed(tag):
    tag[30:32] = b"\xff\xff"
    assert decode(tag).metadata["brand"] == "Generic"
