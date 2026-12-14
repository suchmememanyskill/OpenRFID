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
    normalize_material,
    process_result,
    split_fiber_modifiers,
)
from openrfid.parsers.anycubic import AnycubicTagProcessor
from openrfid.parsers.bambu import BambuTagProcessor
from openrfid.parsers.creality import CrealityTagProcessor
from openrfid.parsers.qidi import QidiTagProcessor
from openrfid.parsers.snapmaker import SnapmakerTagProcessor
from openrfid.runtime.cli import consume_config
from openrfid.runtime.config.configuration import Configuration
from openrfid.runtime.exporters import webhook
from openrfid.runtime.exporters.exporter import ExporterEvent
from openrfid.runtime.reader.mifare_ultralight_reader import MifareUltralightReader

FIXTURES = Path(__file__).parent / "tags"


@pytest.fixture
def u1_config():
    cfg = ConfigParser(interpolation=None)
    cfg.read(FIXTURES.parents[1] / "examples/u1.cfg")
    configuration = Configuration({**cfg["configuration"], "__name": "u1"})
    exporter = webhook.WebhookExporter(
        {**cfg["webhook_exporter success_exporter"], "__name": "u1"}
    )
    return configuration, exporter


def parse_bambu_material(code, tag_type, detail):
    scan = ScanResult(TagType.MifareClassic1k, b"\x01\x02\x03\x04", b"", b"", b"")
    data = bytearray((FIXTURES / "Bambu/PLA-Basic-Bronze.bin").read_bytes())
    data[24:32] = code.encode().ljust(8, b"\x00")
    data[32:48] = tag_type.encode().ljust(16, b"\x00")
    data[64:80] = detail.encode().ljust(16, b"\x00")
    return BambuTagProcessor().parse(scan, bytes(data))


# Material fields from queengooborg/Bambu-Lab-RFID-Library, Support Material.
@pytest.mark.parametrize(
    "code, tag_type, detail, expected",
    [
        ("GFS06", "ABS-S", "Support for ABS", "ABS"),
        ("GFS03", "PA-S", "Support For PA", "PA"),
        ("GFS01", "Support", "Support G", "PA"),
        ("GFS00", "Support", "Support W", "PLA"),
        ("GFS00", "PLA-S", "Support W", "PLA"),
        ("GFS02", "PLA-S", "Support For PLA", "PLA"),
        ("GFS05", "PLA-S", "Support for PLA", "PLA"),
    ],
)
def test_bambu_support_fields_through_u1_pipeline(
    code, tag_type, detail, expected, u1_config
):
    parsed = parse_bambu_material(code, tag_type, detail)
    configuration, _ = u1_config
    result = process_result(parsed, configuration.middleware)
    assert result.raw.material == Material(f"{expected}-S", diameter_mm=1.75)
    assert result.raw.metadata["filament_type"] == tag_type
    assert result.raw.metadata["detailed_type"] == detail
    assert result.filament.material == Material(expected, ("Support",), 1.75)


@pytest.mark.parametrize(
    "code, tag_type, detail, expected",
    [
        ("GFS04", "PVA", "PVA", Material("PVA", diameter_mm=1.75)),
        (
            "GFS00",
            "Support",
            "Support Unknown",
            Material("SUPPORT", ("Unknown",), 1.75),
        ),
    ],
)
def test_bambu_only_resolves_known_support_pairs(code, tag_type, detail, expected):
    filament = parse_bambu_material(code, tag_type, detail).filament
    assert filament.material == expected
    assert normalize_material(filament) is filament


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
    "label, modifiers",
    [
        ("PLA-Silk", ("Silk",)),
        ("PLA-Matte", ("Matte",)),
        ("PLA-Luminous", ("Luminous",)),
        ("PLA-High Speed", ("High", "Speed")),
        ("PLA?High?Speed", ("High", "Speed")),
    ],
)
def test_anycubic_material_aliases_through_u1_pipeline(label, modifiers, u1_config):
    scan = ScanResult(TagType.MifareUltralight, b"\x01", b"", b"", b"")
    data = bytearray(next((FIXTURES / "Anycubic").glob("*.bin")).read_bytes())
    data[0x3C:0x4C] = label.encode("ascii").ljust(16, b"\x00")
    parsed = AnycubicTagProcessor().parse(scan, bytes(data))
    configuration, _ = u1_config
    result = process_result(parsed, configuration.middleware)
    assert result.raw is parsed.filament
    assert result.filament.material == Material("PLA", modifiers, 1.75)


