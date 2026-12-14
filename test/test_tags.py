import os
from pathlib import Path

import pytest
import yaml

from openrfid.core import ScanResult, TagType
from openrfid.parsers.anycubic.processor import AnycubicTagProcessor
from openrfid.parsers.bambu.processor import BambuTagProcessor
from openrfid.parsers.creality.processor import CrealityTagProcessor
from openrfid.parsers.elegoo.processor import ElegooTagProcessor
from openrfid.parsers.filaman import FilamanTagProcessor
from openrfid.parsers.openspool.processor import OpenspoolTagProcessor
from openrfid.parsers.opentag3d import OpenTag3DTagProcessor
from openrfid.parsers.qidi.processor import QidiTagProcessor
from openrfid.parsers.snapmaker.processor import SnapmakerTagProcessor
from openrfid.parsers.spoolease.processor import SpooleaseTagProcessor
from openrfid.parsers.tag_processor import TagProcessor
from openrfid.parsers.tigertag.processor import TigerTagProcessor

FIXTURES_ROOT = Path(__file__).resolve().parent / "tags"

CREALITY_ENCRYPTION_KEY_ENV_VAR = "FILAMENT_DETECT_TEST_CREALITY_ENCRYPTION_KEY"


def _collect_fixture_cases() -> list[Path]:
    return sorted(FIXTURES_ROOT.glob("*/*.bin"))


def _read_required_environment_variable(name: str, processor_name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        pytest.skip(
            f"Skipping {processor_name} fixtures: missing environment variable {name}"
        )
    return value


def _build_creality_processor() -> TagProcessor:
    processor = CrealityTagProcessor(
        encryption_key=_read_required_environment_variable(
            CREALITY_ENCRYPTION_KEY_ENV_VAR, "Creality"
        ),
    )
    assert processor.encryption_key is not None, (
        "Creality processor fixture is missing a valid encryption key. "
        f"Check {CREALITY_ENCRYPTION_KEY_ENV_VAR}."
    )
    return processor


PROCESSOR_FIXTURES = {
    "OpenTag3D": {
        "build_processor": OpenTag3DTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
    "Anycubic": {
        "build_processor": AnycubicTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
    "Bambu": {
        "build_processor": BambuTagProcessor,
        "tag_type": TagType.MifareClassic1k,
    },
    "Creality": {
        "build_processor": _build_creality_processor,
        "tag_type": TagType.MifareClassic1k,
    },
    "Elegoo": {
        "build_processor": ElegooTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
    "FilaMan": {
        "build_processor": FilamanTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
    "OpenSpool": {
        "build_processor": OpenspoolTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
    "Qidi": {
        "build_processor": QidiTagProcessor,
        "tag_type": TagType.MifareClassic1k,
    },
    "SpoolEase": {
        "build_processor": SpooleaseTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
    "Snapmaker": {
        "build_processor": SnapmakerTagProcessor,
        "tag_type": TagType.MifareClassic1k,
    },
    "Tigertag": {
        "build_processor": TigerTagProcessor,
        "tag_type": TagType.MifareUltralight,
    },
}


def _get_processor_fixture(folder_name: str) -> dict:
    if folder_name not in PROCESSOR_FIXTURES:
        raise AssertionError(
            f"No processor fixture definition found for folder '{folder_name}'. "
            "Add it to PROCESSOR_FIXTURES in test/tags.py."
        )

    return PROCESSOR_FIXTURES[folder_name]


def _build_scan_result(tag_type: TagType) -> ScanResult:
    return ScanResult(
        tag_type=tag_type,
        uid=b"\x01\x02\x03\x04",
        atqa=b"\x00\x44",
        bcc=b"\x00",
        sak=b"\x00",
    )


def _assert_expected_matches_actual(expected, actual, path: str = "root") -> None:
    if isinstance(expected, dict):
        assert isinstance(actual, dict), (
            f"{path}: expected dict, got {type(actual).__name__}"
        )

        assert actual.keys() == expected.keys(), f"{path}: unexpected or missing fields"
        for key, expected_value in expected.items():
            _assert_expected_matches_actual(
                expected_value, actual[key], f"{path}.{key}"
            )
        return

    if isinstance(expected, list):
        assert isinstance(actual, list), (
            f"{path}: expected list, got {type(actual).__name__}"
        )
        assert len(actual) == len(expected), (
            f"{path}: expected {len(expected)} items, got {len(actual)}"
        )

        for index, expected_value in enumerate(expected):
            _assert_expected_matches_actual(
                expected_value, actual[index], f"{path}[{index}]"
            )
        return

    if isinstance(expected, float):
        assert actual == pytest.approx(expected), (
            f"{path}: expected {expected!r}, got {actual!r}"
        )
        return

    assert actual == expected, f"{path}: expected {expected!r}, got {actual!r}"


def expected_filament(expected_path: Path) -> dict:
    expected = yaml.safe_load(expected_path.read_text(encoding="utf-8"))
    # These derived strings follow directly from the independently recorded ARGB.
    if "colors_argb" in expected.get("appearance", {}):
        colors = [f"{value:08X}" for value in expected["appearance"]["colors_argb"]]
        expected["appearance"].update(
            colors_rgb_hex=[c[2:] for c in colors],
            colors_alpha_hex=[c[:2] for c in colors],
            colors_rgba_hex=[c[2:] + c[:2] for c in colors],
        )
    return expected


@pytest.mark.parametrize(
    "fixture_path", _collect_fixture_cases(), ids=lambda path: path.stem
)
def test_tag_processor_fixture_matches_expected_output(fixture_path: Path) -> None:
    folder_name = fixture_path.parent.name
    expected_path = fixture_path.with_suffix(".yml")
    processor_fixture = _get_processor_fixture(folder_name)

    processor = processor_fixture["build_processor"]()
    filament = processor.parse(
        _build_scan_result(processor_fixture["tag_type"]),
        fixture_path.read_bytes(),
    )

    assert expected_path.exists(), (
        f"Missing expected output file for {fixture_path.name}"
    )
    assert filament is not None, (
        f"{folder_name} returned no filament for {fixture_path.name}"
    )

    expected = expected_filament(expected_path)
    actual = filament.filament.to_dict()

    if folder_name == "Creality":
        # The encrypted capture has no independently recorded serial, supplier
        # or length. Check their layout here and exact values on the clear tag.
        metadata = actual["metadata"]
        assert metadata.pop("material_code") == "01001"
        assert len(metadata.pop("serial")) == 6
        assert len(metadata.pop("supplier_code")) == 4
        if "spool" in actual:
            spool = actual.pop("spool")
            assert spool.keys() == {"filament_length_m"}
            assert spool["filament_length_m"] > 0
    _assert_expected_matches_actual(expected, actual)
