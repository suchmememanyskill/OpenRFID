"""Composable transformations and validation for decoded filaments."""

from collections.abc import Callable, Iterable

from openrfid.core import Filament

from .material import RequireMaterial, fold_fiber_modifiers, split_fiber_modifiers
from .profiles import TemperatureProfile
from .temperature import FillMissingTemperatures, FillTemperatureMidpoints

__all__ = [
    "FillMissingTemperatures",
    "FillTemperatureMidpoints",
    "FilamentMiddleware",
    "RequireMaterial",
    "TemperatureProfile",
    "apply_middleware",
    "fold_fiber_modifiers",
    "split_fiber_modifiers",
]

FilamentMiddleware = Callable[[Filament], Filament | None]


def apply_middleware(
    filament: Filament, steps: Iterable[FilamentMiddleware]
) -> Filament | None:
    for step in steps:
        result = step(filament)
        if result is None:
            return None
        filament = result
    return filament