def test_anycubic_uses_format_brand_only_when_tag_brand_is_blank():
    scan = ScanResult(TagType.MifareUltralight, b"\x01", b"", b"", b"")
    data = bytearray(next((FIXTURES / "Anycubic").glob("*.bin")).read_bytes())
    parser = AnycubicTagProcessor()
    assert parser.parse(scan, bytes(data)).filament.metadata[MetadataKey.BRAND] == "AC"

    data[0x28:0x38] = bytes(16)
    filament = parser.parse(scan, bytes(data)).filament
    assert filament.metadata[MetadataKey.BRAND] == "Anycubic"
    assert filament.manufacturer is None


@pytest.mark.parametrize(
    ("material_code", "modifiers"),
    [(b"01001", ("Hyper",)), (b"02001", ("CF", "Hyper"))],
)
def test_clear_creality_data_can_be_decoded_before_enrichment(material_code, modifiers):
    scan = ScanResult(TagType.MifareClassic1k, b"\x01\x02\x03\x04", b"", b"", b"")
    payload = b"001261150001" + material_code + b"#7F86FF0330000001" + b"0" * 14
    result = CrealityTagProcessor().parse(scan, bytes(64) + payload)

    assert result.filament.material == Material("PLA", modifiers)
    assert result.filament.metadata == {
        "brand": "Creality",
        "material_code": material_code.decode("ascii"),
        "manufacturing_date": "2026-01-15",
        "serial": "000001",
        "supplier_code": "0001",
    }
    assert result.filament.spool.filament_length_m == 330
    assert result.filament.spool.nominal_filament_weight_g is None
    assert result.filament.printing is None

    enriched = process_result(result, [FillMissingTemperatures(groups="hotend")])
    assert enriched.raw.printing is None
    assert enriched.filament.printing == Printing(
        hotend=Temperature(min_c=190, max_c=240)
    )
    assert enriched.filament.drying is None


