from collections.abc import Mapping
from dataclasses import replace
from math import isfinite

from openrfid.core import Drying, Filament, MaterialModifier, Printing, Temperature

from .profiles import DEFAULT_TEMPERATURE_PROFILES, TemperatureProfile


def _fill_temperature(
    current: Temperature | None, defaults: Temperature | None
) -> Temperature | None:
    if current is None or defaults is None:
        return current if current is not None else defaults

    low, high, target = current.min_c, current.max_c, current.target_c
    if low is None and defaults.min_c is not None:
        limits = [value for value in (high, target) if value is not None]
        if all(defaults.min_c <= limit for limit in limits):
            low = defaults.min_c
    if high is None and defaults.max_c is not None:
        limits = [value for value in (low, target) if value is not None]
        if all(defaults.max_c >= limit for limit in limits):
            high = defaults.max_c
    profile_target = defaults.target_c
    if target is None and profile_target is not None:
        if (low is None or low <= profile_target) and (
            high is None or profile_target <= high
        ):
            target = profile_target
    return Temperature(target_c=target, min_c=low, max_c=high)


def fill_from_profile(filament: Filament, profile: TemperatureProfile) -> Filament:
    """Fill absent settings from one profile, respecting supplied setpoints and limits."""
    printing, drying = filament.printing, filament.drying
    if profile.printing is not None:
        current = printing or Printing()
        printing = Printing(
            hotend=_fill_temperature(current.hotend, profile.printing.hotend),
            bed=_fill_temperature(current.bed, profile.printing.bed),
        )
    if profile.drying is not None:
        current = drying or Drying()
        drying = Drying(
            temperature=_fill_temperature(
                current.temperature, profile.drying.temperature
            ),
            duration_hours=(
                current.duration_hours
                if current.duration_hours is not None
                else profile.drying.duration_hours
            ),
        )
    return replace(filament, printing=printing, drying=drying)


class FillMissingTemperatures:
    def __init__(self, profiles: Mapping[str, TemperatureProfile] | None = None):
        self.profiles = dict(
            DEFAULT_TEMPERATURE_PROFILES if profiles is None else profiles
        )

    def __call__(self, filament: Filament) -> Filament:
        material = filament.material
        if material is None:
            return filament

        modifiers = material.modifiers or ()
        fibers = tuple(
            modifier
            for modifier in modifiers
            if modifier in (MaterialModifier.CF, MaterialModifier.GF)
        )
        labels = (
            ("-".join((material.type, *modifiers))),
            ("-".join((material.type, *fibers))),
            material.type,
        )
        for label in dict.fromkeys(labels):
            profile = self.profiles.get(label)
            if profile is not None:
                return fill_from_profile(filament, profile)
        return filament


def _midpoint(temperature: Temperature | None) -> Temperature | None:
    if temperature is None or temperature.target_c is not None:
        return temperature
    low, high = temperature.min_c, temperature.max_c
    if (
        low is None
        or high is None
        or not isfinite(low)
        or not isfinite(high)
        or low > high
    ):
        return temperature
    return replace(temperature, target_c=low / 2 + high / 2)


class FillTemperatureMidpoints:
    """Opt into midpoint setpoints for a printer's hotend and/or bed."""

    def __init__(self, *, hotend: bool = False, bed: bool = False):
        self.hotend = hotend
        self.bed = bed

    def __call__(self, filament: Filament) -> Filament:
        if filament.printing is None:
            return filament
        printing = filament.printing
        return replace(
            filament,
            printing=replace(
                printing,
                hotend=_midpoint(printing.hotend) if self.hotend else printing.hotend,
                bed=_midpoint(printing.bed) if self.bed else printing.bed,
            ),
        )
