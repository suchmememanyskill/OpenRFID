from collections.abc import Iterable
from dataclasses import replace

from openrfid.core import Filament, MaterialModifier
from openrfid.core.valid_materials import VALID_BASE_MATERIALS

_FIBER_MODIFIERS = (MaterialModifier.CF, MaterialModifier.GF)


def split_fiber_modifiers(filament: Filament) -> Filament:
    """Extract trailing CF and GF suffixes from a material label."""
    material = filament.material
    if material is None:
        return filament

    label = material.type
    suffixes = []
    base, _, suffix = label.rpartition("-")
    while base and suffix in _FIBER_MODIFIERS:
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
    if material is None or not material.modifiers:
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
        self.allowed = frozenset(allowed)

    def __call__(self, filament: Filament) -> Filament | None:
        if filament.material is None or filament.material.type not in self.allowed:
            return None
        return filament
