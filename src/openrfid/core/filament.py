"""Shared, sparse data decoded from filament tags."""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from enum import StrEnum
from types import MappingProxyType


class MaterialType(StrEnum):
    ABS = "ABS"
    ASA = "ASA"
    ASA_AERO = "ASA-AERO"
    BVOH = "BVOH"
    COPE = "COPE"
    EVA = "EVA"
    FLEX = "FLEX"
    HIPS = "HIPS"
    PA = "PA"
    PA11 = "PA11"
    PA12 = "PA12"
    PA6 = "PA6"
    PAHT = "PAHT"
    PC = "PC"
    PC_ABS = "PC-ABS"
    PC_PBT = "PC-PBT"
    PCL = "PCL"
    PCTG = "PCTG"
    PE = "PE"
    PEBA = "PEBA"
    PEEK = "PEEK"
    PEI_1010 = "PEI-1010"
    PEI_9085 = "PEI-9085"
    PEKK = "PEKK"
    PES = "PES"
    PET = "PET"
    PETG = "PETG"
    PHA = "PHA"
    PI = "PI"
    PLA = "PLA"
    PLA_AERO = "PLA-AERO"
    POM = "POM"
    PP = "PP"
    PPA = "PPA"
    PPS = "PPS"
    PPSU = "PPSU"
    PSU = "PSU"
    PVA = "PVA"
    PVB = "PVB"
    PVDF = "PVDF"
    SBS = "SBS"
    TPE = "TPE"
    TPI = "TPI"
    TPU = "TPU"


class MaterialModifier(StrEnum):
    CF = "CF"
    GF = "GF"
    HF = "HF"


class ColorMode(StrEnum):
    GRADIENT = "gradient"
    SEGMENTED = "segmented"


class MetadataKey(StrEnum):
    BARCODE = "barcode"
    BRAND = "brand"
    COLOR_NAME = "color_name"
    MANUFACTURING_DATE = "manufacturing_date"
    MULTI_COLOR_MODE = "multi_color_mode"
    SERIAL = "serial"
    SKU = "sku"
    VENDOR = "vendor"


@dataclass(frozen=True)
class Material:
    type: str
    modifiers: tuple[str, ...] | None = None
    diameter_mm: float | None = None

    def __post_init__(self):
        if not isinstance(self.type, str) or not self.type.strip():
            raise ValueError("Material type must be nonempty")
        object.__setattr__(self, "type", self.type.upper())


@dataclass(frozen=True)
class Appearance:
    colors_argb: tuple[int, ...] | None = None
    transmission_distance_mm: float | None = None
    color_mode: ColorMode | None = None


@dataclass(frozen=True)
class Spool:
    nominal_filament_weight_g: float | None = None
    measured_filament_weight_g: float | None = None
    filament_length_m: float | None = None
    reported_weight_g: float | None = None
    measured_gross_weight_g: float | None = None


@dataclass(frozen=True)
class Temperature:
    target_c: float | None = None
    min_c: float | None = None
    max_c: float | None = None


@dataclass(frozen=True)
class Printing:
    hotend: Temperature | None = None
    bed: Temperature | None = None


@dataclass(frozen=True)
class Drying:
    temperature: Temperature | None = None
    duration_hours: float | None = None


def _present_fields(model) -> dict:
    result = {}
    for model_field in fields(model):
        value = getattr(model, model_field.name)
        if value is None:
            continue
        if isinstance(
            value, (Material, Appearance, Spool, Temperature, Printing, Drying)
        ):
            value = _present_fields(value)
            if not value:
                continue
        elif isinstance(value, StrEnum):
            value = value.value
        elif isinstance(value, tuple):
            value = list(value)
        elif isinstance(value, Mapping):
            if not value:
                continue
            value = dict(value)
        result[model_field.name] = value
    if isinstance(model, Appearance) and model.colors_argb is not None:
        rgb_hex = [f"{color & 0xFFFFFF:06X}" for color in model.colors_argb]
        alpha_hex = [f"{(color >> 24) & 0xFF:02X}" for color in model.colors_argb]
        result["colors_rgb_hex"] = rgb_hex
        result["colors_rgba_hex"] = [
            rgb + alpha for rgb, alpha in zip(rgb_hex, alpha_hex)
        ]
        result["colors_alpha_hex"] = alpha_hex
    return result


@dataclass(frozen=True)
class Filament:
    material: Material
    manufacturer: str | None = None
    appearance: Appearance | None = None
    spool: Spool | None = None
    printing: Printing | None = None
    drying: Drying | None = None
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.material, Material):
            raise TypeError("A filament requires a material")
        metadata = dict(self.metadata)
        if any(
            not isinstance(k, str) or not isinstance(v, str)
            for k, v in metadata.items()
        ):
            raise TypeError("Metadata keys and values must be strings")
        object.__setattr__(self, "metadata", MappingProxyType(metadata))

    def to_dict(self) -> dict:
        """Serialize known data, including explicit zeroes and empty sequences."""
        return _present_fields(self)
