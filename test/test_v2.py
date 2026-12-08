from configparser import ConfigParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from openrfid.core import (
    Appearance,
    Drying,
    Filament,
    Material,
    MetadataKey,
    ParseResult,
    Printing,
    ScanResult,
    TagType,
    Temperature,
)
from openrfid.middleware import (
    FillMissingTemperatures,
    FillTemperatureMidpoints,
    TemperatureProfile,
    apply_middleware,
    split_fiber_modifiers,
)
from openrfid.parsers.creality import CrealityTagProcessor
from openrfid.parsers.qidi import QidiTagProcessor
from openrfid.parsers.snapmaker import SnapmakerTagProcessor
from openrfid.runtime.cli import consume_config
from openrfid.runtime.config.configuration import Configuration
from openrfid.runtime.exporters import webhook
from openrfid.runtime.exporters.exporter import ExporterEvent
from openrfid.runtime.reader.mifare_ultralight_reader import MifareUltralightReader

FIXTURES = Path(__file__).parent / "tags"


def test_standalone_qidi_and_snapmaker_reads():
    scan = ScanResult(TagType.MifareClassic1k, b"\x01\x02\x03\x04", b"", b"", b"")
    qidi_data = next((FIXTURES / "Qidi").glob("*.bin")).read_bytes()
    snapmaker_data = next((FIXTURES / "Snapmaker").glob("*.bin")).read_bytes()

    qidi = QidiTagProcessor().parse(scan, qidi_data)
    assert qidi.filament.material.type == "PETG"
    assert qidi.filament.material.diameter_mm is None
    assert qidi.filament.spool is None
    assert qidi.filament.printing is None

    snapmaker = SnapmakerTagProcessor().parse(scan, snapmaker_data)
    assert isinstance(snapmaker.filament.metadata[MetadataKey.SKU], str)
    assert isinstance(snapmaker.filament.metadata["tray"], str)
    assert MetadataKey.MANUFACTURING_DATE not in snapmaker.filament.metadata


@pytest.mark.parametrize(
    ("material_code", "modifiers"),
    [(b"01001", ("Hyper",)), (b"02001", ("CF", "Hyper"))],
)
def test_clear_creality_data_can_be_decoded_before_enrichment(material_code, modifiers):
    scan = ScanResult(TagType.MifareClassic1k, b"\x01\x02\x03\x04", b"", b"", b"")
    payload = b"001261150001" + material_code + b"#7F86FF0330000001" + b"0" * 14
    result = CrealityTagProcessor().parse(scan, bytes(64) + payload)

    assert result.filament.material == Material("PLA", modifiers)
    assert result.filament.spool.filament_length_m == 330
    assert result.filament.spool.nominal_filament_weight_g is None
    assert result.filament.printing is None


def test_sparse_serialization_preserves_zero_and_empty_colors():
    filament = Filament(
        appearance=Appearance(colors_argb=(), transmission_distance_mm=0),
        printing=Printing(),
        metadata={"tray": "0"},
    )

    assert filament.to_dict() == {
        "appearance": {
            "colors_argb": [],
            "colors_rgb_hex": [],
            "colors_rgba_hex": [],
            "colors_alpha_hex": [],
            "transmission_distance_mm": 0,
        },
        "metadata": {"tray": "0"},
    }


def test_serialization_formats_each_color_as_hex():
    filament = Filament(appearance=Appearance(colors_argb=(0x080022CC, 0xFF123456)))

    assert filament.to_dict()["appearance"] == {
        "colors_argb": [0x080022CC, 0xFF123456],
        "colors_rgb_hex": ["0022CC", "123456"],
        "colors_rgba_hex": ["0022CC08", "123456FF"],
        "colors_alpha_hex": ["08", "FF"],
    }


