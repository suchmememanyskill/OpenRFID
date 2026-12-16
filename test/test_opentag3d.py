"""Independent payload offsets exercise the bundled official schema and NDEF path."""
from contextlib import nullcontext
import copy
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

from openrfid.core import ScanResult, TagType
from openrfid.middleware import Rejection, RequireMaterial, fold_fiber_modifiers
from openrfid.parsers import InvalidTagData
from openrfid.parsers.opentag3d import OpenTag3DTagProcessor
from openrfid.parsers.opentag3d.schema import SCHEMAS, decode_payload


@pytest.fixture
def processor():
    return OpenTag3DTagProcessor()


@pytest.fixture
def scan():
    return ScanResult(TagType.MifareUltralight, b"\x01\x02\x03\x04", b"\x00\x44", b"\x00", b"\x00")


@pytest.fixture
def payload():
    # Preserve the supplied capture's actual length, including its omitted tail.
    path = Path(__file__).parent / "tags/OpenTag3D/Polar Filament PLA Pure Light Blue.payload.hex"
    return bytearray.fromhex(path.read_text())


def record(payload, mime=b"application/opentag3d", long=False, flags=0xc0, identifier=b""):
    header = flags | 2 | (0 if long else 0x10) | (8 if identifier else 0)
    length = len(payload).to_bytes(4 if long else 1, "big")
    return bytes([header, len(mime)]) + length + (bytes([len(identifier)]) if identifier else b"") + mime + identifier + payload


def tag(message, padding=b""):
    length = bytes([len(message)]) if len(message) < 255 else b"\xff" + len(message).to_bytes(2, "big")
    return bytes.fromhex("e1103e00") + padding + b"\x03" + length + message + b"\xfe"


def test_fixture_payload_is_independent(payload):
    assert len(payload) == 216
    assert payload[:5] == b"\x07\xd0PLA"


def test_binary_fixture_wraps_captured_payload(payload):
    # Only framing and simulated system memory are generated. Assert the main
    # fixture suite receives exactly the captured payload, with its real length.
    path = Path(__file__).parent / "tags/OpenTag3D/Polar Filament PLA Pure Light Blue.bin"
    expected = bytes(12) + tag(record(payload))
    assert path.read_bytes() == expected.ljust(540, b"\x00")


def test_modified_payload_utf8_multicolor_and_td(processor, scan, payload):
    # Exercise fields the real single-color spool does not populate, while
    # leaving the saved fixture faithful to the captured payload.
    payload[12:28] = "Example Mfg Ω".encode().ljust(16, b"\x00")
    payload[60:76] = bytes.fromhex("ff804080 002244ff 00000000 00000000")
    payload[167] = 118
    result = processor.parse(scan, tag(record(payload)))
    assert result.filament.manufacturer == "Example Mfg Ω"
    assert result.filament.appearance.colors_argb == (0x80ff8040, 0xff002244)
    assert result.filament.appearance.transmission_distance_mm == pytest.approx(11.8)


@pytest.mark.parametrize("long", [False, True])
def test_multiple_records_and_identifier(processor, scan, payload, long):
    message = record(b"{}", b"application/json", flags=0x80)
    message += record(payload, long=long, flags=0x40, identifier=b"spool")
    result = processor.parse(scan, tag(message))
    assert result.filament.manufacturer == "Polar Filament"
    assert result.filament.appearance.colors_argb == (0xff14addb,)
    json.dumps(result.filament.to_dict())


@pytest.mark.parametrize("version", [2000, 2001, 2002, 2003, 2004, 2005])
def test_supported_and_newer_minor_versions(processor, scan, payload, caplog, version):
    payload[:2] = version.to_bytes(2, "big")
    assert processor.parse(scan, tag(record(payload))) is not None
    assert ("newer than supported" in caplog.text) == (version > 2004)


@pytest.mark.parametrize("version", [0, 1003, 3000])
def test_unsupported_major_versions(processor, scan, payload, version):
    payload[:2] = version.to_bytes(2, "big")
    with pytest.raises(InvalidTagData):
        processor.parse(scan, tag(record(payload)))