def test_sparse_serialization_preserves_zero_and_empty_colors():
    filament = Filament(
        material=Material("PLA"),
        appearance=Appearance(colors_argb=(), transmission_distance_mm=0),
        printing=Printing(),
        metadata={"tray": "0"},
    )

    assert filament.to_dict() == {
        "material": {"type": "PLA"},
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
    filament = Filament(
        Material("PLA"), appearance=Appearance(colors_argb=(0x080022CC, 0xFF123456))
    )

    assert filament.to_dict()["appearance"] == {
        "colors_argb": [0x080022CC, 0xFF123456],
        "colors_rgb_hex": ["0022CC", "123456"],
        "colors_rgba_hex": ["0022CC08", "123456FF"],
        "colors_alpha_hex": ["08", "FF"],
    }


@pytest.mark.parametrize(
    ("group", "printing", "drying"),
    [
        ("hotend", Printing(hotend=Temperature(min_c=190, max_c=240)), None),
        ("bed", Printing(bed=Temperature(target_c=60)), None),
        ("drying", None, Drying(Temperature(target_c=50), 8)),
    ],
)
def test_fill_one_temperature_group(group, printing, drying):
    config = Configuration({"__name": "config", "middleware": f"fill_missing_{group}"})
    filament = Filament(Material("PLA"))
    expected = Filament(Material("PLA"), printing=printing, drying=drying)
    assert apply_middleware(filament, config.middleware) == expected
    assert FillMissingTemperatures(groups=group)(filament) == expected


def test_selected_groups_preserve_tag_data_and_leave_other_groups_alone():
    filament = Filament(
        Material("PLA"),
        printing=Printing(hotend=Temperature(min_c=200), bed=Temperature(max_c=70)),
        drying=Drying(duration_hours=4),
    )
    filled = FillMissingTemperatures(groups=("hotend", "drying"))(filament)
    assert filled.printing.hotend == Temperature(min_c=200, max_c=240)
    assert filled.printing.bed == filament.printing.bed
    assert filled.drying == Drying(Temperature(target_c=50), 4)

    config = Configuration(
        {
            "__name": "config",
            "middleware": "fill_missing_hotend, fill_missing_drying, midpoint_hotend",
        }
    )
    result = apply_middleware(filament, config.middleware)
    assert result == FillTemperatureMidpoints(hotend=True)(filled)
    assert result.printing.hotend.target_c == 220


def test_missing_hotend_range_leaves_printing_absent():
    filament = Filament(Material("PLA-S"))
    assert FillMissingTemperatures(groups="hotend")(filament) == filament


@pytest.mark.parametrize("groups", [(), "nozzle", ("bed", "unknown")])
def test_invalid_temperature_groups(groups):
    with pytest.raises(ValueError, match="temperature groups"):
        FillMissingTemperatures(groups=groups)


@pytest.mark.parametrize(
    "modifiers, low", [(None, 210), (("HP",), 190), (("CR",), 210)]
)
def test_tpu_hotend_profiles(modifiers, low):
    filament = Filament(Material("TPU", modifiers))
    filled = FillMissingTemperatures()(filament)
    assert filled.printing.hotend == Temperature(min_c=low, max_c=240)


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
    filament = Filament(Material("PLA"), printing=Printing(hotend=temperature))
    assert FillTemperatureMidpoints(hotend=True)(filament) == filament


@pytest.mark.parametrize(
    ("material", "expected"),
    [
        (Material("PLA-CF", ("HF", "CF")), Material("PLA", ("CF", "HF"))),
        (Material("PEI-1010-GF-CF"), Material("PEI-1010", ("GF", "CF"))),
        (Material("PC-ABS"), Material("PC-ABS")),
        (Material("PLA-HF"), Material("PLA-HF")),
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
        assert rejected["rejection"]["code"] == "unsupported_material"
        assert "PLA-GF" in rejected["rejection"]["message"]
        return

    assert set(sent) == {
        "https://example.test/printer",
        "https://example.test/inventory",
    }
    printer = sent["https://example.test/printer"]
    inventory = sent["https://example.test/inventory"]
    assert "raw" not in inventory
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


def test_webhook_templates_default_missing_nested_fields_and_preserve_zero(monkeypatch):
    exporter = webhook.WebhookExporter(
        {
            "__name": "report",
            "event": "tag_read",
            "url_template": "https://example.test/{{ raw.metadata.sku | default('unknown') }}",
            "body_json_template": """{
                "min": {{ filament.printing.hotend.min_c | default(none) | tojson }},
                "bed": {{ filament.printing.bed.target_c | default(60) }}
            }""",
        }
    )
    scan = ScanResult(TagType.MifareUltralight, b"\x01", b"", b"", b"")
    filament = Filament(Material("PLA"), printing=Printing(bed=Temperature(target_c=0)))
    result = process_result(ParseResult(filament, scan, "test", "test"), [])
    sent = []

    def send(**kwargs):
        sent.append((kwargs["url"], kwargs["json"]))
        return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(webhook.requests, "request", send)
    exporter.export_data(
        scan,
        result,
        SimpleNamespace(name="reader", slot=0),
        event=ExporterEvent.TAG_READ,
    )
    assert sent == [("https://example.test/unknown", {"min": None, "bed": 0})]


@pytest.mark.parametrize(
    ("filament", "expected_info"),
    [
        (Filament(Material("PCL")), {"type": "PCL"}),
        (
            Filament(Material("PLA")),
            {"type": "PLA", "bed_temp": 60, "min_temp": 190, "max_temp": 240},
        ),
        (
            Filament(Material("PLA+")),
            {
                "type": "PLA",
                "subtype": "+",
                "bed_temp": 60,
                "min_temp": 190,
                "max_temp": 240,
            },
        ),
        (
            Filament(Material("pla-gf")),
            {
                "type": "PLA-GF",
                "subtype": "",
                "bed_temp": 60,
                "min_temp": 190,
                "max_temp": 240,
            },
        ),
        (
            Filament(Material("PLA-S")),
            {"type": "PLA", "subtype": "Support", "bed_temp": 45},
        ),
        (
            Filament(Material("ABS-S")),
            {"type": "ABS", "subtype": "Support", "bed_temp": 95},
        ),
        (
            Filament(Material("PA-S")),
            {"type": "PA", "subtype": "Support", "bed_temp": 110},
        ),
        (
            Filament(Material("TPU-AMS")),
            {"type": "TPU", "subtype": "AMS", "bed_temp": 33},
        ),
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
    filament, expected_info, monkeypatch, u1_config
):
    configuration, exporter = u1_config
    scan = ScanResult(TagType.MifareUltralight, b"\x04\xab\x12\x34", b"", b"", b"")
    result = process_result(
        ParseResult(filament, scan, "test", "test"), configuration.middleware
    )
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
