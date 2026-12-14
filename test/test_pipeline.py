"""Public contracts for the standalone model, pipeline and runtime configuration."""

from configparser import ConfigParser
from types import SimpleNamespace

import pytest

from openrfid.core import (
    Filament,
    Material,
    MaterialType,
    ParseResult,
    Printing,
    ProcessedResult,
    ScanResult,
    TagType,
    Temperature,
)
from openrfid.middleware import (
    FillMissingTemperatures,
    Rejection,
    ReplaceMaterial,
    RequireMaterial,
    SplitModifiers,
    TemperatureProfile,
    apply_middleware,
    fold_fiber_modifiers,
    process_result,
    split_fiber_modifiers,
)
from openrfid.runtime.cli import consume_config
from openrfid.runtime.config import config_manager
from openrfid.runtime.exporters import webhook


def test_material_required_and_unknown_names_allowed():
    with pytest.raises(TypeError):
        Filament()
    with pytest.raises(TypeError):
        Filament(None)
    for label in ("", "  ", None):
        with pytest.raises(ValueError):
            Material(label)
    unknown = Filament(Material("XXXXX"))
    assert isinstance(RequireMaterial()(unknown), Rejection)
    assert RequireMaterial(["XXXXX"])(unknown) is unknown


@pytest.mark.parametrize("label", ["pla", "pLa-gF", "CoPE", "xXxXx", MaterialType.COPE])
def test_type_is_uppercase_before_middleware(label):
    filament = Filament(Material(label, ("Basic",)), manufacturer="Polymaker")
    assert filament.material.type == label.upper()
    assert filament.to_dict()["material"] == {
        "type": label.upper(),
        "modifiers": ["Basic"],
    }
    assert filament.manufacturer == "Polymaker"
    assert RequireMaterial([label])(filament) is filament


def test_material_lookup_is_case_insensitive():
    filament = Filament(Material("Pla-s"))
    profile = TemperatureProfile(printing=Printing(bed=Temperature(target_c=45)))
    result = apply_middleware(
        filament,
        [
            FillMissingTemperatures({"pla-s": profile}),
            ReplaceMaterial({"pla-s": "pla"}),
            RequireMaterial(["pla"]),
        ],
    )
    assert result.material.type == "PLA"
    assert result.printing.bed.target_c == 45


def test_metadata_is_an_immutable_snapshot():
    source = {"sku": "001234"}
    filament = Filament(Material("PLA"), metadata=source)
    source.clear()
    with pytest.raises(TypeError):
        filament.metadata["sku"] = "changed"
    filament.to_dict()["metadata"].clear()
    assert filament.metadata == {"sku": "001234"}
    with pytest.raises(TypeError):
        Filament(Material("PLA"), metadata={"sku": []})


@pytest.mark.parametrize(
    "step,initial,expected",
    [
        (
            SplitModifiers(),
            Material("TPU", ("95A HF",)),
            Material("TPU", ("95A", "HF")),
        ),
        (
            ReplaceMaterial({"PLA+": Material("PLA", ("+",))}),
            Material("PLA+", ("RAPID",), 1.75),
            Material("PLA", ("+", "RAPID"), 1.75),
        ),
        (split_fiber_modifiers, Material("PPA-CF"), Material("PPA", ("CF",))),
        (fold_fiber_modifiers, Material("PPA", ("CF",)), Material("PPA-CF", ())),
        (fold_fiber_modifiers, Material("PLA", ("GF",)), Material("PLA-GF", ())),
    ],
)
def test_normalization_is_opt_in_and_repeatable(step, initial, expected):
    original = Filament(initial)
    assert apply_middleware(original, []) is original
    normalized = step(original)
    assert normalized.material == expected
    assert step(normalized) == normalized
    assert original.material == initial
    assert RequireMaterial()(normalized) is normalized


def test_first_rejection_stops_the_pipeline():
    rejection = Rejection("unsupported_material", "Expected PLA")

    def unexpected(_):
        pytest.fail("A step ran after rejection")

    filament = Filament(Material("PETG"))
    assert apply_middleware(filament, [lambda _: rejection, unexpected]) is rejection
    with pytest.raises(TypeError, match="Filament or Rejection"):
        apply_middleware(filament, [lambda _: None])


def test_named_steps_and_template_raw_access(monkeypatch):
    cfg = ConfigParser(interpolation=None)
    cfg.read_string("""
[configuration]
middleware = fill_missing_temperatures, labels, supported

[webhook_exporter report]
event = tag_read
url = https://example.test/
body_json_template = {"decoded": {{ raw | tojson }}, "processed": {{ filament | tojson }}}

[replace_material labels]
PLA-S = PLA
PLA+ = PLA, +

[require_material supported]
allowed = PLA
""")
    monkeypatch.setattr(config_manager, "LOADED_MODULES", [])
    runtime = consume_config({k: dict(cfg[k]) for k in cfg.sections()})
    scan = ScanResult(TagType.MifareUltralight, b"\x01", b"", b"", b"")
    decoded = ParseResult(Filament(Material("PLA-S")), scan, "spoolease", "reader")
    processed = process_result(decoded, runtime.config.middleware)
    assert isinstance(processed, ProcessedResult)
    assert processed.raw is decoded.filament
    assert process_result(processed, []).raw is decoded.filament
    assert processed.raw.printing is None
    assert processed.filament.material == Material("PLA")
    assert processed.filament.printing.bed.target_c == 45
    assert processed.scan is scan
    assert processed.format_name == "spoolease"
    assert processed.source_processor == "reader"
    assert isinstance(
        apply_middleware(Filament(Material("PETG")), runtime.config.middleware),
        Rejection,
    )
    sent = []

    def send(**kwargs):
        sent.append(kwargs["json"])
        return SimpleNamespace(raise_for_status=lambda: None)

    monkeypatch.setattr(webhook.requests, "request", send)
    runtime._handle_tag_read(decoded, SimpleNamespace(name="reader", slot=0))
    assert sent == [
        {
            "decoded": decoded.filament.to_dict(),
            "processed": processed.filament.to_dict(),
        }
    ]


@pytest.mark.parametrize(
    "sections",
    [
        {"require_material allowed": {"allowed": []}},
        {"replace_material midpoint_bed": {"PLA-S": "PLA"}},
        {
            "replace_material labels": {},
            "require_material labels": {"allowed": ["PLA"]},
        },
    ],
)
def test_invalid_named_steps_fail_on_startup(monkeypatch, sections):
    monkeypatch.setattr(config_manager, "LOADED_MODULES", [])
    with pytest.raises(ValueError):
        consume_config({"configuration": {}, **sections})
