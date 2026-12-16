from pathlib import Path

import pytest

from openrfid.core import ScanResult, TagType
from openrfid.middleware.valid_materials import VALID_BASE_MATERIALS
from openrfid.parsers import InvalidTagData
from openrfid.parsers.snapmaker import SnapmakerTagProcessor, constants


def test_snapmaker_types_supported_by_default():
    names = constants.FILAMENT_PROTO_MAIN_TYPE_MAPPING.values()
    assert len(names) == 18
    assert set(names) <= VALID_BASE_MATERIALS


@pytest.fixture
def decode(monkeypatch):
    capture = next(
        (Path(__file__).parent / "tags/Snapmaker").glob("*.bin")
    ).read_bytes()
    parser = SnapmakerTagProcessor()
    # Synthetic variants cannot carry a real manufacturer's signature.
    monkeypatch.setattr(
        parser, "_SnapmakerTagProcessor__verify_signature", lambda _: (True, 0)
    )
    scan = ScanResult(TagType.MifareClassic1k, b"1234", b"", b"", b"")

    def parse(main, sub, mode=0):
        data = bytearray(capture)
        data[66:70] = main.to_bytes(2, "little") + sub.to_bytes(2, "little")
        data[74] = mode
        return parser.parse(scan, bytes(data)).filament

    return parse


@pytest.mark.parametrize(
    "main,sub,name,modifiers",
    [
        (22, 0, "PEBA", None),
        (23, 9, "TPE", ("90A",)),
        (26, 13, "PA6-GF", ("Full Spectrum",)),
        (27, 18, "ASA-CF", ("Aero",)),
    ],
)
def test_u1_materials(decode, main, sub, name, modifiers):
    filament = decode(main, sub)
    assert filament.material.type == name
    assert filament.material.modifiers == modifiers


@pytest.mark.parametrize("main,sub", [(0, 1), (7, 1), (1, 20)])
def test_invalid_material_codes(decode, main, sub):
    with pytest.raises(InvalidTagData):
        decode(main, sub)


@pytest.mark.parametrize("sub, modifiers", [(0, None), (19, ("Gradient",))])
@pytest.mark.parametrize(
    "mode, name", [(0, "segmented"), (1, "gradient"), (2, "gradient")]
)
def test_snapmaker_color_mode(decode, sub, modifiers, mode, name):
    filament = decode(1, sub, mode)
    assert filament.material.modifiers == modifiers
    assert filament.appearance.color_mode.value == name
    assert filament.metadata["multi_color_mode"] == str(mode)