@pytest.mark.parametrize("profile_target, expected_target", [(213, 213), (250, 215)])
def test_temperature_profile_precedes_midpoint_within_read_bounds(
    profile_target, expected_target
):
    filament = Filament(
        material=Material("PLA", ("CF", "HF")),
        printing=Printing(hotend=Temperature(min_c=200, max_c=230)),
        drying=Drying(temperature=Temperature(max_c=55)),
    )
    profiles = {
        "PLA": TemperatureProfile(Printing(hotend=Temperature(target_c=208))),
        "PLA-CF": TemperatureProfile(
            Printing(hotend=Temperature(target_c=profile_target))
        ),
    }

    result = apply_middleware(
        filament,
        [FillMissingTemperatures(profiles), FillTemperatureMidpoints(hotend=True)],
    )

    assert result.printing.hotend == Temperature(
        target_c=expected_target, min_c=200, max_c=230
    )
    assert result.drying.temperature == Temperature(max_c=55)
    assert filament.printing.hotend.target_c is None


@pytest.mark.parametrize(
    "temperature",
    [
        Temperature(min_c=200),
        Temperature(min_c=230, max_c=200),
        Temperature(min_c=200, max_c=float("inf")),
        Temperature(min_c=200, max_c=230, target_c=210),
    ],
)
def test_midpoint_leaves_partial_invalid_or_explicit_setpoints(temperature):
    filament = Filament(printing=Printing(hotend=temperature))
    assert FillTemperatureMidpoints(hotend=True)(filament) == filament


@pytest.mark.parametrize(
    ("material", "expected"),
    [
        (Material("PLA-CF", ("HF", "CF")), Material("PLA", ("CF", "HF"))),
        (Material("PEI-1010-GF-CF"), Material("PEI-1010", ("GF", "CF"))),
        (Material("PC-ABS"), Material("PC-ABS")),
        (Material("PLA-HF"), Material("PLA-HF")),
        (None, None),
    ],
)
def test_split_fiber_modifiers_only_extracts_trailing_fibers(material, expected):
    filament = Filament(material=material)

    assert split_fiber_modifiers(filament).material == expected
    assert filament.material == material


@pytest.mark.parametrize("allowed_material", ["PLA-GF", "PETG"])
def test_runtime_applies_middleware_once_before_export(allowed_material, monkeypatch):
    from openrfid.runtime.config import config_manager

    monkeypatch.setattr(config_manager, "LOADED_MODULES", [])
    runtime = consume_config(
        {
            "configuration": {
                "middleware": [
                    "split_fiber_modifiers",
                    "fill_missing_temperatures",
                    "fold_fiber_modifiers",
                    "midpoint_hotend",
                    "require_material",
                ],
                "allowed_materials": [allowed_material],
            },
            "openspool_tag_processor": {},
            "webhook_exporter printer": {
                "event": "tag_read",
                "url": "https://example.test/printer",
                "body_json_template": "{{ filament | tojson }}",
            },
            "webhook_exporter inventory": {
                "event": "tag_read",
                "url": "https://example.test/inventory",
            },
            "webhook_exporter rejected": {
                "event": "tag_rejected",
                "url": "https://example.test/rejected",
            },
        }
    )
    scan = ScanResult(TagType.MifareUltralight, b"\x01\x02\x03\x04", b"", b"", b"")
    payload = b'{"protocol":"openspool","type":"PLA-GF","subtype":"HF","min_temp":200,"max_temp":230}'
    ndef = bytes([0xD2, 16, len(payload)]) + b"application/json" + payload
    tag = bytes.fromhex("e1103e00") + bytes([3, len(ndef)]) + ndef + b"\xfe"

    class FixtureReader(MifareUltralightReader):
        def start_session(self):
            pass

        def end_session(self):
            pass

        def scan(self):
            return scan

        def read_mifare_ultralight(self, scan_result):
            return tag

    reader = FixtureReader({"__name": "reader"})
    runtime.rfid_readers.append(reader)
    runtime.read_retries_left.append(0)
    runtime.start_reading_tag(0)

    middleware_inputs = []
    sent = {}

    def record_middleware_input(filament):
        middleware_inputs.append(filament)
        return filament

    def send(**kwargs):
        sent[kwargs["url"]] = kwargs["json"]
        return SimpleNamespace(raise_for_status=lambda: None)

    class EndLoop(Exception):
        pass

    def stop_after_iteration(_):
        raise EndLoop

    runtime.config.middleware = (record_middleware_input, *runtime.config.middleware)
    monkeypatch.setattr(webhook.requests, "request", send)
    monkeypatch.setattr(
        "openrfid.runtime.service.time", SimpleNamespace(sleep=stop_after_iteration)
    )

    with pytest.raises(EndLoop):
        runtime.loop()

    assert runtime.read_retries_left == [0]
    assert len(middleware_inputs) == 1
    assert middleware_inputs[0].material == Material("PLA-GF", ("HF",))
    assert middleware_inputs[0].printing.hotend.target_c is None

    if allowed_material == "PETG":
        assert set(sent) == {"https://example.test/rejected"}
        rejected = sent["https://example.test/rejected"]
        assert rejected["event"] == "tag_rejected"
        assert rejected["scan"]["uid"] == "01020304"
        assert rejected["filament"] is None
        return

    assert set(sent) == {
        "https://example.test/printer",
        "https://example.test/inventory",
    }
    printer = sent["https://example.test/printer"]
    inventory = sent["https://example.test/inventory"]
    assert inventory["event"] == "tag_read"
    assert inventory["scan"]["uid"] == "01020304"
    assert inventory["parse"] == {
        "format": "openspool",
        "source_processor": "openspool_tag_processor",
    }
    assert printer == inventory["filament"]
    assert printer["material"] == {"type": "PLA-GF", "modifiers": ["HF"]}
    assert printer["printing"]["hotend"]["target_c"] == 215
    assert "target_c" in printer["printing"]["bed"]