@pytest.mark.parametrize("payload", [b"", b"\x07"])
def test_missing_version(processor, scan, payload):
    with pytest.raises(InvalidTagData):
        processor.parse(scan, tag(record(payload)))


def test_short_payload_keeps_only_the_reported_target(processor, scan, payload):
    payload[132:139] = bytes(7)
    # The record actually ends after target temperature; missing fields are zero.
    result = processor.parse(scan, tag(record(payload[:145])))
    assert result.filament.to_dict()["printing"] == {"hotend": {"target_c": 215}}
    assert "spool" not in result.filament.to_dict()
    assert "manufacturing_date" not in result.filament.metadata
    assert decode_payload(payload[:145], SCHEMAS[2])["mfg_time"] is None


def test_primary_transparent_black_and_cf_modifier(processor, scan, payload):
    payload[60:76] = bytes(16)
    payload[7:12] = b"CF\x00\x00\x00"
    result = processor.parse(scan, tag(record(payload)))
    assert result.filament.appearance.colors_argb == (0,)
    assert result.filament.material.type == "PLA"
    assert result.filament.material.modifiers == ("CF",)
    assert fold_fiber_modifiers(result.filament).material.type == "PLA-CF"


@pytest.mark.parametrize("offset,value", [(12, 255), (134, 13), (136, 25), (145, 60)])
def test_invalid_text_date_time_or_temperature(processor, scan, payload, offset, value):
    payload[offset] = value
    with pytest.raises(InvalidTagData):
        processor.parse(scan, tag(record(payload)))


def test_unknown_material_can_be_rejected_by_middleware(processor, scan, payload):
    payload[2:7] = b"XXXXX"
    result = processor.parse(scan, tag(record(payload)))
    assert result.filament.material.type == "XXXXX"
    assert isinstance(RequireMaterial()(result.filament), Rejection)


def test_unrelated_mime(processor, scan, payload):
    assert processor.parse(scan, tag(record(payload, b"application/other"))) is None


def test_truncated_payload_record(processor, scan, payload):
    assert processor.parse(scan, tag(record(payload))[:-8]) is None


def test_all_schema_fields(payload):
    expected_path = Path(__file__).parent / "tags/OpenTag3D/Polar Filament PLA Pure Light Blue.decoded.yml"
    expected = yaml.safe_load(expected_path.read_text())
    actual = decode_payload(payload, SCHEMAS[2])
    assert actual.keys() == expected.keys()
    for key, value in expected.items():
        assert actual[key] == (pytest.approx(value) if isinstance(value, float) else value)


def test_schema_controls_new_fields_offsets_and_scaling(payload):
    schema = copy.deepcopy(SCHEMAS[2])
    schema["core"]["fields"].append({"id": "future_field", "type": "int", "start": "0x9E", "length": 2, "scaling": 0.5})
    assert decode_payload(payload, schema)["future_field"] == 500


def test_no_schema_io_during_scans(processor, scan, payload, monkeypatch):
    def unexpected_read(*args, **kwargs):
        pytest.fail("Schema should be loaded only once at module import")
    monkeypatch.setattr(Path, "read_text", unexpected_read)
    assert processor.parse(scan, tag(record(payload))) is not None
    assert processor.parse(scan, tag(record(payload))) is not None


def test_batch_serial_and_tag_uid_are_independent(processor, scan, payload):
    payload[76:108] = b"BATCH-8".ljust(32, b"\0")
    result = processor.parse(scan, tag(record(payload)))

    assert result.scan.uid == b"\x01\x02\x03\x04"
    assert result.filament.metadata["serial"] == "BATCH-8"


def test_long_payload_ignores_reserved_extension_bytes(processor, scan, payload):
    payload.extend(bytes(80))
    result = processor.parse(scan, tag(record(payload, long=True)))
    assert result.filament.material.diameter_mm == 1.75
    assert result.filament.spool.nominal_filament_weight_g == 1000


