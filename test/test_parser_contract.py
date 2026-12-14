"""Recognition and invalid data are distinct outcomes across decoders."""

import logging

import pytest
from test_tags import (
    PROCESSOR_FIXTURES,
    _build_scan_result,
    _collect_fixture_cases,
)

from openrfid.core import TagType
from openrfid.parsers import InvalidTagData
from openrfid.parsers.creality import CrealityTagProcessor
from openrfid.parsers.openspool import OpenspoolTagProcessor
from openrfid.parsers.spoolease import SpooleaseTagProcessor
from openrfid.runtime.cli import consume_config
from openrfid.runtime.config import config_manager

DUMPS = _collect_fixture_cases()


def decoder(name):
    if name == "Creality":
        return CrealityTagProcessor()
    return PROCESSOR_FIXTURES[name]["build_processor"]()


@pytest.mark.parametrize("path", DUMPS, ids=lambda path: path.stem)
def test_unrelated_formats_do_not_claim_captures(path, caplog):
    tag_type = PROCESSOR_FIXTURES[path.parent.name]["tag_type"]
    scan = _build_scan_result(tag_type)
    data = path.read_bytes()
    for name in PROCESSOR_FIXTURES:
        if name != path.parent.name:
            assert decoder(name).parse(scan, data) is None, name
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize(
    "name,length",
    [
        ("Anycubic", 64),
        ("Elegoo", 72),
        ("Tigertag", 32),
        ("Bambu", 80),
    ],
)
def test_truncated_recognized_tag(name, length):
    data = next(p for p in DUMPS if p.parent.name == name).read_bytes()
    scan = _build_scan_result(PROCESSOR_FIXTURES[name]["tag_type"])
    processor = decoder(name)
    assert processor.parse(scan, data[:4]) is None
    with pytest.raises(InvalidTagData):
        processor.parse(scan, data[:length])


def ndef(*records):
    body = b"".join(records)
    return bytes.fromhex("e1103e00") + bytes([3, len(body)]) + body + b"\xfe"


def json_record(payload, flags=0xD2):
    return bytes([flags, 16, len(payload)]) + b"application/json" + payload


def test_openspool_recognition_and_multiple_records():
    scan = _build_scan_result(TagType.MifareUltralight)
    parser = OpenspoolTagProcessor()
    for unrelated in (b"{}", b"[]", b"unrelated"):
        assert parser.parse(scan, ndef(json_record(unrelated))) is None
    invalid = b'{"protocol":"openspool","diameter":1.75}'
    with pytest.raises(InvalidTagData, match="Material type"):
        parser.parse(scan, ndef(json_record(invalid)))
    valid = b'{"protocol":"openspool","type":"pla"}'
    result = parser.parse(
        scan, ndef(json_record(invalid, 0x92), json_record(valid, 0x52))
    )
    assert result.filament.material.type == "PLA"


@pytest.mark.parametrize("label", ["PLA-S", "TPU-AMS", "PLA+", "pla"])
def test_spoolease_preserves_material_suffixes_and_uppercases_type(label):
    scan = _build_scan_result(TagType.MifareUltralight)
    payload = b"\x04tag.spoolease.io/S1/?M=" + label.replace("+", "%2B").encode()
    dump = ndef(bytes([0xD1, 1, len(payload)]) + b"U" + payload)
    result = SpooleaseTagProcessor().parse(scan, dump)
    assert result.filament.to_dict() == {"material": {"type": label.upper()}}


def test_invalid_tag_retains_scan_for_parse_error(monkeypatch):
    from openrfid.runtime.reader.mifare_ultralight_reader import MifareUltralightReader

    scan = _build_scan_result(TagType.MifareUltralight)

    class Reader(MifareUltralightReader):
        def start_session(self):
            pass

        def end_session(self):
            pass

        def scan(self):
            return scan

        def read_mifare_ultralight(self, scan_result):
            return ndef(json_record(b'{"protocol":"openspool"}'))

    monkeypatch.setattr(config_manager, "LOADED_MODULES", [])
    runtime = consume_config({"openspool_tag_processor": {}})
    assert runtime.process_reader_single(Reader({"__name": "reader"})) == (
        scan,
        None,
        False,
    )


def test_standalone_imports_without_runtime_packages():
    import subprocess
    import sys
    from pathlib import Path

    # Start with a clean interpreter so runtime imports from pytest cannot mask
    # a dependency. -S excludes site-packages, including all printer libraries.
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-c",
            """
import sys
sys.path.insert(0, sys.argv[1])
from openrfid.core import Filament, Material
from openrfid.middleware import RequireMaterial
from openrfid.parsers.opentag3d import OpenTag3DTagProcessor

assert 'openrfid.runtime' not in sys.modules
assert RequireMaterial()(Filament(Material('PLA'))).material.type == 'PLA'
""",
            str(Path(__file__).resolve().parents[1] / "src"),
        ],
        check=True,
    )


def test_filaman_preserves_format_and_missing_fields(monkeypatch):
    monkeypatch.setattr(config_manager, "LOADED_MODULES", [])
    runtime = consume_config({"filaman_tag_processor inventory": {}})
    parser, = runtime.tag_processors
    scan = _build_scan_result(TagType.MifareUltralight)
    invalid = json_record(b'{"protocol":"filaman"}', 0x92)
    valid = json_record(b'{"protocol":"filaman","type":"pla+"}', 0x52)
    parsed = parser.parse(scan, ndef(invalid, valid))
    assert parsed.format_name == "filaman"
    assert parsed.source_processor == "inventory"
    assert parsed.filament.to_dict() == {"material": {"type": "PLA+"}}