def test_unknown_application_middleware_is_reported_at_startup():
    with pytest.raises(
        ValueError, match="Unknown middleware 'unknown' in configuration"
    ):
        Configuration({"__name": "configuration", "middleware": "unknown"})


@pytest.mark.parametrize(
    ("filament", "expected_info"),
    [
        (Filament(), {}),
        (
            Filament(
                appearance=Appearance(colors_argb=(0x80224466,)),
                material=Material("PLA", ("CF", "HF")),
                printing=Printing(
                    Temperature(min_c=200, max_c=230), Temperature(min_c=50, max_c=70)
                ),
                metadata={MetadataKey.VENDOR: 'Test "vendor"'},
            ),
            {
                "alpha": "80",
                "bed_temp": 60,
                "color": "224466",
                "max_temp": 230,
                "min_temp": 200,
                "subtype": "HF",
                "type": "PLA-CF",
                "vendor": 'Test "vendor"',
            },
        ),
    ],
)
def test_u1_template_uses_structured_filament_and_physical_uid(
    filament, expected_info, monkeypatch
):
    cfg = ConfigParser(interpolation=None)
    cfg.read(FIXTURES.parents[1] / "examples/u1.cfg")
    exporter = webhook.WebhookExporter(
        {**cfg["webhook_exporter success_exporter"], "__name": "u1"}
    )
    scan = ScanResult(TagType.MifareUltralight, b"\x04\xab\x12\x34", b"", b"", b"")
    configuration = Configuration({**cfg["configuration"], "__name": "configuration"})
    processed = apply_middleware(filament, configuration.middleware)
    result = ParseResult(processed, scan, "test", "test")
    sent = []

    def send(**kwargs):
        sent.append(kwargs["json"])
        return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(webhook.requests, "request", send)
    exporter.export_data(
        scan,
        result,
        SimpleNamespace(name="reader", slot=2),
        event=ExporterEvent.TAG_READ,
    )

    assert sent == [{"channel": 2, "info": {"card_uid": "04AB1234", **expected_info}}]