def test_configuration_runtime_and_webhook(scan, payload, monkeypatch):
    # Import the application's real configuration factory without Linux-only
    # GPIO/SPI modules; this test never constructs or accesses physical hardware.
    monkeypatch.setitem(sys.modules, "gpiod", ModuleType("gpiod"))
    monkeypatch.setitem(sys.modules, "spidev", ModuleType("spidev"))
    import openrfid.runtime.config.config_manager as manager
    from openrfid.runtime.cli import consume_config

    monkeypatch.setattr(manager, "LOADED_MODULES", [])
    runtime = consume_config({
        "opentag3d_tag_processor enabled": {},
        "opentag3d_tag_processor disabled": {"enabled": "false"},
        "webhook_exporter": {
            "event": "tag_read", "url": "https://example.test/filament",
            "body_json_template": '{"type":"{{ filament.material.type }}","min_temp":{{ filament.printing.hotend.min_c }}}',
        },
    })
    assert [p.name for p in runtime.mifare_ultralight_processors] == ["enabled"]
    reader = SimpleNamespace(
        session=nullcontext,
        scan=lambda: scan, read_mifare_ultralight=lambda _: tag(record(payload)),
        name="test_reader", slot=0,
    )
    filament, retry = runtime.process_mifare_ultralight(reader, scan)
    assert filament is not None and not retry
    requests = []
    def capture_request(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(raise_for_status=lambda: None)
    monkeypatch.setattr("openrfid.runtime.exporters.webhook.requests.request", capture_request)
    runtime._handle_tag_read(filament, reader)
    assert requests[0]["json"] == {"type": "PLA", "min_temp": 205}


@pytest.mark.parametrize("version,legacy,current,grams", [
    (2003, 216, 9999, "2160"),  # reserved bytes on pre-2.004 tags
    (2004, 216, 0, "2160"),
    (2004, 0, 2160, "2160"),
    (2004, 216, 325, "325"),
    (2004, 0, 10000, "10000"),
    (2004, 0, 0, None),
])
def test_mfi_load_in_grams(processor, scan, payload, version, legacy, current, grams):
    payload[:2] = version.to_bytes(2, "big")
    payload[0xA9] = legacy
    payload[0xAB:0xAD] = current.to_bytes(2, "big")
    result = processor.parse(scan, tag(record(payload)))
    assert result.filament.metadata.get("mfi_load_g") == grams


def test_short_v2004_payload_retains_deprecated_load(processor, scan, payload):
    payload[:2] = (2004).to_bytes(2, "big")
    result = processor.parse(scan, tag(record(payload[:0xAB])))
    assert result.filament.metadata["mfi_load_g"] == "2160"


@pytest.mark.parametrize("version", [2001, 2002, 2003, 2004])
def test_production_measurements_and_brand(processor, scan, payload, version):
    payload[:2] = version.to_bytes(2, "big")
    payload[0xA2:0xA6] = bytes.fromhex("0150 04BF")  # 336 m, 1215 g
    filament = processor.parse(scan, tag(record(payload))).filament
    spool = filament.to_dict()["spool"]
    weight_key = "measured_gross_weight_g" if version >= 2004 else "measured_filament_weight_g"
    assert spool == {
        "nominal_filament_weight_g": 1000,
        "filament_length_m": 336,
        weight_key: 1215,
    }
    assert filament.metadata.get("chamber_target_c") == ("0" if version >= 2002 else None)
    if version >= 2004:
        assert filament.metadata["brand"] == "Polar Filament"
        assert filament.manufacturer is None
    else:
        assert filament.manufacturer == "Polar Filament"
        assert "brand" not in filament.metadata


def test_missing_chamber_field_is_distinct_from_zero(processor, scan, payload):
    payload[:2] = (2004).to_bytes(2, "big")
    result = processor.parse(scan, tag(record(payload[:0x93])))
    assert "chamber_target_c" not in result.filament.metadata
