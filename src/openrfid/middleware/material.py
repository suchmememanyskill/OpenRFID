from collections.abc import Iterable, Mapping
from dataclasses import replace

from openrfid.core import Filament, Material, MaterialModifier

from .pipeline import Rejection
from .valid_materials import VALID_BASE_MATERIALS

_FIBER_MODIFIERS = (MaterialModifier.CF, MaterialModifier.GF)


class ReplaceMaterial:
    """Apply one case-insensitive alias, keeping existing modifiers and diameter."""

    def __init__(self, aliases: Mapping[str, str | Material]):
        self.aliases: dict[str, Material] = {}
        for label, target in aliases.items():
            key = label.upper()
            if not key.strip() or key in self.aliases:
                raise ValueError(f"Empty or duplicate material alias {label!r}")
            self.aliases[key] = Material(target) if isinstance(target, str) else target

    def __call__(self, filament: Filament) -> Filament:
        material = filament.material
        modifiers = material.modifiers
        target = self.aliases.get(material.type)
        # Anycubic splits "PLA-High Speed" into type "PLA-HIGH" and modifier "Speed".
        if target is None and modifiers:
            target = self.aliases.get(f"{material.type} {modifiers[0].upper()}")
            if target is not None:
                modifiers = modifiers[1:]
        if target is None:
            return filament
        if target.modifiers:
            modifiers = tuple(dict.fromkeys((*target.modifiers, *(modifiers or ()))))
        diameter = material.diameter_mm
        if diameter is None:
            diameter = target.diameter_mm
        return replace(filament, material=Material(target.type, modifiers, diameter))


# Each entry maps a complete tag label to a base type and one modifier.
MATERIAL_ALIASES = {
    "PLA+": ("PLA", "+"),
    "PLA-SILK": ("PLA", "Silk"),
    "PLA-MATTE": ("PLA", "Matte"),
    "PLA-LUMINOUS": ("PLA", "Luminous"),
    "PLA-HIGH SPEED": ("PLA", "High Speed"),
    "PLA?HIGH?SPEED": ("PLA", "High Speed"),
    "PLA-S": ("PLA", "Support"),
    "ABS-S": ("ABS", "Support"),
    "PA-S": ("PA", "Support"),
    "TPU-AMS": ("TPU", "AMS"),
}

normalize_material = ReplaceMaterial(
    {
        label: Material(base, (modifier,))
        for label, (base, modifier) in MATERIAL_ALIASES.items()
    }
)


class SplitModifiers:
    """Split combined modifier strings only when requested by the consumer."""

    def __init__(self, separator: str | None = None):
        if separator is not None and (not isinstance(separator, str) or not separator):
            raise ValueError("Modifier separator must be a nonempty string")
        self.separator = separator

    def __call__(self, filament: Filament) -> Filament:
        material = filament.material
        if not material.modifiers:
            return filament
        modifiers = tuple(
            part.strip()
            for modifier in material.modifiers
            for part in modifier.split(self.separator)
            if part.strip()
        )
        return replace(filament, material=replace(material, modifiers=modifiers))


def split_fiber_modifiers(filament: Filament) -> Filament:
    """Extract trailing CF and GF suffixes from a material label."""
    material = filament.material

    label = material.type
    suffixes = []
    base, _, suffix = label.rpartition("-")
    while base.strip() and suffix in _FIBER_MODIFIERS:
        suffixes.append(suffix)
        label = base
        base, _, suffix = label.rpartition("-")
    if not suffixes:
        return filament

    modifiers = tuple(dict.fromkeys((*reversed(suffixes), *(material.modifiers or ()))))
    return replace(
        filament, material=replace(material, type=label, modifiers=modifiers)
    )


def fold_fiber_modifiers(filament: Filament) -> Filament:
    """Move CF and GF into the material name for printers that expect suffixes."""
    material = filament.material
    if not material.modifiers:
        return filament

    suffixes = [fiber for fiber in _FIBER_MODIFIERS if fiber in material.modifiers]
    if not suffixes:
        return filament
    material_type = material.type
    for fiber in suffixes:
        if fiber not in material_type.split("-")[1:]:
            material_type += f"-{fiber}"
    return replace(
        filament,
        material=replace(
            material,
            type=material_type,
            modifiers=tuple(
                modifier
                for modifier in material.modifiers
                if modifier not in _FIBER_MODIFIERS
            ),
        ),
    )


class RequireMaterial:
    def __init__(self, allowed: Iterable[str] = VALID_BASE_MATERIALS):
        self.allowed = frozenset(label.upper() for label in allowed)

    def __call__(self, filament: Filament) -> Filament | Rejection:
        if filament.material.type not in self.allowed:
            return Rejection(
                "unsupported_material",
                f"Unsupported material {filament.material.type!r}",
            )
        return filament
